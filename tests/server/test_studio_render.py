from __future__ import annotations

from ultron.server.studio_render import _build_ffmpeg_command, _license_is_editable


def test_render_command_builds_vertical_h264_with_audio_mix(tmp_path):
    images = [tmp_path / "one.jpg", tmp_path / "two.png"]
    narration = tmp_path / "voice.wav"
    music = tmp_path / "music.mp3"
    output = tmp_path / "final.mp4"
    command = _build_ffmpeg_command(
        "ffmpeg", images, output, 1080, 1920, 5,
        narration, music, 1.0, 0.15,
    )
    joined = " ".join(command)
    assert "scale=1080:1920" in joined
    assert "concat=n=2" in joined
    assert "amix=inputs=2" in joined
    assert "-c:v libx264" in joined
    assert "-movflags +faststart" in joined
    assert str(output) in command


def test_render_command_supports_silent_video(tmp_path):
    command = _build_ffmpeg_command(
        "ffmpeg", [tmp_path / "one.jpg"], tmp_path / "out.mp4",
        1920, 1080, 4,
    )
    assert "-an" in command
    assert "[vout]" in command
    assert "amix=" not in " ".join(command)


def test_audio_search_license_filter_excludes_nc_and_nd():
    assert _license_is_editable("CC0 1.0")
    assert _license_is_editable("Public domain")
    assert _license_is_editable("CC BY 4.0")
    assert _license_is_editable("CC BY-SA 4.0")
    assert not _license_is_editable("CC BY-NC 4.0")
    assert not _license_is_editable("CC BY-ND 4.0")
    assert not _license_is_editable("CC BY-SA-NC 4.0")


def test_render_command_uses_individual_scene_durations(tmp_path):
    images = [tmp_path / "one.jpg", tmp_path / "two.jpg", tmp_path / "three.jpg"]
    output = tmp_path / "timed.mp4"
    command = _build_ffmpeg_command(
        "ffmpeg", images, output, 1080, 1920, 5,
        scene_durations=[3, 7, 4],
    )
    # Each still image receives its own duration; the final timeline is 14 s.
    assert command.count("-t") == 4
    assert command[command.index("-t") + 1] == "3"
    assert command[command.index("-t", command.index("-t") + 2) + 1] == "7"
    assert command[-2] == "14"


def test_render_command_loops_video_clips_for_selected_duration(tmp_path):
    clip = tmp_path / "clip.mp4"
    output = tmp_path / "clip-render.mp4"
    command = _build_ffmpeg_command(
        "ffmpeg", [clip], output, 1080, 1920, 5,
        scene_durations=[9],
    )
    assert "-stream_loop" in command
    assert "-loop" not in command
    assert command[command.index("-t") + 1] == "9"
    assert command[-2] == "9"
