"""Superset guest-token minting service.

Security contract (CONTRIBUTING.md §2):
  - This module MUST only be called server-side from the ARE orchestrator.
  - The resulting guest token is passed to the frontend via a proxied API
    endpoint — it NEVER originates from a client-side call.
  - The Superset service-account credentials (SUPERSET_ADMIN_USER /
    SUPERSET_ADMIN_PASS) are read from env vars, never hardcoded.
"""

from __future__ import annotations

import os
import time
from typing import Optional

import requests

SUPERSET_BASE_URL = os.getenv("SUPERSET_BASE_URL", "http://localhost:8088")
SUPERSET_ADMIN_USER = os.getenv("SUPERSET_ADMIN_USER", "admin")
SUPERSET_ADMIN_PASS = os.getenv("SUPERSET_ADMIN_PASS", "admin")

# Module-level token cache — refreshed automatically when expiring
_access_token: Optional[str] = None
_access_token_expiry: float = 0.0
_TOKEN_REFRESH_BUFFER = 60  # seconds before real expiry


def get_service_token() -> str:
    """Return a valid Superset service-account access token.

    Caches and auto-refreshes the token transparently.

    Raises:
        RuntimeError: if login fails.
    """
    global _access_token, _access_token_expiry

    if _access_token and time.monotonic() < _access_token_expiry:
        return _access_token

    resp = requests.post(
        f"{SUPERSET_BASE_URL}/api/v1/security/login",
        json={
            "username": SUPERSET_ADMIN_USER,
            "password": SUPERSET_ADMIN_PASS,
            "provider": "db",
            "refresh": True,
        },
        timeout=10,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Superset login failed ({resp.status_code}): {resp.text}"
        )

    data = resp.json()
    _access_token = data["access_token"]
    # Superset tokens default to 3600 s; cache with a 60 s safety buffer
    _access_token_expiry = time.monotonic() + 3600 - _TOKEN_REFRESH_BUFFER
    return _access_token


def mint_guest_token(
    dataset_id: int,
    user_context: Optional[dict] = None,
    rls_rules: Optional[list] = None,
) -> str:
    """Mint a Superset guest JWT for the given dataset.

    Args:
        dataset_id:    Superset dataset ID (int) returned by dataset_sync.
        user_context:  Optional dict with {'username', 'first_name', 'last_name'}
                       to attribute the session in Superset's audit log.
        rls_rules:     Optional list of row-level security rules dicts.

    Returns:
        A signed guest JWT string.

    Raises:
        RuntimeError: on Superset API error.
    """
    service_token = get_service_token()
    payload: dict = {
        "user": user_context or {
            "username": "are_researcher",
            "first_name": "ARE",
            "last_name": "Researcher",
        },
        "resources": [{"type": "dataset", "id": dataset_id}],
        "rls": rls_rules or [],
    }

    resp = requests.post(
        f"{SUPERSET_BASE_URL}/api/v1/security/guest_token/",
        json=payload,
        headers={
            "Authorization": f"Bearer {service_token}",
            "Content-Type": "application/json",
        },
        timeout=10,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Guest token minting failed ({resp.status_code}): {resp.text}"
        )

    return resp.json()["token"]


def mint_dashboard_guest_token(
    dashboard_uuid: str,
    user_context: Optional[dict] = None,
    rls_rules: Optional[list] = None,
) -> str:
    """Mint a guest token for embedding an entire Superset dashboard.

    Args:
        dashboard_uuid: The UUID shown on the Superset "embed" dialog.
        user_context:   Optional attribution dict.
        rls_rules:      Optional row-level security rules.

    Returns:
        Signed guest JWT.
    """
    service_token = get_service_token()
    payload: dict = {
        "user": user_context or {
            "username": "are_researcher",
            "first_name": "ARE",
            "last_name": "Researcher",
        },
        "resources": [{"type": "dashboard", "id": dashboard_uuid}],
        "rls": rls_rules or [],
    }

    resp = requests.post(
        f"{SUPERSET_BASE_URL}/api/v1/security/guest_token/",
        json=payload,
        headers={
            "Authorization": f"Bearer {service_token}",
            "Content-Type": "application/json",
        },
        timeout=10,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Dashboard guest token minting failed ({resp.status_code}): {resp.text}"
        )

    return resp.json()["token"]
