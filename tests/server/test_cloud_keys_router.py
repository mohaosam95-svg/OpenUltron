from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace

from fastapi import HTTPException

from ultron.server import cloud_keys_router as cloud_keys


def _request_without_engine():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(engine=None)))


def test_cloud_key_is_saved_without_returning_secret(monkeypatch, tmp_path):
    target = tmp_path / "cloud-keys.env"
    monkeypatch.setattr(cloud_keys, "_CLOUD_ENV_FILE", target)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    result = asyncio.run(cloud_keys.save_cloud_key(cloud_keys.CloudKeyUpdate(
        key_name="OPENAI_API_KEY",
        key_value="sk-test-secret-value",
    )), request=_request_without_engine())

    assert result == {"ok": True, "configured": True}
    assert (
        target.read_text(encoding="utf-8").strip()
        == "OPENAI_API_KEY=sk-test-secret-value"
    )
    if os.name == "posix":
        assert target.stat().st_mode & 0o777 == 0o600
    status = asyncio.run(cloud_keys.get_cloud_key_status())
    assert status["OPENAI_API_KEY"] is True
    assert "sk-test-secret-value" not in repr(status)


def test_cloud_key_rejects_unknown_provider(monkeypatch, tmp_path):
    monkeypatch.setattr(cloud_keys, "_CLOUD_ENV_FILE", tmp_path / "cloud-keys.env")
    try:
        asyncio.run(cloud_keys.save_cloud_key(cloud_keys.CloudKeyUpdate(
            key_name="UNSAFE_ENV_VAR",
            key_value="value",
        )), request=_request_without_engine())
    except HTTPException as exc:
        assert exc.status_code == 400
    else:
        raise AssertionError("Unknown environment keys must not be writable")


def test_cloud_key_can_be_removed(monkeypatch, tmp_path):
    target = tmp_path / "cloud-keys.env"
    monkeypatch.setattr(cloud_keys, "_CLOUD_ENV_FILE", target)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    asyncio.run(cloud_keys.save_cloud_key(cloud_keys.CloudKeyUpdate(
        key_name="GEMINI_API_KEY",
        key_value="gemini-test-key",
    )))
    result = asyncio.run(cloud_keys.delete_cloud_key("GEMINI_API_KEY"))
    assert result == {"ok": True, "configured": False}
    assert target.read_text(encoding="utf-8") == ""
