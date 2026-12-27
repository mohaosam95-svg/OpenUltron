from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi", reason="openjarvis[server] not installed")

from fastapi import HTTPException

from ultron.server import phone_mcp, remote_oauth


def test_normalize_phone_mcp_server_url_requires_the_mcp_endpoint():
    assert (
        phone_mcp._normalize_server_url("https://phone.example.com")
        == "https://phone.example.com/mcp"
    )
    assert (
        phone_mcp._normalize_server_url("https://phone.example.com/mcp/")
        == "https://phone.example.com/mcp"
    )
    assert (
        phone_mcp._normalize_server_url("http://127.0.0.1:8787/mcp")
        == "http://127.0.0.1:8787/mcp"
    )
    for invalid in (
        "http://phone.example.com/mcp",
        "https://phone.example.com/api",
        "https://user:pass@phone.example.com/mcp",
        "https://phone.example.com/mcp?token=secret",
    ):
        with pytest.raises(HTTPException):
            phone_mcp._normalize_server_url(invalid)


def test_phone_mcp_aliases_are_stable_and_namespaced():
    first = phone_mcp._alias("phone_notification_reply")
    assert first == phone_mcp._alias("phone_notification_reply")
    assert first.startswith("phone_mcp__")
    assert first != phone_mcp._alias("phone_file_delete")


def test_sensitive_phone_mcp_actions_require_approval():
    assert not phone_mcp._requires_approval("phone_connection", {"readOnlyHint": True})
    assert phone_mcp._requires_approval("unknown_unannotated_tool")
    assert phone_mcp._requires_approval(
        "phone_notification_reply", {"readOnlyHint": False}
    )
    assert phone_mcp._requires_approval("phone_file_delete", {"readOnlyHint": False})
    assert phone_mcp._requires_approval("phone_action", {"readOnlyHint": False})
    assert phone_mcp._requires_approval("phone_ui_flow", {"destructiveHint": False})
    assert phone_mcp._requires_approval("phone_ui_flow", {"destructiveHint": True})


def test_tool_payload_preserves_live_schema_and_security_annotations():
    tool = SimpleNamespace(
        name="phone_notification_reply",
        description="Reply to a notification.",
        inputSchema={"type": "object", "properties": {"text": {"type": "string"}}},
        annotations=SimpleNamespace(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        ),
    )
    payload = phone_mcp._tool_payload(tool)
    assert payload["name"] == "phone_notification_reply"
    assert payload["inputSchema"]["properties"]["text"]["type"] == "string"
    assert payload["requires_approval"] is True
    assert payload["annotations"]["openWorldHint"] is True
    unannotated = SimpleNamespace(
        name="phone_future_action",
        description="A future action without MCP annotations.",
        inputSchema={"type": "object", "properties": {}},
        annotations=None,
    )
    assert phone_mcp._tool_payload(unannotated)["requires_approval"] is True


def test_mcp_image_results_are_bounded_and_typed():
    result = SimpleNamespace(
        isError=False,
        structuredContent={"ok": True},
        content=[
            SimpleNamespace(type="text", text="Screen observed."),
            SimpleNamespace(type="image", mimeType="image/png", data="YWJj"),
        ],
    )
    payload = phone_mcp._result_payload(result)
    assert payload["structuredContent"] == {"ok": True}
    assert payload["content"][0] == {"type": "text", "text": "Screen observed."}
    assert payload["content"][1] == {
        "type": "image",
        "mimeType": "image/png",
        "data": "YWJj",
    }


@pytest.mark.asyncio
async def test_phone_mcp_remote_oauth_uses_its_own_public_callback_path():
    callback = remote_oauth.RemoteOAuthCallback(
        "https://ultron.example",
        callback_path="/v1/studio/phone-mcp/oauth/callback",
    )
    assert callback.redirect_uri == (
        "https://ultron.example/v1/studio/phone-mcp/oauth/callback"
    )
    await callback.redirect("https://phone.example.com/authorize?state=phone-state")
    assert remote_oauth.pending_oauth_by_state["phone-state"] is callback
    assert callback.receive(code="code-1", state="phone-state")
    result = await callback.wait()
    assert result.code == "code-1"
    assert result.state == "phone-state"
    remote_oauth.pending_oauth_by_state.pop("phone-state", None)


def test_agent_tool_specs_use_the_live_connected_catalog(monkeypatch):
    monkeypatch.setattr(
        phone_mcp,
        "_read_state",
        lambda: {
            "connected": True,
            "server_url": "https://phone.example.com/mcp",
            "tools": [
                {
                    "name": "phone_connection",
                    "description": "Check the phone connection.",
                    "inputSchema": {"type": "object", "properties": {}},
                    "requires_approval": False,
                }
            ],
        },
    )
    specs = phone_mcp.agent_tool_specs()
    assert len(specs) == 1
    assert specs[0]["function"]["name"].startswith("phone_mcp__")
    assert "paired Android device" in specs[0]["function"]["description"]


def test_agent_tool_execution_requires_approval_and_uses_live_catalog(monkeypatch):
    state = {
        "connected": True,
        "server_url": "https://phone.example.com/mcp",
        "tools": [
            {
                "name": "phone_notification_reply",
                "description": "Reply to a notification.",
                "inputSchema": {"type": "object", "properties": {}},
                "requires_approval": True,
            }
        ],
    }
    monkeypatch.setattr(phone_mcp, "_read_state", lambda: state)
    with pytest.raises(PermissionError):
        phone_mcp.call_agent_tool("phone_notification_reply", {}, approved=False)

    class FakeClient:
        async def call_tool(self, name, arguments):
            assert name == "phone_notification_reply"
            assert arguments == {"text": "Hello"}
            return SimpleNamespace(
                isError=False,
                structuredContent={"sent": True},
                content=[SimpleNamespace(type="text", text="Reply sent.")],
            )

    @asynccontextmanager
    async def fake_client(server_url, callback=None):
        assert server_url == "https://phone.example.com/mcp"
        yield FakeClient()

    monkeypatch.setattr(phone_mcp, "_client", fake_client)
    result = phone_mcp.call_agent_tool(
        "phone_notification_reply",
        {"text": "Hello"},
        approved=True,
    )
    assert result["structuredContent"] == {"sent": True}
    assert result["content"][0]["text"] == "Reply sent."
