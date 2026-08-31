"""Method Card LLM backends: Ollama model choice and request shape, Claude response handling.

The Anthropic SDK is not installed in this environment, so the Claude path is exercised with a
fake client that mimics ``client.beta.messages.stream(...)`` — it checks our request arguments
and our handling of stop reasons, not the live API.
"""

from __future__ import annotations

import json
import sys
import types
from contextlib import contextmanager

import httpx
import pytest

from services.intake import llm
from services.intake.llm import ClaudeExtractor, ExtractionError, OllamaExtractor, pick_ollama_model

SCHEMA = {"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"]}


# ─── Ollama ───────────────────────────────────────────────────────────────────

INSTALLED = [
    {"name": "hf.co/x/Unlimited-OCR-GGUF:Q4_K_M", "size": 3_000},
    {"name": "gemma4:12b", "size": 7_600},
    {"name": "huihui_ai/gemma-4-abliterated:e4b", "size": 9_600},
    {"name": "nomic-embed-text:latest", "size": 300},
    {"name": "llama3.2:latest", "size": 2_000},
]


def test_pick_model_prefers_requested_then_largest_general_model():
    assert pick_ollama_model(INSTALLED, "llama3.2") == "llama3.2"
    assert pick_ollama_model(INSTALLED, "not-installed") == "gemma4:12b"  # abliterated/OCR/embed skipped
    assert pick_ollama_model(INSTALLED, None) == "gemma4:12b"
    assert pick_ollama_model([{"name": "nomic-embed-text", "size": 1}], None) is None


def test_ollama_request_sets_context_and_schema(monkeypatch):
    seen = {}

    def fake_post(url, json, timeout):
        seen.update(url=url, body=json)
        return httpx.Response(200, json={"message": {"content": '{"task": "segmentation"}'}, "done_reason": "stop"},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    out = OllamaExtractor("gemma4:12b", "http://ollama", num_ctx=16384).extract("sys", "user", SCHEMA)
    assert out == {"task": "segmentation"}
    assert seen["url"] == "http://ollama/api/chat"
    assert seen["body"]["format"] == SCHEMA and seen["body"]["stream"] is False
    assert seen["body"]["options"] == {"num_ctx": 16384, "temperature": 0}


@pytest.mark.parametrize("payload,err", [
    ({"message": {"content": "{"}, "done_reason": "length"}, "context limit"),
    ({"message": {"content": "not json"}, "done_reason": "stop"}, "invalid JSON"),
])
def test_ollama_bad_outputs_raise(monkeypatch, payload, err):
    monkeypatch.setattr(llm.httpx, "post", lambda url, json, timeout: httpx.Response(
        200, json=payload, request=httpx.Request("POST", url)))
    with pytest.raises(ExtractionError, match=err):
        OllamaExtractor("m", "http://ollama").extract("s", "u", SCHEMA)


# ─── Claude (fake SDK) ────────────────────────────────────────────────────────

class _Block:
    def __init__(self, text):
        self.type, self.text = "text", text


class _Msg:
    def __init__(self, text, stop_reason="end_turn"):
        self.content, self.stop_reason = [_Block(text)], stop_reason


class _FakeClient:
    def __init__(self, msg):
        self.msg, self.kwargs = msg, None
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(stream=self._stream))

    @contextmanager
    def _stream(self, **kwargs):
        self.kwargs = kwargs
        yield types.SimpleNamespace(get_final_message=lambda: self.msg)


@pytest.fixture
def fake_anthropic(monkeypatch):
    """Minimal stand-in for the `anthropic` module (only the error classes our code catches)."""
    mod = types.ModuleType("anthropic")

    class APIStatusError(Exception):
        status_code, message = 500, "err"

    class RateLimitError(APIStatusError):
        pass

    class APIConnectionError(Exception):
        pass

    mod.APIStatusError, mod.RateLimitError, mod.APIConnectionError = APIStatusError, RateLimitError, APIConnectionError
    monkeypatch.setitem(sys.modules, "anthropic", mod)
    return mod


