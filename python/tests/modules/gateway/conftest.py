"""The module as the app serves it, with GitHub and github-mcp-server played by fakes."""

from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import JsonValue

from app_github_mcp.main import create_app
from app_github_mcp.modules.gateway.domain.policy import ClientId
from app_github_mcp.modules.gateway.module import build_module
from app_github_mcp.modules.github_app.adapters.http import GithubAppHttp
from app_github_mcp.modules.github_app.settings import GithubAppSettings
from app_github_mcp.settings import Settings
from tests.conftest import FixedClock
from tests.modules.gateway.fakes import (
    ACCOUNTS,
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

    def start(self, accounts: int = len(ACCOUNTS)) -> TestClient:
        """Start the service as it finds the world now; it stops when the test ends."""
        github = GithubAppHttp(
            GithubAppSettings(), self.clock, transport=httpx2.MockTransport(self.github.handler)
        )
        module = build_module(
            settings_in(self.directory, accounts),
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
    """The headers of a caller that got its token."""
    return {
        "Authorization": f"Bearer {ask(client, client_id).json()['access_token']}",
        "Accept": "application/json, text/event-stream",
    }


def message(method: str, **params: JsonValue) -> dict[str, JsonValue]:
    return {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}


def call_tool(
    client: TestClient, client_id: ClientId, name: str, /, **arguments: JsonValue
) -> httpx2.Response:
    """Call a tool as ``client_id``."""
    body = message("tools/call", name=name, arguments=arguments)
    return client.post("/mcp", json=body, headers=bearer(client, client_id))


def failure(response: httpx2.Response) -> str:
    """The text of a tool call that this service answered itself, as a failure."""
    assert response.status_code == 200
    answer = response.json()
    assert answer["id"] == 7
    assert answer["result"]["isError"] is True
    (content,) = answer["result"]["content"]
    return content["text"]
