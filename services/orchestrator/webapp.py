"""The built desktop app for remote use (implementation_plan.md §21.7), and the tunnel's password gate.

``npm run build`` (apps/desktop) writes the app to apps/desktop/dist; the backend then serves it at ``/`` next to the
API, so one port carries everything and a tunnel needs no dev server. Paths the app routes itself fall back to
index.html.

The gate is the same as the dev server's (apps/desktop/vite.config.ts): a request that came through a Cloudflare
tunnel (it carries ``cf-connecting-ip`` or ``cf-ray``) must give the password tunnel.ps1 stored in
data/tunnel/password.json (HTTP Basic, user ``are``); with no password file, remote access is refused. Requests made on
this computer are not affected.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "apps" / "desktop" / "dist"
PASSWORD_FILE = ROOT / "data" / "tunnel" / "password.json"


class TunnelGate:
    """ASGI middleware: HTTP and WebSocket requests from a tunnel need the stored password."""

    def __init__(self, app, password_file: Path = PASSWORD_FILE):
        self.app = app
        self.password_file = password_file
        self._cached: tuple[float, str, bytes] | None = None

    def _expected(self) -> tuple[str, bytes] | None:
        try:
            mtime = self.password_file.stat().st_mtime
            if not self._cached or self._cached[0] != mtime:
                d = json.loads(self.password_file.read_text(encoding="utf-8"))
                self._cached = (mtime, str(d["salt"]), bytes.fromhex(d["sha256"]))
            return self._cached[1], self._cached[2]
        except (OSError, ValueError, KeyError):
            self._cached = None
            return None

    @staticmethod
    def _password(header: bytes | None) -> str | None:
        if not header or not header[:6].lower() == b"basic ":
            return None
        try:
            decoded = base64.b64decode(header[6:].strip()).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return None
        return decoded.split(":", 1)[1] if ":" in decoded else None

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        if b"cf-connecting-ip" not in headers and b"cf-ray" not in headers:
            return await self.app(scope, receive, send)
        want = self._expected()
        password = self._password(headers.get(b"authorization"))
        if want and password is not None:
            got = hashlib.sha256((want[0] + password).encode("utf-8")).digest()
            if hmac.compare_digest(got, want[1]):
                return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        if not want:
            response = PlainTextResponse("Remote access is off. Start it with tunnel.ps1 on the computer running ARE.", 403)
        else:
            response = PlainTextResponse("Password required", 401, headers={"WWW-Authenticate": 'Basic realm="ARE", charset="UTF-8"'})
        await response(scope, receive, send)


def mount(app: FastAPI, dist: Path = DIST) -> None:
    """Serve the built app at / (register after every API route: this one catches the rest)."""

    @app.get("/{path:path}", include_in_schema=False)
    def built_app(path: str):
        if path.startswith("api/") or path == "api":
            raise HTTPException(404, "not found")
        index = dist / "index.html"
        if not index.is_file():
            return PlainTextResponse("The app is not built. Run `npm run build` in apps/desktop (or use the dev server on "
                                     "http://localhost:1420).", 404)
        root = dist.resolve()
        f = (root / path).resolve()
        if path and root in f.parents and f.is_file():
            # Vite names built assets by their content, so they never change under the same name
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(f, headers={"Cache-Control": cache})
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
