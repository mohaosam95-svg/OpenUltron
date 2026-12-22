from __future__ import annotations

import asyncio

from ultron.server import audiovisual_studio as studio


def _isolated_store(monkeypatch, tmp_path):
    monkeypatch.setattr(studio, "_state_path", lambda: tmp_path / "studio.json")


def test_initial_categories_and_atomic_roundtrip(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    assert {item["id"] for item in state["categories"]} >= {"islamic", "interesting"}
    state["projects"].append({"id": "p1", "title": "Test"})
    studio._write(state)
    assert studio._read()["projects"][0]["id"] == "p1"


def test_create_custom_category(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    result = asyncio.run(studio.create_category(studio.CategoryCreate(
        name="Ciencia curiosa", description="Ciencia explicada"
    )))
    assert result["id"] == "ciencia-curiosa"
    assert result["name"] == "Ciencia curiosa"
    assert studio._read()["categories"][-1]["id"] == "ciencia-curiosa"


def test_project_requires_existing_category(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    request = studio.ProjectCreate(title="Vídeo de prueba", category_id="missing")
    try:
        asyncio.run(studio.create_project(request))
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404
    else:
        raise AssertionError("A project must not be created for an unknown category")


def test_publish_is_queued_as_needing_oauth(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append({
        "id": "project-1", "title": "Test", "category_id": "islamic"
    })
    studio._write(state)
    result = asyncio.run(studio.queue_publish(studio.PublishRequest(
        project_id="project-1", platforms=["youtube"], caption="Test"
    )))
    assert result["status"] == "needs_connection"
    assert "autorización oficial" in result["detail"]
    assert studio._read()["publishing"][0]["id"] == result["id"]


def test_seed_categories_cannot_be_deleted(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    try:
        asyncio.run(studio.delete_category("islamic"))
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 400
    else:
        raise AssertionError("Seed categories must remain available")
