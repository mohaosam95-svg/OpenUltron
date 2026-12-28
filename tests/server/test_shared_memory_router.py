from __future__ import annotations

import pytest

pytest.importorskip("fastapi", reason="openjarvis[server] not installed")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server import shared_memory, shared_memory_router


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(shared_memory_router.router)
    return TestClient(app)


def test_shared_memory_status_returns_sanitized_status(client, monkeypatch):
    monkeypatch.setattr(
        shared_memory,
        "run",
        lambda name, args, user_text: {
            "untrusted": "GitHub shared memory status",
            "data": {"configured": True, "reachable": True, "private": False},
        },
    )
    response = client.get("/v1/studio/shared-memory/status")
    assert response.status_code == 200
    assert response.json()["data"]["reachable"] is True


def test_shared_memory_tools_returns_live_tool_schemas(client, monkeypatch):
    monkeypatch.setattr(
        shared_memory,
        "TOOLS",
        [{"type": "function", "function": {"name": "shared_task_list"}}],
    )
    response = client.get("/v1/studio/shared-memory/tools")
    assert response.status_code == 200
    assert response.json()["tools"][0]["function"]["name"] == "shared_task_list"


def test_shared_memory_call_forwards_explicit_user_request(client, monkeypatch):
    monkeypatch.setattr(shared_memory, "NAMES", {"shared_memory_write"})
    calls = []

    def fake_run(name, arguments, user_text):
        calls.append((name, arguments, user_text))
        return {"ok": True, "written": False}

    monkeypatch.setattr(shared_memory, "run", fake_run)
    response = client.post(
        "/v1/studio/shared-memory/call",
        json={
            "tool_name": "shared_memory_write",
            "arguments": {"path": "agent-memory/shared-context.md", "content": "test"},
            "user_text": "Remember this preference for future conversations.",
        },
    )
    assert response.status_code == 200
    assert response.json()["result"]["ok"] is True
    assert calls == [
        (
            "shared_memory_write",
            {"path": "agent-memory/shared-context.md", "content": "test"},
            "Remember this preference for future conversations.",
        )
    ]


def test_shared_memory_call_rejects_unknown_tool(client, monkeypatch):
    monkeypatch.setattr(shared_memory, "NAMES", {"shared_task_list"})
    response = client.post(
        "/v1/studio/shared-memory/call",
        json={"tool_name": "delete_everything", "arguments": {}, "user_text": ""},
    )
    assert response.status_code == 404
