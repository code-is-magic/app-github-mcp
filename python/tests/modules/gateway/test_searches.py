"""Whether a search's text limits it to one owner."""

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import JsonValue

from app_github_mcp.modules.gateway.domain.calls import Call, parse
from app_github_mcp.modules.gateway.domain.searches import limited_to, scoped


@pytest.mark.parametrize(
    "query",
    [
        "org:acme",
        "bug org:ACME is:open",
        "user:Acme fix",
        "repo:acme/tool fix",
        'repo:"acme/tool" fix',
        "ORG:acme repo:acme/tool",
        "repo:acme/one repo:acme/two",
        '"a phrase" org:acme',
        'label:"this OR that" ORG:"acme"',
        "org:acme -label:bug",
        "why does it not start or stop org:acme",
        "org:acme AND bug",
    ],
)
def test_limited(query: str) -> None:
    assert limited_to(query) == "acme"


@pytest.mark.parametrize(
    "query",
    [
        "",
        "bug",
        "org:acme org:other",
        "repo:acme/tool user:other",
        "-org:acme",
        "org:acme -repo:acme/tool",
        "NOT org:acme",
        "org:acme OR bug",
        "(org:acme bug)",
        "org:acme (bug)",
        '"org:acme"',
        'org:acme "open quote',
        # Without their quotes, which one of the searches drops, these would not be limited.
        '"org:other says" org:acme',
        '"this OR that" org:acme',
        "x,org:acme",
        "org:acme x=user:other",
        "org:",
        "acme/tool",
        "in:org acme",
    ],
)
def test_not_limited_or_not_surely(query: str) -> None:
    assert limited_to(query) is None


@pytest.mark.parametrize(
    ("query", "owner", "repo", "only"),
    [
        ("bug", "Acme", "tool", "acme"),
        ("bug", "Acme", None, None),  # github-mcp-server ignores it then
        ("bug org:acme", "acme", "tool", "acme"),
        ("bug org:other", "acme", "tool", None),
        ("bug org:other", "acme", None, "other"),
        ('"see repo:x/y" bug', "acme", "tool", None),
        ("bug xrepo:y", "acme", "tool", "acme"),
        # github-mcp-server then ignores both arguments.
        ("repo:other/thing bug", "acme", "tool", "other"),
        ("bug OR fix", "acme", "tool", None),
    ],
)
def test_with_the_tools_own_arguments(
    query: str, owner: str, repo: str | None, only: str | None
) -> None:
    assert limited_to(query, owner, repo) == only


@given(st.text(alphabet='ab:-"() \tORNTorg/'))
def test_an_owner_it_names_is_in_the_text(query: str) -> None:
    only = limited_to(query)
    assert only is None or only in query.lower()


def search(tool: str, **arguments: JsonValue) -> Call:
    params: JsonValue = {"name": tool, "arguments": arguments}
    message: JsonValue = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
    return parse(json.dumps(message).encode())


@pytest.mark.parametrize("tool", ["search_issues", "search_pull_requests"])
def test_an_owner_alone_is_put_into_the_text(tool: str) -> None:
    call = scoped(search(tool, query="a bug", owner="Acme", page=2))
    limited = {"query": "user:Acme a bug", "owner": "Acme", "page": 2}
    assert call.arguments == limited
    assert json.loads(call.body)["params"] == {"name": tool, "arguments": limited}


@pytest.mark.parametrize(
    "call",
    [
        search("search_issues", query="a bug", owner="acme", repo="tool"),
        search("search_issues", query="a bug org:other", owner="acme"),
        search("search_issues", query="a OR b", owner="acme"),
        search("search_issues", query="", owner="acme"),
        search("search_issues", query="a bug"),
        search("search_code", query="a bug", owner="acme"),
        search("list_issues", query="a bug", owner="acme"),
    ],
    ids=["repo-too", "own-scope", "or", "no-text", "no-owner", "no-such-argument", "no-search"],
)
def test_any_other_text_stays(call: Call) -> None:
    assert scoped(call) is call
