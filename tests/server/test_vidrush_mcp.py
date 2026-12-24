from __future__ import annotations

import json
import os

import pytest
from fastapi import HTTPException

from ultron.server import vidrush_mcp as vidrush


def test_paid_and_destructive_tools_require_explicit_approval():
    assert vidrush._requires_approval("start_video")
    assert vidrush._requires_approval("generate_thumbnail")
    assert vidrush._requires_approval("delete_project")
    assert vidrush._requires_approval("create_video")
    assert vidrush._requires_approval("upload_media")
    assert not vidrush._requires_approval("list_models")
    assert not vidrush._requires_approval("get_brand_profile")
    assert not vidrush._requires_approval("get_credits")


def test_approval_guard_rejects_unconfirmed_paid_action():
    with pytest.raises(HTTPException) as error:
        vidrush._require_approval("start_video", False)
    assert error.value.status_code == 409
    vidrush._require_approval("start_video", True)
    vidrush._require_approval("list_models", False)


def test_oauth_encryption_key_is_created_once_and_stays_outside_repo(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(vidrush.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("OPENJARVIS_VIDRUSH_STORE_KEY", raising=False)
    first = vidrush._encryption_key()
    second = vidrush._encryption_key()
    key_path = tmp_path / ".openjarvis" / "vidrush" / "oauth-store.key"
    assert first == second
    assert len(first) == 64
    assert key_path.read_text(encoding="utf-8") == first
    if os.name != "nt":
        assert key_path.stat().st_mode & 0o777 == 0o600
        assert key_path.parent.stat().st_mode & 0o777 == 0o700


def test_configured_oauth_key_takes_precedence(monkeypatch, tmp_path):
    monkeypatch.setattr(vidrush.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("OPENJARVIS_VIDRUSH_STORE_KEY", "external-secret")
    assert vidrush._encryption_key() == "external-secret"
    assert not (tmp_path / ".openjarvis" / "vidrush" / "oauth-store.key").exists()


def test_connection_state_roundtrip_is_atomic_and_contains_no_tokens(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(vidrush.Path, "home", lambda: tmp_path)
    tools = [
        {
            "name": "list_models",
            "description": "List available video models",
            "inputSchema": {"type": "object", "properties": {}},
            "requires_approval": False,
        }
    ]
    vidrush._write_state({"connected": True, "tools": tools})
    assert vidrush._read_state() == {"connected": True, "tools": tools}
    saved = json.loads(
        (tmp_path / ".openjarvis" / "vidrush" / "connection.json").read_text(
            encoding="utf-8"
        )
    )
    assert "access_token" not in json.dumps(saved)
    assert "refresh_token" not in json.dumps(saved)


def test_oauth_payload_is_encrypted_at_rest(monkeypatch, tmp_path):
    monkeypatch.setattr(vidrush.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("OPENJARVIS_VIDRUSH_STORE_KEY", raising=False)
    encrypted = vidrush._encrypt_payload("sensitive-oauth-token")
    assert b"sensitive-oauth-token" not in encrypted
    assert vidrush._decrypt_payload(encrypted) == "sensitive-oauth-token"


def test_oauth_store_persists_only_encrypted_token_payloads(monkeypatch, tmp_path):
    monkeypatch.setattr(vidrush.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("OPENJARVIS_VIDRUSH_STORE_KEY", raising=False)

    class DummyOAuthModel:
        def __init__(self, value):
            self.value = value

        def model_dump_json(self):
            return json.dumps({"value": self.value})

        @classmethod
        def model_validate_json(cls, value):
            return cls(json.loads(value)["value"])

    store = vidrush._VidrushTokenStore()
    if os.name != "nt":
        assert store.directory.stat().st_mode & 0o777 == 0o700
    store._write("dummy.enc", DummyOAuthModel("sensitive-refresh-token"))
    encrypted = (store.directory / "dummy.enc").read_bytes()
    assert b"sensitive-refresh-token" not in encrypted
    assert store._read("dummy.enc", DummyOAuthModel).value == "sensitive-refresh-token"


@pytest.mark.asyncio
async def test_oauth_callback_server_captures_code_state_and_issuer():
    from urllib.request import urlopen

    callback = vidrush._OAuthCallbackServer()
    try:
        url = (
            f"http://127.0.0.1:{callback.server.server_port}/callback"
            "?code=test-code&state=test-state&iss=https%3A%2F%2Fauth.example"
        )
        with urlopen(url, timeout=5) as response:
            assert response.status == 200
        assert callback.event.is_set()
        assert callback.data == {
            "code": "test-code",
            "state": "test-state",
            "iss": "https://auth.example",
        }
    finally:
        callback.close()


def test_oauth_provider_uses_local_loopback_redirect(monkeypatch, tmp_path):
    monkeypatch.setattr(vidrush.Path, "home", lambda: tmp_path)
    callback = vidrush._OAuthCallbackServer()
    try:
        auth = vidrush._oauth(callback)
        redirect = auth.context.client_metadata.redirect_uris[0]
        assert str(redirect).startswith(
            f"http://127.0.0.1:{callback.server.server_port}/callback"
        )
        assert auth.context.server_url == vidrush.SERVER_URL
    finally:
        callback.close()


def test_vidrush_tools_are_exposed_to_ultron_only_when_connected(monkeypatch, tmp_path):
    monkeypatch.setattr(vidrush.Path, "home", lambda: tmp_path)
    vidrush._write_state(
        {
            "connected": False,
            "tools": [
                {
                    "name": "create_video",
                    "description": "Create a video",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"prompt": {"type": "string"}},
                    },
                }
            ],
        }
    )
    assert vidrush.agent_tool_specs() == []

    vidrush._write_state(
        {
            "connected": True,
            "tools": [
                {
                    "name": "create_video",
                    "description": "Create a video",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"prompt": {"type": "string"}},
                    },
                },
                {
                    "name": "list_models",
                    "description": "List models",
                    "inputSchema": {"type": "object", "properties": {}},
                },
            ],
        }
    )
    specs = vidrush.agent_tool_specs()
    assert len(specs) == 2
    create = specs[0]["function"]
    assert create["name"].startswith("vidrush__")
    assert create["parameters"]["properties"]["prompt"]["type"] == "string"
    assert "explicit user confirmation" in create["description"]
    assert vidrush.resolve_agent_tool(create["name"])["name"] == "create_video"
    assert specs[1]["function"]["description"].endswith("Read-only operation.")


def test_vidrush_agent_aliases_are_stable_and_distinct():
    first = vidrush._agent_tool_alias("create-video")
    assert first == vidrush._agent_tool_alias("create-video")
    assert first != vidrush._agent_tool_alias("create_video")
    assert len(first) <= 64


def test_ultron_brain_offers_connected_vidrush_tools_to_natural_language_planner(
    monkeypatch, tmp_path
):
    from ultron.server import ultron_brain

    monkeypatch.setattr(vidrush.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(ultron_brain, "_modules", lambda: ())
    vidrush._write_state(
        {
            "connected": True,
            "tools": [
                {
                    "name": "list_models",
                    "description": "List video models",
                    "inputSchema": {"type": "object", "properties": {}},
                }
            ],
        }
    )
    names = {item["function"]["name"] for item in ultron_brain._tools()}
    assert vidrush._agent_tool_alias("list_models") in names


def test_ultron_brain_requires_confirmation_before_vidrush_mutation(
    monkeypatch,
):
    from ultron.server import ultron_brain

    called = []
    monkeypatch.setattr(
        vidrush,
        "call_agent_tool",
        lambda name, args, approved=False: (
            called.append((name, args, approved)) or {"ok": True}
        ),
    )
    monkeypatch.setattr(ultron_brain, "log_action", lambda *args, **kwargs: None)
    draft = {
        "kind": "vidrush",
        "tool_name": "create_video",
        "args": {"prompt": "test"},
        "say": "Confirmar la creación del vídeo",
    }
    assert "cancelada" in ultron_brain._approved("test", draft, "cancelar").lower()
    assert called == []
    result = ultron_brain._approved("test", draft, "sí")
    assert called == [("create_video", {"prompt": "test"}, True)]
    assert '"ok": true' in result.lower()


def test_agent_tool_invocation_checks_catalog_and_confirmation(monkeypatch, tmp_path):
    monkeypatch.setattr(vidrush.Path, "home", lambda: tmp_path)
    vidrush._write_state(
        {
            "connected": True,
            "tools": [
                {
                    "name": "create_video",
                    "description": "Create a video",
                    "inputSchema": {"type": "object", "properties": {}},
                },
                {
                    "name": "list_models",
                    "description": "List models",
                    "inputSchema": {"type": "object", "properties": {}},
                },
            ],
        }
    )

    async def fake_invoke(name, arguments):
        return {"tool": name, "arguments": arguments, "ok": True}

    monkeypatch.setattr(vidrush, "_invoke_tool_async", fake_invoke)
    with pytest.raises(HTTPException) as error:
        vidrush.call_agent_tool("create_video", {"prompt": "demo"})
    assert error.value.status_code == 409

    result = vidrush.call_agent_tool("create_video", {"prompt": "demo"}, approved=True)
    assert result == {
        "tool": "create_video",
        "arguments": {"prompt": "demo"},
        "ok": True,
    }
    assert vidrush.call_agent_tool("list_models", {})["ok"] is True

    with pytest.raises(HTTPException) as missing:
        vidrush.call_agent_tool("delete_project", {}, approved=True)
    assert missing.value.status_code == 404


@pytest.mark.asyncio
async def test_remote_oauth_callback_accepts_public_code_state_and_issuer():
    callback = vidrush._RemoteOAuthCallback("https://ultron.example")
    assert callback.redirect_uri == (
        "https://ultron.example/v1/studio/vidrush/oauth/callback"
    )
    await callback.redirect("https://auth.vidrush.example/authorize?state=opaque")
    assert callback.auth_url.startswith("https://auth.vidrush.example/authorize")
    assert callback.url_event.is_set()
    assert not callback.receive(code="wrong-code", state="wrong-state")
    assert callback.receive(
        code="remote-code",
        state="opaque",
        iss="https://auth.vidrush.example",
    )
    result = await callback.wait()
    assert result.code == "remote-code"
    assert result.state == "opaque"
    assert result.iss == "https://auth.vidrush.example"
    assert callback.event.is_set()
    vidrush._pending_oauth_by_state.pop("opaque", None)


def test_public_oauth_base_url_requires_https(monkeypatch):
    monkeypatch.setenv("OPENJARVIS_PUBLIC_URL", "http://ultron.example")
    with pytest.raises(HTTPException) as error:
        vidrush._public_base_url()
    assert error.value.status_code == 500

    monkeypatch.setenv("OPENJARVIS_PUBLIC_URL", "https://ultron.example/base/")
    assert vidrush._public_base_url() == "https://ultron.example/base"


def test_oauth_provider_uses_public_callback_redirect():
    callback = vidrush._RemoteOAuthCallback("https://ultron.example")
    auth = vidrush._oauth(callback)
    assert str(auth.context.client_metadata.redirect_uris[0]) == callback.redirect_uri
    assert auth.context.server_url == vidrush.SERVER_URL
