"""Minimal HTTP facade so resolvers can be tested with recorded fixtures."""

from __future__ import annotations

import os
import threading
import time
import urllib.parse
from typing import Any, Protocol

import httpx

USER_AGENT = "ARE-intake/0.1"
MAX_TEXT_BYTES = 5 * 1024 * 1024
MAX_PDF_BYTES = 40 * 1024 * 1024


class HttpError(Exception):
    def __init__(self, url: str, status: int | None, message: str = ""):
        super().__init__(f"{status or 'ERR'} {url} {message}".strip())
        self.url = url
        self.status = status


class Http(Protocol):
    def get_json(self, url: str, headers: dict[str, str] | None = None) -> Any: ...
    def get_text(self, url: str, headers: dict[str, str] | None = None) -> str: ...
    def get_bytes(self, url: str, max_bytes: int = MAX_PDF_BYTES) -> bytes: ...


def _auth_headers(url: str) -> dict[str, str]:
    """Optional API keys raise rate limits; they never leave their own host."""
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        return {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"}
    if url.startswith("https://huggingface.co/") and os.environ.get("HF_TOKEN"):
        return {"Authorization": f"Bearer {os.environ['HF_TOKEN']}"}
    if url.startswith("https://api.semanticscholar.org/") and os.environ.get("S2_API_KEY"):
        return {"x-api-key": os.environ["S2_API_KEY"]}
    return {}


# Hosts that ask clients to space out requests (arXiv: one request every 3 seconds)
MIN_INTERVAL_S = {"export.arxiv.org": 3.0, "arxiv.org": 1.0}
_last_request: dict[str, float] = {}
_throttle_lock = threading.Lock()


def _throttle(url: str) -> None:
    host = urllib.parse.urlparse(url).netloc
    gap = MIN_INTERVAL_S.get(host)
    if not gap:
        return
    with _throttle_lock:
        wait = _last_request.get(host, 0.0) + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request[host] = time.monotonic()


class HttpxClient:
    def __init__(self, timeout: float = 10.0):
        self._client = httpx.Client(
            timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT}
        )

    def _get(self, url: str, headers: dict[str, str] | None, max_bytes: int) -> bytes:
        _throttle(url)
        try:
            with self._client.stream("GET", url, headers={**_auth_headers(url), **(headers or {})}) as resp:
                if resp.status_code >= 400:
                    raise HttpError(url, resp.status_code)
                chunks, size = [], 0
                for chunk in resp.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise HttpError(url, None, f"response exceeds {max_bytes} bytes")
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.HTTPError as e:
            raise HttpError(url, None, type(e).__name__) from e

    def get_json(self, url: str, headers: dict[str, str] | None = None) -> Any:
        import json
        return json.loads(self._get(url, headers, MAX_TEXT_BYTES))

    def get_text(self, url: str, headers: dict[str, str] | None = None) -> str:
        return self._get(url, headers, MAX_TEXT_BYTES).decode("utf-8", errors="replace")

    def get_bytes(self, url: str, max_bytes: int = MAX_PDF_BYTES) -> bytes:
        return self._get(url, None, max_bytes)
