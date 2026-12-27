from __future__ import annotations

from pathlib import Path

from ultron.server.studio_render import _build_ffmpeg_command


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
