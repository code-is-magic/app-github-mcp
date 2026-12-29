"""The answers this service gives itself, as JSON-RPC messages."""

from collections.abc import Mapping
from http import HTTPStatus

from fastapi.responses import JSONResponse
from pydantic import JsonValue

from app_github_mcp.modules.gateway.domain.calls import Call, Code

VERSION = "MCP-Protocol-Version"
# From this version on, a result says that it is one.
_TYPED_RESULTS = "2026-07-28"


def result(call: Call, version: str, content: Mapping[str, JsonValue]) -> JSONResponse:
    """A successful answer to ``call``, for a client of protocol ``version``."""
    typed = {"resultType": "complete"} if version >= _TYPED_RESULTS else {}
    return JSONResponse({"jsonrpc": "2.0", "id": call.id, "result": {**content, **typed}})


def tool(call: Call, version: str, text: str, *, failed: bool = False) -> JSONResponse:
    """A tool's result. A failure is one too: unlike an error, the model gets to read it."""
    content: JsonValue = [{"type": "text", "text": text}]
    return result(call, version, {"content": content, "isError": failed})


def error(
    code: Code, text: str, call: Call | None = None, status: HTTPStatus = HTTPStatus.OK
) -> JSONResponse:
    """An error, about ``call`` if it could be read."""
    call_id = call.id if call is not None else None
    details = {"code": int(code), "message": text}
    return JSONResponse({"jsonrpc": "2.0", "id": call_id, "error": details}, status)
