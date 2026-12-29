"""The github-mcp-server behind this service, over HTTP."""

from collections.abc import AsyncGenerator, Mapping
from http import HTTPStatus

import httpx2
from fastapi import Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import SecretStr

from app_github_mcp.modules.gateway.ports.outbound import McpServer
from app_github_mcp.outbound.http import make_client

# A tool call is one answer, sent when GitHub has given it: long, but never this long.
TIMEOUT = httpx2.Timeout(connect=5, read=300, write=30, pool=5)
PROBE_TIMEOUT = 5
READONLY = "x-mcp-readonly"
# What a caller may say to github-mcp-server. Its other headers and its query can switch on tools
# that this service doesn't know, and the caller's own credentials are no business of its.
FROM_CALLER = frozenset(
    {
        "accept",
        "content-type",
        "x-mcp-exclude-tools",
        "x-mcp-lockdown",
        "x-mcp-tools",
        "x-mcp-toolsets",
        READONLY,
    }
)
FROM_SERVER = frozenset({"cache-control", "content-type"})
PROTOCOL = "mcp-"  # headers of the protocol itself: its version, and what a request is about


class McpServerHttp(McpServer):
    """Passes calls on and streams the answers back."""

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

    async def forward(
        self,
        path: str,
        headers: Mapping[str, str],
        body: bytes,
        token: SecretStr,
        *,
        readonly: bool,
    ) -> Response:
        """Send ``body`` on with ``token``, and relay the answer as it arrives.

        Args:
            path: One of github-mcp-server's own.
            headers: The caller's. Only those in ``FROM_CALLER`` and the protocol's go on.
            body: One message.
            token: The only credential that goes on.
            readonly: Make the server offer and run nothing that writes, whatever the caller says.
        """
        chosen = _only(headers, FROM_CALLER)
        chosen |= {"authorization": f"Bearer {token.get_secret_value()}"}
        if readonly:
            chosen[READONLY] = "true"
        request = self._client.build_request(
            "POST", self._base_url + path, headers=chosen, content=body
        )
        try:
            upstream = await self._client.send(request, stream=True)
        except httpx2.HTTPError:
            return JSONResponse({"error": "github-mcp-server unreachable"}, HTTPStatus.BAD_GATEWAY)

        async def relay() -> AsyncGenerator[bytes]:
            try:
                async for chunk in upstream.aiter_bytes():
                    yield chunk
            finally:  # also when the caller has gone
                await upstream.aclose()

        return StreamingResponse(
            relay(),
            status_code=upstream.status_code,
            headers=_only(upstream.headers, FROM_SERVER),
        )


def _only(headers: Mapping[str, str], names: frozenset[str]) -> dict[str, str]:
    return {
        name.lower(): value
        for name, value in headers.items()
        if name.lower() in names or name.lower().startswith(PROTOCOL)
    }
