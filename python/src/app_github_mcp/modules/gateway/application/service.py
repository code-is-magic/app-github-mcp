"""Implements the use cases (``ports/inbound.py``). Framework-free: its collaborators are ports."""

import asyncio
import hashlib
import hmac
from datetime import timedelta

import structlog

from app_github_mcp.modules.common.ports.outbound import Clock
from app_github_mcp.modules.gateway.domain.models import CallerToken, IssuedToken, Readiness
from app_github_mcp.modules.gateway.domain.policy import ClientId, Policy
from app_github_mcp.modules.gateway.ports.inbound import (
    GatewayUseCases,
    InvalidClientError,
    NoTokenError,
)
from app_github_mcp.modules.gateway.ports.outbound import (
    Client,
    Clients,
    IssuedTokens,
    McpServer,
)
from app_github_mcp.modules.github_app.ports.outbound import (
    GithubAppError,
    GithubAppPort,
    InstallationToken,
)

# A GitHub token is reused while it has more than this left; GitHub issues them for an hour.
REFRESH_MARGIN = timedelta(minutes=10)
# When a client is told to come back: early enough that a lost record costs little, and always
# before the token really expires.
MAX_EXPIRES_IN = timedelta(minutes=15)
EXPIRY_SAFETY = timedelta(minutes=5)
# Compared with when the client is unknown, so that the time to refuse doesn't say which ids exist.
_NOBODYS_SECRET = "x" * 48


class GatewayService(GatewayUseCases):
    """Implements the module's use-case port (subclassed, so the type checker holds it to it)."""

    def __init__(
        self,
        clients: Clients,
        github: GithubAppPort,
        issued: IssuedTokens,
        server: McpServer,
        clock: Clock,
    ) -> None:
        self._clients = clients
        self._github = github
        self._issued = issued
        self._server = server
        self._clock = clock
        self._tokens: dict[ClientId, InstallationToken] = {}
        self._locks = {client_id: asyncio.Lock() for client_id in clients.ready}

    async def issue(self, client_id: str, secret: str) -> CallerToken:
        client = self._authenticate(client_id, secret)
        token = await self._current_token(client)
        remaining = token.expires_at - self._clock.now() - EXPIRY_SAFETY
        expires_in = max(1, int(min(MAX_EXPIRES_IN, remaining).total_seconds()))
        return CallerToken(token=token.token, expires_in=expires_in)

    def authorise(self, token: str) -> Policy | None:
        issued = self._issued.find(token, self._clock.now())
        client = self._clients.ready.get(issued.client_id) if issued is not None else None
        if issued is None or client is None or issued.identity != self._identity(client):
            return None  # the last: the service was started again with another account or App
        return client.policy

    async def readiness(self) -> Readiness:
        answers = await self._server.answers()
        degraded = {
            client_id: token.degraded
            for client_id, token in sorted(self._tokens.items())
            if token.degraded
        }
        status = "ok-degraded" if degraded else "ok"
        return Readiness(
            status=status if answers and not self._clients.missing else "degraded",
            clients=tuple(sorted(self._clients.ready)),
            missing_secrets=self._clients.missing,
            upstream="ok" if answers else "unreachable",
            degraded_permissions=degraded,
        )

    def _authenticate(self, client_id: str, secret: str) -> Client:
        found = next(
            (
                known
                for known in self._clients.ready.values()
                if known.policy.client_id == client_id
            ),
            None,
        )
        expected = found.secret.get_secret_value() if found is not None else _NOBODYS_SECRET
        same = hmac.compare_digest(_digest(secret), _digest(expected))
        if found is None or not same:
            raise InvalidClientError
        return found

    def _identity(self, client: Client) -> str:
        return f"{self._clients.owner.lower()}/{client.app.app_id}"

    async def _current_token(self, client: Client) -> InstallationToken:
        """The client's token: the one it has, or a new one when that is about to expire.

        Raises:
            NoTokenError: a new one was needed, and GitHub gave none.
        """
        client_id = client.policy.client_id
        log = structlog.get_logger(__name__).bind(client=client_id)
        async with self._locks[client_id]:
            now = self._clock.now()
            token = self._tokens.get(client_id)
            if token is not None and token.expires_at - now > REFRESH_MARGIN:
                return token
            try:
                token = await self._github.mint(
                    client.app, self._clients.owner, client.policy.permissions
                )
            except GithubAppError as error:
                log.warning("no token from GitHub", reason=str(error))
                raise NoTokenError from None
            if token.degraded:
                log.warning("the App's installation lacks permissions", lacking=token.degraded)
            self._tokens[client_id] = token
            record = IssuedToken(
                client_id=client_id,
                identity=self._identity(client),
                expires_at=token.expires_at,
            )
            self._issued.add(token.token.get_secret_value(), record, now)
            return token


def _digest(secret: str) -> bytes:
    """Of one length whatever the secret's, so that comparing two takes as long for any."""
    return hashlib.sha256(secret.encode()).digest()
