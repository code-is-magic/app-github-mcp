"""Driving port: the use cases the interfaces call."""

from typing import Protocol

from app_github_mcp.modules.gateway.domain.models import CallerToken, Readiness
from app_github_mcp.modules.gateway.domain.policy import Policy


class InvalidClientError(Exception):
    """The client is unknown, its secret is wrong, or its secrets are missing here."""


class NoTokenError(Exception):
    """GitHub gave no usable token for the client."""


class GatewayUseCases(Protocol):
    """What the outside world can ask of this module."""

    async def issue(self, client_id: str, secret: str) -> CallerToken:
        """A token for the client, if ``secret`` is its own.

        Raises:
            InvalidClientError: it isn't.
            NoTokenError: it is, and GitHub gave no token.
        """
        ...

    def authorise(self, token: str) -> Policy | None:
        """What the holder of ``token`` may do; None if it wasn't issued here or has expired."""
        ...

    async def readiness(self) -> Readiness:
        """What works and what doesn't."""
        ...
