"""The routing table against the tools that the pinned github-mcp-server really has.

``github_mcp_server_tools.json`` is what it answered to ``tools/list``, whole and read-only;
``make e2e`` compares it with the running server.
"""

import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from app_github_mcp.modules.gateway.domain.tools import TOOLS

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
    owners = {"owner", "org", "organization", "user"} & real.arguments
    assert owners <= {*tool.owner, *({"owner"} if tool.kind == "search" else ())}
