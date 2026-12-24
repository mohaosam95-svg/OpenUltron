from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi", reason="openjarvis[server] not installed")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server import drive_memory_mcp


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(drive_memory_mcp.router)
    return TestClient(app)


def test_drive_memory_url_uses_the_configured_supabase_function(monkeypatch):
    monkeypatch.delenv("OPENJARVIS_DRIVE_MEMORY_MCP_URL", raising=False)
    assert drive_memory_mcp._server_url().endswith("/functions/v1/ultron-memory-mcp")
    monkeypatch.setenv(
        "OPENJARVIS_DRIVE_MEMORY_MCP_URL",
        "https://project.example/functions/v1/ultron-memory-mcp",
    )
    assert drive_memory_mcp._server_url() == (
        "https://project.example/functions/v1/ultron-memory-mcp"
    )
    monkeypatch.setenv(
        "OPENJARVIS_DRIVE_MEMORY_MCP_URL",
        "http://project.example/functions/v1/ultron-memory-mcp",
    )
    with pytest.raises(Exception):
        drive_memory_mcp._server_url()


def test_drive_memory_tool_payload_marks_archive_as_sensitive():
    archive = SimpleNamespace(
        name="drive_memory_archive",
        description="Append a memory snapshot.",
        inputSchema={"type": "object", "properties": {"content": {"type": "string"}}},
        annotations=SimpleNamespace(readOnlyHint=False, destructiveHint=False),
    )
    read = SimpleNamespace(
        name="drive_memory_read",
        description="Read an existing memory file.",
        inputSchema={"type": "object", "properties": {"file_id": {"type": "string"}}},
        annotations=SimpleNamespace(readOnlyHint=True, destructiveHint=False),
    )
    assert drive_memory_mcp._tool_payload(archive)["requires_approval"] is True
    assert drive_memory_mcp._tool_payload(read)["requires_approval"] is False
    unknown = SimpleNamespace(
        name="drive_memory_future_write",
        description="A future tool without read-only annotations.",
        inputSchema={"type": "object", "properties": {}},
        annotations=SimpleNamespace(readOnlyHint=False, destructiveHint=False),
    )
    assert drive_memory_mcp._tool_payload(unknown)["requires_approval"] is True
    unannotated = SimpleNamespace(
        name="future_tool_without_annotations",
        description="A tool with no MCP annotations.",
        inputSchema={"type": "object", "properties": {}},
        annotations=None,
    )
    assert drive_memory_mcp._tool_payload(unannotated)["requires_approval"] is True


def test_drive_memory_alias_is_stable_and_namespaced():
    alias = drive_memory_mcp._alias("drive_memory_archive")
    assert alias == drive_memory_mcp._alias("drive_memory_archive")
    assert alias.startswith("drive_memory__")


def test_drive_memory_agent_tools_use_the_live_catalog(monkeypatch):
    monkeypatch.setattr(
        drive_memory_mcp,
        "_read_state",
        lambda: {
            "connected": True,
            "server_url": "https://project.example/functions/v1/ultron-memory-mcp",
            "tools": [
                {
                    "name": "drive_memory_archive",
                    "description": "Archive an approved memory snapshot.",
                    "inputSchema": {"type": "object", "properties": {}},
                    "requires_approval": True,
                }
            ],
        },
    )
    specs = drive_memory_mcp.agent_tool_specs()
    assert len(specs) == 1
    assert specs[0]["function"]["name"].startswith("drive_memory__")
    assert "existing connected Drive pool" in specs[0]["function"]["description"]


def test_drive_memory_agent_tool_requires_approval(monkeypatch):
    monkeypatch.setattr(
        drive_memory_mcp,
        "_read_state",
        lambda: {
            "connected": True,
            "server_url": "https://project.example/functions/v1/ultron-memory-mcp",
            "tools": [
                {
                    "name": "drive_memory_archive",
                    "description": "Archive an approved memory snapshot.",
                    "inputSchema": {"type": "object", "properties": {}},
                    "requires_approval": True,
                }
            ],
        },
    )
    with pytest.raises(PermissionError):
        drive_memory_mcp.call_agent_tool("drive_memory_archive", {}, approved=False)


def test_drive_memory_call_route_blocks_archive_without_approval(client, monkeypatch):
    monkeypatch.setattr(
        drive_memory_mcp,
        "_read_state",
        lambda: {
            "connected": True,
            "server_url": "https://project.example/functions/v1/ultron-memory-mcp",
            "tools": [
                {
                    "name": "drive_memory_archive",
                    "description": "Archive a memory snapshot.",
                    "inputSchema": {"type": "object", "properties": {}},
                    "requires_approval": True,
                }
            ],
        },
    )
    response = client.post(
        "/v1/studio/drive-memory/call",
        json={"tool_name": "drive_memory_archive", "arguments": {}, "approved": False},
    )
    assert response.status_code == 409
