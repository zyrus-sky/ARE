"""AgyExtractor: the agy command line, its read-only workspace agent, and result parsing (agy is faked)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from services.intake import llm
from services.intake.llm import AGY_AGENT, AgyExtractor, ExtractionError

SCHEMA = {"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"]}


class FakeAgy:
    """Records each call and what the workspace held at that moment; replies with queued stream-json results."""

    def __init__(self, *results, stderr: str = "", returncode: int = 0):
        self.results = list(results)
        self.stderr, self.returncode = stderr, returncode
        self.calls: list[dict] = []

    def __call__(self, cmd, cwd, input, timeout, **kw):
        ws = Path(cwd)
        self.calls.append({
            "cmd": cmd, "cwd": ws, "stdin": input, "timeout": timeout,
            "files": sorted(str(p.relative_to(ws)).replace("\\", "/") for p in ws.rglob("*") if p.is_file()),
            "agent": (ws / ".agents" / "agents" / AGY_AGENT / "agent.md").read_text(encoding="utf-8"),
            "pdf": (ws / "paper.pdf").read_bytes() if (ws / "paper.pdf").exists() else None,
            "schema": json.loads((ws / "schema.json").read_text(encoding="utf-8")),
        })
        lines = [json.dumps({"event": "init", "init": {"model": "gemini-3.8-flash-medium"}})]
        if self.results:
            lines.append(json.dumps({"event": "result", "result": self.results.pop(0)}))
        return subprocess.CompletedProcess(cmd, self.returncode, "\n".join(lines), self.stderr)


def _ok(out=None, **extra):
    return {"status": "SUCCESS", "conversation_id": "c1", "structured_output": out, "response": "",
            "usage": {"input_tokens": 10, "output_tokens": 5}, **extra}


def test_command_line_and_workspace_are_read_only():
    fake = FakeAgy(_ok({"task": "segmentation"}))
    out = AgyExtractor("agy", runner=fake).extract("SYS", "SOURCES", SCHEMA, files={"../../evil/paper.pdf": b"%PDF-1"})
    assert out == {"task": "segmentation"}
    call = fake.calls[0]
    cmd = call["cmd"]
    assert "--dangerously-skip-permissions" not in cmd and "--sandbox" not in cmd
    assert cmd[cmd.index("--agent") + 1] == AGY_AGENT
    assert cmd[cmd.index("--input-format") + 1] == "stream-json" and cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert Path(cmd[cmd.index("--json-schema") + 1]) == call["cwd"] / "schema.json"  # by path: no size limit
    assert call["schema"] == SCHEMA
    # only the agent, the schema and the PDF (flattened name) are in the workspace
    assert call["files"] == [f".agents/agents/{AGY_AGENT}/agent.md", "paper.pdf", "schema.json"]
    assert call["pdf"] == b"%PDF-1"
    # the workspace is a temporary directory outside the repository, removed afterwards
    assert not call["cwd"].exists()
    assert Path(__file__).resolve().parents[2] not in call["cwd"].parents
    # the sources go on stdin as one stream-json user message, with the PDF's absolute path
    msg = json.loads(call["stdin"])
    assert msg["event"] == "user" and msg["message"]["content"].startswith("SYS\n\nSOURCES")
    assert str(call["cwd"] / "paper.pdf") in msg["message"]["content"]


def test_agent_tool_allowlist_has_no_write_shell_or_web_tools():
    md = llm.AGY_AGENT_MD
    front = md.split("---")[1]
    tools = [l.strip()[2:] for l in front.splitlines() if l.strip().startswith("- ")]
    assert set(tools) == {"read_file", "view_file", "grep_search", "list_dir", "finish"}
    assert "commandExecutionPolicy: off" in front and "excludeDefaultComponents: true" in front
    assert "subagent: false" in front


def test_response_text_fallback_strips_tool_fields():
    resp = 'Here: {"task": "detection", "toolAction": "Submitting", "toolSummary": "Finish"}'
    fake = FakeAgy(_ok(None, response=resp))
    assert AgyExtractor("agy", runner=fake).extract("S", "U", SCHEMA) == {"task": "detection"}


def test_empty_success_is_nudged_once_in_the_same_conversation():
    fake = FakeAgy(_ok(None), _ok({"task": "x"}))
    assert AgyExtractor("agy", runner=fake).extract("S", "U", SCHEMA) == {"task": "x"}
    second = fake.calls[1]["cmd"]
    assert second[second.index("--conversation") + 1] == "c1" and "-p" in second
    assert fake.calls[1]["stdin"] is None


@pytest.mark.parametrize("fake, err", [
    (FakeAgy(stderr="AGY_ERROR code=3\nnot logged in", returncode=3), "not logged in"),
    (FakeAgy({"status": "ERROR", "error": {"message": "quota exhausted"}}), "quota exhausted"),
    (FakeAgy(_ok(None), _ok(None)), "no structured answer"),
])
def test_failures_raise_extraction_errors(fake, err):
    with pytest.raises(ExtractionError, match=err):
        AgyExtractor("agy", runner=fake).extract("S", "U", SCHEMA)


def test_timeout_raises_extraction_error():
    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])
    with pytest.raises(ExtractionError, match="did not finish"):
        AgyExtractor("agy", timeout_s=5, runner=slow).extract("S", "U", SCHEMA)


def test_get_extractor_prefers_agy_over_local(monkeypatch):
    monkeypatch.setenv("ARE_INTAKE_LLM", "auto")
    monkeypatch.setattr(llm.ClaudeExtractor, "create", classmethod(lambda cls: None))
    monkeypatch.setattr(llm, "find_agy", lambda: "C:/agy/agy.exe")
    ex = llm.get_extractor()
    assert isinstance(ex, AgyExtractor) and ex.exe == "C:/agy/agy.exe"
    monkeypatch.setenv("ARE_INTAKE_LLM", "agy")
    monkeypatch.setattr(llm, "find_agy", lambda: None)
    assert llm.get_extractor() is None
