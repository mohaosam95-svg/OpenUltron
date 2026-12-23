from __future__ import annotations

import base64
import json

import httpx
import pytest

from ultron.server import shared_memory


def test_read_memory_uses_allowlist_and_decodes(monkeypatch):
    monkeypatch.setenv("ULTRON_SHARED_MEMORY_GITHUB_TOKEN", "test-token")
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
        return httpx.Response(200, json={
            "commit": {"sha": "b" * 40},
            "content": {
                "sha": "c" * 40,
                "html_url": "https://github.com/example/repo/file",
            },
        })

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
