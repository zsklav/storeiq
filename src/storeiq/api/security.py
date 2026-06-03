"""API-key authentication via HTTP middleware.

Opt-in by design: if STOREIQ_API_KEY is unset, auth is OFF (so the demo and
tests run friction-free). Set it, and every HTTP route except the public ones
(health, docs, the live page) requires a matching `X-API-Key` header.

Implemented as HTTP middleware rather than a dependency so it never interferes
with WebSocket routes (those authenticate via a `?key=` query param inside the
handler). This is the right default for a hackathon artifact: secure when
configured, zero-friction when evaluating.
"""
from __future__ import annotations

import os

from fastapi import Request
from fastapi.responses import JSONResponse

_PUBLIC_PREFIXES = ("/health", "/docs", "/redoc", "/openapi.json", "/live", "/ws")


def _is_public(path: str) -> bool:
    return any(path == p or path.startswith(p) for p in _PUBLIC_PREFIXES)


async def api_key_guard(request: Request, call_next):
    expected = os.getenv("STOREIQ_API_KEY")
    if expected and not _is_public(request.url.path):
        if request.headers.get("x-api-key") != expected:
            return JSONResponse({"detail": "invalid or missing X-API-Key"}, status_code=401)
    return await call_next(request)
