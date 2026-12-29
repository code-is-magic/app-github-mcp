"""The tool list, corrected where this service answers in another way than github-mcp-server."""

from collections.abc import Mapping

from pydantic import JsonValue

from app_github_mcp.modules.gateway.domain.tools import TOOLS

GET_ME = (
    "Get which GitHub accounts this server covers and what it may do there. It acts as GitHub Apps,"
    " so there is no user of its own: name an owner in other calls."
)
SEARCH = (
    " This server covers several accounts: unless the search is limited to one owner, it runs once"
    " for each, and the answer has the merged items, a note on what is missing, and each account's"
    " own total."
)


TEAMS = (
    " This server covers several accounts: it asks with each, and the answer has the merged items"
    " and a note on what is missing. At most 100 organisations, and 100 teams of each, are read."
    " user is required: this server is no user itself."
)


def corrected(result: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """The result of ``tools/list`` with this service's own words for its own answers.

    Those tools lose their output schema too, which only clients of the newest protocol see: it
    describes one user, or one account's answer, and their answers here are neither.
    """
    tools = result.get("tools")
    if not isinstance(tools, list):
        return dict(result)
    return {**result, "tools": [_tool(tool) if isinstance(tool, dict) else tool for tool in tools]}


def _tool(tool: dict[str, JsonValue]) -> JsonValue:
    name = tool.get("name")
    known = TOOLS.get(name) if isinstance(name, str) else None
    if known is None or known.kind == "owned":
        return tool
    theirs = tool.get("description", "")
    match known.kind:
        case "me":
            described = GET_ME
        case "teams":
            described = f"{theirs}{TEAMS}"
        case "search":
            described = f"{theirs}{SEARCH}"
    rest = {key: value for key, value in tool.items() if key != "outputSchema"}
    return {**rest, "description": described}
