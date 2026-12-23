"""VidRush remote MCP connector for Ultron Studio.

Uses VidRush's official Streamable HTTP MCP endpoint and OAuth authorization
code flow. OAuth tokens and client registration are encrypted at rest.
"""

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
import webbrowser
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import AnyUrl, BaseModel, Field

router = APIRouter(prefix="/v1/studio/vidrush", tags=["vidrush"])
SERVER_URL = "https://mcp.vidrush.ai/mcp"


def _root() -> Path:
    path = Path.home() / ".openjarvis" / "vidrush"
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _encryption_key() -> str:
    """Load a stable local key without ever putting it in the repository."""
    configured = os.environ.get("OPENJARVIS_VIDRUSH_STORE_KEY", "").strip()
    if configured:
        return configured
    key_path = _root() / "oauth-store.key"
    try:
        key = key_path.read_text(encoding="utf-8").strip()
        if not key:
            raise RuntimeError("La clave local de VidRush está vacía.")
        return key
    except FileNotFoundError:
        key = secrets.token_hex(32)
        try:
            descriptor = os.open(
                key_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
        except FileExistsError:
            key = key_path.read_text(encoding="utf-8").strip()
            if not key:
                raise RuntimeError("La clave local de VidRush está vacía.")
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
            detail="El almacenamiento cifrado de VidRush necesita cryptography.",
        ) from exc
    key = base64.urlsafe_b64encode(
        hashlib.sha256(_encryption_key().encode("utf-8")).digest()
    )
    return Fernet(key)


def _encrypt_payload(value: str) -> bytes:
    return _cipher().encrypt(value.encode("utf-8"))


def _decrypt_payload(value: bytes) -> str:
    try:
        return _cipher().decrypt(value).decode("utf-8")
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="No se pudieron descifrar las credenciales locales de VidRush.",
        ) from exc


