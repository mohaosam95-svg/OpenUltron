"""Security and lifecycle tests for independent-agent task hand-off."""

from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server.agent_collaboration import router


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "ULTRON_AGENT_PEER_TOKENS",
        json.dumps(
            {
                "ultron": "u" * 48,
                "chatgpt": "c" * 48,
            }
        ),
    )
    monkeypatch.setenv("ULTRON_AGENT_COLLAB_DB", str(tmp_path / "agents.sqlite3"))
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_two_independent_agents_can_delegate_claim_and_return_result(
    monkeypatch, tmp_path
):
    client = _client(monkeypatch, tmp_path)
    ultron = {"Authorization": "Bearer " + "u" * 48}
    chatgpt = {"Authorization": "Bearer " + "c" * 48}
    visible = client.get("/v1/agent-collaboration/tasks", headers=chatgpt)
    assert visible.status_code == 200
    assert visible.json()["tasks"][0]["id"]

    status = client.get("/v1/agent-collaboration/status", headers=ultron)
    assert status.status_code == 200
    assert status.json()["agent_id"] == "ultron"
    assert status.json()["peers"] == ["chatgpt"]

    created = client.post(
        "/v1/agent-collaboration/tasks",
        headers=ultron,
        json={
            "assigned_to": "chatgpt",
            "title": "Review a patch",
            "description": "Review the implementation and report test gaps.",
        },
    )
    assert created.status_code == 200
    task = created.json()
    assert task["status"] == "queued"
    assert task["created_by"] == "ultron"

    inbox = client.get("/v1/agent-collaboration/tasks", headers=chatgpt)
    assert [item["id"] for item in inbox.json()["tasks"]] == [task["id"]]

    claimed = client.post(
        f"/v1/agent-collaboration/tasks/{task['id']}/claim", headers=chatgpt
    )
    assert claimed.status_code == 200
    assert claimed.json()["status"] == "claimed"

    completed = client.post(
        f"/v1/agent-collaboration/tasks/{task['id']}/complete",
        headers=chatgpt,
        json={"status": "completed", "result": "Review complete; no blocking issues."},
    )
    assert completed.status_code == 200
    assert completed.json()["result"] == "Review complete; no blocking issues."

    events = client.get(
        f"/v1/agent-collaboration/tasks/{task['id']}/events", headers=ultron
    )
    assert [event["event"] for event in events.json()["events"]] == [
        "delegated",
        "claimed",
        "completed",
    ]


def test_agent_cannot_claim_another_agents_task_or_read_unshared_task(
    monkeypatch, tmp_path
):
    client = _client(monkeypatch, tmp_path)
    ultron = {"Authorization": "Bearer " + "u" * 48}
    chatgpt = {"Authorization": "Bearer " + "c" * 48}
    created = client.post(
        "/v1/agent-collaboration/tasks",
        headers=ultron,
        json={
            "assigned_to": "chatgpt",
            "title": "Private task",
            "description": "Do work.",
        },
    ).json()
    visible = client.get("/v1/agent-collaboration/tasks", headers=chatgpt)
    assert created["id"] in [task["id"] for task in visible.json()["tasks"]]

    assert (
        client.post(
            f"/v1/agent-collaboration/tasks/{created['id']}/claim", headers=ultron
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/v1/agent-collaboration/tasks/{created['id']}/events",
            headers={"Authorization": "Bearer " + "x" * 48},
        ).status_code
        == 401
    )


def test_peer_authentication_and_self_delegation_are_rejected(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    ultron = {"Authorization": "Bearer " + "u" * 48}
    assert client.get("/v1/agent-collaboration/status").status_code == 401
    response = client.post(
        "/v1/agent-collaboration/tasks",
        headers=ultron,
        json={
            "assigned_to": "ultron",
            "title": "Self",
            "description": "No self-delegation.",
        },
    )
    assert response.status_code == 400


def test_ultron_native_tools_use_its_own_peer_identity(monkeypatch, tmp_path):
    _client(monkeypatch, tmp_path)
    monkeypatch.setenv("ULTRON_AGENT_SELF_ID", "ultron")
    from ultron.server import agent_collaboration as collaboration

    delegated = collaboration.delegate_for_local_agent(
        "chatgpt", "Research task", "Research current MCP authentication options."
    )
    assert delegated["created_by"] == "ultron"
    assert delegated["assigned_to"] == "chatgpt"
    assert collaboration.list_for_local_agent("outbox")[0]["id"] == delegated["id"]

    # A local Ultron identity cannot claim work assigned to the ChatGPT peer.
    try:
        collaboration.claim_for_local_agent(delegated["id"])
    except PermissionError:
        pass
    else:
        raise AssertionError("Ultron claimed a task assigned to ChatGPT")
