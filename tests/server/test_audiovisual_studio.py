from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest

from ultron.server import audiovisual_studio as studio


def _isolated_store(monkeypatch, tmp_path):
    monkeypatch.setattr(studio, "_state_path", lambda: tmp_path / "studio.json")


def test_generate_scenes_uses_active_engine_and_persists_plan(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "scene-project",
            "title": "Ciencia",
            "category_id": "interesting",
            "duration_minutes": 1,
            "prompt": "Explica la gravedad",
            "script": "La gravedad nos mantiene en el suelo.",
            "language": "es",
        }
    )
    studio._write(state)

    class Engine:
        def __init__(self):
            self.calls = 0

        def generate(self, messages, model=None):
            self.calls += 1
            assert model == "test-model"
            return {
                "content": '{"scenes": ['
                + ",".join(
                    '{"index": %d, "duration_seconds": 15, '
                    '"visual_prompt": "Plano %d", "narration": "Voz %d", '
                    '"on_screen_text": "Gravedad", "transition": "fade"}'
                    % (index, index, index)
                    for index in range(1, 5)
                )
                + "]}"
            }

    engine = Engine()
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(engine=engine, model="test-model"))
    )
    result = asyncio.run(
        studio.generate_project_scenes(
            "scene-project",
            studio.SceneGenerationRequest(scene_count=4),
            request,
        )
    )
    assert len(result["scenes"]) == 4
    assert result["duration_seconds"] == 60
    assert engine.calls == 2
    assert studio._read()["projects"][0]["scene_plan"][0]["visual_prompt"] == "Plano 1"


def test_generate_scenes_rejects_malformed_engine_output(monkeypatch, tmp_path):

    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "bad-scene-project",
            "title": "Test",
            "category_id": "islamic",
            "duration_minutes": 1,
            "prompt": "Test",
        }
    )
    studio._write(state)

    class Engine:
        def generate(self, messages, model=None):
            return {"content": "Esto no es JSON"}

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(engine=Engine(), model="test-model"))
    )
    with pytest.raises(Exception) as error:
        asyncio.run(
            studio.generate_project_scenes(
                "bad-scene-project",
                studio.SceneGenerationRequest(scene_count=4),
                request,
            )
        )
    assert getattr(error.value, "status_code", None) == 502


def test_generate_visuals_creates_original_image_and_motion_clip(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    monkeypatch.setattr(studio.shutil, "which", lambda _: "/usr/bin/ffmpeg")
    state = studio._read()
    state["projects"].append(
        {
            "id": "visual-project",
            "title": "Paisajes",
            "category_id": "islamic",
            "prompt": "Un vídeo educativo con imágenes simbólicas",
            "format": "vertical",
            "scene_plan": [
                {
                    "index": 1,
                    "duration_seconds": 12,
                    "visual_prompt": "Un paisaje de montaña al amanecer",
                    "narration": "La creación invita a reflexionar.",
                    "on_screen_text": "Reflexiona",
                    "transition": "fade",
                }
            ],
            "assets": [],
            "timeline": [],
        }
    )
    studio._write(state)
    captured = {}

    png = bytes([137, 80, 78, 71, 13, 10, 26, 10]) + b"png-data"

    def fake_generate(client, prompt, size):
        captured["prompt"] = prompt
        captured["size"] = size
        return png

    async def fake_clip(image_path, clip_path, duration, width, height):
        assert image_path.is_file()
        assert image_path.read_bytes() == png
        assert duration == 12
        assert (width, height) == (1024, 1536)
        clip_path.write_bytes(b"mp4-data")

    monkeypatch.setattr(studio, "_generate_scene_image", fake_generate)
    monkeypatch.setattr(studio, "_create_motion_clip", fake_clip)
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(image_generation_client=object()))
    )
    result = asyncio.run(
        studio.generate_project_visuals(
            "visual-project", studio.VisualGenerationRequest(), request
        )
    )

    saved = studio._read()["projects"][0]
    assert len(result["assets"]) == 2
    assert {asset["asset_type"] for asset in result["assets"]} == {
        "generated_image",
        "generated_clip",
    }
    assert len(saved["timeline"]) == 1
    assert saved["timeline"][0]["duration_seconds"] == 12
    assert "do not depict any prophet" in captured["prompt"]
    assert captured["size"] == "1024x1536"
    for asset in result["assets"]:
        suffix = ".png" if asset["asset_type"] == "generated_image" else ".mp4"
        assert (tmp_path / "media" / f"{asset['id']}{suffix}").is_file()


