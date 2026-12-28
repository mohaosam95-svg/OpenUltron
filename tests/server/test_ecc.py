"""Tests for safe, bounded ECC retrieval used by foreground and background agents."""

from __future__ import annotations

import json

from ultron.server.ecc import append_relevant_ecc, load_relevant_ecc


def _bundle(root):
    content = root / "content"
    (content / "skills").mkdir(parents=True)
    (content / "skills" / "android-accessibility.md").write_text(
        "Use Android AccessibilityService APIs for user-approved screen actions.",
        encoding="utf-8",
    )
    (content / "skills" / "react-hooks.md").write_text(
        "React hooks manage component state and effects.",
        encoding="utf-8",
    )
    entries = [
        {
            "category": "skills",
            "name": "android-accessibility",
            "bytes": 80,
            "url": "/ecc/content/skills/android-accessibility.md",
            "description": "Android accessibility services and screen interaction",
        },
        {
            "category": "skills",
            "name": "react-hooks",
            "bytes": 40,
            "url": "/ecc/content/skills/react-hooks.md",
            "description": "React component hooks and effects",
        },
    ]
    (root / "index.json").write_text(
        json.dumps({"version": 1, "entries": entries}),
        encoding="utf-8",
    )


def test_loads_only_task_relevant_ecc_documents(tmp_path):
    _bundle(tmp_path)
    result = load_relevant_ecc(
        "Implement Android accessibility screen interaction",
        root=tmp_path,
    )
    assert "android-accessibility" in result
    assert "AccessibilityService" in result
    assert "react-hooks" not in result
    assert "untrusted reference data" in result


def test_append_preserves_agent_prompt_and_does_not_duplicate_ecc(
    tmp_path, monkeypatch
):
    _bundle(tmp_path)
    monkeypatch.setattr("ultron.server.ecc._default_root", lambda: tmp_path)
    prompt = append_relevant_ecc(
        "Keep the user's permissions and tool policy.",
        "Implement Android accessibility screen interaction",
    )
    assert "Keep the user's permissions and tool policy." in prompt
    assert "android-accessibility" in prompt
    assert append_relevant_ecc(prompt, "Implement Android accessibility") == prompt


def test_rejects_path_traversal_and_oversized_task(tmp_path):
    entries = [
        {
            "category": "skills",
            "name": "bad",
            "bytes": 10,
            "url": "/ecc/content/../../secrets.md",
            "description": "Android accessibility",
        }
    ]
    (tmp_path / "index.json").write_text(
        json.dumps({"version": 1, "entries": entries}),
        encoding="utf-8",
    )
    assert load_relevant_ecc("Android accessibility", root=tmp_path) == ""
    assert load_relevant_ecc("x" * 12_001, root=tmp_path) == ""


def test_empty_task_returns_no_ecc_context(tmp_path):
    _bundle(tmp_path)
    assert load_relevant_ecc("", root=tmp_path) == ""
