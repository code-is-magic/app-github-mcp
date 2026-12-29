"""Stand-ins for GitHub, for tests only: the port in memory, and the API it is implemented over."""

import json
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cache

import httpx2
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from pydantic import SecretStr

from app_github_mcp.modules.github_app.domain.permissions import grants_something, narrow
from app_github_mcp.modules.github_app.ports.outbound import (
    App,
    GithubAppNotFoundError,
    GithubAppPort,
    GithubAppRejectedError,
    InstallationToken,
    Permissions,
)
from tests.conftest import NOW

LIFETIME = timedelta(hours=1)


@cache
def signing_key() -> rsa.RSAPrivateKey:
    """One made-up key for the whole run: making one is slow."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@cache
def pem() -> str:
    return signing_key().private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()


def an_app(slug: str = "example-app", app_id: str = "101") -> App:
    return App(slug=slug, app_id=app_id, private_key=SecretStr(pem()))


class FakeGithubApp(GithubAppPort):
    """The port over a dict of what each App holds on each account."""

    def __init__(self, held: dict[tuple[str, str], Permissions]) -> None:
        self.held = held
        self.minted = 0

    async def mint(
        self, app: App, owner: str, permissions: Permissions | None
    ) -> InstallationToken:
        held = self.held.get((app.slug, owner.lower()))
        if held is None:
            raise GithubAppNotFoundError(app.slug)
        asked, degraded = narrow(permissions, held) if permissions is not None else (held, {})
        if not grants_something(asked):
            raise GithubAppRejectedError(app.slug)
        self.minted += 1
        return InstallationToken(
            token=SecretStr(f"ghs_{app.slug}_{self.minted}"),
            expires_at=NOW + LIFETIME,
            degraded=degraded,
        )


@dataclass
class Mint:
    """One request for a token, as GitHub got it."""

    app_id: str
    path: str
    body: dict[str, dict[str, str]]


@dataclass
class GithubApi:
    """GitHub's App endpoints, for ``httpx2.MockTransport(api.handler)``.

    It grants what was asked unless told otherwise, and like GitHub refuses a JWT that wasn't signed
    with the App's key. A token's text has the number of the installation it is for.
    """

    installations: dict[str, dict[str, int]]
    """Per App id, the account logins it is installed on and the id of each installation."""
    held: dict[str, dict[str, str]] = field(default_factory=dict)
    """Per App id, the permissions its installations report."""
    granted: dict[str, dict[str, str]] = field(default_factory=dict)
    """Per App id, what its tokens carry, whatever was asked for."""
    mint_status: int = 201
    mints: list[Mint] = field(default_factory=list)
    grant_reads: int = 0

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        claims = jwt.decode(
            request.headers["Authorization"].removeprefix("Bearer "),
            signing_key().public_key(),
            algorithms=["RS256"],
            options={"verify_exp": False, "verify_iat": False},
        )
        app_id = claims["iss"]
        path = request.url.path
        if path == "/app/installations":
            return httpx2.Response(
                200,
                json=[
                    {"id": 1, "account": {"login": "someone-else"}},
                    {"id": 2, "account": None},
                    *(
                        {"id": number, "account": {"login": login}}
                        for login, number in self.installations[app_id].items()
                    ),
                ],
            )
        if path.endswith("/access_tokens"):
            return self._mint(app_id, path, json.loads(request.content))
        self.grant_reads += 1
        return httpx2.Response(200, json={"id": 1, "permissions": self.held.get(app_id, {})})

    def _mint(self, app_id: str, path: str, body: dict[str, dict[str, str]]) -> httpx2.Response:
        self.mints.append(Mint(app_id, path, body))
        if self.mint_status != 201:
            return httpx2.Response(self.mint_status, json={"message": "nope"})
        carried = self.granted.get(app_id) or body.get("permissions") or self.held[app_id]
        return httpx2.Response(
            201,
            json={
                "token": f"ghs_{path.split('/')[3]}_{len(self.mints)}",
                "expires_at": (NOW + LIFETIME).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "permissions": carried,
            },
        )
