"""GitHub's tokens: one for each client on each account, minted when needed and reused."""

import asyncio
from collections import defaultdict
from datetime import datetime, timedelta

import structlog

from app_github_mcp.modules.common.ports.outbound import Clock
from app_github_mcp.modules.gateway.domain.policy import ClientId, Policy
from app_github_mcp.modules.gateway.ports.outbound import Account
from app_github_mcp.modules.github_app.ports.outbound import (
    GithubAppError,
    GithubAppPort,
    InstallationToken,
)

# A token is reused while it has more than this left; GitHub issues them for an hour.
REFRESH_MARGIN = timedelta(minutes=10)
# After a failure GitHub is left alone for this long, so that calls to a broken account fail fast.
RETRY_AFTER = timedelta(seconds=30)


class NoTokenError(Exception):
    """GitHub gave no usable token for the client on this account."""


class AppTokens:
    """Mints and keeps the tokens. One account failing never touches another's."""

    def __init__(self, github: GithubAppPort, clock: Clock) -> None:
        self._github = github
        self._clock = clock
        self._tokens: dict[tuple[ClientId, str], InstallationToken] = {}
        self._failed: dict[tuple[ClientId, str], datetime] = {}
        self._locks: defaultdict[tuple[ClientId, str], asyncio.Lock] = defaultdict(asyncio.Lock)

    async def get(self, policy: Policy, account: Account) -> InstallationToken:
        """The client's token for ``account``: the one there is, or a new one if that runs out.

        Raises:
            NoTokenError: a new one was needed, and there is none.
        """
        key = (policy.client_id, account.owner)
        async with self._locks[key]:
            now = self._clock.now()
            token = self._tokens.get(key)
            if token is not None and token.expires_at - now > REFRESH_MARGIN:
                return token
            failed = self._failed.get(key)
            app = account.apps.get(policy.client_id)
            if app is None or (failed is not None and now - failed < RETRY_AFTER):
                raise NoTokenError(account.owner)
            log = structlog.get_logger(__name__).bind(client=policy.client_id, owner=account.owner)
            try:
                token = await self._github.mint(app, account.owner, policy.permissions)
            except GithubAppError as error:
                log.warning("no token from GitHub", reason=str(error))
                self._failed[key] = now
                raise NoTokenError(account.owner) from None
            if token.degraded:
                log.warning("the App's installation lacks permissions", lacking=token.degraded)
            self._failed.pop(key, None)
            self._tokens[key] = token
            return token