def test_generate_scene_image_uses_current_image_api_and_decodes_png(monkeypatch):
    import base64

    png = bytes([137, 80, 78, 71, 13, 10, 26, 10]) + b"image-data"
    captured = {}

    class Images:
        def generate(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                data=[SimpleNamespace(b64_json=base64.b64encode(png).decode())]
            )

    monkeypatch.setenv("OPENAI_IMAGE_MODEL", "gpt-image-2.6-sunburst")
    result = studio._generate_scene_image(
        SimpleNamespace(images=Images()), "A cinematic landscape", "1024x1536"
    )

    assert result == png
    assert captured["model"] == "gpt-image-2.6-sunburst"
    assert captured["size"] == "1024x1536"
    assert captured["quality"] == "medium"
    assert captured["extra_body"] == {"output_format": "png"}


def test_ffmpeg_executable_prefers_system_binary(monkeypatch):
    monkeypatch.setattr(studio.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    assert studio._ffmpeg_executable() == "/usr/bin/ffmpeg"


def test_ffmpeg_executable_falls_back_to_bundled_binary(monkeypatch, tmp_path):
    bundled = tmp_path / "ffmpeg"
    bundled.write_bytes(b"binary")
    fake_module = SimpleNamespace(get_ffmpeg_exe=lambda: str(bundled))
    monkeypatch.setattr(studio.shutil, "which", lambda name: None)
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", fake_module)
    assert studio._ffmpeg_executable() == str(bundled)


def test_generate_visuals_requires_image_provider(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(studio, "_studio_image_client", lambda request: None)
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(image_generation_client=None))
    )
    with pytest.raises(Exception) as error:
        asyncio.run(
            studio.generate_project_visuals(
                "missing", studio.VisualGenerationRequest(), request
            )
        )
    assert getattr(error.value, "status_code", None) == 503


def test_initial_categories_and_atomic_roundtrip(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    assert {item["id"] for item in state["categories"]} >= {"islamic", "interesting"}
    state["projects"].append({"id": "p1", "title": "Test"})
    studio._write(state)
    assert studio._read()["projects"][0]["id"] == "p1"


def test_create_custom_category(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    result = asyncio.run(
        studio.create_category(
            studio.CategoryCreate(
                name="Ciencia curiosa", description="Ciencia explicada"
            )
        )
    )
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
    state["projects"].append(
        {"id": "project-1", "title": "Test", "category_id": "islamic"}
    )
    studio._write(state)
    result = asyncio.run(
        studio.queue_publish(
            studio.PublishRequest(
                project_id="project-1", platforms=["youtube"], caption="Test"
            )
        )
    )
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


def test_all_default_categories_are_protected(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    for category_id in ("islamic", "interesting", "documentary"):
        try:
            asyncio.run(studio.delete_category(category_id))
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 400
        else:
            raise AssertionError(
                f"Default category {category_id} must remain available"
            )


def test_default_categories_are_not_mutated_between_workspaces(monkeypatch, tmp_path):
    first_workspace = tmp_path / "first"
    second_workspace = tmp_path / "second"
    first_workspace.mkdir()
    second_workspace.mkdir()
    _isolated_store(monkeypatch, first_workspace)
    asyncio.run(studio.create_category(studio.CategoryCreate(name="Temporal")))
    _isolated_store(monkeypatch, second_workspace)
    categories = studio._read()["categories"]
    assert "temporal" not in {category["id"] for category in categories}


def test_publish_persists_requested_account_count(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {"id": "project-2", "title": "Multi account", "category_id": "interesting"}
    )
    studio._write(state)
    result = asyncio.run(
        studio.queue_publish(
            studio.PublishRequest(
                project_id="project-2",
                platforms=["youtube", "instagram"],
                accounts_per_platform={"youtube": 3, "instagram": 2},
            )
        )
    )
    assert result["accounts_per_platform"] == {"youtube": 3, "instagram": 2}


def test_publish_schedule_is_timezone_aware_and_persisted(monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone

    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "scheduled-project",
            "title": "Scheduled video",
            "category_id": "islamic",
        }
    )
    studio._write(state)
    requested = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    result = asyncio.run(
        studio.queue_publish(
            studio.PublishRequest(
                project_id="scheduled-project",
                platforms=["youtube"],
                scheduled_at=requested,
            )
        )
    )
    saved = studio._read()["publishing"][0]
    assert result["schedule_state"] == "scheduled"
    assert result["status"] == "needs_connection"
    assert saved["scheduled_at"] == result["scheduled_at"]
    assert saved["schedule_state"] == "scheduled"


def test_publish_schedule_rejects_naive_and_past_datetimes():
    from datetime import datetime, timedelta, timezone

    naive = (datetime.now() + timedelta(days=1)).isoformat()
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    for value in (naive, past, "not-a-date"):
        with pytest.raises(Exception) as error:
            studio._validated_schedule(value)
        assert getattr(error.value, "status_code", None) == 400


def test_publish_can_be_rescheduled_and_cancelled(monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone

    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "reschedule-project",
            "title": "Reschedule me",
            "category_id": "interesting",
        }
    )
    studio._write(state)
    first = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    queued = asyncio.run(
        studio.queue_publish(
            studio.PublishRequest(
                project_id="reschedule-project",
                platforms=["instagram"],
                scheduled_at=first,
            )
        )
    )
    second = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    updated = asyncio.run(
        studio.reschedule_publish(
            queued["id"], studio.ScheduleUpdate(scheduled_at=second)
        )
    )
    assert updated["scheduled_at"] != queued["scheduled_at"]
    assert updated["schedule_state"] == "scheduled"
    cancelled = asyncio.run(studio.cancel_publish(queued["id"]))
    assert cancelled["cancelled"] == queued["id"]
    assert not studio._read()["publishing"]


def test_studio_library_lists_assets_without_exposing_disk_paths(monkeypatch, tmp_path):

    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "project-library",
            "title": "Vídeo biblioteca",
            "category_id": "islamic",
            "assets": [
                {
                    "id": "asset-1",
                    "filename": "nasheed.mp4",
                    "path": str(tmp_path / "secret" / "nasheed.mp4"),
                    "size_bytes": 1234,
                    "content_type": "video/mp4",
                }
            ],
            "renders": [
                {
                    "id": "render-1",
                    "filename": "render.mp4",
                    "path": str(tmp_path / "secret" / "render.mp4"),
                }
            ],
        }
    )
    studio._write(state)
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(engine=None, engine_name="test", model="test-model")
        )
    )
    result = asyncio.run(studio.get_studio(request))
    assert len(result["library"]) == 1
    assert result["library"][0]["filename"] == "nasheed.mp4"
    assert "path" not in result["library"][0]
    assert "path" not in result["projects"][0]["assets"][0]
    assert "path" not in result["projects"][0]["renders"][0]


