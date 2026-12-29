"""The MCP front: answers a call, or passes it on to github-mcp-server with the right token."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from http import HTTPStatus

import structlog
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from pydantic import JsonValue

from app_github_mcp.modules.gateway.adapters import answers
from app_github_mcp.modules.gateway.adapters.bodies import bounded_body
from app_github_mcp.modules.gateway.adapters.everyone import ask_each
from app_github_mcp.modules.gateway.adapters.mcp_server import (
    Answer,
    McpServerHttp,
    NoAnswerError,
)
from app_github_mcp.modules.gateway.adapters.oauth import REALM
from app_github_mcp.modules.gateway.adapters.tool_list import corrected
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
from app_github_mcp.modules.gateway.ports.inbound import (
    AskEach,
    Forward,
    GatewayUseCases,
    Identity,
    Outcome,
    Owners,
)

MAX_BODY = 8 * 1024 * 1024
NO_USER = "This server acts as GitHub Apps, not as a user. Name one of the accounts as the owner."
# github-mcp-server answers on every path. These are the ones that mean something and add no tool:
# all of it, only what reads, and only one toolset.
PATHS = re.compile(r"/(mcp/?)?|/readonly|/x/[a-z_]+(/readonly)?")


@dataclass(frozen=True)
class _Exchange:
    """A call that got through, and what came with it."""

    policy: Policy
    call: Call
    request: Request
    log: structlog.typing.FilteringBoundLogger

    @property
    def address(self) -> tuple[str, Mapping[str, str]]:
        """Where to send it on to, and the headers to choose from."""
        return self.request.url.path, self.request.headers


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
            return await self._carry_out(outcome, _Exchange(policy, call, request, log))
        except BadCallError as error:
            log.info("call", result="invalid")
            return answers.error(error.code, str(error), call)
        except RefusedError as error:
            log.info("call", result="refused")
            if call.tool is None:
                return answers.error(Code.INTERNAL, str(error), call)
            return answers.tool(call, version, str(error), failed=True)

    async def _carry_out(self, outcome: Outcome, exchange: _Exchange) -> Response:
        call, log = exchange.call, exchange.log
        version = exchange.request.headers.get(answers.VERSION, "")
        match outcome:
            case Owners(names):
                log.info("call", result="answered here")
                values: JsonValue = [*names]
                found: JsonValue = {"values": values, "total": len(names), "hasMore": False}
                return answers.result(call, version, {"completion": found})
            case Identity(accounts, access):
                log.info("call", result="answered here")
                text = json.dumps({"accounts": accounts, "access": access, "note": NO_USER})
                return answers.tool(call, version, text)
            case AskEach():
                text = await ask_each(call, outcome, partial(self._ask, exchange))
                return answers.tool(call, version, text)
            case Forward() if call.method == "tools/list":
                return await self._list_tools(outcome, exchange)
            case Forward(token, account):
                response = await self._server.forward(
                    *exchange.address, call.body, token, readonly=exchange.policy.readonly
                )
                log.info("call", owner=account, result=response.status_code)
                return response

    async def _list_tools(self, plan: Forward, exchange: _Exchange) -> Response:
        try:
            listed = await self._ask(exchange, exchange.call, plan)
        except NoAnswerError as error:
            return JSONResponse({"error": str(error)}, HTTPStatus.BAD_GATEWAY)
        if listed.result is None:
            text = "github-mcp-server listed no tools"
            return answers.error(Code.INTERNAL, text, exchange.call)
        # It is github-mcp-server's own result, with what the protocol's version wants in it.
        return answers.result(exchange.call, "", corrected(listed.result))

    async def _ask(self, exchange: _Exchange, call: Call, side: Forward) -> Answer:
        log = exchange.log.bind(owner=side.account)
        try:
            answer = await self._server.ask(
                *exchange.address, call.body, side.token, readonly=exchange.policy.readonly
            )
        except NoAnswerError as error:
            log.info("call", result=str(error))
            raise
        failed = answer.result is None or answer.result.get("isError") is True
        log.info("call", result="failed" if failed else "ok")
        return answer
