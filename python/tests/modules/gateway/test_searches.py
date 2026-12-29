"""Whether a search's text limits it to one owner."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app_github_mcp.modules.gateway.domain.searches import limited_to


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
        '"org:other says" org:acme',
        '"this OR that" org:acme',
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
        ("bug", "Acme", None, "acme"),
        ("bug org:acme", "acme", "tool", "acme"),
        ("bug org:other", "acme", "tool", None),
        ("bug org:other", "acme", None, None),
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
    assert only is None or f":{only}" in query.lower().replace('"', "")
