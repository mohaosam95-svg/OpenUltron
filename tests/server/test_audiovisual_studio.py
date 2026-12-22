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


def test_publish_persists_requested_account_count(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append({
        "id": "project-2", "title": "Multi account", "category_id": "interesting"
    })
    studio._write(state)
    result = asyncio.run(studio.queue_publish(studio.PublishRequest(
        project_id="project-2",
        platforms=["youtube", "instagram"],
        accounts_per_platform={"youtube": 3, "instagram": 2},
    )))
    assert result["accounts_per_platform"] == {"youtube": 3, "instagram": 2}


def test_studio_library_lists_assets_without_exposing_disk_paths(monkeypatch, tmp_path):
    from types import SimpleNamespace

    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append({
        "id": "project-library",
        "title": "Vídeo biblioteca",
        "category_id": "islamic",
        "assets": [{
            "id": "asset-1",
            "filename": "nasheed.mp4",
            "path": str(tmp_path / "secret" / "nasheed.mp4"),
            "size_bytes": 1234,
            "content_type": "video/mp4",
        }],
    })
    studio._write(state)
    monkeypatch.delenv("OPENJARVIS_STUDIO_DRIVE_ACCOUNTS", raising=False)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        engine=None, engine_name="test", model="test-model"
    )))
    result = asyncio.run(studio.get_studio(request))
    assert len(result["library"]) == 1
    assert result["library"][0]["filename"] == "nasheed.mp4"
    assert "path" not in result["library"][0]
    assert len(result["storage_accounts"]) == 4
    assert not any(account["connected"] for account in result["storage_accounts"])


def test_project_persists_generated_script(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    result = asyncio.run(studio.create_project(studio.ProjectCreate(
        title="Guion generado",
        category_id="islamic",
        prompt="Vídeo educativo",
        script="Escena 1: apertura.\nEscena 2: explicación.",
    )))
    assert result["script"].startswith("Escena 1")
    assert studio._read()["projects"][0]["script"] == result["script"]
