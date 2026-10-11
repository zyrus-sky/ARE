"""The built app served at / and the tunnel password gate (services/orchestrator/webapp.py, implementation_plan.md §21.7)."""

from __future__ import annotations

import base64
import hashlib
import json

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from services.orchestrator.webapp import TunnelGate, mount

TUNNEL = {"cf-ray": "8a1b2c3d4e5f-BOM", "cf-connecting-ip": "203.0.113.9"}


def basic(password: str, user: str = "are") -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


@pytest.fixture
def site(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>ARE</title>", encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("no", encoding="utf-8")
    pw = tmp_path / "password.json"
    app = FastAPI()

    @app.get("/api/ping")
    def ping():
        return {"ok": True}

    @app.websocket("/api/ws")
    async def ws(socket: WebSocket):
        await socket.accept()
        await socket.send_text("hi")
        await socket.close()

    mount(app, dist)
    app.add_middleware(TunnelGate, password_file=pw)
    return TestClient(app), pw, dist


def set_password(pw, password: str) -> None:
    salt = "0f" * 8
    pw.write_text(json.dumps({"salt": salt, "sha256": hashlib.sha256((salt + password).encode()).hexdigest()}), encoding="utf-8")


def test_the_built_app_is_served_beside_the_api(site):
    c, _, dist = site
    assert c.get("/api/ping").json() == {"ok": True}
    home = c.get("/")
    assert home.status_code == 200 and "<title>ARE</title>" in home.text and home.headers["cache-control"] == "no-cache"
    assert "<title>ARE</title>" in c.get("/library/some/page").text            # the app routes its own paths
    asset = c.get("/assets/index-abc123.js")
    assert asset.text == "console.log(1)" and "immutable" in asset.headers["cache-control"]
    assert c.get("/api/nope").status_code == 404                              # unknown API paths stay errors
    assert "secret" not in c.get("/../secret.txt").text and "secret" not in c.get("/%2e%2e/secret.txt").text
    (dist / "index.html").unlink()
    gone = c.get("/")
    assert gone.status_code == 404 and "npm run build" in gone.text


def test_tunnel_requests_need_the_password(site):
    c, pw, _ = site
    assert c.get("/api/ping").status_code == 200                              # on this computer: no gate
    off = c.get("/api/ping", headers=TUNNEL)
    assert off.status_code == 403 and "Remote access is off" in off.text      # no password file: refused
    set_password(pw, "correct horse")
    need = c.get("/", headers=TUNNEL)
    assert need.status_code == 401 and need.headers["www-authenticate"].startswith("Basic")
    assert c.get("/api/ping", headers={**TUNNEL, **basic("wrong")}).status_code == 401
    assert c.get("/api/ping", headers={**TUNNEL, "Authorization": "Basic !!notbase64"}).status_code == 401
    assert c.get("/api/ping", headers={**TUNNEL, **basic("correct horse")}).json() == {"ok": True}
    assert c.get("/", headers={"cf-ray": "x", **basic("correct horse")}).status_code == 200
    set_password(pw, "changed")                                               # a new password applies at once
    assert c.get("/api/ping", headers={**TUNNEL, **basic("correct horse")}).status_code == 401


def test_tunnel_websockets_need_the_password(site):
    c, pw, _ = site
    set_password(pw, "pw")
    with c.websocket_connect("/api/ws", headers={**TUNNEL, **basic("pw")}) as ws:
        assert ws.receive_text() == "hi"
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/api/ws", headers=TUNNEL) as ws:
            ws.receive_text()
