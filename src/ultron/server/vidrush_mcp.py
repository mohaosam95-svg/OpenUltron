"""VidRush remote MCP connector for Ultron Studio.

Authentication is delegated to the official MCP OAuth flow. Tokens are stored
encrypted on the local machine and never returned to the browser. The connector
only exposes tools discovered from the official VidRush server; paid/destructive
tool names require a separate explicit confirmation in the request.
"""
from __future__ import annotations

import json
import os
import secrets
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/v1/studio/vidrush", tags=["vidrush"])
SERVER_URL = "https://mcp.vidrush.ai/mcp"


def _root() -> Path:
    path = Path.home() / ".openjarvis" / "vidrush"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _encryption_key() -> str:
    """Load a stable local key without ever putting it in the repository."""
    configured = os.environ.get("OPENJARVIS_VIDRUSH_STORE_KEY", "").strip()
    if configured:
        return configured
    key_path = _root() / "oauth-store.key"
    try:
        return key_path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        key = secrets.token_hex(32)
        try:
            descriptor = os.open(
                key_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
        except FileExistsError:
            return key_path.read_text(encoding="utf-8").strip()
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(key)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        return key


def _oauth():
    try:
        from mcp.client.oauth import BrowserAuth, FileOAuthStore
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                "El conector VidRush necesita el extra MCP. "
                "Instala OpenUltron con el extra de servidor actualizado."
            ),
        ) from exc
    store = FileOAuthStore(
        str(_root() / "oauth"),
        encryption_key=_encryption_key(),
    )
    return BrowserAuth("OpenUltron Studio", store=store)


def _state_path() -> Path:
    return _root() / "connection.json"


def _read_state() -> dict[str, Any]:
    path = _state_path()
    if not path.exists():
        return {"connected": False, "tools": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("invalid state")
        tools = data.get("tools", [])
        if not isinstance(tools, list):
            tools = []
        return {"connected": bool(data.get("connected")), "tools": tools}
    except (OSError, ValueError, json.JSONDecodeError):
        raise HTTPException(
            status_code=500,
            detail="No se pudo leer el estado local de VidRush",
        )


def _write_state(data: dict[str, Any]) -> None:
    path = _state_path()
    descriptor, temporary = tempfile.mkstemp(
        prefix="vidrush-",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _tool_payload(tool: Any) -> dict[str, Any]:
    payload = tool.model_dump(mode="json", by_alias=True, exclude_none=True)
    name = str(payload.get("name", ""))
    payload["requires_approval"] = _requires_approval(name)
    return payload


def _requires_approval(tool_name: str) -> bool:
    """Paid generation and destructive operations must be separately approved."""
    name = tool_name.lower().replace("-", "_")
    return any(
        marker in name
        for marker in ("start", "generate", "produce", "render", "delete", "create", "make", "upload")
    )


def _require_approval(tool_name: str, approved: bool) -> None:
    if _requires_approval(tool_name) and not approved:
        raise HTTPException(
            status_code=409,
            detail=(
                "Esta herramienta puede iniciar una acción de pago o irreversible. "
                "Revisa el coste y confirma expresamente antes de continuar."
            ),
        )


class ToolCallRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)
    approved: bool = False


@router.get("/status")
async def vidrush_status():
    state = _read_state()
    return {
        "server_url": SERVER_URL,
        "connected": state["connected"],
        "tools": state["tools"],
    }


@router.post("/connect")
async def connect_vidrush():
    try:
        from mcp import Client
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="El SDK MCP no está instalado en esta instalación de OpenUltron.",
        ) from exc
    try:
        async with Client(SERVER_URL, auth=_oauth()) as client:
            result = await client.list_tools()
            tools = [_tool_payload(tool) for tool in result.tools]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"No se pudo completar la conexión OAuth con VidRush: {exc}",
        ) from exc
    _write_state({"connected": True, "tools": tools})
    return {"connected": True, "server_url": SERVER_URL, "tools": tools}


@router.post("/disconnect")
async def disconnect_vidrush():
    auth = _oauth()
    try:
        await auth.for_server(SERVER_URL).delete_tokens()
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"No se pudo revocar la sesión de VidRush: {exc}",
        ) from exc
    _write_state({"connected": False, "tools": []})
    return {"connected": False, "disconnected": True}


@router.post("/call")
async def call_vidrush_tool(body: ToolCallRequest):
    state = _read_state()
    if not state["connected"]:
        raise HTTPException(
            status_code=409,
            detail="Conecta primero tu cuenta de VidRush.",
        )
    tool = next(
        (
            item for item in state["tools"]
            if item.get("name") == body.tool_name
        ),
        None,
    )
    if tool is None:
        raise HTTPException(
            status_code=404,
            detail="La herramienta no pertenece al catálogo actual de VidRush.",
        )
    _require_approval(body.tool_name, body.approved)
    try:
        from mcp import Client
        async with Client(SERVER_URL, auth=_oauth()) as client:
            result = await client.call_tool(body.tool_name, body.arguments)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"VidRush no pudo completar la herramienta solicitada: {exc}",
        ) from exc
    return result.model_dump(mode="json", by_alias=True, exclude_none=True)
