"""OAuth client for the user's VidRush-hosted VidRush video workspace MCP."""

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

from ultron.server import remote_oauth

DEFAULT_SERVER_URL = (
    "https://mcp.vidrush.ai/mcp"
)
router = APIRouter(prefix="/v1/studio/vidrush", tags=["vidrush"])
_pending_vidrush_oauth: dict[str, remote_oauth.RemoteOAuthCallback] = {}


def _server_url() -> str:
    value = os.environ.get(
        "OPENJARVIS_VIDRUSH_MCP_URL", DEFAULT_SERVER_URL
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
            detail="VidRush MCP must use a valid HTTPS VidRush MCP URL.",
        )
    return value.rstrip("/")


def _root() -> Path:
    path = Path.home() / ".openjarvis" / "vidrush"
    path.mkdir(parents=True, exist_ok=True)
    try:
        # 0700 is owner-only and protects OAuth secrets.
        os.chmod(path, 0o700)  # nosemgrep
    except OSError:
        pass
    return path


def _encryption_key() -> str:
    configured = os.environ.get("OPENJARVIS_VIDRUSH_STORE_KEY", "").strip()
    if configured:
        return configured
    key_path = _root() / "oauth-store.key"
    try:
        key = key_path.read_text(encoding="utf-8").strip()
        if not key:
            raise RuntimeError("The VidRush OAuth key file is empty.")
        return key
    except FileNotFoundError:
        key = secrets.token_hex(32)
        try:
            descriptor = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            key = key_path.read_text(encoding="utf-8").strip()
            if not key:
                raise RuntimeError("The VidRush OAuth key file is empty.")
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
            detail="Encrypted VidRush OAuth storage needs cryptography.",
        ) from exc
    key = base64.urlsafe_b64encode(
        hashlib.sha256(_encryption_key().encode("utf-8")).digest()
    )
    return Fernet(key)