class _VidrushTokenStore:
    """Minimal encrypted TokenStorage implementation for MCP OAuthClientProvider."""

    def __init__(self) -> None:
        self.directory = _root() / "oauth"
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.directory, 0o700)
        except OSError:
            pass

    def _read(self, filename: str, model: Any):
        path = self.directory / filename
        if not path.is_file():
            return None
        try:
            return model.model_validate_json(_decrypt_payload(path.read_bytes()))
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail="El almacén OAuth de VidRush está dañado o no es válido.",
            ) from exc

    def _write(self, filename: str, value: Any) -> None:
        path = self.directory / filename
        encrypted = _encrypt_payload(value.model_dump_json())
        descriptor, temporary = tempfile.mkstemp(
            prefix="vidrush-oauth-",
            suffix=".tmp",
            dir=str(self.directory),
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


class _OAuthCallbackServer:
    def __init__(self, service_name: str = "VidRush") -> None:
        self.service_name = service_name
        self.data: dict[str, str] = {}
        self.event = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                params = parse_qs(urlparse(self.path).query)
                if params.get("error"):
                    owner.data["error"] = params["error"][0]
                    owner.data["error_description"] = params.get(
                        "error_description", [""]
                    )[0]
                elif params.get("code") and params.get("state"):
                    owner.data["code"] = params["code"][0]
                    owner.data["state"] = params["state"][0]
                    if params.get("iss"):
                        owner.data["iss"] = params["iss"][0]
                valid_response = bool(owner.data.get("code") or owner.data.get("error"))
                if valid_response:
                    owner.event.set()
                self.send_response(200 if owner.data.get("code") else 400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                title = owner.service_name.encode("ascii", errors="replace")
                self.wfile.write(
                    b"<!doctype html><title>"
                    + title
                    + b"</title><p>Autorizacion recibida. "
                    b"Puedes volver a Ultron Studio.</p>"
                )

            def log_message(self, format, *args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.redirect_uri = f"http://127.0.0.1:{self.server.server_port}/callback"
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            name="vidrush-oauth-callback",
            daemon=True,
        )
        self.thread.start()

    async def redirect(self, url: str) -> None:
        if not webbrowser.open(url):
            raise RuntimeError(
                f"No se pudo abrir el navegador para autorizar {self.service_name}."
            )

    async def wait(self):
        from mcp.client.auth import AuthorizationCodeResult

        received = await asyncio.to_thread(self.event.wait, 300)
        if not received:
            raise TimeoutError("Tiempo de espera agotado al autorizar VidRush.")
        if self.data.get("error"):
            raise RuntimeError(self.data.get("error_description") or self.data["error"])
        return AuthorizationCodeResult(
            code=self.data["code"],
            state=self.data["state"],
            iss=self.data.get("iss"),
        )

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=1)


class _RemoteOAuthCallback:
    """OAuth callback delivered to the public HTTPS server, not its host browser."""

    def __init__(
        self,
        public_url: str,
        callback_path: str = "/v1/studio/vidrush/oauth/callback",
    ) -> None:
        self.id = secrets.token_urlsafe(24)
        self.data: dict[str, str] = {}
        self.auth_url: str | None = None
        self.state: str | None = None
        self.error: str | None = None
        self.url_event = asyncio.Event()
        self.code_event = asyncio.Event()
        self.done_event = asyncio.Event()
        self.task: asyncio.Task | None = None
        if (
            not callback_path.startswith("/")
            or "?" in callback_path
            or "#" in callback_path
        ):
            raise ValueError("Invalid OAuth callback path.")
        self.redirect_uri = public_url.rstrip("/") + callback_path

    async def redirect(self, url: str) -> None:
        state = parse_qs(urlparse(url).query).get("state", [None])[0]
        if not state:
            raise RuntimeError("VidRush no incluyó el estado OAuth esperado.")
        self.auth_url = url
        self.state = state
        _pending_oauth_by_state[state] = self
        self.url_event.set()

    def receive(
        self,
        *,
        code: str | None = None,
        state: str | None = None,
        iss: str | None = None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> bool:
        if state != self.state or not state:
            return False
        if error:
            self.error = (error_description or error)[:300]
            self.data["error"] = error
            self.data["state"] = state
        elif code:
            self.data.update({"code": code, "state": state})
            if iss:
                self.data["iss"] = iss
        else:
            return False
        self.code_event.set()
        return True

    async def wait(self):
        from mcp.client.auth import AuthorizationCodeResult

        try:
            received = await asyncio.wait_for(self.code_event.wait(), 300)
        except TimeoutError as exc:
            raise TimeoutError(
                "Tiempo de espera agotado al autorizar VidRush."
            ) from exc
        if not received:
            raise TimeoutError("Tiempo de espera agotado al autorizar VidRush.")
        if self.error:
            raise RuntimeError("El usuario canceló la autorización de VidRush.")
        return AuthorizationCodeResult(
            code=self.data["code"],
            state=self.data["state"],
            iss=self.data.get("iss"),
        )


_pending_oauth: dict[str, _RemoteOAuthCallback] = {}
_pending_oauth_by_state: dict[str, _RemoteOAuthCallback] = {}


def _public_base_url() -> str | None:
    raw = os.environ.get("OPENJARVIS_PUBLIC_URL", "").strip().rstrip("/")
    if not raw:
        return None
    parsed = urlparse(raw)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise HTTPException(
            status_code=500,
            detail=(
                "OPENJARVIS_PUBLIC_URL debe ser una URL HTTPS pública "
                "sin credenciales ni query."
            ),
        )
    return raw


def _oauth(callback):
    from mcp.client.auth import OAuthClientProvider
    from mcp.shared.auth import OAuthClientMetadata

    return OAuthClientProvider(
        server_url=SERVER_URL,
        client_metadata=OAuthClientMetadata(
            client_name="OpenUltron Studio",
            redirect_uris=[AnyUrl(callback.redirect_uri)],
        ),
        storage=_VidrushTokenStore(),
        redirect_handler=callback.redirect,
        callback_handler=callback.wait,
    )


@asynccontextmanager
async def _client(callback=None):
    try:
        import httpx2
        from mcp.client.streamable_http import streamable_http_client

        from mcp import Client
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="El SDK MCP no está instalado en esta instalación de OpenUltron.",
        ) from exc
    owns_callback = callback is None
    callback = callback or _OAuthCallbackServer()
    try:
        auth = _oauth(callback)
        async with httpx2.AsyncClient(
            auth=auth,
            timeout=httpx2.Timeout(30.0, read=300.0),
        ) as http_client:
            async with streamable_http_client(
                SERVER_URL,
                http_client=http_client,
            ) as transport:
                async with Client(transport) as client:
                    yield client
    finally:
        if owns_callback:
            callback.close()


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


def _agent_tool_alias(tool_name: str) -> str:
    """Return a stable OpenAI-compatible name for a remote MCP tool."""
    clean = re.sub(r"[^a-zA-Z0-9_]", "_", tool_name).strip("_") or "tool"
    digest = hashlib.sha256(tool_name.encode("utf-8")).hexdigest()[:8]
    return f"vidrush__{clean[:46]}_{digest}"


def agent_tool_specs() -> list[dict[str, Any]]:
    """Expose connected VidRush tools to Ultron's natural-language tool planner."""
    state = _read_state()
    if not state["connected"]:
        return []
    specs = []
    for item in state["tools"]:
        remote_name = str(item.get("name", "")).strip()
        if not remote_name:
            continue
        schema = item.get("inputSchema")
        if not isinstance(schema, dict) or schema.get("type") != "object":
            schema = {"type": "object", "properties": {}}
        description = str(item.get("description") or "Remote VidRush MCP action")
        approval = _requires_approval(remote_name)
        specs.append(
            {
                "type": "function",
                "function": {
                    "name": _agent_tool_alias(remote_name),
                    "description": (
                        f"VidRush MCP tool: {description} "
                        + (
                            "Requires explicit user confirmation before execution."
                            if approval
                            else "Read-only operation."
                        )
                    )[:1000],
                    "parameters": schema,
                },
            }
        )
    return specs


def resolve_agent_tool(alias: str) -> dict[str, Any] | None:
    """Resolve a model-visible alias only against the currently connected catalog."""
    state = _read_state()
    if not state["connected"]:
        return None
    for item in state["tools"]:
        remote_name = str(item.get("name", "")).strip()
        if remote_name and _agent_tool_alias(remote_name) == alias:
            return item
    return None


async def _invoke_tool_async(
    tool_name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    async with _client() as client:
        result = await client.call_tool(tool_name, arguments)
    return result.model_dump(mode="json", by_alias=True, exclude_none=True)


def call_agent_tool(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    approved: bool = False,
) -> dict[str, Any]:
    """Invoke one catalogued VidRush tool from Ultron's synchronous agent loop."""
    state = _read_state()
    if not state["connected"]:
        raise HTTPException(status_code=409, detail="VidRush no está conectado.")
    item = next(
        (entry for entry in state["tools"] if entry.get("name") == tool_name),
        None,
    )
    if item is None:
        raise HTTPException(
            status_code=404,
            detail="La herramienta VidRush ya no está disponible.",
        )
    _require_approval(tool_name, approved)

    result: list[dict[str, Any]] = []
    failure: list[BaseException] = []

    def run() -> None:
        try:
            result.append(asyncio.run(_invoke_tool_async(tool_name, arguments)))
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
        raise TimeoutError("VidRush no respondió dentro del límite de 330 segundos.")
    if failure:
        exc = failure[0]
        if isinstance(exc, HTTPException):
            raise exc
        raise HTTPException(
            status_code=502,
            detail=f"VidRush no pudo completar la herramienta ({type(exc).__name__}).",
        ) from exc
    return result[0]


def _requires_approval(tool_name: str) -> bool:
    """Treat only clearly read-only MCP tools as safe without confirmation."""
    name = tool_name.lower().replace("-", "_")
    read_only_prefixes = (
        "get_",
        "list_",
        "read_",
        "check_",
        "status_",
        "fetch_",
    )
    return not name.startswith(read_only_prefixes)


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


async def _finish_remote_connect(pending: _RemoteOAuthCallback) -> None:
    try:
        async with _client(callback=pending) as client:
            result = await client.list_tools()
            tools = [_tool_payload(tool) for tool in result.tools]
        _write_state({"connected": True, "tools": tools})
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        pending.error = (
            "No se pudo completar la autorización de VidRush "
            f"({type(exc).__name__}). Revisa OAuth y la URL pública."
        )
    finally:
        if pending.state:
            _pending_oauth_by_state.pop(pending.state, None)
        pending.done_event.set()


@router.post("/connect")
async def connect_vidrush():
    public_url = _public_base_url()
    if public_url:
        pending = _RemoteOAuthCallback(public_url)
        _pending_oauth[pending.id] = pending
        pending.task = asyncio.create_task(_finish_remote_connect(pending))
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
            if pending.error:
                _pending_oauth.pop(pending.id, None)
                raise HTTPException(status_code=502, detail=pending.error)
            state = _read_state()
            _pending_oauth.pop(pending.id, None)
            if pending.state:
                _pending_oauth_by_state.pop(pending.state, None)
            return {
                "connected": True,
                "server_url": SERVER_URL,
                "tools": state["tools"],
            }
        if pending.auth_url:
            return {
                "connected": False,
                "pending": True,
                "pending_id": pending.id,
                "authorization_url": pending.auth_url,
                "server_url": SERVER_URL,
            }
        if pending.task and not pending.task.done():
            pending.task.cancel()
        _pending_oauth.pop(pending.id, None)
        raise HTTPException(
            status_code=502,
            detail="VidRush no devolvió una URL de autorización en el tiempo esperado.",
        )

    try:
        async with _client() as client:
            result = await client.list_tools()
            tools = [_tool_payload(tool) for tool in result.tools]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                "No se pudo completar la conexión OAuth con VidRush "
                f"({type(exc).__name__}). Comprueba la autorización y la conexión."
            ),
        ) from exc
    _write_state({"connected": True, "tools": tools})
    return {"connected": True, "server_url": SERVER_URL, "tools": tools}


