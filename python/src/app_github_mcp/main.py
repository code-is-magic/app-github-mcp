"""Composition root. Run: uvicorn app_github_mcp.main:app.

Seeded by template-core: yours.
"""

import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app_github_mcp import __version__, observability
from app_github_mcp.module import Module
from app_github_mcp.registry import build_modules
from app_github_mcp.settings import Settings

SERVICE = "app-github-mcp"
REQUEST_LOGGERS = ("uvicorn.access", "httpx2")


class Health(BaseModel):
    """Liveness payload."""

    status: Literal["ok"] = "ok"


def create_app(
    settings: Settings | None = None,
    modules: Sequence[Module] | None = None,
) -> FastAPI:
    """Wire every module's interface into one ASGI app.

    Each is served from the root, not under a prefix: OAuth and MCP clients expect their paths. No
    documentation is served either: the gateway answers every path that isn't one of ours.
    """
    settings = settings if settings is not None else Settings()
    modules = tuple(modules) if modules is not None else build_modules()
    names = [module.name for module in modules]
    if len(set(names)) != len(names):
        msg = f"module names must be unique: {names}"
        raise ValueError(msg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        observability.configure(service=SERVICE, level=settings.log_level)
        # Their lines per request have the path and the query, which are the caller's text.
        for name in REQUEST_LOGGERS:
            logging.getLogger(name).disabled = True
        yield

    app = FastAPI(title=SERVICE, version=__version__, lifespan=lifespan, openapi_url=None)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.get("/healthz", tags=["ops"])
    def healthz() -> Health:
        return Health()

    for module in modules:
        app.include_router(module.router, tags=[module.name])
    return app


def __getattr__(name: str) -> FastAPI:
    """Build ``app`` when the server asks for it: importing this module needs no configuration.

    Raises:
        AttributeError: ``name`` is anything else.
    """
    if name != "app":
        msg = f"module {__name__!r} has no attribute {name!r}"
        raise AttributeError(msg)
    return create_app()
