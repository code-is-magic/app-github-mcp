"""Whether a search's text limits it to one owner."""

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import JsonValue

from app_github_mcp.modules.gateway.domain.calls import Call, RefusedError, parse
from app_github_mcp.modules.gateway.domain.searches import limited_to, owner_beside, scoped


@pytest.mark.parametrize(
    "query",
    [
        "org:acme",
        "bug org:ACME is:open",
        "user:Acme fix",
        "repo:acme/tool fix",
        "ORG:acme repo:acme/tool",
        "repo:acme/one repo:acme/two",
        '"a phrase" org:acme',
        'label:"needs triage" ORG:acme',
        "org:acme -label:bug",
        "org:acme AND bug",
        "why does it not start or stop org:acme",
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
        "repo:acme",
        "org:acme/tool",
        # GitHub or github-mcp-server might read these either way.
        'repo:"acme/tool" fix',
        'org:acme label:"this OR that"',
        '\u00e9:"a OR b" org:acme',
        'org:acme "a "b" c org:other"',
        'org:acme"x"',
        '"x"org:acme',
        "org:acme\u00a0x",
        "org:acme\u200bx y",
        "org:acme a\u2028b",
        "org:acme\x00x\x00",
        "\u201cthe org:acme way\u201d",
        r'"a \" org:acme b \" c"',
        "/the org:acme way/",
        "content:/the org:acme way/",
        "org:acme a|b",
        "org:acme OR x",
        "org:acme NOT x",
        "org:acme owner:other",
        "org:acme enterprise:other",
        "org:acme TypeError: x",
        "u\u017fer:acme",
        "acme/tool",
        "in:org acme",
    ],
)
def test_not_limited_or_not_surely(query: str) -> None:
    assert limited_to(query) is None


@pytest.mark.parametrize(
    ("query", "only"),
    [
        ("bug", "acme"),
        ("bug org:acme", "acme"),
        ("bug org:other", None),
        ("repo:other/thing bug", None),
        ("bug OR fix", None),
        ('"see repo:x/y" bug', None),
        ("\u00e9repo:x/y bug", None),
    ],
)
def test_with_an_owner_beside_it(query: str, only: str | None) -> None:
    assert limited_to(query, "Acme") == only


@pytest.mark.parametrize(
    ("tool", "arguments", "owner"),
    [
        ("search_issues", {"owner": "acme", "repo": "tool"}, "acme"),
        ("search_pull_requests", {"owner": "acme", "repo": "tool"}, "acme"),
        ("search_issues", {"owner": "acme"}, None),
        ("search_issues", {"repo": "tool"}, None),
        ("search_code", {"owner": "acme", "repo": "tool"}, None),
        ("search_users", {"owner": "acme", "repo": "tool"}, None),
    ],
)
def test_which_tools_add_their_owner(
    tool: str, arguments: dict[str, JsonValue], owner: str | None
) -> None:
    assert owner_beside(search(tool, query="a bug", **arguments)) == owner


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
        search("search_issues", query="a bug org:Acme", owner="acme"),
        search("search_issues", query="", owner="acme"),
        search("search_issues", query="a bug"),
        search("search_code", query="a bug", owner="acme"),
        search("list_issues", query="a bug", owner="acme"),
    ],
    ids=["repo-too", "own-scope", "no-text", "no-owner", "no-such-argument", "no-search"],
)
def test_any_other_text_stays(call: Call) -> None:
    assert scoped(call) is call


@pytest.mark.parametrize("tool", ["search_issues", "search_pull_requests"])
@pytest.mark.parametrize("beside", [{}, {"repo": "tool"}], ids=["owner", "owner-and-repo"])
@pytest.mark.parametrize(
    "query",
    ["a OR b", "field.x:y a OR b", "a|b", "org:other a", '"the org:other way"', "-org:acme"],
)
def test_an_owner_that_the_text_could_escape_is_refused(
    tool: str, beside: dict[str, JsonValue], query: str
) -> None:
    with pytest.raises(RefusedError, match="leave 'owner' out"):
        scoped(search(tool, query=query, owner="acme", **beside))


@pytest.mark.parametrize("tool", ["search_issues", "search_pull_requests"])
def test_a_repository_without_its_owner_is_refused(tool: str) -> None:
    with pytest.raises(RefusedError, match="needs the 'owner'"):
        scoped(search(tool, query="a bug", repo="tool"))
