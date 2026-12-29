"""Driving port: the use cases the interfaces call."""

from dataclasses import dataclass
from typing import Protocol

from pydantic import SecretStr

from app_github_mcp.modules.gateway.domain.calls import Call
from app_github_mcp.modules.gateway.domain.models import CallerToken, Readiness
from app_github_mcp.modules.gateway.domain.policy import Policy


class InvalidClientError(Exception):
    """The client is unknown, its secret is wrong, or its secret is missing here."""


@dataclass(frozen=True)
class Forward:
    """Pass the call on with ``token``."""

    token: SecretStr
    account: str
    """Whose token it is, for the log: a configured owner, or "-" for no one's."""


@dataclass(frozen=True)
class Owners:
    """Answer an owner's completion with these."""

    names: tuple[str, ...]


@dataclass(frozen=True)
class AskEach:
    """Make the call with each of these, and merge what they answer."""

    sides: tuple[Forward, ...]
    without: tuple[str, ...]
    """The accounts that can't be asked, since there is no token for them."""


@dataclass(frozen=True)
class Identity:
    """Answer who the caller is with this."""

    accounts: tuple[str, ...]
    access: str


type Outcome = Forward | Owners | AskEach | Identity


class GatewayUseCases(Protocol):
    """What the outside world can ask of this module."""

    def issue(self, client_id: str, secret: str) -> CallerToken:
        """A token for the client, if ``secret`` is its own.

        Raises:
            InvalidClientError: it isn't.
        """
        ...

    def authorise(self, token: str) -> Policy | None:
        """What the holder of ``token`` may do; None if it wasn't issued here or has expired."""
        ...

    async def route(self, policy: Policy, call: Call) -> Outcome:
        """What to do with ``call``.

        Raises:
            BadCallError: it can't be acted on.
            RefusedError: it is a tool call that this service won't pass on.
        """
        ...

    async def readiness(self) -> Readiness:
        """What works and what doesn't."""
        ...
