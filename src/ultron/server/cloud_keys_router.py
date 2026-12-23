"""Owner-local API key management for cloud inference providers.

Keys are written only on the Ultron server, never returned to the browser.
The API is protected by AuthMiddleware when OPENJARVIS_API_KEY is configured;
keyless servers are required to bind to loopback by the CLI.
"""
from __future__ import annotations

import os
import tempfile
import threading

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ultron.core.paths import get_config_dir

router = APIRouter(prefix="/v1/cloud-keys", tags=["cloud-keys"])
_LOCK = threading.RLock()
_CLOUD_ENV_FILE = get_config_dir() / "cloud-keys.env"
_KEY_NAMES = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENROUTER_API_KEY",
    "MINIMAX_API_KEY",
    "ATLASCLOUD_API_KEY",
)


class CloudKeyUpdate(BaseModel):
    key_name: str = Field(min_length=1, max_length=64)
    key_value: str = Field(min_length=1, max_length=2048)


def _read_file_keys() -> dict[str, str]:
    values: dict[str, str] = {}
    if not _CLOUD_ENV_FILE.exists():
        return values
    for raw in _CLOUD_ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[name.strip()] = value
    return values


def _write_file_keys(values: dict[str, str]) -> None:
    _CLOUD_ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".cloud-keys-", dir=_CLOUD_ENV_FILE.parent)
    try:
        try:
            os.fchmod(fd, 0o600)
        except (AttributeError, OSError):
            pass
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            for name in sorted(values):
                value = values[name]
                if name.isidentifier() and value:
                    handle.write(f"{name}={value}\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, _CLOUD_ENV_FILE)
        try:
            os.chmod(_CLOUD_ENV_FILE, 0o600)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _reload_active_cloud_engine(request: Request | None) -> bool:
    """Refresh cloud clients through the app's transparent engine wrappers."""
    if request is None:
        return False
    pending = [getattr(request.app.state, "engine", None)]
    visited: set[int] = set()
    while pending:
        engine = pending.pop()
        if engine is None or id(engine) in visited:
            continue
        visited.add(id(engine))
        reload_keys = getattr(engine, "reload_api_keys", None)
        if callable(reload_keys):
            reload_keys()
            return True
        for attribute in ("_inner", "_engine"):
            inner = getattr(engine, attribute, None)
            if inner is not None:
                pending.append(inner)
    return False


def _status() -> dict[str, bool]:
    file_values = _read_file_keys()
    return {
        name: bool(os.environ.get(name) or file_values.get(name))
        for name in _KEY_NAMES
    }


@router.get("/status")
async def get_cloud_key_status():
    """Return configured flags only; secret values never leave the server."""
    with _LOCK:
        return _status()


@router.post("")
async def save_cloud_key(body: CloudKeyUpdate, request: Request | None = None):
    """Save a provider key in the owner-local config directory."""
    if body.key_name not in _KEY_NAMES:
        raise HTTPException(status_code=400, detail="Proveedor de API no admitido")
    value = body.key_value.strip()
    if not value or any(char in value for char in ("\n", "\r", "\x00")):
        raise HTTPException(status_code=400, detail="La clave API no es válida")
    with _LOCK:
        values = _read_file_keys()
        values[body.key_name] = value
        _write_file_keys(values)
    reloaded = _reload_active_cloud_engine(request)
    return {"ok": True, "configured": True, "engine_reloaded": reloaded}


@router.delete("/{key_name}")
async def delete_cloud_key(key_name: str, request: Request | None = None):
    """Remove a persisted provider key without exposing its value."""
    if key_name not in _KEY_NAMES:
        raise HTTPException(status_code=400, detail="Proveedor de API no admitido")
    with _LOCK:
        values = _read_file_keys()
        values.pop(key_name, None)
        _write_file_keys(values)
        configured = bool(os.environ.get(key_name))
    reloaded = _reload_active_cloud_engine(request)
    return {
        "ok": True,
        "configured": configured,
        "engine_reloaded": reloaded,
    }
