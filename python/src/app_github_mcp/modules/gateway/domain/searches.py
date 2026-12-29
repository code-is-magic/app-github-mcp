"""Which owner a search is limited to, if its text leaves no doubt."""

import re

# -qualifier:value, a quoted phrase, or a word. A value can be quoted too.
_TOKEN = re.compile(r'(?P<not>-?)(?P<name>[A-Za-z][A-Za-z-]*):(?P<value>"[^"]*"|\S+)|"[^"]*"|\S+')
_SCOPES = {"repo", "org", "user"}
_OPERATORS = {"OR", "NOT"}  # GitHub reads them as such in capitals only


def limited_to(query: str, owner: str | None = None, repo: str | None = None) -> str | None:
    """The one owner that ``query`` is limited to, lower case; None if it isn't, or isn't surely.

    Several ``repo:``, ``org:`` and ``user:`` widen a search, so they must all name the same owner.
    Anything that could turn one around (``-org:``, ``NOT``, ``OR``, brackets, an open quote) makes
    the answer None: searching more accounts than needed loses nothing.

    Args:
        query: The search's text.
        owner: The tool's own ``owner`` argument, if it was given.
        repo: The tool's own ``repo`` argument; github-mcp-server ignores both arguments when the
            text has a ``repo:`` of its own.
    """
    if query.count('"') % 2:
        return None
    owners: set[str] = set()
    names: set[str] = set()
    for token in _TOKEN.finditer(query):
        name = (token["name"] or "").lower()
        if name in _SCOPES:
            if token["not"]:
                return None
            names.add(name)
            owners.add(token["value"].strip('"').partition("/")[0].lower())
        elif not token[0].startswith('"') and _turns_around(token[0]):
            return None
    if owner is not None and (repo is None or "repo" not in names):
        owners.add(owner.lower())
    return owners.pop() if len(owners) == 1 else None


def _turns_around(word: str) -> bool:
    return word in _OPERATORS or "(" in word or ")" in word
