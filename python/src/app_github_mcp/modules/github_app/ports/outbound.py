"""The port: what features ask of GitHub's App API, and how it fails.

Features import this file only. Every implementation, the tests' fake included, passes the contract
suite in ``tests/modules/github_app/contract.py``.
"""

from typing import Protocol

from app_github_mcp.modules.github_app.domain.models import (
    App,
    InstallationToken,
    Level,
    Permissions,
)
from app_github_mcp.outbound.errors import (
    Errors,
    NotFoundError,
    OutboundError,
    RejectedError,
    UnavailableError,
)

__all__ = [
    "ERRORS",
    "App",
    "GithubAppError",
    "GithubAppNotFoundError",
    "GithubAppPort",
    "GithubAppRejectedError",
    "GithubAppUnavailableError",
    "InstallationToken",
    "Level",
    "Permissions",
]


class GithubAppError(OutboundError):
    """No usable token. The message never holds a token or a key: it is safe to log."""


class GithubAppNotFoundError(GithubAppError, NotFoundError):
    """The App isn't installed on that account."""


class GithubAppUnavailableError(GithubAppError, UnavailableError):
    """GitHub didn't answer in time or is down: retry later."""


class GithubAppRejectedError(GithubAppError, RejectedError):
    """GitHub refused, or granted something other than what was asked for."""


ERRORS = Errors(
    base=GithubAppError,
    not_found=GithubAppNotFoundError,
    unavailable=GithubAppUnavailableError,
    rejected=GithubAppRejectedError,
)


class GithubAppPort(Protocol):
    """Mints installation tokens; raises only this port's errors."""

    async def mint(
        self, app: App, owner: str, permissions: Permissions | None
    ) -> InstallationToken:
        """A new token for ``app``'s installation on ``owner``.

        It carries ``permissions`` narrowed to what the installation holds, and exactly those: a
        token that differs in either direction is discarded. ``None`` asks for everything the
        installation holds.
        """
        ...
