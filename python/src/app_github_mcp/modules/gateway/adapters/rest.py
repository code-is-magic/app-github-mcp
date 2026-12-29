"""The HTTP interface, served from the root: OAuth and MCP clients choose the paths, not we.

``/oauth/token`` gives a client its token, ``/readyz`` says what works, and every other path is
github-mcp-server's, for the bearer of a token issued here.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from http import HTTPStatus

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app_github_mcp.modules.gateway.adapters.bodies import bounded_body
from app_github_mcp.modules.gateway.adapters.mcp_server import McpServerHttp
from app_github_mcp.modules.gateway.adapters.oauth import REALM, token_endpoint
from app_github_mcp.modules.gateway.domain.models import Readiness
from app_github_mcp.modules.gateway.ports.inbound import GatewayUseCases

MAX_BODY = 8 * 1024 * 1024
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
        """Say what works; 503 when a client can't be served or github-mcp-server is down."""
        readiness = await use_cases.readiness()
        if readiness.status == "degraded":
            response.status_code = HTTPStatus.SERVICE_UNAVAILABLE
        return readiness

    @router.api_route("/{path:path}", methods=METHODS)
    async def mcp(request: Request) -> Response:
        """Pass a call on to github-mcp-server."""
        scheme, _, bearer = request.headers.get("authorization", "").partition(" ")
        policy = use_cases.authorise(bearer.strip()) if scheme.lower() == "bearer" else None
        if policy is None:
            return JSONResponse(
                {"error": "invalid_token"},
                HTTPStatus.UNAUTHORIZED,
                headers={"WWW-Authenticate": f'Bearer realm="{REALM}", error="invalid_token"'},
            )
        body = await bounded_body(request, MAX_BODY)
        if body is None:
            return JSONResponse(
                {"error": "request body too large"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE
            )
        return await server.forward(request, body, readonly=policy.readonly)

    return router
