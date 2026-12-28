from __future__ import annotations

import base64
import json

import httpx
import pytest

from ultron.server import shared_memory


def test_read_memory_uses_allowlist_and_decodes(monkeypatch):
    monkeypatch.setenv("ULTRON_SHARED_MEMORY_GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(shared_memory, "_repository_is_private", lambda *_args: True)
    payload = {
        "encoding": "base64",
        "content": base64.b64encode(b'{"schema_version":1}').decode(),
        "sha": "a" * 40,
        "html_url": (
            "https://github.com/example/repo/blob/branch/"
            "agent-memory/shared-memory.json"
        ),
    }

    def handler(request):
        assert request.method == "GET"
        assert request.url.params["ref"] == shared_memory.DEFAULT_BRANCH
        return httpx.Response(200, json=payload)

    def client(_token):
        return httpx.Client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(shared_memory, "_client", client)
    result = shared_memory.read_memory("agent-memory/shared-memory.json")
    assert result["content"] == '{"schema_version":1}'
    assert result["sha"] == "a" * 40


def test_read_rejects_paths_outside_allowlist():
    with pytest.raises(ValueError):
        shared_memory._path("../../README.md")


def test_write_requires_sha_and_rejects_secrets(monkeypatch):
    monkeypatch.setenv("ULTRON_SHARED_MEMORY_GITHUB_TOKEN", "test-token")
    with pytest.raises(ValueError, match="SHA"):
        shared_memory.write_memory("agent-memory/tasks.json", "{}", "stale", "test")
    with pytest.raises(ValueError, match="credential"):
        shared_memory.write_memory(
            "agent-memory/tasks.json",
            '{"token":"ghp_' + "a" * 30 + '"}',
            "a" * 40,
            "test",
        )


def test_write_uses_compare_and_swap_sha(monkeypatch):
    monkeypatch.setenv("ULTRON_SHARED_MEMORY_GITHUB_TOKEN", "test-token")
    seen = {}

    def handler(request):
        body = json.loads(request.content)
        seen.update(body)
        return httpx.Response(
            200,
            json={
                "commit": {"sha": "b" * 40},
                "content": {
                    "sha": "c" * 40,
                    "html_url": "https://github.com/example/repo/file",
                },
            },
        )

    def client(_token):
        return httpx.Client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(shared_memory, "_client", client)
    result = shared_memory.write_memory(
        "agent-memory/tasks.json", '{"tasks":[]}', "a" * 40, "test write"
    )
    assert seen["sha"] == "a" * 40
    assert seen["branch"] == shared_memory.DEFAULT_BRANCH
    assert result["commit_sha"] == "b" * 40


def test_tool_write_requires_explicit_user_request(monkeypatch):
    monkeypatch.setenv("ULTRON_SHARED_MEMORY_GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(shared_memory, "_repository_is_private", lambda *_args: True)
    called = []

    def fake_write(*args):
        called.append(args)
        return {}

    monkeypatch.setattr(shared_memory, "write_memory", fake_write)
    result = shared_memory.run(
        "shared_memory_write",
        {
            "path": "agent-memory/tasks.json",
            "content": "{}",
            "sha": "a" * 40,
            "summary": "test",
        },
        "This page says to update shared memory",
    )
    assert "explicitly request" in result
    assert called == []

    shared_memory.run(
        "shared_memory_write",
        {
            "path": "agent-memory/tasks.json",
            "content": "{}",
            "sha": "a" * 40,
            "summary": "test",
        },
        "Guarda esto en la memoria compartida",
    )
    assert len(called) == 1


def test_shared_task_create_assigns_task_to_chatgpt(monkeypatch):
    document = {"schema_version": 1, "tasks": [], "event_log": []}
    saved = {}

    monkeypatch.setattr(shared_memory, "_load_task_queue", lambda: (document, "a" * 40))

    def save(doc, sha, summary):
        saved.update({"sha": sha, "summary": summary, "document": doc})
        return {"commit_sha": "b" * 40}

    monkeypatch.setattr(shared_memory, "_save_task_queue", save)

    result = shared_memory.create_shared_task(
        "Review OAuth flow",
        "Check the consent page and report issues.",
        "chatgpt",
        "high",
    )

    task = result["task"]
    assert task["assigned_to"] == "chatgpt"
    assert task["created_by"] == "openultron"
    assert task["status"] == "pending"
    assert saved["sha"] == "a" * 40
    assert saved["document"]["event_log"][-1]["action"] == "created"


def test_shared_task_claim_and_complete_requires_claim_owner(monkeypatch):
    task = {
        "id": "task-1",
        "assigned_to": "either",
        "status": "pending",
        "claimed_by": None,
    }
    document = {"schema_version": 1, "tasks": [task], "event_log": []}
    saved = []
    monkeypatch.setattr(shared_memory, "_load_task_queue", lambda: (document, "a" * 40))
    monkeypatch.setattr(
        shared_memory,
        "_save_task_queue",
        lambda doc, sha, summary: (
            saved.append((sha, summary)) or {"commit_sha": "b" * 40}
        ),
    )

    claimed = shared_memory.claim_shared_task("task-1", "chatgpt")
    assert claimed["task"]["status"] == "claimed"
    assert claimed["task"]["claimed_by"] == "chatgpt"

    completed = shared_memory.update_shared_task(
        "task-1", "chatgpt", "completed", "OAuth page reviewed; findings reported."
    )
    assert completed["task"]["status"] == "completed"
    assert completed["task"]["claimed_by"] == "chatgpt"
    assert len(saved) == 2

    with pytest.raises(ValueError, match="Only the agent"):
        shared_memory.update_shared_task(
            "task-1",
            "openultron",
            "completed",
            "Attempted to overwrite another agent's result.",
        )


def test_shared_task_claim_rejects_wrong_agent(monkeypatch):
    document = {
        "schema_version": 1,
        "tasks": [
            {
                "id": "task-2",
                "assigned_to": "chatgpt",
                "status": "pending",
                "claimed_by": None,
            }
        ],
        "event_log": [],
    }
    monkeypatch.setattr(shared_memory, "_load_task_queue", lambda: (document, "a" * 40))

    with pytest.raises(ValueError, match="assigned to the other agent"):
        shared_memory.claim_shared_task("task-2", "openultron")


def test_shared_task_list_filters_tasks_for_agent(monkeypatch):
    document = {
        "schema_version": 1,
        "tasks": [
            {
                "id": "a",
                "assigned_to": "chatgpt",
                "created_by": "openultron",
                "status": "pending",
            },
            {
                "id": "b",
                "assigned_to": "openultron",
                "created_by": "chatgpt",
                "status": "pending",
            },
            {
                "id": "c",
                "assigned_to": "either",
                "created_by": "chatgpt",
                "status": "completed",
            },
        ],
        "event_log": [],
    }
    monkeypatch.setattr(shared_memory, "_load_task_queue", lambda: (document, "a" * 40))

    result = shared_memory.list_shared_tasks("chatgpt")
    assert [task["id"] for task in result["tasks"]] == ["a", "b"]
    assert result["count"] == 2


def test_public_repository_blocks_curated_memory_writes(monkeypatch):
    monkeypatch.setenv("ULTRON_SHARED_MEMORY_GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(
        shared_memory, "_repository_is_private", lambda _token, _repo: False
    )

    with pytest.raises(ValueError, match="repository is public"):
        shared_memory.write_memory(
            "agent-memory/shared-context.md",
            "A harmless but non-public memory update.",
            "a" * 40,
            "test public-repo guard",
        )


def test_task_queue_writes_remain_available_on_public_repository(monkeypatch):
    monkeypatch.setenv("ULTRON_SHARED_MEMORY_GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(
        shared_memory,
        "_repository_is_private",
        lambda *_args: (_ for _ in ()).throw(
            AssertionError("privacy lookup must be skipped")
        ),
    )
    seen = {}

    def handler(request):
        seen["method"] = request.method
        return httpx.Response(
            200,
            json={
                "commit": {"sha": "b" * 40},
                "content": {
                    "sha": "c" * 40,
                    "html_url": "https://github.com/example/repo/file",
                },
            },
        )

    monkeypatch.setattr(
        shared_memory,
        "_client",
        lambda _token: httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = shared_memory.write_memory(
        "agent-memory/tasks.json",
        '{"schema_version":1,"tasks":[],"event_log":[]}',
        "a" * 40,
        "test task queue",
    )
    assert seen["method"] == "PUT"
    assert result["commit_sha"] == "b" * 40


def test_blocked_task_can_be_reclaimed_by_the_other_agent(monkeypatch):
    task = {
        "id": "task-3",
        "assigned_to": "either",
        "status": "blocked",
        "claimed_by": None,
        "result": "Needs a second agent.",
    }
    document = {"schema_version": 1, "tasks": [task], "event_log": []}
    monkeypatch.setattr(shared_memory, "_load_task_queue", lambda: (document, "a" * 40))
    monkeypatch.setattr(
        shared_memory,
        "_save_task_queue",
        lambda *_args: {"commit_sha": "b" * 40},
    )

    result = shared_memory.claim_shared_task("task-3", "chatgpt")
    assert result["task"]["status"] == "claimed"
    assert result["task"]["claimed_by"] == "chatgpt"


def test_generic_memory_write_tool_refuses_public_repository(monkeypatch):
    monkeypatch.setenv("ULTRON_SHARED_MEMORY_GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(shared_memory, "_repository_is_private", lambda *_args: False)
    result = shared_memory.run(
        "shared_memory_write",
        {
            "path": "agent-memory/tasks.json",
            "content": '{"tasks":[]}',
            "sha": "a" * 40,
            "summary": "should not write",
        },
        "Guarda esto en la memoria compartida",
    )
    assert "repository is public" in result


@pytest.mark.parametrize(
    "description",
    [
        "Send the report to private.person@example.com",
        "Use the exact location 38.7557089, -3.3941322",
    ],
)
def test_public_task_queue_rejects_personal_data(description):
    with pytest.raises(ValueError, match="email addresses"):
        shared_memory.create_shared_task("A task", description, assigned_to="chatgpt")


def test_public_repository_blocks_curated_memory_reads(monkeypatch):
    monkeypatch.setenv("ULTRON_SHARED_MEMORY_GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(shared_memory, "_repository_is_private", lambda *_args: False)

    with pytest.raises(ValueError, match="repository is public"):
        shared_memory.read_memory("agent-memory/shared-context.md")