def test_project_persists_generated_script(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    result = asyncio.run(
        studio.create_project(
            studio.ProjectCreate(
                title="Guion generado",
                category_id="islamic",
                prompt="Vídeo educativo",
                script="Escena 1: apertura.\nEscena 2: explicación.",
            )
        )
    )
    assert result["script"].startswith("Escena 1")
    assert studio._read()["projects"][0]["script"] == result["script"]


def test_timeline_persists_only_project_video_and_image_assets(monkeypatch, tmp_path):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    video_path = media_dir / "clip.mp4"
    video_path.write_bytes(b"test-video")
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "timeline-project",
            "title": "Timeline",
            "category_id": "islamic",
            "assets": [
                {
                    "id": "clip-1",
                    "filename": "clip.mp4",
                    "path": str(video_path),
                    "size_bytes": 10,
                }
            ],
        }
    )
    studio._write(state)

    result = asyncio.run(
        studio.update_project_timeline(
            "timeline-project",
            studio.TimelineUpdate(
                scenes=[studio.TimelineScene(asset_id="clip-1", duration_seconds=12)]
            ),
        )
    )

    assert result["duration_seconds"] == 12
    assert studio._read()["projects"][0]["timeline"][0]["asset_id"] == "clip-1"


def test_timeline_rejects_assets_from_another_project(monkeypatch, tmp_path):
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "timeline-project",
            "title": "Timeline",
            "category_id": "islamic",
            "assets": [],
        }
    )
    studio._write(state)

    try:
        asyncio.run(
            studio.update_project_timeline(
                "timeline-project",
                studio.TimelineUpdate(
                    scenes=[
                        studio.TimelineScene(
                            asset_id="foreign-asset", duration_seconds=5
                        )
                    ]
                ),
            )
        )
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 400
    else:
        raise AssertionError("Timeline must not reference another project's assets")


def test_timeline_rejects_audio_as_a_video_scene(monkeypatch, tmp_path):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    audio_path = media_dir / "voice.mp3"
    audio_path.write_bytes(b"test-audio")
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "timeline-project",
            "title": "Timeline",
            "category_id": "islamic",
            "assets": [
                {
                    "id": "voice-1",
                    "filename": "voice.mp3",
                    "path": str(audio_path),
                    "size_bytes": 10,
                }
            ],
        }
    )
    studio._write(state)

    try:
        asyncio.run(
            studio.update_project_timeline(
                "timeline-project",
                studio.TimelineUpdate(
                    scenes=[
                        studio.TimelineScene(asset_id="voice-1", duration_seconds=5)
                    ]
                ),
            )
        )
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 400
    else:
        raise AssertionError(
            "Audio files must be attached as the soundtrack, not as scenes"
        )


