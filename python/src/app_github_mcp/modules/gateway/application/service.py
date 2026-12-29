"""Implements the use cases (``ports/inbound.py``). Framework-free: its collaborators are ports."""

import asyncio
import hmac
from collections.abc import Mapping

from pydantic import SecretStr

from app_github_mcp.modules.common.ports.outbound import Clock
from app_github_mcp.modules.gateway.application import caller_tokens
from app_github_mcp.modules.gateway.application.app_tokens import AppTokens, NoTokenError
from app_github_mcp.modules.gateway.domain.calls import Call, RefusedError
from app_github_mcp.modules.gateway.domain.models import AccountHealth, CallerToken, Readiness
from app_github_mcp.modules.gateway.domain.policy import POLICIES, ClientId, Policy
from app_github_mcp.modules.gateway.domain.routing import (
    CompleteOwner,
    Everyone,
    Myself,
    NoOwner,
    Owned,
    target,
)
from app_github_mcp.modules.gateway.ports.inbound import (
    AskEach,
    Forward,
    GatewayUseCases,
    Identity,
    InvalidClientError,
    Outcome,
    Owners,
)
from app_github_mcp.modules.gateway.ports.outbound import Account, Deployment, McpServer
from app_github_mcp.modules.github_app.ports.outbound import GithubAppPort, InstallationToken

# Compared with when the client is unknown, so that the time to refuse doesn't say which ids exist.
_NOBODYS_SECRET = SecretStr("x" * 48)
# github-mcp-server wants a token shaped like GitHub's even for what needs none. Not a real one.
NO_TOKEN = Forward(SecretStr("ghs_" + "0" * 36), account="-")

_ACCESS: Mapping[ClientId, str] = {
    "github_readonly": "read only",
    "github": "read; write contents, issues, pull requests and Actions",
    "github_admin": "everything that each account's GitHub App may do",
}


class GatewayService(GatewayUseCases):
    """Implements the module's use-case port (subclassed, so the type checker holds it to it)."""

    def __init__(
        self, deployment: Deployment, github: GithubAppPort, server: McpServer, clock: Clock
    ) -> None:
        self._secrets = deployment.secrets
        self._accounts = {account.owner.lower(): account for account in deployment.accounts}
        self._missing = deployment.missing
        self._tokens = AppTokens(github, clock)
        self._server = server
        self._clock = clock

    def issue(self, client_id: str, secret: str) -> CallerToken:
        known = next((known for known in self._secrets if known == client_id), None)
        expected = self._secrets[known] if known is not None else _NOBODYS_SECRET
        same = hmac.compare_digest(secret.encode(), expected.get_secret_value().encode())
        if known is None or not same:
            raise InvalidClientError
        return caller_tokens.issue(known, expected, self._clock.now())

    def authorise(self, token: str) -> Policy | None:
        client_id = caller_tokens.holder(token, self._secrets, self._clock.now())
        return POLICIES[client_id] if client_id is not None else None

    async def route(self, policy: Policy, call: Call) -> Outcome:
        match target(call, policy):
            case NoOwner():
                return NO_TOKEN
            case Owned(owner, writes):
                return await self._for_owner(policy, owner, writes=writes)
            case CompleteOwner(prefix):
                names = (account.owner for account in self._accounts.values())
                chosen = [name for name in names if name.lower().startswith(prefix.lower())]
                return Owners(tuple(chosen))
            case Everyone():
                return await self._for_everyone(policy)
            case Myself():
                names = tuple(account.owner for account in self._accounts.values())
                return Identity(names, _ACCESS[policy.client_id])

    async def readiness(self) -> Readiness:
        clients = [POLICIES[client_id] for client_id in self._secrets]
        checks = asyncio.gather(
            *(
                self._health(policy, account)
                for account in self._accounts.values()
                for policy in clients
            )
        )
        answers, checked = await asyncio.gather(self._server.answers(), checks)
        accounts: dict[str, dict[ClientId, AccountHealth]] = {
            account.owner: {} for account in self._accounts.values()
        }
        for owner, policy, health in checked:
            accounts[owner][policy.client_id] = health
        states = {health.status for _, _, health in checked}
        if not answers or self._missing or states == {"no token"}:
            status = "down"
        else:
            status = "ok" if states == {"ok"} else "degraded"
        return Readiness(
            status=status,
            upstream="ok" if answers else "unreachable",
            missing_files=self._missing,
            accounts=accounts,
        )

    async def _health(self, policy: Policy, account: Account) -> tuple[str, Policy, AccountHealth]:
        try:
            token = await self._tokens.get(policy, account)
        except NoTokenError:
            health = AccountHealth(status="no token")
        else:
            status = "lacks permissions" if token.degraded else "ok"
            health = AccountHealth(status=status, lacking=token.degraded)
        return account.owner, policy, health

    async def _for_owner(self, policy: Policy, owner: str, *, writes: bool) -> Forward:
        account = self._accounts.get(owner.lower())
        if account is None:
            return await self._for_stranger(policy, owner, writes=writes)
        try:
            token = await self._tokens.get(policy, account)
        except NoTokenError:
            text = (
                f"no access to {account.owner} right now: GitHub gave this server no token for it"
            )
            raise RefusedError(text) from None
        return Forward(token.token, account.owner)

    async def _for_everyone(self, policy: Policy) -> Forward | AskEach:
        """Ask with every account's token.

        Raises:
            RefusedError: there is none.
        """
        accounts = tuple(self._accounts.values())
        if len(accounts) == 1:
            return await self._for_owner(policy, accounts[0].owner, writes=False)
        tokens = await asyncio.gather(*(self._token_or_none(policy, a) for a in accounts))
        found = list(zip(accounts, tokens, strict=True))
        sides = tuple(Forward(t.token, a.owner) for a, t in found if t is not None)
        without = tuple(a.owner for a, t in found if t is None)
        if not sides:
            text = "no account can be asked right now: GitHub gave this server no token"
            raise RefusedError(text)
        return AskEach(sides, without)

    async def _token_or_none(self, policy: Policy, account: Account) -> InstallationToken | None:
        try:
            return await self._tokens.get(policy, account)
        except NoTokenError:
            return None  # logged where it failed; the answer says that the account is missing

    async def _for_stranger(self, policy: Policy, owner: str, *, writes: bool) -> Forward:
        """Read what is public of an account that isn't configured, with any token that works.

        Raises:
            RefusedError: the call writes, or there is no such token.
        """
        if writes:
            text = f"{owner} can only be read: this server writes to {self._covered()} alone"
            raise RefusedError(text)
        for account in self._accounts.values():
            try:
                token = await self._tokens.get(policy, account)
            except NoTokenError:
                continue  # logged where it failed; the next account may work
            return Forward(token.token, account.owner)
        text = f"{owner} can't be read right now: GitHub gave this server no token"
        raise RefusedError(text)

    def _covered(self) -> str:
        return ", ".join(account.owner for account in self._accounts.values())
