"""The github-mcp-server behind this service, over HTTP."""

from collections.abc import AsyncGenerator
from http import HTTPStatus

import httpx2
from fastapi import Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app_github_mcp.modules.gateway.ports.outbound import McpServer
from app_github_mcp.outbound.http import make_client

# A tool call is one answer, sent when GitHub has given it: long, but never this long.
TIMEOUT = httpx2.Timeout(connect=5, read=300, write=30, pool=5)
PROBE_TIMEOUT = 5
READONLY = "X-MCP-Readonly"
# About one connection, so never passed on (RFC 9110 section 7.6.1), or set by the client itself.
HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
    }
)


class McpServerHttp(McpServer):
    """Passes requests on and streams the answers back."""

    def __init__(
        self, base_url: str, *, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        """Talk to ``base_url``; ``transport`` replaces the network in tests."""
        self._base_url = base_url.rstrip("/")
        self._client = make_client("", timeout=TIMEOUT, transport=transport)

    async def close(self) -> None:
        """Close the connections."""
        await self._client.aclose()

    async def answers(self) -> bool:
        try:
            response = await self._client.get(f"{self._base_url}/", timeout=PROBE_TIMEOUT)
        except httpx2.HTTPError:
            return False
        return response.status_code < HTTPStatus.INTERNAL_SERVER_ERROR

    async def forward(self, request: Request, body: bytes, *, readonly: bool) -> Response:
        """Send ``request`` on with its own bearer, and relay the answer as it arrives."""
        headers = [
            (name, value)
            for name, value in request.headers.items()
            if name.lower() not in HOP_BY_HOP
            and not (readonly and name.lower() == READONLY.lower())
        ]
        if readonly:
            headers.append((READONLY, "true"))
        url = self._base_url + request.url.path
        if request.url.query:
            url += f"?{request.url.query}"
        try:
            upstream = await self._client.send(
                self._client.build_request(request.method, url, headers=headers, content=body),
                stream=True,
            )
        except httpx2.HTTPError:
            return JSONResponse({"error": "github-mcp-server unreachable"}, HTTPStatus.BAD_GATEWAY)

        async def relay() -> AsyncGenerator[bytes]:
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            finally:  # also when the caller has gone
                await upstream.aclose()

        return StreamingResponse(
            relay(),
            status_code=upstream.status_code,
            headers={
                name: value
                for name, value in upstream.headers.items()
                if name.lower() not in HOP_BY_HOP
            },
        )