class _VidRushTokenStore:
    def __init__(self) -> None:
        self.directory = _root() / "oauth"
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            # 0700 is owner-only and protects OAuth secrets.
            os.chmod(self.directory, 0o700)  # nosemgrep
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
                detail="The VidRush OAuth store is damaged or invalid.",
            ) from exc

    def _write(self, filename: str, value: Any) -> None:
        path = self.directory / filename
        encrypted = _cipher().encrypt(value.model_dump_json().encode("utf-8"))
        descriptor, temporary = tempfile.mkstemp(
            prefix="vidrush-oauth-", suffix=".tmp", dir=str(self.directory)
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
        prefix="vidrush-state-", suffix=".tmp", dir=str(path.parent)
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
        raise ValueError("VidRush MCP returned an invalid tool name.")
    schema = _field(tool, "inputSchema", None)
    if not isinstance(schema, dict) or schema.get("type") != "object":
        schema = {"type": "object", "properties": {}}
    annotations = _field(tool, "annotations", None)
    read_only = bool(_field(annotations, "readOnlyHint", False))
    name_parts = set(re.split(r"[^a-z0-9]+", name.lower()))
    # VidRush drafts and price estimates are free preparation steps. They may
    # run so the agent can show the latest quote before asking to start work.
    # Production, rendering, publishing, deletion and unknown writes stay gated.
    preparation = bool(name_parts & {
        "draft", "quote", "estimate", "list", "get", "search", "status",
        "models", "brand", "workspaces", "credits", "voices", "read", "check",
    })
    # VidRush's official start-video tool has its own quote-first, two-step
    # approval flow. Let the first call return the draft and price; Brain holds
    # the returned quote and requires the user's yes before approving it.
    quote_gated_start = is_quote_gated_start_tool(name)
    consequential = bool(name_parts & {
        "start", "render", "publish", "delete", "remove", "cancel", "submit",
        "approve", "generate", "upload", "update", "edit", "set",
    })
    requires_approval = not read_only and not quote_gated_start and (consequential or not preparation)
    return {
        "name": name,
        "description": str(_field(tool, "description", "") or "")[:1200],
        "inputSchema": schema,
        "read_only": read_only,
        "requires_approval": requires_approval,
    }


def is_quote_gated_start_tool(name: str) -> bool:
    parts = set(re.split(r"[^a-z0-9]+", name.lower()))
    return "start" in parts and "video" in parts


def build_approved_start_args(
    tool: dict[str, Any], original_args: dict[str, Any], quote: dict[str, Any]
) -> dict[str, Any] | None:
    """Build the second-phase VidRush approval call from its live tool schema."""
    schema = tool.get("inputSchema") or {}
    properties = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(properties, dict):
        return None
    payload = quote.get("structuredContent")
    if not isinstance(payload, dict):
        payload = quote
    nested = payload.get("quote")
    if isinstance(nested, dict):
        payload = nested
    args = dict(original_args)
    quote_keys = (
        "quote_id", "quoteId", "draft_id", "draftId", "approval_token",
        "approvalToken", "draft_version", "draftVersion",
    )
    for key in quote_keys:
        if key in properties and payload.get(key) is not None:
            args[key] = payload[key]
    approval_fields = {"approve", "approved", "confirm", "confirmed", "accept", "accepted", "start_now"}
    approved = False
    for key, spec in properties.items():
        description = str((spec or {}).get("description", "")).lower()
        if key.lower() in approval_fields or any(word in description for word in ("approve", "confirm", "accept")):
            if (spec or {}).get("type") == "boolean":
                args[key] = True
                approved = True
            elif (spec or {}).get("type") == "string" and key in {"approval", "decision"}:
                args[key] = "approve"
                approved = True
    has_quote_reference = any(key in args for key in quote_keys)
    return args if approved or has_quote_reference else None


def is_quote_tool(name: str) -> bool:
    parts = set(re.split(r"[^a-z0-9]+", name.lower()))
    return bool(parts & {"quote", "estimate", "pricing", "price"})


def is_production_tool(name: str) -> bool:
    parts = set(re.split(r"[^a-z0-9]+", name.lower()))
    if parts & {"draft", "quote", "estimate", "pricing", "price"}:
        return False
    return bool(
        parts & {"start", "generate", "render", "publish", "submit", "create", "launch"}
    )


def quote_matches_args(quote: dict[str, Any], action_args: dict[str, Any]) -> bool:
    """Reject a production call that does not carry the quote's returned ID."""
    payload = quote.get("structuredContent")
    if not isinstance(payload, dict):
        payload = quote
    nested_quote = payload.get("quote")
    if isinstance(nested_quote, dict):
        payload = nested_quote
    quote_id = payload.get("quote_id") or payload.get("quoteId")
    if quote_id and action_args.get("quote_id", action_args.get("quoteId")) != quote_id:
        return False
    for key in ("draft_id", "draftId", "project_id", "projectId", "workspace_id", "workspaceId"):
        quoted = payload.get(key)
        supplied = action_args.get(key)
        if quoted is not None and supplied is not None and str(quoted) != str(supplied):
            return False
    return True


def has_price_quote(result: dict[str, Any]) -> bool:
    serialized = json.dumps(result, ensure_ascii=False, default=str).lower()
    return any(
        marker in serialized
        for marker in ("credit", "price", "cost", "amount", "estimated")
    )


def _alias(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_]", "_", name).strip("_")[:42] or "tool"
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
    return f"vidrush__{clean}_{digest}"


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
    callback = callback or remote_oauth.OAuthCallbackServer("VidRush")
    try:
        auth = OAuthClientProvider(
            server_url=server_url,
            client_metadata=OAuthClientMetadata(
                client_name="OpenUltron VidRush",
                redirect_uris=[AnyUrl(callback.redirect_uri)],
            ),
            storage=_VidRushTokenStore(),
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
            "Could not complete the VidRush OAuth connection "
            f"({type(exc).__name__}). Check OAuth 2.1, dynamic registration, "
            "the deployed consent page and the superadmin session."
        )
    finally:
        if pending.state:
            remote_oauth.pending_oauth_by_state.pop(pending.state, None)
        pending.done_event.set()


@router.get("/status")
async def vidrush_status():
    state = _read_state()
    return {
        "connected": state["connected"],
        "server_url": state["server_url"],
        "tool_count": len(state["tools"]),
        "tools": state["tools"],
    }


@router.post("/connect")
async def connect_vidrush():
    server_url = _server_url()
    _write_state({"connected": False, "server_url": server_url, "tools": []})
    public_url = remote_oauth.public_base_url()
    if public_url:
        pending = remote_oauth.RemoteOAuthCallback(
            public_url,
            callback_path="/v1/studio/vidrush/oauth/callback",
        )
        _pending_vidrush_oauth[pending.id] = pending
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
            _pending_vidrush_oauth.pop(pending.id, None)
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
        _pending_vidrush_oauth.pop(pending.id, None)
        raise HTTPException(
            status_code=502,
            detail="VidRush did not return an OAuth authorization URL in time.",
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
            detail=f"Could not connect to VidRush MCP ({type(exc).__name__}).",
        ) from exc
    state = {"connected": True, "server_url": server_url, "tools": tools}
    _write_state(state)
    return state


@router.get("/connect/status/{pending_id}")
async def vidrush_connect_status(pending_id: str):
    pending = _pending_vidrush_oauth.get(pending_id)
    if pending is None:
        raise HTTPException(
            status_code=404,
            detail="The VidRush OAuth request is no longer active.",
        )
    if not pending.done_event.is_set():
        return {"pending": True, "connected": False, "tools": []}
    _pending_vidrush_oauth.pop(pending_id, None)
    if pending.error:
        return {
            "pending": False,
            "connected": False,
            "error": pending.error,
            "tools": [],
        }
    return {"pending": False, **_read_state()}


@router.get("/oauth/callback", response_class=HTMLResponse)
async def vidrush_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    iss: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
):
    pending = remote_oauth.pending_oauth_by_state.get(state or "")
    if pending is None or pending.id not in _pending_vidrush_oauth:
        return HTMLResponse(
            "<!doctype html><title>VidRush</title>"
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
            "<!doctype html><title>VidRush</title>"
            "<p>The OAuth response is invalid. Return to OpenUltron Studio.</p>",
            status_code=400,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    return HTMLResponse(
        "<!doctype html><title>VidRush</title>"
        "<p>Authorization received. You can return to OpenUltron Studio.</p>",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.post("/disconnect")
async def disconnect_vidrush():
    for pending in list(_pending_vidrush_oauth.values()):
        if pending.task and not pending.task.done():
            pending.task.cancel()
        if pending.state:
            remote_oauth.pending_oauth_by_state.pop(pending.state, None)
    _pending_vidrush_oauth.clear()
    _VidRushTokenStore().clear()
    state = _read_state()
    _write_state({"connected": False, "server_url": state["server_url"], "tools": []})
    return {"connected": False, "disconnected": True}


class ToolCallRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)
    approved: bool = False


@router.post("/call")
async def call_vidrush_tool(body: ToolCallRequest):
    state = _read_state()
    if not state["connected"]:
        raise HTTPException(status_code=409, detail="Connect VidRush MCP first.")
    tool = _tool_map().get(body.tool_name)
    if tool is None:
        raise HTTPException(
            status_code=404, detail="The tool is not in the live VidRush catalog."
        )
    if tool.get("requires_approval") and not body.approved:
        raise HTTPException(
            status_code=409, detail="Starting or changing a VidRush job requires explicit approval."
        )
    try:
        async with _client(state["server_url"]) as client:
            result = await client.call_tool(body.tool_name, body.arguments)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"VidRush MCP operation failed ({type(exc).__name__}).",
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
                        "VidRush video workspace. "
                        + description
                        + " Use only the user's authenticated VidRush account and selected workspace. "
                        "Prepare and show the latest draft and credit quote first. Never start production, render, publish, delete or spend credits without explicit user confirmation of the exact action and quote. Never store credentials or raw private conversations."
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
        raise RuntimeError("VidRush MCP is not connected.")
    item = _tool_map().get(tool_name)
    if item is None:
        raise RuntimeError("VidRush tool is no longer in the live catalog.")
    if item.get("requires_approval") and not approved:
        raise PermissionError("Starting or changing a VidRush job requires explicit user approval.")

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
        name="ultron-vidrush-tool",
        daemon=True,
    )
    worker.start()
    worker.join(timeout=330)
    if worker.is_alive():
        raise TimeoutError("VidRush MCP did not respond within 330 seconds.")
    if failure:
        exc = failure[0]
        if isinstance(exc, HTTPException):
            raise exc
        raise RuntimeError(
            f"VidRush MCP tool failed ({type(exc).__name__})."
        ) from exc
    return result[0]

    parts = set(re.split(r"[^a-z0-9]+", name.lower()))
    return bool(parts & {"quote", "estimate", "pricing", "price"})


