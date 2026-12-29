"""The port over GitHub's REST API: App JWT, the owner's installation, a narrowed token."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx2
from pydantic import AwareDatetime, BaseModel, ConfigDict, SecretStr, TypeAdapter

from app_github_mcp.modules.common.ports.outbound import Clock
from app_github_mcp.modules.github_app.adapters.signing import app_jwt
from app_github_mcp.modules.github_app.domain.models import (
    App,
    InstallationToken,
    Level,
    Permissions,
)
from app_github_mcp.modules.github_app.domain.permissions import (
    differences,
    grants_something,
    narrow,
)
from app_github_mcp.modules.github_app.ports.outbound import (
    ERRORS,
    GithubAppError,
    GithubAppNotFoundError,
    GithubAppPort,
    GithubAppRejectedError,
)
from app_github_mcp.modules.github_app.settings import GithubAppSettings
from app_github_mcp.outbound.http import make_client, translate

API_VERSION = "2022-11-28"
PAGE = 100
# How long an installation's permissions are trusted before they are read again: its owner accepting
# an App's new permissions shows within this.
GRANT_TTL = timedelta(minutes=10)


class _Answer(BaseModel):
    """An answer of GitHub's. Its errors never quote it: one holds a token."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)


class _Account(_Answer):
    login: str = ""


class _Installation(_Answer):
    id: int
    account: _Account | None = None
    permissions: dict[str, str] = {}


class _Token(_Answer):
    token: SecretStr
    expires_at: AwareDatetime
    permissions: dict[str, str] = {}


_INSTALLATIONS = TypeAdapter(list[_Installation])


@dataclass
class _Known:
    """What was last read about one App on one account."""

    installation: int
    permissions: dict[str, str] = field(default_factory=dict)
    read_at: datetime | None = None


class GithubAppHttp(GithubAppPort):
    """Mints tokens over HTTP, remembering each App's installation on each account."""

    def __init__(
        self,
        settings: GithubAppSettings,
        clock: Clock,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        """Talk to ``settings.base_url``; ``transport`` replaces the network in tests."""
        self._settings = settings
        self._clock = clock
        self._transport = transport
        self._known: dict[tuple[str, str], _Known] = {}

    async def mint(
        self, app: App, owner: str, permissions: Permissions | None
    ) -> InstallationToken:
        try:
            return await self._mint(app, owner, permissions)
        except GithubAppError:
            # The App may have been reinstalled, or hold less than it did: read both again.
            self._known.pop((app.slug, owner.lower()), None)
            raise

    async def _mint(
        self, app: App, owner: str, permissions: Permissions | None
    ) -> InstallationToken:
        async with self._client(app) as client, translate(ERRORS):
            known = await self._installation(client, app, owner)
            asked: dict[str, Level] | None = None
            degraded: dict[str, str] = {}
            if permissions is not None:
                await self._read_grant(client, known)
                asked, degraded = narrow(permissions, known.permissions)
                if not grants_something(asked):
                    msg = f"the installation of {app.slug} holds none of the permissions asked for"
                    raise GithubAppRejectedError(msg)
            response = await client.post(
                f"/app/installations/{known.installation}/access_tokens",
                json={} if asked is None else {"permissions": asked},
            )
            response.raise_for_status()
            token = _Token.model_validate_json(response.content)
        _check(app, asked, token.permissions)
        return InstallationToken(token=token.token, expires_at=token.expires_at, degraded=degraded)

    def _client(self, app: App) -> httpx2.AsyncClient:
        return make_client(
            self._settings.base_url,
            headers={
                "Authorization": f"Bearer {app_jwt(app, self._clock.now())}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
            },
            transport=self._transport,
        )

    async def _installation(self, client: httpx2.AsyncClient, app: App, owner: str) -> _Known:
        key = (app.slug, owner.lower())
        if key in self._known:
            return self._known[key]
        response = await client.get("/app/installations", params={"per_page": PAGE})
        response.raise_for_status()
        installations = _INSTALLATIONS.validate_json(response.content)
        if len(installations) >= PAGE:
            msg = f"{app.slug} has {PAGE} installations or more: too many to look through"
            raise GithubAppError(msg)
        ids = [
            found.id
            for found in installations
            if found.account is not None and found.account.login.lower() == owner.lower()
        ]
        if len(ids) != 1:
            msg = f"{app.slug} has {len(ids)} installations on {owner}, not one"
            raise GithubAppNotFoundError(msg)
        return self._known.setdefault(key, _Known(ids[0]))

    async def _read_grant(self, client: httpx2.AsyncClient, known: _Known) -> None:
        now = self._clock.now()
        if known.read_at is not None and now - known.read_at < GRANT_TTL:
            return
        response = await client.get(f"/app/installations/{known.installation}")
        response.raise_for_status()
        known.permissions = _Installation.model_validate_json(response.content).permissions
        known.read_at = now


def _check(app: App, asked: Permissions | None, granted: dict[str, str]) -> None:
    """Refuse a token whose permissions aren't exactly the ones asked for.

    Raises:
        GithubAppRejectedError: they differ, or there are none.
    """
    if not granted:
        msg = f"the token for {app.slug} carries no permissions: discarded"
        raise GithubAppRejectedError(msg)
    problems = differences(asked, granted) if asked is not None else []
    if problems:
        msg = (
            f"the token for {app.slug} differs from the request ({'; '.join(problems)}): discarded"
        )
        raise GithubAppRejectedError(msg)