def test_render_requires_ffmpeg(monkeypatch, tmp_path):
    import shutil

    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    monkeypatch.setattr(shutil, "which", lambda _: None)
    state = studio._read()
    state["projects"].append(
        {"id": "missing-ffmpeg", "title": "Test", "category_id": "islamic"}
    )
    studio._write(state)

    try:
        asyncio.run(studio.render_project("missing-ffmpeg"))
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 503
        assert "FFmpeg" in str(exc.detail)
    else:
        raise AssertionError(
            "Rendering must report a clear error when FFmpeg is missing"
        )


def test_render_records_output_and_marks_project_rendered(monkeypatch, tmp_path):
    import shutil
    from pathlib import Path

    media_dir = tmp_path / "media"
    media_dir.mkdir()
    video_path = media_dir / "clip.mp4"
    video_path.write_bytes(b"test-video")
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/ffmpeg")

    state = studio._read()
    state["projects"].append(
        {
            "id": "render-project",
            "title": "Render test",
            "category_id": "islamic",
            "format": "vertical",
            "assets": [
                {
                    "id": "clip-1",
                    "filename": "clip.mp4",
                    "path": str(video_path),
                    "size_bytes": 10,
                }
            ],
            "timeline": [{"asset_id": "clip-1", "duration_seconds": 2}],
            "audio_volume": 0.75,
            "audio_fade_in_seconds": 0.5,
            "audio_fade_out_seconds": 0.5,
            "include_original_audio": False,
        }
    )
    studio._write(state)

    captured = {}

    class FakeProcess:
        returncode = 0

        async def communicate(self):
            return b"", b""

    async def fake_create_subprocess_exec(*command, **kwargs):
        captured["command"] = command
        Path(command[-1]).write_bytes(b"rendered-mp4")
        return FakeProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)
    result = asyncio.run(studio.render_project("render-project"))

    saved = studio._read()["projects"][0]
    assert result["id"] == saved["renders"][0]["id"]
    assert result["size_bytes"] == len(b"rendered-mp4")
    assert saved["status"] == "rendered"
    assert "-filter_complex" in captured["command"]
    assert "libx264" in captured["command"]
    filter_graph = captured["command"][captured["command"].index("-filter_complex") + 1]
    assert "volume=0.75" in filter_graph
    assert "afade=t=in:st=0:d=0.5" in filter_graph
    assert "afade=t=out:st=1.5:d=0.5" in filter_graph
    assert "[final_audio]" in filter_graph
    assert Path(saved["renders"][0]["path"]).is_file()


def test_timeline_rejects_non_finite_durations():
    from pydantic import ValidationError

    try:
        studio.TimelineScene(asset_id="clip", duration_seconds=float("nan"))
    except ValidationError:
        pass
    else:
        raise AssertionError("NaN scene durations must be rejected")


def test_render_timeout_terminates_ffmpeg_process(monkeypatch, tmp_path):
    import shutil
    from pathlib import Path

    media_dir = tmp_path / "media"
    media_dir.mkdir()
    video_path = media_dir / "clip.mp4"
    video_path.write_bytes(b"test-video")
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/ffmpeg")

    state = studio._read()
    state["projects"].append(
        {
            "id": "timeout-project",
            "title": "Timeout test",
            "category_id": "islamic",
            "assets": [
                {
                    "id": "clip-1",
                    "filename": "clip.mp4",
                    "path": str(video_path),
                    "size_bytes": 10,
                }
            ],
            "timeline": [{"asset_id": "clip-1", "duration_seconds": 2}],
            "include_original_audio": False,
        }
    )
    studio._write(state)

    class FakeProcess:
        returncode = None
        terminated = False
        killed = False

        async def communicate(self):
            return b"", b""

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.killed = True

        async def wait(self):
            self.returncode = -15

    process = FakeProcess()

    async def fake_create_subprocess_exec(*command, **kwargs):
        Path(command[-1]).write_bytes(b"partial-output")
        return process

    wait_calls = 0

    async def fake_wait_for(awaitable, timeout):
        nonlocal wait_calls
        wait_calls += 1
        if wait_calls == 1:
            awaitable.close()
            raise TimeoutError
        return await awaitable

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)
    monkeypatch.setattr(asyncio, "wait_for", fake_wait_for)

    try:
        asyncio.run(studio.render_project("timeout-project"))
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 408
    else:
        raise AssertionError("A timed-out render must return HTTP 408")

    assert process.terminated
    assert not process.killed
    assert not list((tmp_path / "renders").glob("*.mp4"))