def is_production_tool(name: str) -> bool:
    parts = set(re.split(r"[^a-z0-9]+", name.lower()))
    if parts & {"draft", "quote", "estimate", "pricing", "price"}:
        return False
    return bool(
        parts & {"start", "generate", "render", "publish", "submit", "create", "launch"}
    )


def quote_matches_args(quote: dict[str, Any], action_args: dict[str, Any]) -> bool:
    """Reject a production call that does not carry the quote's returned ID."""
    payload = quote.get("structuredContent")
    if not isinstance(payload, dict):
        payload = quote
    nested_quote = payload.get("quote")
    if isinstance(nested_quote, dict):
        payload = nested_quote
    quote_id = payload.get("quote_id") or payload.get("quoteId")
    if quote_id and action_args.get("quote_id", action_args.get("quoteId")) != quote_id:
        return False
    for key in ("draft_id", "draftId", "project_id", "projectId", "workspace_id", "workspaceId"):
        quoted = payload.get(key)
        supplied = action_args.get(key)
        if quoted is not None and supplied is not None and str(quoted) != str(supplied):
            return False
    return True


def has_price_quote(result: dict[str, Any]) -> bool:
    serialized = json.dumps(result, ensure_ascii=False, default=str).lower()
    return any(
        marker in serialized
        for marker in ("credit", "price", "cost", "amount", "estimated")
    )


