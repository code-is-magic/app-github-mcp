"""Which owner a search is limited to, if its text leaves no doubt.

github-mcp-server changes some texts before GitHub gets them: ``search_issues`` loses the quotes
around free text, and the tool's own ``owner`` and ``repo`` arguments are added only when both are
there and nothing in the text looks like ``repo:``, quoted or not. So a text counts as limited only
if it is with and without its quotes.
"""

import re

from app_github_mcp.modules.gateway.domain.calls import Call

# These two take an owner beside the text.
_WITH_OWNER = {"search_issues", "search_pull_requests"}
_SCOPES = {"repo", "org", "user"}
_SCOPE = re.compile(r"(?<![A-Za-z])(repo|org|user):", re.IGNORECASE)
_QUALIFIER = re.compile(r"(?P<not>-?)(?P<name>[A-Za-z]+):(?P<value>.+)")
_QUOTED_VALUE = re.compile(r'([\w.-]+:)"([^"]*)"')
_PHRASE = re.compile(r'"[^"]*"')
_OPERATORS = {"OR", "NOT"}  # GitHub reads them as such in capitals only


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


def limited_to(query: str, owner: str | None = None, repo: str | None = None) -> str | None:
    """The one owner that ``query`` is limited to, lower case; None if it isn't, or isn't surely.

    Several ``repo:``, ``org:`` and ``user:`` widen a search, so they must all name the same owner.
    Anything that could turn one around or isn't clearly one (``-org:``, ``NOT``, ``OR``, brackets,
    quotes) makes the answer None: searching more accounts than needed loses nothing.

    Args:
        query: The search's text.
        owner: The tool's own ``owner`` argument, if it was given.
        repo: The tool's own ``repo`` argument, if it was given.
    """
    # A value's quotes stay in every search, so what is in them is one word.
    text = _QUOTED_VALUE.sub(lambda m: m[1] + "_".join(m[2].split()), query)
    if text.count('"') % 2 or any(_SCOPE.search(phrase) for phrase in _PHRASE.findall(text)):
        return None
    owners: set[str] = set()
    for word in text.replace('"', " ").split():
        found = _QUALIFIER.fullmatch(word)
        if found is not None and found["name"].lower() in _SCOPES and not found["not"]:
            owners.add(found["value"].partition("/")[0].lower())
        elif _SCOPE.search(word) or word in _OPERATORS or "(" in word or ")" in word:
            return None
    if owner and repo and not re.search(r"(^|\W)repo:\S", query):
        owners.add(owner.lower())
    return owners.pop() if len(owners) == 1 else None
