"""Tests for API key authentication middleware."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi", reason="openjarvis[server] not installed")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server.auth_middleware import AuthMiddleware


def _make_app(api_key: str) -> FastAPI:
    app = FastAPI()
    app.add_middleware(AuthMiddleware, api_key=api_key)

    @app.get("/v1/models")
    async def models():
        return {"models": []}

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.post("/webhooks/twilio")
    async def twilio_webhook():
        return {"status": "received"}

    @app.get("/metrics")
    async def metrics():
        return {"requests": 0}

    @app.get("/v1/studio/vidrush/oauth/callback")
    async def vidrush_oauth_callback():
        return {"status": "callback"}

    @app.get("/v1/studio/vidrush/status")
    async def vidrush_status():
        return {"connected": False}

    @app.get("/v1/studio/phone-mcp/oauth/callback")
    async def phone_mcp_oauth_callback():
        return {"status": "callback"}

    @app.get("/v1/studio/phone-mcp/status")
    async def phone_mcp_status():
        return {"connected": False}

    @app.get("/v1/studio/drive-memory/oauth/callback")
    async def drive_memory_oauth_callback():
        return {"status": "callback"}

    @app.get("/v1/studio/drive-memory/status")
    async def drive_memory_status():
        return {"connected": False}

    return app


@pytest.fixture
def client():
    return TestClient(_make_app("oj_sk_test123"))


class TestAuthMiddleware:
    def test_rejects_missing_auth_header(self, client):
        resp = client.get("/v1/models")
        assert resp.status_code == 401
        assert "missing" in resp.json()["detail"].lower()

    def test_rejects_wrong_key(self, client):
        resp = client.get(
            "/v1/models",
            headers={"Authorization": "Bearer wrong"},
        )
        assert resp.status_code == 401
        assert "invalid" in resp.json()["detail"].lower()

    def test_accepts_valid_key(self, client):
        resp = client.get(
            "/v1/models",
            headers={"Authorization": "Bearer oj_sk_test123"},
        )
        assert resp.status_code == 200

    def test_health_exempt(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200

    def test_webhooks_exempt(self, client):
        resp = client.post("/webhooks/twilio")
        assert resp.status_code == 200

    def test_vidrush_oauth_callback_exempt(self, client):
        # The OAuth provider redirects the browser without the OpenUltron API
        # key. The callback validates its one-time pending ID and OAuth state.
        resp = client.get("/v1/studio/vidrush/oauth/callback")
        assert resp.status_code == 200

    def test_vidrush_status_still_requires_auth(self, client):
        resp = client.get("/v1/studio/vidrush/status")
        assert resp.status_code == 401

    def test_phone_mcp_oauth_callback_exempt(self, client):
        resp = client.get("/v1/studio/phone-mcp/oauth/callback")
        assert resp.status_code == 200

    def test_phone_mcp_status_still_requires_auth(self, client):
        resp = client.get("/v1/studio/phone-mcp/status")
        assert resp.status_code == 401

    def test_drive_memory_oauth_callback_exempt(self, client):
        resp = client.get("/v1/studio/drive-memory/oauth/callback")
        assert resp.status_code == 200

    def test_drive_memory_status_still_requires_auth(self, client):
        resp = client.get("/v1/studio/drive-memory/status")
        assert resp.status_code == 401

    def test_metrics_requires_auth(self, client):
        resp = client.get("/metrics")
        assert resp.status_code == 401

    def test_metrics_accepts_valid_key(self, client):
        resp = client.get("/metrics", headers={"Authorization": "Bearer oj_sk_test123"})
        assert resp.status_code == 200

    def test_no_key_configured_allows_all(self):
        client = TestClient(_make_app(""))
        resp = client.get("/v1/models")
        assert resp.status_code == 200
        assert client.get("/metrics").status_code == 200

    def test_cors_preflight_exempt(self, client):
        """Regression for #758: browser preflights never carry Authorization,
        so AuthMiddleware must not reject OPTIONS with 401 -- otherwise the
        request never reaches CORSMiddleware and preflight fails outright."""
        resp = client.options(
            "/v1/models",
            headers={
                "Origin": "https://example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert resp.status_code != 401

    @pytest.mark.parametrize(
        "headers",
        [
            {},
            {"Origin": "https://example.com"},
            {"Access-Control-Request-Method": "GET"},
        ],
    )
    def test_non_preflight_options_still_requires_auth(self, client, headers):
        resp = client.options("/v1/models", headers=headers)
        assert resp.status_code == 401


class TestApiDocsAreGated:
    """The OpenAPI schema and its viewers must not be readable unauthenticated.

    On an exposed deployment they hand an attacker a complete map of every
    route and payload shape, which is useful reconnaissance even though the
    endpoints themselves are protected.
    """

    @pytest.mark.parametrize("path", ["/openapi.json", "/docs", "/redoc"])
    def test_docs_require_auth(self, path):
        app = _make_app("oj_sk_test123")
        with TestClient(app) as c:
            assert c.get(path).status_code == 401

    @pytest.mark.parametrize("path", ["/openapi.json", "/docs"])
    def test_docs_reachable_with_key(self, path):
        app = _make_app("oj_sk_test123")
        with TestClient(app) as c:
            r = c.get(path, headers={"Authorization": "Bearer oj_sk_test123"})
            assert r.status_code == 200

    @pytest.mark.parametrize("path", ["/openapi.json", "/docs"])
    def test_docs_open_when_no_key_configured(self, path):
        """Keyless local use is unchanged — the middleware no-ops without a key."""
        app = _make_app("")
        with TestClient(app) as c:
            assert c.get(path).status_code == 200

    def test_health_stays_open(self):
        app = _make_app("oj_sk_test123")
        with TestClient(app) as c:
            assert c.get("/health").status_code == 200
