"""VidRush remote MCP integration safety and routing tests."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from ultron.server import vidrush_mcp


def test_default_vidrush_mcp_endpoint(monkeypatch):
    monkeypatch.delenv("OPENJARVIS_VIDRUSH_MCP_URL", raising=False)
    assert vidrush_mcp._server_url() == "https://mcp.vidrush.ai/mcp"


def test_vidrush_mcp_rejects_non_https_endpoint(monkeypatch):
    monkeypatch.setenv("OPENJARVIS_VIDRUSH_MCP_URL", "http://example.test/mcp")
    with pytest.raises(HTTPException) as exc:
        vidrush_mcp._server_url()
    assert exc.value.status_code == 503


@pytest.mark.parametrize(
    "tool_name,requires_approval",
    [
        ("get_brand_profile", False),
        ("list_models", False),
        ("check_video_status", False),
        ("create_video_draft", False),
        ("estimate_video_cost", False),
        ("start_video", False),
        ("render_video", True),
        ("delete_video", True),
        ("add_file", True),
        ("unknown_mutating_tool", True),
    ],
)
def test_vidrush_tool_policy_requires_approval_for_writes(tool_name, requires_approval):
    tool = {
        "name": tool_name,
        "description": "test",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {},
    }
    assert vidrush_mcp._tool_payload(tool)["requires_approval"] is requires_approval


def test_explicit_read_only_annotation_is_respected():
    tool = {
        "name": "get_brand_profile",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    }
    payload = vidrush_mcp._tool_payload(tool)
    assert payload["read_only"] is True
    assert payload["requires_approval"] is False


def test_vidrush_tool_alias_is_stable_and_namespaced():
    alias = vidrush_mcp._alias("start_video")
    assert alias.startswith("vidrush__start_video_")
    assert alias == vidrush_mcp._alias("start_video")


def test_vidrush_start_video_uses_remote_quote_gate_but_other_writes_need_approval():
    assert vidrush_mcp.is_quote_gated_start_tool("start_video")
    assert not vidrush_mcp.is_quote_gated_start_tool("render_video")
    start = vidrush_mcp._tool_payload({
        "name": "start_video",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {},
    })
    render = vidrush_mcp._tool_payload({
        "name": "render_video",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {},
    })
    assert start["requires_approval"] is False
    assert render["requires_approval"] is True


def test_vidrush_quote_requires_price_or_credit_data():
    assert vidrush_mcp.has_price_quote({"structuredContent": {"estimated_credits": 24}})
    assert vidrush_mcp.has_price_quote({"content": [{"text": "Estimated cost: 24 credits"}]})
    assert not vidrush_mcp.has_price_quote({"content": [{"text": "Draft saved"}]})
    assert not vidrush_mcp.has_price_quote({"structuredContent": {"quote_id": "q-1"}})


def test_vidrush_second_phase_approval_uses_live_schema_and_quote_id():
    tool = {
        "inputSchema": {
            "type": "object",
            "properties": {
                "draft_id": {"type": "string"},
                "quote_id": {"type": "string"},
                "approve": {"type": "boolean"},
            },
        }
    }
    quote = {
        "structuredContent": {
            "quote_id": "q-123",
            "draft_id": "draft-1",
            "estimated_credits": 24,
        }
    }
    args = vidrush_mcp.build_approved_start_args(tool, {"topic": "coffee"}, quote)
    assert args == {
        "topic": "coffee",
        "quote_id": "q-123",
        "draft_id": "draft-1",
        "approve": True,
    }


def test_vidrush_does_not_start_if_remote_schema_has_no_approval_step():
    tool = {"inputSchema": {"type": "object", "properties": {"topic": {"type": "string"}}}}
    quote = {"structuredContent": {"estimated_credits": 24}}
    assert vidrush_mcp.build_approved_start_args(tool, {"topic": "coffee"}, quote) is None
