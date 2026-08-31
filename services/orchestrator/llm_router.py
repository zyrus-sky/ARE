"""
LLM Router — resolves which LLM backend to use for the /api/nodes/plan endpoint.

Priority order:
  1. vLLM  (if VLLM_BASE_URL is set)        — GPU, OpenAI-compatible, LoRA support
  2. llama.cpp server (if LLAMACPP_BASE_URL) — CPU/GPU, OpenAI-compat, LoRA support
  3. Ollama (if OLLAMA_BASE_URL / auto-detect)— OpenAI-compat, no LoRA
  4. Gemini (if GEMINI_API_KEY)              — cloud, free tier available
  5. Fallback: pure vector/keyword search    — always available, no LLM

All LLM backends (1-3) are called via the OpenAI Python SDK using a custom base_url.
"""

from __future__ import annotations
import os
import json
import logging
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Backend detection helpers
# ---------------------------------------------------------------------------

def _detect_ollama() -> str | None:
    """Return Ollama base URL if reachable, else None."""
    import urllib.request
    url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    try:
        with urllib.request.urlopen(f"{url}/api/tags", timeout=1.5) as r:
            if r.status == 200:
                return url
    except Exception:
        pass
    return None


def _build_openai_client(base_url: str, api_key: str = "none"):
    """Build an openai.OpenAI client pointed at any OpenAI-compatible endpoint."""
    try:
        import openai  # type: ignore
        return openai.OpenAI(api_key=api_key, base_url=base_url)
    except ImportError:
        return None


# ---------------------------------------------------------------------------
# Main router
# ---------------------------------------------------------------------------

class LLMRouter:
    """
    Selects and calls the best available LLM backend.
    Returns a dict: { "scripts": [...script_ids], "rationale": "..." }
    or raises RuntimeError to trigger fallback.
    """

    SYSTEM_PROMPT = (
        "You are ARE's pipeline planning assistant. "
        "Given a user intent and a JSON list of available scripts (with id, description, sector, params), "
        "return a JSON object with two keys:\n"
        '  "scripts": [ordered list of script ids to use, max 6]\n'
        '  "rationale": "brief explanation"\n'
        "Return ONLY valid JSON. No markdown, no explanation outside the JSON."
    )

    def __init__(self):
        self.backend: str | None = None
        self._client: Any = None
        self._model: str = "llama3.2"
        self._gemini_key: str | None = None
        self._resolve()

    def _resolve(self):
        # 1. vLLM
        vllm_url = os.environ.get("VLLM_BASE_URL")
        if vllm_url:
            client = _build_openai_client(f"{vllm_url}/v1")
            if client:
                self.backend = "vllm"
                self._client = client
                self._model = os.environ.get("VLLM_MODEL", "meta-llama/Llama-3.2-3B-Instruct")
                logger.info(f"LLMRouter: using vLLM @ {vllm_url} model={self._model}")
                return

        # 2. llama.cpp server
        llamacpp_url = os.environ.get("LLAMACPP_BASE_URL")
        if llamacpp_url:
            client = _build_openai_client(f"{llamacpp_url}/v1")
            if client:
                self.backend = "llamacpp"
                self._client = client
                self._model = os.environ.get("LLAMACPP_MODEL", "local-model")
                logger.info(f"LLMRouter: using llama.cpp server @ {llamacpp_url}")
                return

        # 3. Ollama (auto-detect)
        ollama_url = _detect_ollama()
        if ollama_url:
            client = _build_openai_client(f"{ollama_url}/v1")
            if client:
                self.backend = "ollama"
                self._client = client
                self._model = os.environ.get("LLM_MODEL", "llama3.2")
                logger.info(f"LLMRouter: using Ollama @ {ollama_url} model={self._model}")
                return

        # 4. Gemini
        gemini_key = os.environ.get("GEMINI_API_KEY")
        if gemini_key:
            self.backend = "gemini"
            self._gemini_key = gemini_key
            logger.info("LLMRouter: using Gemini API")
            return

        # 5. Fallback
        self.backend = "fallback"
        logger.info("LLMRouter: no LLM backend found, using pure vector search")

    def is_llm_available(self) -> bool:
        return self.backend not in (None, "fallback")

    def plan(self, intent: str, scripts_meta: list[dict], request_api_key: str | None = None) -> dict:
        """
        Returns {"scripts": [...], "rationale": "..."} or raises RuntimeError.

        Args:
            intent: user's natural-language intent string
            scripts_meta: list of script dicts from the indexer
            request_api_key: Gemini API key from frontend request header (overrides env)
        """
        # Override Gemini key from frontend if provided
        if request_api_key and self.backend in ("gemini", "fallback"):
            self._gemini_key = request_api_key
            if self.backend == "fallback":
                self.backend = "gemini"

        if not self.is_llm_available():
            raise RuntimeError("No LLM backend available")

        user_msg = (
            f"User intent: {intent}\n\n"
            f"Available scripts:\n{json.dumps(scripts_meta, indent=2)}"
        )

        if self.backend == "gemini":
            return self._call_gemini(user_msg)
        else:
            return self._call_openai_compat(user_msg)

    def _call_openai_compat(self, user_msg: str) -> dict:
        resp = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": self.SYSTEM_PROMPT},
                {"role": "user",   "content": user_msg},
            ],
            temperature=0.1,
            max_tokens=512,
        )
        raw = resp.choices[0].message.content.strip()
        return self._parse_json(raw)

    def _call_gemini(self, user_msg: str) -> dict:
        try:
            import google.generativeai as genai  # type: ignore
            genai.configure(api_key=self._gemini_key)
            model = genai.GenerativeModel("gemini-1.5-flash")
            resp = model.generate_content(
                f"{self.SYSTEM_PROMPT}\n\n{user_msg}",
                generation_config={"temperature": 0.1, "max_output_tokens": 512},
            )
            return self._parse_json(resp.text.strip())
        except ImportError:
            raise RuntimeError("google-generativeai not installed: pip install google-generativeai")

    def complete_json(self, system: str, user: str, max_tokens: int = 4096) -> dict:
        """Generic JSON completion on the resolved backend (used by paper intake's Method Card extractor)."""
        if not self.is_llm_available():
            raise RuntimeError("No LLM backend available")
        if self.backend == "gemini":
            try:
                import google.generativeai as genai  # type: ignore
            except ImportError:
                raise RuntimeError("google-generativeai not installed: pip install google-generativeai")
            genai.configure(api_key=self._gemini_key)
            resp = genai.GenerativeModel("gemini-1.5-flash").generate_content(
                f"{system}\n\n{user}",
                generation_config={"temperature": 0, "max_output_tokens": max_tokens},
            )
            return self._loads(resp.text)
        resp = self._client.chat.completions.create(
            model=self._model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0,
            max_tokens=max_tokens,
        )
        return self._loads(resp.choices[0].message.content)

    @staticmethod
    def _loads(raw: str) -> dict:
        # Strip markdown fences if any
        clean = raw.strip()
        if clean.startswith("```"):
            clean = clean.split("```")[1]
            if clean.startswith("json"):
                clean = clean[4:]
        return json.loads(clean.strip())

    @staticmethod
    def _parse_json(raw: str) -> dict:
        result = LLMRouter._loads(raw)
        if "scripts" not in result:
            raise ValueError(f"LLM returned JSON missing 'scripts' key: {result}")
        return result


# Module-level singleton
_router: LLMRouter | None = None


def get_router() -> LLMRouter:
    global _router
    if _router is None:
        _router = LLMRouter()
    return _router
