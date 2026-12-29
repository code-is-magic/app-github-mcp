"""The module as the app serves it, with GitHub and github-mcp-server played by fakes."""

from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from app_github_mcp.main import create_app
from app_github_mcp.modules.gateway.domain.policy import ClientId
from app_github_mcp.modules.gateway.module import build_module
from app_github_mcp.modules.gateway.settings import Account
from app_github_mcp.modules.github_app.adapters.http import GithubAppHttp
from app_github_mcp.modules.github_app.settings import GithubAppSettings
from app_github_mcp.settings import Settings
from tests.conftest import FixedClock
from tests.modules.gateway.fakes import (
    ACCOUNT,
    SECRETS,
    FakeMcpServer,
    github_api,
    settings_in,
    write_files,
)
from tests.modules.github_app.fakes import GithubApi


@dataclass
class World:
    """Everything around the service, and ways to use it."""

    directory: Path
    contexts: ExitStack
    github: GithubApi = field(default_factory=github_api)
    server: FakeMcpServer = field(default_factory=FakeMcpServer)
    clock: FixedClock = field(default_factory=FixedClock)

    @property
    def files(self) -> Path:
        return self.directory / "files"

    def start(self, account: Account = ACCOUNT) -> TestClient:
        """Start the service as it finds the world now; it stops when the test ends."""
        github = GithubAppHttp(
            GithubAppSettings(), self.clock, transport=httpx2.MockTransport(self.github.handler)
        )
        module = build_module(
            settings_in(self.directory, account),
            github,
            self.clock,
            transport=httpx2.MockTransport(self.server.handler),
        )
        app = create_app(Settings(cors_origins=()), modules=(module,))
        return self.contexts.enter_context(TestClient(app))


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    write_files(tmp_path / "files")
    with ExitStack() as contexts:
        yield World(tmp_path, contexts)


@pytest.fixture
def client(world: World) -> TestClient:
    return world.start()


def ask(client: TestClient, client_id: str, **form: str) -> httpx2.Response:
    """Ask for a token as ``client_id`` with its own secret, unless ``form`` says otherwise."""
    fields = {"grant_type": "client_credentials", "client_id": client_id, **form}
    fields.setdefault(
        "client_secret", next((s for known, s in SECRETS.items() if known == client_id), "")
    )
    return client.post("/oauth/token", data=fields)


def bearer(client: TestClient, client_id: ClientId) -> dict[str, str]:
    """The header of a caller that got its token."""
    return {"Authorization": f"Bearer {ask(client, client_id).json()['access_token']}"}
