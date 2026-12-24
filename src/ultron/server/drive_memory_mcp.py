"""OAuth client for the user's Supabase-hosted Google Drive memory MCP."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import AnyUrl, BaseModel, Field

from ultron.server import vidrush_mcp

DEFAULT_SERVER_URL = (
    "https://faqfipofrexhbyhycjfq.supabase.co/functions/v1/ultron-memory-mcp"
)
router = APIRouter(prefix="/v1/studio/drive-memory", tags=["drive-memory"])
_pending_drive_oauth: dict[str, vidrush_mcp._RemoteOAuthCallback] = {}


def _server_url() -> str:
    value = os.environ.get(
        "OPENJARVIS_DRIVE_MEMORY_MCP_URL", DEFAULT_SERVER_URL
    ).strip()
    parsed = urlparse(value)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.password
    ):
        raise HTTPException(
            status_code=503,
            detail="Drive Memory MCP must use a valid HTTPS Supabase function URL.",
        )
    return value.rstrip("/")


def _root() -> Path:
    path = Path.home() / ".openjarvis" / "drive-memory"
    path.mkdir(parents=True, exist_ok=True)
    try:
        # 0700 is owner-only and protects OAuth secrets.
        os.chmod(
            path, 0o700
        )  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
    except OSError:
        pass
    return path


def _encryption_key() -> str:
    configured = os.environ.get("OPENJARVIS_DRIVE_MEMORY_STORE_KEY", "").strip()
    if configured:
        return configured
    key_path = _root() / "oauth-store.key"
    try:
        key = key_path.read_text(encoding="utf-8").strip()
        if not key:
            raise RuntimeError("The Drive Memory OAuth key file is empty.")
        return key
    except FileNotFoundError:
        key = secrets.token_hex(32)
        try:
            descriptor = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            key = key_path.read_text(encoding="utf-8").strip()
            if not key:
                raise RuntimeError("The Drive Memory OAuth key file is empty.")
            return key
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(key)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        return key


def _cipher():
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="Encrypted Drive Memory OAuth storage needs cryptography.",
        ) from exc
    key = base64.urlsafe_b64encode(
        hashlib.sha256(_encryption_key().encode("utf-8")).digest()
    )
    return Fernet(key)


class _DriveMemoryTokenStore:
    def __init__(self) -> None:
        self.directory = _root() / "oauth"
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            # 0700 is owner-only and protects OAuth secrets.
            os.chmod(
                self.directory, 0o700
            )  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
        except OSError:
            pass

    def _read(self, filename: str, model: Any):
        path = self.directory / filename
        if not path.is_file():
            return None
        try:
            return model.model_validate_json(
                _cipher().decrypt(path.read_bytes()).decode("utf-8")
            )
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail="The Drive Memory OAuth store is damaged or invalid.",
            ) from exc

    def _write(self, filename: str, value: Any) -> None:
        path = self.directory / filename
        encrypted = _cipher().encrypt(value.model_dump_json().encode("utf-8"))
        descriptor, temporary = tempfile.mkstemp(
            prefix="drive-memory-oauth-", suffix=".tmp", dir=str(self.directory)
        )
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(encrypted)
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

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken

        return self._read("tokens.enc", OAuthToken)

    async def set_tokens(self, tokens) -> None:
        self._write("tokens.enc", tokens)

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull

        return self._read("client.enc", OAuthClientInformationFull)

    async def set_client_info(self, client_info) -> None:
        self._write("client.enc", client_info)

    def clear(self) -> None:
        for filename in ("tokens.enc", "client.enc"):
            (self.directory / filename).unlink(missing_ok=True)


def _read_state() -> dict[str, Any]:
    path = _root() / "connection.json"
    if not path.is_file():
        return {"connected": False, "server_url": _server_url(), "tools": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("tools"), list):
            raise ValueError("invalid state")
        return {
            "connected": data.get("connected") is True,
            "server_url": str(data.get("server_url") or _server_url()),
            "tools": data["tools"],
        }
    except Exception:
        return {"connected": False, "server_url": _server_url(), "tools": []}


def _write_state(value: dict[str, Any]) -> None:
    path = _root() / "connection.json"
    descriptor, temporary = tempfile.mkstemp(
        prefix="drive-memory-state-", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False)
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


def _field(value: Any, name: str, default=None):
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _tool_payload(tool: Any) -> dict[str, Any]:
    name = str(_field(tool, "name", "") or "").strip()
    if not name or len(name) > 120:
        raise ValueError("Supabase Drive MCP returned an invalid tool name.")
    schema = _field(tool, "inputSchema", None)
    if not isinstance(schema, dict) or schema.get("type") != "object":
        schema = {"type": "object", "properties": {}}
    annotations = _field(tool, "annotations", None)
    read_only = bool(_field(annotations, "readOnlyHint", False))
    return {
        "name": name,
        "description": str(_field(tool, "description", "") or "")[:1200],
        "inputSchema": schema,
        "read_only": read_only,
        "requires_approval": name == "drive_memory_archive"
        or bool(_field(annotations, "destructiveHint", False)),
    }


def _alias(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_]", "_", name).strip("_")[:42] or "tool"
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
    return f"drive_memory__{clean}_{digest}"


@asynccontextmanager
async def _client(server_url: str, callback=None):
    try:
        import httpx2
        from mcp.client.auth import OAuthClientProvider
        from mcp.client.streamable_http import streamable_http_client
        from mcp.shared.auth import OAuthClientMetadata

        from mcp import Client
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="The MCP SDK is not installed in this OpenUltron deployment.",
        ) from exc
    owns_callback = callback is None
    callback = callback or vidrush_mcp._OAuthCallbackServer("Drive Memory")
    try:
        auth = OAuthClientProvider(
            server_url=server_url,
            client_metadata=OAuthClientMetadata(
                client_name="OpenUltron Drive Memory",
                redirect_uris=[AnyUrl(callback.redirect_uri)],
            ),
            storage=_DriveMemoryTokenStore(),
            redirect_handler=callback.redirect,
            callback_handler=callback.wait,
        )
        async with httpx2.AsyncClient(
            auth=auth,
            timeout=httpx2.Timeout(30.0, read=300.0),
        ) as http_client:
            async with streamable_http_client(
                server_url,
                http_client=http_client,
            ) as transport:
                async with Client(transport) as client:
                    yield client
    finally:
        if owns_callback:
            callback.close()


def _tool_map() -> dict[str, dict[str, Any]]:
    return {
        item["name"]: item
        for item in _read_state()["tools"]
        if isinstance(item, dict) and item.get("name")
    }


async def _finish_remote_connect(pending, server_url: str) -> None:
    try:
        async with _client(server_url, callback=pending) as client:
            result = await client.list_tools()
            tools = [_tool_payload(tool) for tool in result.tools]
        _write_state({"connected": True, "server_url": server_url, "tools": tools})
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        pending.error = (
            "Could not complete the Supabase Drive Memory OAuth connection "
            f"({type(exc).__name__}). Check OAuth 2.1, dynamic registration, "
            "the deployed consent page and the superadmin session."
        )
    finally:
        if pending.state:
            vidrush_mcp._pending_oauth_by_state.pop(pending.state, None)
        pending.done_event.set()


@router.get("/status")
async def drive_memory_status():
    state = _read_state()
    return {
        "connected": state["connected"],
        "server_url": state["server_url"],
        "tool_count": len(state["tools"]),
        "tools": state["tools"],
    }


@router.post("/connect")
async def connect_drive_memory():
    server_url = _server_url()
    _write_state({"connected": False, "server_url": server_url, "tools": []})
    public_url = vidrush_mcp._public_base_url()
    if public_url:
        pending = vidrush_mcp._RemoteOAuthCallback(
            public_url,
            callback_path="/v1/studio/drive-memory/oauth/callback",
        )
        _pending_drive_oauth[pending.id] = pending
        pending.task = asyncio.create_task(_finish_remote_connect(pending, server_url))
        url_wait = asyncio.create_task(pending.url_event.wait())
        done_wait = asyncio.create_task(pending.done_event.wait())
        try:
            await asyncio.wait(
                {url_wait, done_wait},
                timeout=20,
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            for waiter in (url_wait, done_wait):
                if not waiter.done():
                    waiter.cancel()
        if pending.done_event.is_set():
            _pending_drive_oauth.pop(pending.id, None)
            if pending.error:
                raise HTTPException(status_code=502, detail=pending.error)
            return _read_state()
        if pending.auth_url:
            return {
                "connected": False,
                "pending": True,
                "pending_id": pending.id,
                "authorization_url": pending.auth_url,
                "server_url": server_url,
            }
        if pending.task and not pending.task.done():
            pending.task.cancel()
        _pending_drive_oauth.pop(pending.id, None)
        raise HTTPException(
            status_code=502,
            detail="Supabase did not return an OAuth authorization URL in time.",
        )

    try:
        async with _client(server_url) as client:
            result = await client.list_tools()
            tools = [_tool_payload(tool) for tool in result.tools]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not connect to Drive Memory MCP ({type(exc).__name__}).",
        ) from exc
    state = {"connected": True, "server_url": server_url, "tools": tools}
    _write_state(state)
    return state


@router.get("/connect/status/{pending_id}")
async def drive_memory_connect_status(pending_id: str):
    pending = _pending_drive_oauth.get(pending_id)
    if pending is None:
        raise HTTPException(
            status_code=404,
            detail="The Drive Memory OAuth request is no longer active.",
        )
    if not pending.done_event.is_set():
        return {"pending": True, "connected": False, "tools": []}
    _pending_drive_oauth.pop(pending_id, None)
    if pending.error:
        return {
            "pending": False,
            "connected": False,
            "error": pending.error,
            "tools": [],
        }
    return {"pending": False, **_read_state()}


@router.get("/oauth/callback", response_class=HTMLResponse)
async def drive_memory_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    iss: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
):
    pending = vidrush_mcp._pending_oauth_by_state.get(state or "")
    if pending is None or pending.id not in _pending_drive_oauth:
        return HTMLResponse(
            "<!doctype html><title>Drive Memory</title>"
            "<p>This authorization is no longer active. "
            "Return to OpenUltron Studio.</p>",
            status_code=404,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    if not pending.receive(
        code=code,
        state=state,
        iss=iss,
        error=error,
        error_description=error_description,
    ):
        return HTMLResponse(
            "<!doctype html><title>Drive Memory</title>"
            "<p>The OAuth response is invalid. Return to OpenUltron Studio.</p>",
            status_code=400,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    return HTMLResponse(
        "<!doctype html><title>Drive Memory</title>"
        "<p>Authorization received. You can return to OpenUltron Studio.</p>",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.post("/disconnect")
async def disconnect_drive_memory():
    for pending in list(_pending_drive_oauth.values()):
        if pending.task and not pending.task.done():
            pending.task.cancel()
        if pending.state:
            vidrush_mcp._pending_oauth_by_state.pop(pending.state, None)
    _pending_drive_oauth.clear()
    _DriveMemoryTokenStore().clear()
    state = _read_state()
    _write_state({"connected": False, "server_url": state["server_url"], "tools": []})
    return {"connected": False, "disconnected": True}


class ToolCallRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)
    approved: bool = False


@router.post("/call")
async def call_drive_memory_tool(body: ToolCallRequest):
    state = _read_state()
    if not state["connected"]:
        raise HTTPException(status_code=409, detail="Connect Drive Memory MCP first.")
    tool = _tool_map().get(body.tool_name)
    if tool is None:
        raise HTTPException(
            status_code=404, detail="The tool is not in the live Drive Memory catalog."
        )
    if tool.get("requires_approval") and not body.approved:
        raise HTTPException(
            status_code=409, detail="Archiving memory requires explicit approval."
        )
    try:
        async with _client(state["server_url"]) as client:
            result = await client.call_tool(body.tool_name, body.arguments)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Drive Memory MCP operation failed ({type(exc).__name__}).",
        ) from exc
    return {
        "isError": bool(_field(result, "isError", False)),
        "structuredContent": _field(result, "structuredContent", None),
        "content": [
            {
                "type": "text",
                "text": str(_field(item, "text", ""))[:20000],
            }
            for item in (_field(result, "content", []) or [])
            if _field(item, "type", "") == "text"
        ],
    }


def agent_tool_specs() -> list[dict[str, Any]]:
    state = _read_state()
    if not state["connected"]:
        return []
    specs = []
    for item in state["tools"]:
        name = str(item.get("name", ""))
        schema = item.get("inputSchema")
        if not name or not isinstance(schema, dict):
            continue
        description = str(item.get("description", ""))[:1200]
        specs.append(
            {
                "type": "function",
                "function": {
                    "name": _alias(name),
                    "description": (
                        "Supabase Google Drive memory pool. "
                        + description
                        + " Use only the user's existing connected Drive pool. "
                        "Never store credentials or raw private conversations."
                    ),
                    "parameters": schema,
                },
            }
        )
    return specs


def resolve_agent_tool(name: str) -> dict[str, Any] | None:
    for item in _read_state()["tools"]:
        if _alias(str(item.get("name", ""))) == name:
            return item
    return None


def call_agent_tool(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    approved: bool = False,
) -> dict[str, Any]:
    state = _read_state()
    if not state["connected"]:
        raise RuntimeError("Drive Memory MCP is not connected.")
    item = _tool_map().get(tool_name)
    if item is None:
        raise RuntimeError("Drive Memory tool is no longer in the live catalog.")
    if item.get("requires_approval") and not approved:
        raise PermissionError("Archiving memory requires explicit user approval.")

    result: list[dict[str, Any]] = []
    failure: list[BaseException] = []

    def run() -> None:
        try:

            async def invoke():
                async with _client(state["server_url"]) as client:
                    remote_result = await client.call_tool(tool_name, arguments)
                    return {
                        "isError": bool(_field(remote_result, "isError", False)),
                        "structuredContent": _field(
                            remote_result, "structuredContent", None
                        ),
                        "content": [
                            {
                                "type": "text",
                                "text": str(_field(block, "text", ""))[:20000],
                            }
                            for block in (_field(remote_result, "content", []) or [])
                            if _field(block, "type", "") == "text"
                        ],
                    }

            result.append(asyncio.run(invoke()))
        except BaseException as exc:
            failure.append(exc)

    worker = threading.Thread(
        target=run,
        name="ultron-drive-memory-tool",
        daemon=True,
    )
    worker.start()
    worker.join(timeout=330)
    if worker.is_alive():
        raise TimeoutError("Drive Memory MCP did not respond within 330 seconds.")
    if failure:
        exc = failure[0]
        if isinstance(exc, HTTPException):
            raise exc
        raise RuntimeError(
            f"Drive Memory MCP tool failed ({type(exc).__name__})."
        ) from exc
    return result[0]
