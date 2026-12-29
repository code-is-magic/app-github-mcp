"""The permission rules on their own: narrower or equal, never wider."""

from hypothesis import given
from hypothesis import strategies as st

from app_github_mcp.modules.github_app.domain.models import Level
from app_github_mcp.modules.github_app.domain.permissions import (
    RANK,
    differences,
    grants_something,
    narrow,
)

NAMES = st.sampled_from(["contents", "issues", "metadata", "workflows"])
LEVELS: st.SearchStrategy[Level] = st.sampled_from(["read", "write", "admin"])


@given(
    st.dictionaries(NAMES, LEVELS),
    st.dictionaries(NAMES, st.sampled_from(["read", "write", "admin", "superuser", ""])),
)
def test_the_request_is_never_wider_than_the_policy_or_the_grant(
    wanted: dict[str, Level], granted: dict[str, str]
) -> None:
    request, degraded = narrow(wanted, granted)
    for name, level in request.items():
        assert RANK[level] <= RANK[wanted[name]]
        assert RANK[level] <= RANK[granted[name]]
    # And whatever isn't as wanted is named.
    assert {name for name in wanted if request.get(name) != wanted[name]} == set(degraded)


def test_levels_intersect_to_the_lower_one() -> None:
    lowered = {"contents": "wanted write, granted read"}
    assert narrow({"contents": "write"}, {"contents": "read"}) == ({"contents": "read"}, lowered)


def test_a_higher_grant_does_not_raise_the_request() -> None:
    assert narrow({"contents": "read"}, {"contents": "write"}) == ({"contents": "read"}, {})


def test_a_missing_permission_is_dropped_and_named() -> None:
    request, degraded = narrow({"issues": "write", "contents": "write"}, {"contents": "write"})
    assert request == {"contents": "write"}
    assert degraded == {"issues": "wanted write, granted nothing"}


def test_a_granted_permission_nobody_asked_for_is_not_requested() -> None:
    granted = {"contents": "write", "workflows": "write"}
    assert narrow({"contents": "read"}, granted) == ({"contents": "read"}, {})


def test_an_unknown_granted_level_counts_as_not_granted() -> None:
    nothing = {"contents": "wanted read, granted nothing"}
    assert narrow({"contents": "read"}, {"contents": "superuser"}) == ({}, nothing)


def test_metadata_alone_is_nothing() -> None:
    assert not grants_something({"metadata": "read"})
    assert grants_something({"metadata": "read", "contents": "read"})


def test_a_token_is_compared_in_both_directions() -> None:
    asked: dict[str, Level] = {"contents": "read", "issues": "write"}
    assert differences(asked, {**asked, "metadata": "read"}) == []
    assert differences(asked, {"contents": "read"}) == ["issues: wanted write, granted nothing"]
    assert differences(asked, {**asked, "workflows": "write"}) == [
        "EXTRA write permission that was not asked for"
    ]
    assert differences({"contents": "read"}, {"contents": "secret", "secret": "secret"}) == [
        "contents: wanted read, granted an unknown level",
        "EXTRA an unknown level permission that was not asked for",
    ]