def test_claude_request_shape_and_success(fake_anthropic):
    client = _FakeClient(_Msg(json.dumps({"task": "segmentation"})))
    out = ClaudeExtractor(client, model="claude-opus-5-5").extract("sys", "paper text", SCHEMA)
    assert out == {"task": "segmentation"}
    kw = client.kwargs
    assert kw["model"] == "claude-opus-5-5" and kw["system"] == "sys"
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA}
    assert kw["messages"] == [{"role": "user", "content": "paper text"}]


@pytest.mark.parametrize("msg,err", [
    (_Msg("", "refusal"), "declined"),
    (_Msg("{", "max_tokens"), "token limit"),
    (_Msg("not json"), "invalid JSON"),
])
def test_claude_stop_reasons(fake_anthropic, msg, err):
    with pytest.raises(ExtractionError, match=err):
        ClaudeExtractor(_FakeClient(msg)).extract("s", "u", SCHEMA)


def test_claude_api_errors_become_extraction_errors(fake_anthropic):
    client = _FakeClient(None)

    @contextmanager
    def boom(**kwargs):
        raise fake_anthropic.RateLimitError("slow down")
        yield  # pragma: no cover

    client.beta.messages.stream = boom
    with pytest.raises(ExtractionError, match="rate limited"):
        ClaudeExtractor(client).extract("s", "u", SCHEMA)


def test_get_extractor_off_and_claude_without_sdk(monkeypatch):
    monkeypatch.setenv("ARE_INTAKE_LLM", "off")
    assert llm.get_extractor() is None
    monkeypatch.setenv("ARE_INTAKE_LLM", "claude")
    monkeypatch.setitem(sys.modules, "anthropic", None)  # import fails -> no Claude
    assert llm.get_extractor() is None


def test_ollama_retries_with_smaller_context_after_server_error(monkeypatch):
    calls = []

    def fake_post(url, json, timeout):
        calls.append(json)
        req = httpx.Request("POST", url)
        if len(calls) == 1:
            return httpx.Response(500, text="model runner stopped: out of memory", request=req)
        return httpx.Response(200, json={"message": {"content": '{"task": "x"}'}, "done_reason": "stop"}, request=req)

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    ext = OllamaExtractor("m", "http://ollama", num_ctx=16384)
    assert ext.extract("sys", "A" * 1000 + "\n\nFill in the card.", SCHEMA) == {"task": "x"}
    assert calls[1]["options"]["num_ctx"] == 8192
    assert calls[1]["messages"][1]["content"].endswith("Fill in the card.")
    assert len(calls[1]["messages"][1]["content"]) < 1000
    assert "retried" in ext.name


def test_ollama_error_message_includes_server_text(monkeypatch):
    monkeypatch.setattr(llm.httpx, "post", lambda url, json, timeout: httpx.Response(
        400, text="invalid format schema", request=httpx.Request("POST", url)))
    with pytest.raises(ExtractionError, match="invalid format schema"):
        OllamaExtractor("m", "http://ollama").extract("s", "u", SCHEMA)


def test_ollama_cuda_error_retries_on_cpu(monkeypatch):
    calls = []

    def fake_post(url, json, timeout):
        calls.append(json)
        req = httpx.Request("POST", url)
        if len(calls) == 1:
            return httpx.Response(500, text='{"error":"CUDA error: an illegal memory access was encountered"}', request=req)
        return httpx.Response(200, json={"message": {"content": '{"task": "x"}'}, "done_reason": "stop"}, request=req)

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    ext = OllamaExtractor("m", "http://ollama", num_ctx=16384)
    assert ext.extract("s", "u", SCHEMA) == {"task": "x"}
    assert calls[1]["options"]["num_gpu"] == 0 and calls[1]["options"]["num_ctx"] == 16384
    assert "CPU only" in ext.name
