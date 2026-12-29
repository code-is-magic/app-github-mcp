"""Which owner a search is limited to, if its text leaves no doubt.

github-mcp-server and GitHub each read a search's text in their own way, and differently for each
tool: some drop quotes, some know brackets and ``OR``. This doesn't imitate them. It recognises one
plain form, a qualifier that stands alone as a word, and calls everything else unclear: then all
accounts are searched, which loses nothing.
"""

import re
import unicodedata

from app_github_mcp.modules.gateway.domain.calls import Call, RefusedError

# The two tools that have ``owner`` and ``repo`` arguments; the others ignore them.
_WITH_OWNER = {"search_issues", "search_pull_requests"}
_SCOPE = re.compile(r"(?<![A-Za-z])(repo|org|user):", re.IGNORECASE)
_NAME = r"(?P<owner>[A-Za-z0-9][A-Za-z0-9_-]*)"
_CLEAR = re.compile(
    rf"((org|user):{_NAME}|repo:(?P<of>[A-Za-z0-9][A-Za-z0-9_-]*)/[A-Za-z0-9._-]+)",
    re.ASCII | re.IGNORECASE,
)
# What could turn a qualifier around, add an alternative or make it part of something else, wherever
# it is: brackets, operators, an escaped quote, the start of a regular expression.
# GitHub takes "or" and "not" in lower case for plain words.
_UNCLEAR = re.compile(r"[()|\\]|\b(OR|NOT)\b|(^|[ :-])/")
# What makes a search find things outside the owner in front of it: "user:a x OR y".
_ALTERNATIVE = re.compile(r"\bOR\b|\|")
# The qualifiers that only ever narrow a search. One that isn't here might name an owner.
_NARROWING = frozenset(
    [
        "archived",
        "assignee",
        "author",
        "author-date",
        "author-email",
        "author-name",
        "base",
        "closed",
        "comments",
        "commenter",
        "committer",
        "committer-date",
        "committer-email",
        "committer-name",
        "created",
        "draft",
        "extension",
        "filename",
        "followers",
        "fork",
        "forks",
        "hash",
        "head",
        "in",
        "interactions",
        "involves",
        "is",
        "label",
        "language",
        "license",
        "linked",
        "mentions",
        "merge",
        "merged",
        "milestone",
        "no",
        "parent",
        "path",
        "pushed",
        "reactions",
        "reason",
        "review",
        "review-requested",
        "reviewed-by",
        "sha",
        "size",
        "stars",
        "state",
        "status",
        "topic",
        "topics",
        "tree",
        "type",
        "updated",
    ]
)


def scoped(call: Call) -> Call:
    """``call``, truly limited to its ``owner`` argument.

    github-mcp-server ignores that argument without a ``repo`` beside it or with a ``repo:`` in the
    text, and would search all that the token can see.

    Raises:
        RefusedError: the text can't be limited to that owner.
    """
    arguments = call.arguments
    query, owner = arguments.get("query"), arguments.get("owner")
    if call.tool not in _WITH_OWNER:
        return call
    if arguments.get("repo") and not owner:
        text = "'repo' needs the 'owner' beside it"  # github-mcp-server would ignore it
        raise RefusedError(text)
    if not (isinstance(query, str) and query and isinstance(owner, str) and owner):
        return call
    if _ALTERNATIVE.search(query):
        text = "with OR in the text, leave 'owner' out and write user:NAME into every alternative"
        raise RefusedError(text)
    if _SCOPE.search(query):
        if limited_to(query, owner) != owner.lower():
            text = "the text has a repo:, org: or user: of its own: leave 'owner' out"
            raise RefusedError(text)
        return call
    return call if arguments.get("repo") else call.with_arguments(query=f"user:{owner} {query}")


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
    if _UNCLEAR.search(query) or any(_is_odd(character) for character in query):
        return None
    if '"' in query:
        # What is in quotes can be a phrase or lose its quotes, so no qualifier may be near them.
        # The quotes stay in place of a phrase, so that a word touching one isn't a clear one.
        parts = query.split('"')
        if len(parts) % 2 == 0 or any(_SCOPE.search(phrase) for phrase in parts[1::2]):
            return None
        query = '"'.join(parts[::2])
    owners = {beside.lower()} if beside is not None else set[str]()
    for word in query.split(" "):
        clear = _CLEAR.fullmatch(word)
        if clear is not None:
            owners.add((clear["owner"] or clear["of"]).lower())
        elif _SCOPE.search(word) or not _narrows(word):
            return None
    return owners.pop() if len(owners) == 1 else None


def _narrows(word: str) -> bool:
    """Whether it is plain text or a qualifier known to only narrow a search."""
    name, colon, _ = word.partition(":")
    return not colon or name.removeprefix("-").lower() in _NARROWING


def _is_odd(character: str) -> bool:
    """Whether it is something that others might take for a space, a quote or nothing at all."""
    if character.isascii():
        return not character.isprintable()
    return unicodedata.category(character)[0] not in "LMN"  # letters, marks and numbers
