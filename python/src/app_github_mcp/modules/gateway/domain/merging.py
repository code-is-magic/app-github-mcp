"""One answer out of several accounts', that says what it is and what it lacks."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import chain, zip_longest

from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter

from app_github_mcp.modules.gateway.domain.calls import Call

# What tells one result from another. A public one is found through every account.
_IDENTITY: Mapping[str, tuple[str, ...]] = {
    "get_teams": ("org",),
    "search_code": ("repository", "path"),
    "search_commits": ("html_url",),
    "search_issues": ("html_url",),
    "search_pull_requests": ("html_url",),
    "search_repositories": ("full_name",),
    "search_users": ("login",),
}
# How far GitHub lets anyone page, however many results there are.
_REACHABLE = 1000
_PER_PAGE = 30  # unless the caller says otherwise


class Page(BaseModel):
    """What github-mcp-server answers to a search; of another call's answer, only ``items``."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    total_count: int = 0
    incomplete_results: bool = False
    items: list[dict[str, JsonValue]] | None = None


@dataclass(frozen=True)
class Side:
    """One account's part: a page, or why there is none."""

    account: str
    page: Page | None = None
    problem: str = ""


_ITEMS = TypeAdapter(list[dict[str, JsonValue]] | None)


def page_of(call: Call, text: str) -> Page:
    """One account's answer to ``call``.

    Raises:
        ValidationError: it is something else.
    """
    if _is_search(call):
        return Page.model_validate_json(text)
    return Page(items=_ITEMS.validate_json(text))


def widened(call: Call) -> Call:
    """``call``, asking for what tells its results apart too if it asks for certain fields only."""
    fields = _fields(call)
    if not fields:
        return call
    lacking = [name for name in _IDENTITY[call.tool or ""] if name not in fields]
    return call.with_arguments(fields=[*fields, *lacking])


def merged(call: Call, sides: Sequence[Side]) -> str:
    """The answer to ``call``: every side's results, each once, and an account of the sides."""
    found = [(side.account, side.page) for side in sides if side.page is not None]
    pages = [page.items or [] for _, page in found]
    if not _is_search(call):  # the account that sees more of an organisation's teams is the one
        pages = [sorted(chain(*pages), key=lambda item: -_length(item.get("teams")))]
    answer = {
        "note": " ".join([*_gaps(sides), *_advice(call, [account for account, _ in found])]),
        "accounts": [_summary(call, side) for side in sides],
        "items": _distinct(call, pages),
    }
    return json.dumps(answer, ensure_ascii=False)


def _gaps(sides: Sequence[Side]) -> list[str]:
    missing = [
        f"INCOMPLETE: nothing from {side.account} is here, because asking it failed."
        for side in sides
        if side.page is None
    ]
    cut = [
        f"INCOMPLETE: GitHub ran out of time in {side.account}'s search and left results out."
        for side in sides
        if side.page is not None and side.page.incomplete_results
    ]
    return [*missing, *cut]


def _advice(call: Call, accounts: Sequence[str]) -> list[str]:
    asked = f"Asked separately with the access of {' and '.join(accounts)}."
    if not _is_search(call):
        return [asked, "What none of them can see is not here."]
    return [
        asked,
        "Each total_count includes public results that the others count too: never add them up.",
        "page and perPage apply to each account, items alternate between the accounts' own orders,",
        "and a public result can come again on another page.",
    ]


def _summary(call: Call, side: Side) -> dict[str, JsonValue]:
    if side.page is None:
        return {"account": side.account, "error": side.problem}
    if not _is_search(call):
        return {"account": side.account, "returned": len(side.page.items or [])}
    seen = _number(call, "page", 1) * _number(call, "perPage", _PER_PAGE)
    return {
        "account": side.account,
        "total_count": side.page.total_count,
        "returned": len(side.page.items or []),
        "more_pages": min(side.page.total_count, _REACHABLE) > seen,
    }


def _distinct(
    call: Call, pages: Sequence[Sequence[dict[str, JsonValue]]]
) -> list[dict[str, JsonValue]]:
    identity, fields = _IDENTITY[call.tool or ""], _fields(call)
    seen: set[str] = set()
    items: list[dict[str, JsonValue]] = []
    for item in chain.from_iterable(zip_longest(*pages)):
        if item is None:
            continue
        values = [item.get(name) for name in identity]
        if None not in values:  # else nobody can tell: better twice than not at all
            key = json.dumps(values).lower()
            if key in seen:
                continue
            seen.add(key)
        items.append({k: v for k, v in item.items() if k in fields} if fields else item)
    return items


def _fields(call: Call) -> list[JsonValue]:
    fields = call.arguments.get("fields")
    return fields if isinstance(fields, list) else []


def _is_search(call: Call) -> bool:
    return call.tool != "get_teams"


def _length(value: JsonValue) -> int:
    return len(value) if isinstance(value, list) else 0


def _number(call: Call, name: str, default: int) -> int:
    value = call.arguments.get(name)
    return int(value) if isinstance(value, int | float) else default
