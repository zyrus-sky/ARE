"""Allowlisting HTTP/HTTPS forward proxy — the build container's only way out (DECISION-010).

Runs inside its own container (stdlib only), attached to both the internal build network and
the outside world. The build container sits on an ``--internal`` Docker network with no route
out, so anything that ignores HTTP(S)_PROXY simply has no network.

Rules: the target host must be on the allowlist (suffix match), must not be an IP literal, the
port must be 80 or 443, and the resolved address must be public (no loopback, private, link-local,
cloud-metadata ranges — blocks DNS-rebinding tricks). Every decision is logged as a JSON line.

Usage: python proxy.py --port 3128 --allow pypi.org --allow files.pythonhosted.org ...
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import select
import socket
import socketserver
import sys
import threading
import time

ALLOWED_PORTS = {80, 443}
_HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
_log_lock = threading.Lock()


def host_allowed(host: str, allowlist: list[str]) -> bool:
    h = host.strip().lower().rstrip(".")
    if not _HOST_RE.match(h) or re.fullmatch(r"[0-9.]+", h):
        return False
    return any(h == d or h.endswith("." + d) for d in allowlist)


def public_address(host: str, port: int) -> str | None:
    """Resolve and return a public IP for host, or None if any resolved address is non-public."""
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError:
        return None
    addrs = [info[4][0] for info in infos]
    for a in addrs:
        ip = ipaddress.ip_address(a)
        if not ip.is_global or ip.is_multicast:
            return None
    return addrs[0] if addrs else None


def log(event: dict) -> None:
    event["ts"] = round(time.time(), 3)
    with _log_lock:
        sys.stdout.write(json.dumps(event) + "\n")
        sys.stdout.flush()


def relay(a: socket.socket, b: socket.socket, idle_timeout: float = 300.0) -> None:
    socks = [a, b]
    while True:
        readable, _, errored = select.select(socks, [], socks, idle_timeout)
        if errored or not readable:
            return
        for s in readable:
            data = s.recv(65536)
            if not data:
                return
            (b if s is a else a).sendall(data)


class Handler(socketserver.BaseRequestHandler):
    allowlist: list[str] = []

    def _read_head(self) -> bytes:
        data = b""
        while b"\r\n\r\n" not in data and len(data) < 65536:
            chunk = self.request.recv(4096)
            if not chunk:
                break
            data += chunk
        return data

    def _deny(self, host: str, port: int, reason: str) -> None:
        log({"host": host, "port": port, "allowed": False, "reason": reason})
        self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

    def handle(self) -> None:
        self.request.settimeout(60)
        try:
            head = self._read_head()
            first, _, rest = head.partition(b"\r\n")
            parts = first.decode("latin-1").split()
            if len(parts) != 3:
                return
            method, target, version = parts
            if method.upper() == "CONNECT":
                host, _, port_s = target.rpartition(":")
                port = int(port_s) if port_s.isdigit() else 443
            else:
                m = re.match(r"http://([^/:]+)(?::(\d+))?(/.*)?$", target)
                if not m:
                    return self._deny(target[:100], 0, "only absolute http:// or CONNECT requests")
                host, port = m.group(1), int(m.group(2) or 80)
            host = host.strip("[]").lower()
            if port not in ALLOWED_PORTS:
                return self._deny(host, port, "port not allowed")
            if not host_allowed(host, self.allowlist):
                return self._deny(host, port, "host not on allowlist")
            addr = public_address(host, port)
            if not addr:
                return self._deny(host, port, "host does not resolve to a public address")
            upstream = socket.create_connection((addr, port), timeout=30)
            log({"host": host, "port": port, "allowed": True})
            with upstream:
                if method.upper() == "CONNECT":
                    self.request.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                else:
                    path = m.group(3) or "/"
                    upstream.sendall(f"{method} {path} {version}\r\n".encode("latin-1") + rest)
                relay(self.request, upstream)
        except (OSError, ValueError) as e:
            log({"error": type(e).__name__})


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=3128)
    ap.add_argument("--allow", action="append", default=[])
    args = ap.parse_args()
    Handler.allowlist = [a.strip().lower().rstrip(".") for a in args.allow if a.strip()]
    log({"event": "start", "allowlist": Handler.allowlist})
    with Server(("0.0.0.0", args.port), Handler) as srv:
        srv.serve_forever()


if __name__ == "__main__":
    main()
