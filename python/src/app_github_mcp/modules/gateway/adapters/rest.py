"""The HTTP interface, served from the root: OAuth and MCP clients choose the paths, not we.

``/oauth/token`` gives a client its token, ``/readyz`` says what works, and github-mcp-server's own
paths take MCP calls from the bearer of a token issued here.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from http import HTTPStatus

from fastapi import APIRouter, FastAPI, Response

from app_github_mcp.modules.gateway.adapters.mcp import McpFront
from app_github_mcp.modules.gateway.adapters.mcp_server import McpServerHttp
from app_github_mcp.modules.gateway.adapters.oauth import token_endpoint
from app_github_mcp.modules.gateway.domain.models import Readiness
from app_github_mcp.modules.gateway.ports.inbound import GatewayUseCases

METHODS = ["GET", "POST", "DELETE", "PUT", "PATCH", "OPTIONS", "HEAD"]


def build_router(use_cases: GatewayUseCases, server: McpServerHttp) -> APIRouter:
    """Create the routes; ``server`` is closed when the app stops."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        yield
        await server.close()

    router = APIRouter(lifespan=lifespan)
    router.add_api_route(
        "/oauth/token", token_endpoint(use_cases), methods=["POST"], response_model=None
    )

    @router.get("/readyz")
    async def readyz(response: Response) -> Readiness:
        """Say what works; 503 when nothing does, or a secret file is missing."""
        readiness = await use_cases.readiness()
        if readiness.status == "down":
            response.status_code = HTTPStatus.SERVICE_UNAVAILABLE
        return readiness

    router.add_api_route(
        "/{path:path}", McpFront(use_cases, server).handle, methods=METHODS, response_model=None
    )
    return router
