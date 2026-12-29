"""Whose token a call needs: decided from the call alone."""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import JsonValue

from app_github_mcp.modules.gateway.domain.arguments import ARGUMENTS, FROM_FORMS
from app_github_mcp.modules.gateway.domain.calls import (
    BadCallError,
    Call,
    Code,
    RefusedError,
    as_object,
)
from app_github_mcp.modules.gateway.domain.policy import Policy
from app_github_mcp.modules.gateway.domain.searches import limited_to, owner_beside
from app_github_mcp.modules.gateway.domain.tools import TOOLS, Tool

# About github-mcp-server itself: it answers them without asking GitHub anything.
WITHOUT_OWNER = frozenset(
    {
        "initialize",
        "logging/setLevel",
        "ping",
        "prompts/get",
        "prompts/list",
        "resources/list",
        "resources/templates/list",
        "server/discover",
        "tools/list",
    }
)
# github-mcp-server puts both into the path of a URL as they are, so nothing else may be in them.
_LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")
_REPO = re.compile(r"(?!\.{1,2}$)[A-Za-z0-9._-]{1,100}")
_REPO_URI = re.compile(r"repo://(?P<owner>[^/]*)/(?P<repo>[^/]*)/.*", re.DOTALL)


@dataclass(frozen=True)
class NoOwner:
    """The call is about no one's things: it needs no token that GitHub would accept."""


@dataclass(frozen=True)
class Owned:
    """The call is about things of ``owner``."""

    owner: str
    writes: bool = False


@dataclass(frozen=True)
class Everyone:
    """The call is about what any account can have: a search that isn't limited to one owner."""


@dataclass(frozen=True)
class Myself:
    """The call asks who the caller is."""


@dataclass(frozen=True)
class CompleteOwner:
    """The caller wants to know which owners start with ``prefix``."""

    prefix: str


type Target = NoOwner | Owned | Everyone | Myself | CompleteOwner


def target(call: Call, policy: Policy) -> Target:
    """Decide what ``call`` is about.

    Raises:
        BadCallError: nothing here answers it, or it isn't clear whose things it is about.
        RefusedError: a tool call lacks what is needed to route it.
    """
    match call.method:
        case "tools/call":
            return _tool(call, policy)
        case "resources/read":
            return _resource(call.params)
        case "completion/complete":
            return _completion(call.params)
        case method if method in WITHOUT_OWNER or method.startswith("notifications/"):
            return NoOwner()
        case method:
            raise BadCallError(Code.METHOD_NOT_FOUND, f"method {method!r} is not available")


def _tool(call: Call, policy: Policy) -> Target:
    tool = TOOLS.get(call.tool or "")
    if tool is None or (tool.writes and policy.readonly):
        raise BadCallError(Code.INVALID_PARAMS, f"unknown tool {call.tool!r}")
    arguments = call.arguments
    name = call.tool or ""
    unknown = arguments.keys() - ARGUMENTS[name] - FROM_FORMS.get(name, frozenset())
    if unknown:
        text = f"{name} has no argument {', '.join(map(repr, sorted(unknown)))}"
        raise BadCallError(Code.INVALID_PARAMS, text)
    match tool.kind:
        case "me":
            return Myself()
        case "search":
            return _search(call)
        case "teams":
            _owner(arguments, tool)  # whose teams, not whose token
            return Everyone()
        case "owned":
            return Owned(_owner(arguments, tool), writes=tool.writes)


def _owner(arguments: Mapping[str, JsonValue], tool: Tool) -> str:
    given = next((name for name in tool.owner if _text(arguments, name)), None)
    if given is None:
        wanted = " or ".join(repr(name) for name in tool.owner)
        text = f"say whose: this server covers several accounts, so {wanted} is needed"
        raise RefusedError(text)
    _checked(arguments, "repo", _REPO)
    for name in tool.owner:
        _checked(arguments, name, _LOGIN)
    owner = _text(arguments, given)
    for name in tool.same:
        if _checked(arguments, name, _LOGIN).lower() not in {"", owner.lower()}:
            text = f"{name!r} has to be the same account as {given!r}: no token covers two accounts"
            raise RefusedError(text)
    return owner


def _search(call: Call) -> Target:
    if any(unicodedata.category(character) == "Cc" for character in _text(call.arguments, "query")):
        text = "a search is one line of text, without control characters"
        raise RefusedError(text)
    _checked(call.arguments, "owner", _LOGIN)
    _checked(call.arguments, "repo", _REPO)
    only = limited_to(_text(call.arguments, "query"), owner_beside(call))
    return Owned(only) if only is not None and _LOGIN.fullmatch(only) else Everyone()


def _resource(params: Mapping[str, JsonValue]) -> Target:
    uri = _text(params, "uri")
    if uri.startswith("ui://"):
        return NoOwner()  # a page that is part of github-mcp-server
    found = _REPO_URI.fullmatch(uri)
    if found is None or not (_LOGIN.fullmatch(found["owner"]) and _REPO.fullmatch(found["repo"])):
        raise BadCallError(Code.INVALID_PARAMS, "unknown resource: expected repo://owner/repo/...")
    return Owned(found["owner"])


def _completion(params: Mapping[str, JsonValue]) -> Target:
    argument = as_object(params.get("argument"))
    if as_object(params.get("ref")).get("type") != "ref/resource":
        return NoOwner()  # github-mcp-server completes nothing in prompts
    if _text(argument, "name") == "owner":
        return CompleteOwner(_text(argument, "value"))
    resolved = as_object(as_object(params.get("context")).get("arguments"))
    owner = _checked(resolved, "owner", _LOGIN)
    _checked(resolved, "repo", _REPO)
    if not owner:
        raise BadCallError(Code.INVALID_PARAMS, "the owner has to be chosen first")
    return Owned(owner)


def _text(values: Mapping[str, JsonValue], name: str) -> str:
    """The text called ``name``, empty if absent.

    Raises:
        BadCallError: it isn't text.
    """
    value = values.get(name)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise BadCallError(Code.INVALID_PARAMS, f"{name!r} has to be text")
    return value


def _checked(values: Mapping[str, JsonValue], name: str, allowed: re.Pattern[str]) -> str:
    """The text called ``name``, which is empty or ``allowed``.

    Raises:
        BadCallError: it is neither.
    """
    value = _text(values, name)
    if value and not allowed.fullmatch(value):
        raise BadCallError(Code.INVALID_PARAMS, f"{name!r} is not a name that GitHub gives")
    return value


def label(call: Call) -> str:
    """What a log calls ``call``: only ever a word of this service's own, never the caller's."""
    if call.method == "tools/call":
        return call.tool if call.tool in TOOLS else "unknown tool"
    if call.method in {*WITHOUT_OWNER, "resources/read", "completion/complete"}:
        return call.method
    return "notification" if call.id is None else "unknown method"
