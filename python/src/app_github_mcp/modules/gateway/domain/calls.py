"""One MCP message, read strictly enough that github-mcp-server can't read it differently.

The token follows from what this service reads in a message. github-mcp-server is written in Go,
whose JSON decoder takes the last of two equal keys and matches a field's name in any case: with
``{"owner": "a", "Owner": "b"}`` the two could disagree about the owner. So such a message is
refused, and what is passed on is this service's own writing of what it read.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import IntEnum

from pydantic import JsonValue

# The names this service acts on in a message. A tool's arguments are checked against that tool's
# own names as well (``arguments.py``).
_NAMES = {
    name.casefold(): name
    for name in (
        *("jsonrpc", "id", "method", "params"),
        *("name", "arguments", "uri", "ref", "argument", "context"),
        *("owner", "repo", "org", "organization", "user", "query"),
    )
}


class Code(IntEnum):
    """JSON-RPC's error codes."""

    PARSE = -32700
    INVALID_REQUEST = -32600
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602
    INTERNAL = -32603


class BadCallError(Exception):
    """A message that can't be acted on. Its text is for the caller only: it may quote the call."""

    def __init__(self, code: Code, message: str) -> None:
        super().__init__(message)
        self.code = code


class RefusedError(Exception):
    """A tool call that is understood and not carried out. Its text is for the caller only."""


@dataclass(frozen=True)
class Call:
    """A request (with an id) or a notification (without one)."""

    method: str
    params: Mapping[str, JsonValue]
    id: int | str | None
    body: bytes
    """The message, to be passed on."""

    @property
    def tool(self) -> str | None:
        """The name of the tool it calls, if it calls one."""
        name = self.params.get("name")
        return name if self.method == "tools/call" and isinstance(name, str) else None

    @property
    def arguments(self) -> Mapping[str, JsonValue]:
        """The tool's or the prompt's arguments."""
        return as_object(self.params.get("arguments"))

    def with_arguments(self, **changed: JsonValue) -> Call:
        """The same call with some arguments added or replaced."""
        arguments: JsonValue = {**self.arguments, **changed}
        params: JsonValue = {**self.params, "arguments": arguments}
        message: JsonValue = {
            "jsonrpc": "2.0",
            "id": self.id,
            "method": self.method,
            "params": params,
        }
        return replace(self, params=params, body=encode(message))


def as_object(value: JsonValue) -> Mapping[str, JsonValue]:
    """``value``, which must be an object or absent, with the names that matter spelt exactly.

    Raises:
        BadCallError: it is something else, or has such a name in another spelling.
    """
    match value:
        case None:
            return {}
        case dict() if all(_NAMES.get(key.casefold(), key) == key for key in value):
            return value
        case dict():
            raise BadCallError(Code.INVALID_PARAMS, "a name is spelt in another case")
        case _:
            raise BadCallError(Code.INVALID_PARAMS, "expected an object")


def parse(body: bytes) -> Call:
    """Read one message.

    Raises:
        BadCallError: it isn't exactly one well-formed request or notification.
    """
    try:
        message: JsonValue = json.loads(body, object_pairs_hook=_object, parse_constant=_not_json)
        canonical = encode(message)
    except ValueError, RecursionError:
        raise BadCallError(Code.PARSE, "the body is not JSON with distinct keys") from None
    if isinstance(message, list):
        text = "batches are not supported: send each call on its own"
        raise BadCallError(Code.INVALID_REQUEST, text)
    fields = as_object(message)
    method, call_id = fields.get("method"), fields.get("id")
    if not isinstance(method, str) or isinstance(call_id, bool | float | list | dict):
        raise BadCallError(Code.INVALID_REQUEST, "not a JSON-RPC request or notification")
    if (call_id is None) != method.startswith("notifications/"):
        raise BadCallError(Code.INVALID_REQUEST, "a request needs an id, a notification has none")
    return Call(method, as_object(fields.get("params")), call_id, canonical)


def encode(message: JsonValue) -> bytes:
    """``message`` as JSON.

    Raises:
        ValueError: it has a number or a character that JSON can't.
    """
    return json.dumps(message, ensure_ascii=False, allow_nan=False).encode()


def _not_json(constant: str) -> JsonValue:
    raise ValueError(constant)


def _object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """An object whose keys are all different.

    Raises:
        ValueError: they aren't.
    """
    read = dict(pairs)
    if len(read) != len(pairs):
        msg = "a key is repeated"
        raise ValueError(msg)
    return read