def test_render_creates_a_real_mp4_when_ffmpeg_is_available(monkeypatch, tmp_path):
    import shutil
    import subprocess
    from pathlib import Path

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe are required for the render integration test")

    media_dir = tmp_path / "media"
    media_dir.mkdir()
    video_path = media_dir / "source.mp4"
    audio_path = media_dir / "voice.wav"
    subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=64x64:r=10",
            "-t",
            "1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:sample_rate=48000",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(video_path),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            "1",
            "-c:a",
            "pcm_s16le",
            str(audio_path),
        ],
        check=True,
        capture_output=True,
    )

    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "real-render-project",
            "title": "Real render",
            "category_id": "islamic",
            "format": "square",
            "assets": [
                {
                    "id": "source-video",
                    "filename": "source.mp4",
                    "path": str(video_path),
                    "size_bytes": video_path.stat().st_size,
                },
                {
                    "id": "voice-track",
                    "filename": "voice.wav",
                    "path": str(audio_path),
                    "size_bytes": audio_path.stat().st_size,
                },
            ],
            "timeline": [{"asset_id": "source-video", "duration_seconds": 1}],
            "audio_asset_id": "voice-track",
            "audio_volume": 0.6,
            "audio_fade_in_seconds": 0.2,
            "audio_fade_out_seconds": 0.2,
        }
    )
    studio._write(state)

    result = asyncio.run(studio.render_project("real-render-project"))
    saved = studio._read()["projects"][0]
    output_path = Path(saved["renders"][0]["path"])
    probe = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(output_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    assert result["size_bytes"] == output_path.stat().st_size
    assert output_path.is_file()
    assert saved["status"] == "rendered"
    assert 0.9 <= float(probe.stdout.strip()) <= 1.2
    streams = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(output_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "video" in streams.stdout.splitlines()
    assert "audio" in streams.stdout.splitlines()


def test_project_update_persists_edited_script_and_metadata(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "editable-project",
            "title": "Original",
            "category_id": "islamic",
            "script": "Guion original",
            "assets": [],
        }
    )
    studio._write(state)

    result = asyncio.run(
        studio.update_project(
            "editable-project",
            studio.ProjectUpdate(
                title="Título actualizado",
                script="Guion revisado",
                format="horizontal",
            ),
        )
    )

    saved = studio._read()["projects"][0]
    assert result["updated_fields"] == ["title", "script", "format"]
    assert saved["title"] == "Título actualizado"
    assert saved["script"] == "Guion revisado"
    assert saved["format"] == "horizontal"


def test_project_update_rejects_unknown_category(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "editable-project",
            "title": "Original",
            "category_id": "islamic",
        }
    )
    studio._write(state)

    try:
        asyncio.run(
            studio.update_project(
                "editable-project",
                studio.ProjectUpdate(category_id="missing"),
            )
        )
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404
    else:
        raise AssertionError("Project update must reject unknown categories")


def test_delete_project_removes_only_its_managed_media(monkeypatch, tmp_path):
    media_dir = tmp_path / "media"
    render_dir = tmp_path / "renders"
    media_dir.mkdir()
    render_dir.mkdir()
    source = media_dir / "source.mp4"
    rendered = render_dir / "render.mp4"
    outside = tmp_path / "keep.txt"
    source.write_bytes(b"source")
    rendered.write_bytes(b"render")
    outside.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "delete-project",
            "title": "Delete me",
            "category_id": "islamic",
            "assets": [{"id": "asset", "path": str(source)}],
            "renders": [{"id": "render", "path": str(rendered)}],
        }
    )
    studio._write(state)

    result = asyncio.run(studio.delete_project("delete-project"))

    assert result["files_removed"] == 2
    assert result["cleanup_failures"] == 0
    assert not source.exists()
    assert not rendered.exists()
    assert outside.read_text(encoding="utf-8") == "keep"
    assert not studio._read()["projects"]


