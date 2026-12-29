"""The MCP front: answers a call, or passes it on to github-mcp-server with the right token."""

import re
from http import HTTPStatus

import structlog
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from pydantic import JsonValue

from app_github_mcp.modules.gateway.adapters import answers
from app_github_mcp.modules.gateway.adapters.bodies import bounded_body
from app_github_mcp.modules.gateway.adapters.mcp_server import McpServerHttp
from app_github_mcp.modules.gateway.adapters.oauth import REALM
from app_github_mcp.modules.gateway.domain.calls import (
    BadCallError,
    Call,
    Code,
    RefusedError,
    parse,
)
from app_github_mcp.modules.gateway.domain.policy import Policy
from app_github_mcp.modules.gateway.domain.routing import label
from app_github_mcp.modules.gateway.domain.searches import scoped
from app_github_mcp.modules.gateway.ports.inbound import Forward, GatewayUseCases, Owners

MAX_BODY = 8 * 1024 * 1024
# github-mcp-server answers on every path. These are the ones that mean something and add no tool:
# all of it, only what reads, and only one toolset.
PATHS = re.compile(r"/(mcp/?)?|/readonly|/x/[a-z_]+(/readonly)?")


class McpFront:
    """Every path that isn't this service's own."""

    def __init__(self, use_cases: GatewayUseCases, server: McpServerHttp) -> None:
        self._use_cases = use_cases
        self._server = server

    async def handle(self, request: Request) -> Response:
        """Check who is calling and what they sent, then answer it."""
        scheme, _, bearer = request.headers.get("authorization", "").partition(" ")
        policy = self._use_cases.authorise(bearer.strip()) if scheme.lower() == "bearer" else None
        if policy is None:
            challenge = {"WWW-Authenticate": f'Bearer realm="{REALM}", error="invalid_token"'}
            return JSONResponse({"error": "invalid_token"}, HTTPStatus.UNAUTHORIZED, challenge)
        if PATHS.fullmatch(request.url.path) is None:
            return JSONResponse({"error": "not found"}, HTTPStatus.NOT_FOUND)
        if request.method != "POST":  # there are no sessions to listen to or to end
            return Response(status_code=HTTPStatus.METHOD_NOT_ALLOWED, headers={"Allow": "POST"})
        body = await bounded_body(request, MAX_BODY)
        if body is None:
            too_large = HTTPStatus.REQUEST_ENTITY_TOO_LARGE
            return JSONResponse({"error": "request body too large"}, too_large)
        log = structlog.get_logger(__name__).bind(client=policy.client_id)
        try:
            call = parse(body)
        except BadCallError as error:
            log.info("call", result="malformed")
            return answers.error(error.code, str(error), status=HTTPStatus.BAD_REQUEST)
        return await self._answer(policy, call, request, log.bind(call=label(call)))

    async def _answer(
        self,
        policy: Policy,
        call: Call,
        request: Request,
        log: structlog.typing.FilteringBoundLogger,
    ) -> Response:
        version = request.headers.get(answers.VERSION, "")
        try:
            call = scoped(call)
            outcome = await self._use_cases.route(policy, call)
        except BadCallError as error:
            log.info("call", result="invalid")
            return answers.error(error.code, str(error), call)
        except RefusedError as error:
            log.info("call", result="refused")
            if call.tool is None:
                return answers.error(Code.INTERNAL, str(error), call)
            return answers.failed_tool(call, version, str(error))
        match outcome:
            case Owners(names):
                log.info("call", result="answered here")
                values: JsonValue = [*names]
                found: JsonValue = {"values": values, "total": len(names), "hasMore": False}
                return answers.result(call, version, {"completion": found})
            case Forward(token, account):
                response = await self._server.forward(
                    request.url.path, request.headers, call.body, token, readonly=policy.readonly
                )
                log.info("call", owner=account, result=response.status_code)
                return response
