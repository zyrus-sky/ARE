"""Tests for Superset guest-token minting.

Uses responses library to mock HTTP calls to Superset REST API so tests
run without a live Docker stack.
"""

from __future__ import annotations

import pytest

try:
    import responses as responses_lib  # noqa: F401  (only whether it is installed)
    RESPONSES_AVAILABLE = True
except ImportError:
    RESPONSES_AVAILABLE = False


pytestmark = pytest.mark.skipif(
    not RESPONSES_AVAILABLE,
    reason="responses library not installed; pip install responses",
)


@pytest.fixture(autouse=True)
def reset_token_cache():
    """Clear the in-process token cache between tests."""
    import services.superset.guest_token as gt
    gt._access_token = None
    gt._access_token_expiry = 0.0
    yield
    gt._access_token = None
    gt._access_token_expiry = 0.0


@pytest.mark.skipif(not RESPONSES_AVAILABLE, reason="responses not installed")
def test_get_service_token_caches():
    """A second call should use the cached token, not re-login."""
    import responses as rsps_lib
    import services.superset.guest_token as gt

    with rsps_lib.RequestsMock() as rsps:
        rsps.add(
            rsps_lib.POST,
            "http://localhost:8088/api/v1/security/login",
            json={"access_token": "tok_abc123"},
            status=200,
        )
        t1 = gt.get_service_token()
        t2 = gt.get_service_token()
        assert t1 == t2 == "tok_abc123"
        # login should only have been called once
        assert len(rsps.calls) == 1


@pytest.mark.skipif(not RESPONSES_AVAILABLE, reason="responses not installed")
def test_mint_guest_token_success():
    """mint_guest_token returns the token string from Superset."""
    import responses as rsps_lib
    import services.superset.guest_token as gt

    with rsps_lib.RequestsMock() as rsps:
        rsps.add(
            rsps_lib.POST,
            "http://localhost:8088/api/v1/security/login",
            json={"access_token": "svc_token"},
            status=200,
        )
        rsps.add(
            rsps_lib.POST,
            "http://localhost:8088/api/v1/security/guest_token/",
            json={"token": "guest_tok_xyz"},
            status=200,
        )
        token = gt.mint_guest_token(dataset_id=42)
        assert token == "guest_tok_xyz"


@pytest.mark.skipif(not RESPONSES_AVAILABLE, reason="responses not installed")
def test_mint_guest_token_superset_error():
    """mint_guest_token raises RuntimeError when Superset returns 4xx."""
    import responses as rsps_lib
    import services.superset.guest_token as gt

    with rsps_lib.RequestsMock() as rsps:
        rsps.add(
            rsps_lib.POST,
            "http://localhost:8088/api/v1/security/login",
            json={"access_token": "svc_token"},
            status=200,
        )
        rsps.add(
            rsps_lib.POST,
            "http://localhost:8088/api/v1/security/guest_token/",
            json={"message": "Not Found"},
            status=404,
        )
        with pytest.raises(RuntimeError, match="Guest token minting failed"):
            gt.mint_guest_token(dataset_id=999)