def test_timeline_persists_audio_volume_and_fades(monkeypatch, tmp_path):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    video_path = media_dir / "clip.mp4"
    video_path.write_bytes(b"test-video")
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "audio-project",
            "title": "Audio controls",
            "category_id": "islamic",
            "assets": [
                {
                    "id": "clip-1",
                    "filename": "clip.mp4",
                    "path": str(video_path),
                    "size_bytes": 10,
                }
            ],
        }
    )
    studio._write(state)

    result = asyncio.run(
        studio.update_project_timeline(
            "audio-project",
            studio.TimelineUpdate(
                scenes=[studio.TimelineScene(asset_id="clip-1", duration_seconds=10)],
                audio_volume=0.65,
                audio_fade_in_seconds=1.5,
                audio_fade_out_seconds=2,
                include_original_audio=False,
            ),
        )
    )

    saved = studio._read()["projects"][0]
    assert result["audio_volume"] == 0.65
    assert saved["audio_volume"] == 0.65
    assert saved["audio_fade_in_seconds"] == 1.5
    assert saved["audio_fade_out_seconds"] == 2
    assert saved["include_original_audio"] is False


def test_timeline_rejects_fades_longer_than_total_duration(monkeypatch, tmp_path):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    video_path = media_dir / "clip.mp4"
    video_path.write_bytes(b"test-video")
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    state = studio._read()
    state["projects"].append(
        {
            "id": "audio-project",
            "title": "Audio controls",
            "category_id": "islamic",
            "assets": [
                {
                    "id": "clip-1",
                    "filename": "clip.mp4",
                    "path": str(video_path),
                    "size_bytes": 10,
                }
            ],
        }
    )
    studio._write(state)

    try:
        asyncio.run(
            studio.update_project_timeline(
                "audio-project",
                studio.TimelineUpdate(
                    scenes=[
                        studio.TimelineScene(asset_id="clip-1", duration_seconds=5)
                    ],
                    audio_fade_in_seconds=3,
                    audio_fade_out_seconds=3,
                ),
            )
        )
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 400
    else:
        raise AssertionError("Overlapping fades must be rejected")


def test_timeline_rejects_invalid_audio_mix_values():
    from pydantic import ValidationError

    invalid_payloads = [
        {"audio_volume": float("nan")},
        {"audio_volume": 2.01},
        {"audio_fade_in_seconds": 30.1},
        {"audio_fade_out_seconds": float("inf")},
    ]
    for invalid in invalid_payloads:
        try:
            studio.TimelineUpdate(
                scenes=[studio.TimelineScene(asset_id="clip", duration_seconds=10)],
                **invalid,
            )
        except ValidationError:
            continue
        raise AssertionError(f"Invalid audio mix values were accepted: {invalid}")


def test_render_adds_silence_when_video_has_no_audio_stream(monkeypatch, tmp_path):
    import shutil
    from pathlib import Path

    media_dir = tmp_path / "media"
    media_dir.mkdir()
    video_path = media_dir / "silent.mp4"
    video_path.write_bytes(b"video-without-audio")
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    _isolated_store(monkeypatch, tmp_path)
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: "/usr/bin/" + name if name in {"ffmpeg", "ffprobe"} else None,
    )
    state = studio._read()
    state["projects"].append(
        {
            "id": "silent-project",
            "title": "Silent clip",
            "category_id": "islamic",
            "assets": [
                {
                    "id": "silent-clip",
                    "filename": "silent.mp4",
                    "path": str(video_path),
                    "size_bytes": video_path.stat().st_size,
                }
            ],
            "timeline": [{"asset_id": "silent-clip", "duration_seconds": 2}],
        }
    )
    studio._write(state)

    captured = {}

    class FakeProcess:
        returncode = 0

        async def communicate(self):
            return b"", b""

    async def fake_create_subprocess_exec(*command, **kwargs):
        if command[0].endswith("ffmpeg"):
            captured["command"] = command
            Path(command[-1]).write_bytes(b"rendered")
        return FakeProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)
    asyncio.run(studio.render_project("silent-project"))

    command = captured["command"]
    assert "anullsrc=channel_layout=stereo:sample_rate=48000" in command
    graph = command[command.index("-filter_complex") + 1]
    assert "concat=n=1:v=1:a=1[outv][outa]" in graph


