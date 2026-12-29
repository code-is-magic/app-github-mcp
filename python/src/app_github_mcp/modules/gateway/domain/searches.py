"""Which owner a search is limited to, if its text leaves no doubt.

github-mcp-server and GitHub each read a search's text in their own way, and differently for each
tool: some drop quotes, some know brackets and ``OR``. This doesn't imitate them. It recognises one
plain form, a qualifier that stands alone as a word, and calls everything else unclear: then all
accounts are searched, which loses nothing.
"""

import re

from app_github_mcp.modules.gateway.domain.calls import Call

# The two tools that have ``owner`` and ``repo`` arguments; the others ignore them.
_WITH_OWNER = {"search_issues", "search_pull_requests"}
_SCOPE = re.compile(r"(?<![A-Za-z])(repo|org|user):", re.IGNORECASE)
_NAME = r"(?P<owner>[A-Za-z0-9][A-Za-z0-9_-]*)"
_CLEAR = re.compile(
    rf"((org|user):{_NAME}|repo:(?P<of>[A-Za-z0-9][A-Za-z0-9_-]*)/[A-Za-z0-9._-]+)",
    re.ASCII | re.IGNORECASE,
)
# What could turn a qualifier around or add an alternative, wherever it is.
_UNCLEAR = re.compile(r"[()]|\bOR\b|\bNOT\b")


def scoped(call: Call) -> Call:
    """``call``, truly limited to its ``owner`` argument.

    github-mcp-server ignores that argument without a ``repo`` beside it, and would search all that
    the token can see.
    """
    arguments = call.arguments
    query, owner = arguments.get("query"), arguments.get("owner")
    if call.tool not in _WITH_OWNER or arguments.get("repo"):
        return call
    if not (isinstance(query, str) and query and isinstance(owner, str) and owner):
        return call
    limited = f"user:{owner} {query}"
    if _SCOPE.search(query) or limited_to(limited) != owner.lower():
        return call  # the text decides
    return call.with_arguments(query=limited)


def owner_beside(call: Call) -> str | None:
    """The owner that github-mcp-server adds to the text of ``call`` itself, if it does."""
    owner, repo = call.arguments.get("owner"), call.arguments.get("repo")
    if call.tool in _WITH_OWNER and isinstance(owner, str) and owner and repo:
        return owner
    return None


def limited_to(query: str, beside: str | None = None) -> str | None:
    """The one owner that a search is limited to, lower case; None if it isn't, or isn't surely.

    Args:
        query: The search's text. Several qualifiers widen it, so all must name the same owner.
        beside: The owner that is added to it (``owner_beside``). It has to agree too: whether it
            really is added depends on the text.
    """
    if _UNCLEAR.search(query):
        return None
    if '"' in query:
        # What is in quotes can be a phrase or lose its quotes, so no qualifier may be near them.
        # The quotes stay in place of a phrase, so that a word touching one isn't a clear one.
        parts = query.split('"')
        if len(parts) % 2 == 0 or any(_SCOPE.search(phrase) for phrase in parts[1::2]):
            return None
        query = '"'.join(parts[::2])
    owners = {beside.lower()} if beside is not None else set[str]()
    for word in re.split(r"[ \t\r\n]+", query):
        clear = _CLEAR.fullmatch(word)
        if clear is not None:
            owners.add((clear["owner"] or clear["of"]).lower())
        elif _SCOPE.search(word):
            return None
    return owners.pop() if len(owners) == 1 else None
