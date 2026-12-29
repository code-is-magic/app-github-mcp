"""The routing table against the tools that the pinned github-mcp-server really has.

``github_mcp_server_tools.json`` is what it answered to ``tools/list``, whole and read-only;
``make e2e`` compares it with the running server.
"""

import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from app_github_mcp.modules.gateway.domain.arguments import ARGUMENTS
from app_github_mcp.modules.gateway.domain.tools import TOOLS
from tests.modules.gateway.valid_calls import OF_NOBODY, READS, WRITES, every

LISTED = Path(__file__).parent / "github_mcp_server_tools.json"


class Listed(BaseModel):
    readonly: bool
    arguments: frozenset[str]
    required: frozenset[str]


REAL = {
    name: Listed.model_validate(tool)
    for name, tool in json.loads(LISTED.read_text())["tools"].items()
}


def test_the_table_has_exactly_the_real_tools() -> None:
    assert set(TOOLS) == set(REAL)


def test_the_arguments_are_exactly_the_real_ones() -> None:
    assert {name: tool.arguments for name, tool in REAL.items()} == ARGUMENTS


@pytest.mark.parametrize("name", sorted(REAL))
def test_a_tool_is_routed_as_it_really_is(name: str) -> None:
    tool, real = TOOLS[name], REAL[name]
    assert tool.writes is not real.readonly
    if tool.kind == "owned":
        assert set(tool.owner) <= real.arguments
        # An owner that has to be given is the one that counts, unless a destination comes first.
        if "owner" in real.required:
            assert tool.owner[-1] == "owner"
    # No other argument could name an owner without this table saying so.
    owners = {name for name in real.arguments if "owner" in name or "org" in name or name == "user"}
    assert owners <= {*tool.owner, *tool.same}


def test_the_calls_that_the_routing_is_tested_with_are_valid() -> None:
    assert {name for name, tool in REAL.items() if not tool.readonly} == set(WRITES)
    assert {name for name, tool in REAL.items() if tool.readonly} == {*READS, *OF_NOBODY}
    for name, arguments in (*every(READS), *every(WRITES)):
        assert REAL[name].required <= set(arguments) <= REAL[name].arguments, name


def test_the_exceptions_are_these() -> None:
    """Written out from reading github-mcp-server's source, not from the table."""
    unusual = {
        name: (tool.owner, tool.same, tool.kind)
        for name, tool in TOOLS.items()
        if tool.owner != ("owner",) or tool.same or tool.kind != "owned"
    }
    searches = ("code", "commits", "issues", "pull_requests", "repositories", "users")
    assert unusual == {
        "create_repository": (("organization",), (), "owned"),
        "fork_repository": (("organization", "owner"), (), "owned"),
        "get_me": (("owner",), (), "me"),
        "get_team_members": (("org",), (), "owned"),
        "get_teams": (("user",), (), "teams"),
        "issue_write": (("owner",), ("parent_owner",), "owned"),
        **{f"search_{name}": (("owner",), (), "search") for name in searches},
    }