@router.get("/connect/status/{pending_id}")
async def vidrush_connect_status(pending_id: str):
    pending = _pending_oauth.get(pending_id)
    if pending is None:
        raise HTTPException(
            status_code=404, detail="La autorización de VidRush ya no está activa."
        )
    if not pending.done_event.is_set():
        return {"pending": True, "connected": False, "tools": []}
    _pending_oauth.pop(pending_id, None)
    if pending.error:
        return {
            "pending": False,
            "connected": False,
            "error": pending.error,
            "tools": [],
        }
    state = _read_state()
    return {
        "pending": False,
        "connected": state["connected"],
        "server_url": SERVER_URL,
        "tools": state["tools"],
    }


@router.get("/oauth/callback", response_class=HTMLResponse)
async def vidrush_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    iss: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
):
    pending = _pending_oauth_by_state.get(state or "")
    if pending is None or pending.id not in _pending_oauth:
        return HTMLResponse(
            "<!doctype html><title>VidRush</title>"
            "<p>Esta autorización ya no está activa. Vuelve a Ultron Studio.</p>",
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
            "<p>La respuesta OAuth no es válida. Vuelve a Ultron Studio.</p>",
            status_code=400,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    return HTMLResponse(
        "<!doctype html><title>VidRush</title>"
        "<p>Autorización recibida. Puedes volver a Ultron Studio.</p>",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.post("/disconnect")
async def disconnect_vidrush():
    for pending in list(_pending_oauth.values()):
        if pending.task and not pending.task.done():
            pending.task.cancel()
    for pending in list(_pending_oauth.values()):
        if pending.state:
            _pending_oauth_by_state.pop(pending.state, None)
    _pending_oauth.clear()
    _VidrushTokenStore().clear()
    _write_state({"connected": False, "tools": []})
    return {
        "connected": False,
        "disconnected": True,
        "note": (
            "Se eliminaron las credenciales locales. Para revocar cualquier "
            "sesión remota, hazlo también desde la configuración de VidRush."
        ),
    }


@router.post("/call")
async def call_vidrush_tool(body: ToolCallRequest):
    state = _read_state()
    if not state["connected"]:
        raise HTTPException(
            status_code=409,
            detail="Conecta primero tu cuenta de VidRush.",
        )
    tool = next(
        (item for item in state["tools"] if item.get("name") == body.tool_name),
        None,
    )
    if tool is None:
        raise HTTPException(
            status_code=404,
            detail="La herramienta no pertenece al catálogo actual de VidRush.",
        )
    _require_approval(body.tool_name, body.approved)
    try:
        async with _client() as client:
            result = await client.call_tool(body.tool_name, body.arguments)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                "VidRush no pudo completar la herramienta solicitada "
                f"({type(exc).__name__}). Revisa los argumentos y "
                "el estado del proyecto."
            ),
        ) from exc
    return result.model_dump(mode="json", by_alias=True, exclude_none=True)
