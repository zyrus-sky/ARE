"""Superset Docker sidecar launcher.

Starts and stops the Apache Superset container stack defined in
services/superset/docker-compose.yml and waits for it to be healthy.

This module is safe to call from the ARE orchestrator. It must NOT
be called from inside a sandbox session.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Optional

import requests

COMPOSE_FILE = Path(__file__).parent / "docker-compose.yml"
SUPERSET_BASE_URL = os.getenv("SUPERSET_BASE_URL", "http://localhost:8088")
HEALTH_TIMEOUT_SECONDS = 60


def start_superset(wait: bool = True) -> bool:
    """Start the Superset Docker Compose stack.

    Args:
        wait: If True, block until Superset reports healthy (or timeout).

    Returns:
        True if Superset is reachable; False on timeout or Docker error.
    """
    try:
        result = subprocess.run(
            ["docker", "compose", "-f", str(COMPOSE_FILE), "up", "-d", "--quiet-pull"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0:
            _log(f"docker compose up failed:\n{result.stderr}")
            return False

        _log("Superset containers started.")
        if wait:
            return _wait_for_health()
        return True
    except FileNotFoundError:
        _log("ERROR: `docker` not found. Install Docker Desktop and add it to PATH.")
        return False
    except subprocess.TimeoutExpired:
        _log("ERROR: docker compose up timed out after 120 s.")
        return False


def stop_superset() -> bool:
    """Stop and remove the Superset Docker Compose stack.

    Returns:
        True on success, False on error.
    """
    try:
        result = subprocess.run(
            ["docker", "compose", "-f", str(COMPOSE_FILE), "down"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode != 0:
            _log(f"docker compose down failed:\n{result.stderr}")
            return False
        _log("Superset containers stopped.")
        return True
    except Exception as exc:
        _log(f"stop_superset error: {exc}")
        return False


def is_running() -> bool:
    """Return True if Superset's health endpoint responds 200."""
    try:
        resp = requests.get(f"{SUPERSET_BASE_URL}/api/v1/health", timeout=3)
        return resp.status_code == 200
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _wait_for_health() -> bool:
    """Poll Superset /api/v1/health until it responds or times out."""
    deadline = time.monotonic() + HEALTH_TIMEOUT_SECONDS
    _log(f"Waiting up to {HEALTH_TIMEOUT_SECONDS}s for Superset to be healthy…")
    while time.monotonic() < deadline:
        if is_running():
            _log("Superset is healthy ✓")
            return True
        time.sleep(2)
    _log(f"Superset did not become healthy within {HEALTH_TIMEOUT_SECONDS}s.")
    return False


def _log(msg: str) -> None:
    """Emit a structured log line (matches ARE OTEL pattern)."""
    print(f"[ARE/superset.launcher] {msg}", flush=True)