def test_default_categories_have_distinct_audio_policies(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    categories = {item["id"]: item for item in studio._read()["categories"]}
    assert categories["islamic"]["audio_policy"] == "nasheed_only"
    assert categories["interesting"]["audio_policy"] == "music_ok"
    assert categories["documentary"]["audio_policy"] == "contextual"


def test_audio_search_returns_only_direct_commons_audio(monkeypatch):
    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "query": {
                    "pages": [
                        {
                            "pageid": 1,
                            "title": "File:Nasheed.ogg",
                            "imageinfo": [
                                {
                                    "url": (
                                        "https://upload.wikimedia.org/"
                                        "wikipedia/commons/a/a1/Nasheed.ogg"
                                    ),
                                    "descriptionurl": (
                                        "https://commons.wikimedia.org/"
                                        "wiki/File:Nasheed.ogg"
                                    ),
                                    "mime": "audio/ogg",
                                    "size": 1234,
                                    "extmetadata": {
                                        "LicenseShortName": {"value": "CC BY 4.0"},
                                        "Artist": {"value": "<a>Creator</a>"},
                                    },
                                }
                            ],
                        },
                        {
                            "pageid": 2,
                            "title": "File:NonCommercial.ogg",
                            "imageinfo": [
                                {
                                    "url": (
                                        "https://upload.wikimedia.org/"
                                        "wikipedia/commons/a/a2/NonCommercial.ogg"
                                    ),
                                    "descriptionurl": (
                                        "https://commons.wikimedia.org/"
                                        "wiki/File:NonCommercial.ogg"
                                    ),
                                    "mime": "audio/ogg",
                                    "size": 1234,
                                    "extmetadata": {
                                        "LicenseShortName": {"value": "CC BY-NC 4.0"},
                                    },
                                }
                            ],
                        },
                        {
                            "pageid": 3,
                            "title": "File:Bad.ogg",
                            "imageinfo": [
                                {
                                    "url": "https://example.com/Bad.ogg",
                                    "mime": "audio/ogg",
                                    "extmetadata": {},
                                }
                            ],
                        },
                    ]
                }
            }

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, params):
            assert params["gsrsearch"] == "nasheed filetype:audio"
            assert params["maxlag"] == 5
            assert "mime|size|extmetadata" in params["iiprop"]
            return Response()

    monkeypatch.setattr(
        studio.httpx,
        "AsyncClient",
        lambda **kwargs: Client(),
    )
    result = asyncio.run(studio.search_audio("nasheed", 10))
    assert len(result["results"]) == 1
    assert result["results"][0]["license"] == "CC BY 4.0"
    assert result["results"][0]["artist"] == "Creator"


def test_audio_import_rejects_non_commons_hosts(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    body = studio.AudioImportRequest(
        project_id="missing",
        url="https://example.com/audio.mp3",
        title="audio.mp3",
    )
    with pytest.raises(Exception) as error:
        asyncio.run(studio.import_audio(body))
    assert getattr(error.value, "status_code", None) == 400


def test_audio_import_saves_file_and_license_attribution(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    monkeypatch.setattr(studio, "_data_dir", lambda: tmp_path)
    asyncio.run(
        studio.create_project(
            studio.ProjectCreate(
                title="Audio test",
                category_id="islamic",
            )
        )
    )

    class Stream:
        status_code = 200
        headers = {"content-type": "audio/ogg", "content-length": "3"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self, chunk_size):
            yield b"ogg"

    class MetadataResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "query": {
                    "pages": [
                        {
                            "title": "File:Nasheed test.ogg",
                            "imageinfo": [
                                {
                                    "url": "https://upload.wikimedia.org/wikipedia/commons/a/a1/Test.ogg",
                                    "descriptionurl": (
                                        "https://commons.wikimedia.org/"
                                        "wiki/File:Nasheed%20test.ogg"
                                    ),
                                    "mime": "audio/ogg",
                                    "size": 3,
                                    "extmetadata": {
                                        "LicenseShortName": {"value": "CC BY 4.0"},
                                        "Artist": {"value": "Author"},
                                        "Attribution": {"value": "Author, CC BY 4.0"},
                                        "AttributionRequired": {"value": "true"},
                                        "LicenseUrl": {
                                            "value": "https://creativecommons.org/licenses/by/4.0/"
                                        },
                                    },
                                }
                            ],
                        }
                    ]
                }
            }

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, params):
            assert url == "https://commons.wikimedia.org/w/api.php"
            assert params["titles"] == "File:Nasheed test.ogg"
            return MetadataResponse()

        def stream(self, method, url):
            assert method == "GET"
            assert url == "https://upload.wikimedia.org/wikipedia/commons/a/a1/Test.ogg"
            return Stream()

    monkeypatch.setattr(
        studio.httpx,
        "AsyncClient",
        lambda **kwargs: Client(),
    )
    project_id = studio._read()["projects"][0]["id"]
    result = asyncio.run(
        studio.import_audio(
            studio.AudioImportRequest(
                project_id=project_id,
                url=("https://upload.wikimedia.org/wikipedia/commons/a/a1/Test.ogg"),
                title="Nasheed test.ogg",
                artist="Author",
                license="CC BY 4.0",
                license_url="https://creativecommons.org/licenses/by/4.0/",
                source_page="https://commons.wikimedia.org/wiki/File:Nasheed%20test.ogg",
            )
        )
    )
    assert result["size_bytes"] == 3
    saved = studio._read()["projects"][0]["assets"][0]
    assert saved["license"] == "CC BY 4.0"
    assert saved["artist"] == "Author"
    assert saved["attribution_required"] is True
    assert saved["attribution"] == "Author, CC BY 4.0"
    assert (tmp_path / "media" / f"{result['id']}.ogg").read_bytes() == b"ogg"


