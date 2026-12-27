"""Shared OAuth callback helpers for remote MCP connectors."""

from __future__ import annotations

import asyncio
import os
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from fastapi import HTTPException


class OAuthCallbackServer:
    """Loopback OAuth callback for a locally hosted MCP client."""

    def __init__(self, service_name: str = "OpenUltron") -> None:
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
                    b"Puedes volver a OpenUltron.</p>"
                )

            def log_message(self, format, *args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.redirect_uri = f"http://127.0.0.1:{self.server.server_port}/callback"
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            name="openultron-oauth-callback",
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
            raise TimeoutError("Tiempo de espera agotado durante OAuth.")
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


class RemoteOAuthCallback:
    """State-bound OAuth callback delivered to the public HTTPS server."""

    def __init__(self, public_url: str, *, callback_path: str) -> None:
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
            raise RuntimeError("The OAuth provider did not include the expected state.")
        self.auth_url = url
        self.state = state
        pending_oauth_by_state[state] = self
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
            await asyncio.wait_for(self.code_event.wait(), 300)
        except TimeoutError as exc:
            raise TimeoutError("Tiempo de espera agotado durante OAuth.") from exc
        if self.error:
            raise RuntimeError("El usuario canceló la autorización OAuth.")
        return AuthorizationCodeResult(
            code=self.data["code"],
            state=self.data["state"],
            iss=self.data.get("iss"),
        )


pending_oauth_by_state: dict[str, RemoteOAuthCallback] = {}


def public_base_url() -> str | None:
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
