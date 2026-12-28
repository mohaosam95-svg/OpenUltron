"""Tests for the bundled YouTube Agent Skill."""

from pathlib import Path

from ultron.skills.loader import discover_skills

BUNDLED_SKILLS = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "ultron"
    / "skills"
    / "bundled"
)


def test_youtube_agent_is_discovered_as_one_skill():
    manifests = discover_skills(BUNDLED_SKILLS)
    youtube = [manifest for manifest in manifests if manifest.name == "youtube-agent"]
    assert len(youtube) == 1
    assert "single canonical YouTube skill" in youtube[0].markdown_content
    assert "YouTube Analytics API" in youtube[0].markdown_content
    assert "explicit confirmation" in youtube[0].markdown_content