def test_audio_suggestion_respects_category_policy(monkeypatch, tmp_path):
    from types import SimpleNamespace

    _isolated_store(monkeypatch, tmp_path)
    project = asyncio.run(
        studio.create_project(
            studio.ProjectCreate(
                title="Recordatorio",
                category_id="islamic",
                prompt="Un recordatorio sobre la paciencia",
            )
        )
    )

    class Engine:
        def generate(self, messages, model=None):
            assert "nasheed_only" in messages[0]["content"]
            return {"content": "nasheed islamic vocal background"}

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(engine=Engine(), model="test-model"))
    )
    result = asyncio.run(studio.suggest_project_audio(project["id"], request))
    assert result["audio_policy"] == "nasheed_only"
    assert result["query"] == "nasheed islamic vocal background"


def test_legacy_categories_are_migrated_with_audio_preferences(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    studio._write(
        {
            "categories": [
                {
                    "id": "islamic",
                    "name": "Vídeos islámicos",
                    "description": "Contenido islámico",
                    "color": "#16a37a",
                },
                {
                    "id": "interesting",
                    "name": "Vídeos interesantes",
                    "description": "Historias y curiosidades",
                    "color": "#6d7cff",
                },
            ],
            "projects": [],
            "publishing": [],
        }
    )
    categories = {item["id"]: item for item in studio._read()["categories"]}
    assert categories["islamic"]["audio_policy"] == "nasheed_only"
    assert categories["interesting"]["audio_policy"] == "music_ok"
    assert categories["interesting"]["name"] == "Entretenimiento"


def test_audio_suggestion_uses_custom_no_music_policy(monkeypatch, tmp_path):
    _isolated_store(monkeypatch, tmp_path)
    category = asyncio.run(
        studio.create_category(
            studio.CategoryCreate(
                name="Audio ambiental",
                audio_policy="no_music",
            )
        )
    )
    project = asyncio.run(
        studio.create_project(
            studio.ProjectCreate(
                title="Naturaleza",
                category_id=category["id"],
                prompt="Un vídeo tranquilo sobre un bosque",
            )
        )
    )

    class Engine:
        def generate(self, messages, model=None):
            assert "no_music" in messages[0]["content"]
            return {"content": "forest ambience birds and wind"}

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(engine=Engine(), model="test-model"))
    )
    result = asyncio.run(studio.suggest_project_audio(project["id"], request))
    assert result["audio_policy"] == "no_music"
    assert result["query"] == "forest ambience birds and wind"


def test_audio_license_allowlist_excludes_nc_and_nd():
    assert studio._license_is_editable("CC0 1.0")
    assert studio._license_is_editable("Public domain")
    assert studio._license_is_editable("CC BY 4.0")
    assert studio._license_is_editable("CC BY-SA 4.0")
    assert not studio._license_is_editable("CC BY-NC 4.0")
    assert not studio._license_is_editable("CC BY-ND 4.0")
    assert not studio._license_is_editable("CC BY-SA-NC 4.0")


def test_motion_clip_uses_ffmpeg_camera_motion_on_generated_still(
    monkeypatch, tmp_path
):
    image_path = tmp_path / "scene.png"
    image_path.write_bytes(bytes([137, 80, 78, 71, 13, 10, 26, 10]) + b"png")
    clip_path = tmp_path / "scene.mp4"
    captured = {}

    class Process:
        returncode = 0

        async def communicate(self):
            clip_path.write_bytes(b"mp4")
            return b"", b""

    async def fake_exec(*args, **kwargs):
        captured["args"] = args
        return Process()

    monkeypatch.setattr(studio.shutil, "which", lambda _: "/usr/bin/ffmpeg")
    monkeypatch.setattr(studio.asyncio, "create_subprocess_exec", fake_exec)
    asyncio.run(studio._create_motion_clip(image_path, clip_path, 6, 1024, 1536))

    args = captured["args"]
    assert args[0] == "/usr/bin/ffmpeg"
    assert "-loop" in args
    assert str(image_path) in args
    assert "zoompan=" in args[args.index("-vf") + 1]
    assert args[-1] == str(clip_path)
    assert clip_path.read_bytes() == b"mp4"
