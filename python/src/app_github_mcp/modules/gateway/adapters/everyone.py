"""A call about what any account can have: asked once for each, answered once."""

import asyncio
import re
from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app_github_mcp.modules.gateway.adapters.mcp_server import Answer, NoAnswerError
from app_github_mcp.modules.gateway.domain.calls import Call, RefusedError
from app_github_mcp.modules.gateway.domain.merging import Side, merged, page_of, prepared
from app_github_mcp.modules.gateway.ports.inbound import AskEach, Forward

NO_TOKEN = "GitHub gave this server no token for it"  # ruff: ignore[hardcoded-password-string] says there is none
# How github-mcp-server words an answer of GitHub that is an error: the request, then the status.
_STATUS = re.compile(r"https://\S+: (?P<status>[45]\d\d) (?P<rest>.*)", re.DOTALL)

type Ask = Callable[[Call, Forward], Awaitable[Answer]]


class _Content(BaseModel):
    text: str = ""


class _ToolResult(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    content: list[_Content] = []
    is_error: bool = Field(default=False, alias="isError")


async def ask_each(call: Call, plan: AskEach, ask: Ask) -> str:
    """The merged answer.

    Raises:
        BadCallError: its paging isn't a number.
        RefusedError: no account gave an answer; it says why for each.
    """
    asked = prepared(call)
    sides = await asyncio.gather(*(_side(asked, side, ask) for side in plan.sides))
    sides += [Side(account, problem=NO_TOKEN) for account in plan.without]
    if all(side.page is None for side in sides):
        reasons = "; ".join(f"{side.account}: {side.problem}" for side in sides)
        text = f"it failed for every account. {reasons}"
        raise RefusedError(text)
    return merged(call, sides)


async def _side(call: Call, side: Forward, ask: Ask) -> Side:
    try:
        answer = await ask(call, side)
    except NoAnswerError as error:
        return Side(side.account, problem=str(error))
    if answer.error is not None:
        return Side(side.account, problem=reason(answer.error.message))
    try:
        result = _ToolResult.model_validate(answer.result)
        text = "".join(part.text for part in result.content)
        if result.is_error:
            return Side(side.account, problem=reason(text))
        return Side(side.account, page_of(call, text))
    except ValidationError:
        return Side(side.account, problem="github-mcp-server's answer is not of the expected kind")


def reason(text: str) -> str:
    """Why github-mcp-server failed, in this service's words: its own repeat the search's text."""
    if "Resource not accessible by integration" in text:
        return "the account's GitHub App lacks a permission for it"
    found = _STATUS.search(text)
    if found is None:
        return "github-mcp-server could not do it"
    limit = " (rate limit)" if "rate limit" in found["rest"].lower() else ""
    return f"GitHub answered with HTTP status {found['status']}{limit}"
