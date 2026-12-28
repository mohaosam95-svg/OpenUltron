from __future__ import annotations

from urllib.request import urlopen

import pytest
from fastapi import HTTPException

from ultron.server import remote_oauth


def test_public_base_url_requires_https_without_credentials_or_query(monkeypatch):
    monkeypatch.setenv("OPENJARVIS_PUBLIC_URL", "https://ultron.example")
    assert remote_oauth.public_base_url() == "https://ultron.example"
    for value in (
        "http://ultron.example",
        "https://user:pass@ultron.example",
        "https://ultron.example?token=secret",
        "https://ultron.example#fragment",
    ):
        monkeypatch.setenv("OPENJARVIS_PUBLIC_URL", value)
        with pytest.raises(HTTPException):
            remote_oauth.public_base_url()


def test_remote_oauth_callback_requires_an_absolute_clean_path():
    for path in (
        "oauth/callback",
        "/oauth/callback?token=x",
        "/oauth/callback#fragment",
    ):
        with pytest.raises(ValueError):
            remote_oauth.RemoteOAuthCallback(
                "https://ultron.example", callback_path=path
            )


@pytest.mark.asyncio
async def test_remote_oauth_callback_binds_state_and_rejects_mismatches():
    callback = remote_oauth.RemoteOAuthCallback(
        "https://ultron.example",
        callback_path="/v1/studio/phone-mcp/oauth/callback",
    )
    assert callback.redirect_uri == (
        "https://ultron.example/v1/studio/phone-mcp/oauth/callback"
    )
    await callback.redirect("https://phone.example/authorize?state=state-123")
    assert remote_oauth.pending_oauth_by_state["state-123"] is callback
    assert not callback.receive(code="bad", state="wrong-state")
    assert callback.receive(
        code="authorization-code",
        state="state-123",
        iss="https://phone.example",
    )
    result = await callback.wait()
    assert result.code == "authorization-code"
    assert result.state == "state-123"
    assert result.iss == "https://phone.example"
    remote_oauth.pending_oauth_by_state.pop("state-123", None)


@pytest.mark.asyncio
async def test_remote_oauth_callback_surfaces_provider_denial():
    callback = remote_oauth.RemoteOAuthCallback(
        "https://ultron.example",
        callback_path="/v1/studio/drive-memory/oauth/callback",
    )
    await callback.redirect("https://drive.example/authorize?state=denied-state")
    assert callback.receive(
        state="denied-state",
        error="access_denied",
        error_description="The user denied access.",
    )
    with pytest.raises(RuntimeError, match="canceló"):
        await callback.wait()
    remote_oauth.pending_oauth_by_state.pop("denied-state", None)


@pytest.mark.asyncio
async def test_loopback_oauth_callback_captures_code_state_and_issuer():
    callback = remote_oauth.OAuthCallbackServer("Phone MCP")
    try:
        url = (
            f"http://127.0.0.1:{callback.server.server_port}/callback"
            "?code=test-code&state=test-state&iss=https%3A%2F%2Fauth.example"
        )
        with urlopen(url, timeout=5) as response:
            assert response.status == 200
        result = await callback.wait()
        assert result.code == "test-code"
        assert result.state == "test-state"
        assert result.iss == "https://auth.example"
    finally:
        callback.close()