def _alias(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_]", "_", name).strip("_")[:42] or "tool"
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
    return f"vidrush__{clean}_{digest}"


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
    callback = callback or remote_oauth.OAuthCallbackServer("VidRush")
    try:
        auth = OAuthClientProvider(
            server_url=server_url,
            client_metadata=OAuthClientMetadata(
                client_name="OpenUltron VidRush",
                redirect_uris=[AnyUrl(callback.redirect_uri)],
            ),
            storage=_VidRushTokenStore(),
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
            "Could not complete the VidRush OAuth connection "
            f"({type(exc).__name__}). Check OAuth 2.1, dynamic registration, "
            "the deployed consent page and the superadmin session."
        )
    finally:
        if pending.state:
            remote_oauth.pending_oauth_by_state.pop(pending.state, None)
        pending.done_event.set()


@router.get("/status")
async def vidrush_status():
    state = _read_state()
    return {
        "connected": state["connected"],
        "server_url": state["server_url"],
        "tool_count": len(state["tools"]),
        "tools": state["tools"],
    }


@router.post("/connect")
async def connect_vidrush():
    server_url = _server_url()
    _write_state({"connected": False, "server_url": server_url, "tools": []})
    public_url = remote_oauth.public_base_url()
    if public_url:
        pending = remote_oauth.RemoteOAuthCallback(
            public_url,
            callback_path="/v1/studio/vidrush/oauth/callback",
        )
        _pending_vidrush_oauth[pending.id] = pending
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
            _pending_vidrush_oauth.pop(pending.id, None)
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
        _pending_vidrush_oauth.pop(pending.id, None)
        raise HTTPException(
            status_code=502,
            detail="VidRush did not return an OAuth authorization URL in time.",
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
            detail=f"Could not connect to VidRush MCP ({type(exc).__name__}).",
        ) from exc
    state = {"connected": True, "server_url": server_url, "tools": tools}
    _write_state(state)
    return state


