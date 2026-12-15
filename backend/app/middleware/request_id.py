"""Middleware ASGI leve para propagação e geração de X-Request-ID."""
from __future__ import annotations

import re
import uuid
from contextvars import ContextVar

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


def get_current_request_id() -> str:
    return request_id_ctx.get()


class RequestIdMiddleware:
    """Atribui um correlation ID seguro a cada requisição HTTP e expõe em X-Request-ID."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming: str | None = None
        for key, value in scope.get("headers", ()):
            if key.lower() == b"x-request-id":
                candidate = value.decode("latin-1", errors="ignore").strip()
                if _SAFE_REQUEST_ID_RE.fullmatch(candidate):
                    incoming = candidate
                break

        req_id = incoming or uuid.uuid4().hex[:16]
        token = request_id_ctx.set(req_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", req_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            request_id_ctx.reset(token)
