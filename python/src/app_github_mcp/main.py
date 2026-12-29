"""Composition root. Run: uvicorn app_github_mcp.main:app.

Seeded by template-core: yours.
"""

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
API_PREFIX = "/api"


class Health(BaseModel):
    """Liveness payload."""

    status: Literal["ok"] = "ok"


def create_app(
    settings: Settings | None = None,
    modules: Sequence[Module] | None = None,
) -> FastAPI:
    """Wire every module's interfaces into one ASGI app."""
    settings = settings if settings is not None else Settings()
    modules = tuple(modules) if modules is not None else build_modules()
    names = [module.name for module in modules]
    if len(set(names)) != len(names):
        msg = f"module names must be unique: {names}"
        raise ValueError(msg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        observability.configure(service=SERVICE, level=settings.log_level)
        yield

    app = FastAPI(title=SERVICE, version=__version__, lifespan=lifespan)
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
        app.include_router(module.router, prefix=f"{API_PREFIX}/{module.name}", tags=[module.name])
    return app


app = create_app()