@router.get("/connect/status/{pending_id}")
async def vidrush_connect_status(pending_id: str):
    pending = _pending_vidrush_oauth.get(pending_id)
    if pending is None:
        raise HTTPException(
            status_code=404,
            detail="The VidRush OAuth request is no longer active.",
        )
    if not pending.done_event.is_set():
        return {"pending": True, "connected": False, "tools": []}
    _pending_vidrush_oauth.pop(pending_id, None)
    if pending.error:
        return {
            "pending": False,
            "connected": False,
            "error": pending.error,
            "tools": [],
        }
    return {"pending": False, **_read_state()}


@router.get("/oauth/callback", response_class=HTMLResponse)
async def vidrush_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    iss: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
):
    pending = remote_oauth.pending_oauth_by_state.get(state or "")
    if pending is None or pending.id not in _pending_vidrush_oauth:
        return HTMLResponse(
            "<!doctype html><title>VidRush</title>"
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
            "<!doctype html><title>VidRush</title>"
            "<p>The OAuth response is invalid. Return to OpenUltron Studio.</p>",
            status_code=400,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    return HTMLResponse(
        "<!doctype html><title>VidRush</title>"
        "<p>Authorization received. You can return to OpenUltron Studio.</p>",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.post("/disconnect")
async def disconnect_vidrush():
    for pending in list(_pending_vidrush_oauth.values()):
        if pending.task and not pending.task.done():
            pending.task.cancel()
        if pending.state:
            remote_oauth.pending_oauth_by_state.pop(pending.state, None)
    _pending_vidrush_oauth.clear()
    _VidRushTokenStore().clear()
    state = _read_state()
    _write_state({"connected": False, "server_url": state["server_url"], "tools": []})
    return {"connected": False, "disconnected": True}


class ToolCallRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)
    approved: bool = False


@router.post("/call")
async def call_vidrush_tool(body: ToolCallRequest):
    state = _read_state()
    if not state["connected"]:
        raise HTTPException(status_code=409, detail="Connect VidRush MCP first.")
    tool = _tool_map().get(body.tool_name)
    if tool is None:
        raise HTTPException(
            status_code=404, detail="The tool is not in the live VidRush catalog."
        )
    if tool.get("requires_approval") and not body.approved:
        raise HTTPException(
            status_code=409, detail="Starting or changing a VidRush job requires explicit approval."
        )
    try:
        async with _client(state["server_url"]) as client:
            result = await client.call_tool(body.tool_name, body.arguments)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"VidRush MCP operation failed ({type(exc).__name__}).",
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
                        "VidRush video workspace. "
                        + description
                        + " Use only the user's authenticated VidRush account and selected workspace. "
                        "Prepare and show the latest draft and credit quote first. Never start production, render, publish, delete or spend credits without explicit user confirmation of the exact action and quote. Never store credentials or raw private conversations."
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
        raise RuntimeError("VidRush MCP is not connected.")
    item = _tool_map().get(tool_name)
    if item is None:
        raise RuntimeError("VidRush tool is no longer in the live catalog.")
    if item.get("requires_approval") and not approved:
        raise PermissionError("Starting or changing a VidRush job requires explicit user approval.")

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
        name="ultron-vidrush-tool",
        daemon=True,
    )
    worker.start()
    worker.join(timeout=330)
    if worker.is_alive():
        raise TimeoutError("VidRush MCP did not respond within 330 seconds.")
    if failure:
        exc = failure[0]
        if isinstance(exc, HTTPException):
            raise exc
        raise RuntimeError(
            f"VidRush MCP tool failed ({type(exc).__name__})."
        ) from exc
    return result[0]
