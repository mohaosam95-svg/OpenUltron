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
        ("start_video", True),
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


def test_vidrush_quote_and_production_tool_classification():
    assert vidrush_mcp.is_quote_tool("estimate_video_cost")
    assert vidrush_mcp.is_quote_tool("get_price_quote")
    assert not vidrush_mcp.is_quote_tool("start_video")
    assert vidrush_mcp.is_production_tool("start_video")
    assert vidrush_mcp.is_production_tool("create_video")
    assert vidrush_mcp.is_production_tool("render_video")
    assert not vidrush_mcp.is_production_tool("create_video_draft")


def test_vidrush_quote_requires_price_or_credit_data():
    assert vidrush_mcp.has_price_quote({"structuredContent": {"estimated_credits": 24}})
    assert vidrush_mcp.has_price_quote({"content": [{"text": "Estimated cost: 24 credits"}]})
    assert not vidrush_mcp.has_price_quote({"content": [{"text": "Draft saved"}]})
    assert not vidrush_mcp.has_price_quote({"structuredContent": {"quote_id": "q-1"}})


def test_vidrush_production_must_use_quote_id_and_matching_project():
    quote = {
        "structuredContent": {
            "quote_id": "q-123",
            "project_id": "project-1",
            "estimated_credits": 24,
        }
    }
    assert vidrush_mcp.quote_matches_args(
        quote, {"quote_id": "q-123", "project_id": "project-1"}
    )
    assert not vidrush_mcp.quote_matches_args(
        quote, {"quote_id": "q-999", "project_id": "project-1"}
    )
    assert not vidrush_mcp.quote_matches_args(
        quote, {"quote_id": "q-123", "project_id": "project-2"}
    )
