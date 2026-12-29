"""What stands in for the outside world: a github-mcp-server, and the secret files."""

import json
from dataclasses import dataclass, field
from pathlib import Path

import httpx2

from app_github_mcp.modules.gateway.domain.policy import POLICIES, READ, WRITE, ClientId
from app_github_mcp.modules.gateway.settings import Account, GatewaySettings, file_names
from tests.modules.github_app.fakes import GithubApi, pem

OWNER = "Example-User"
UPSTREAM = "http://mcp.test:8082"
READER, WRITER, ADMIN = "example-reader", "example-writer", "example-admin"
ACCOUNT = Account(owner=OWNER, readonly_app=READER, write_app=WRITER, admin_app=ADMIN)
APP_IDS = {READER: "101", WRITER: "102", ADMIN: "103"}
INSTALLATIONS = {"101": 9001, "102": 9002, "103": 9003}
# Built, not written out: a scanner takes a long literal for a real secret.
SECRETS: dict[ClientId, str] = {client_id: f"made-up {client_id} " * 4 for client_id in POLICIES}
SECRETS = {client_id: secret.strip() for client_id, secret in SECRETS.items()}


def github_api() -> GithubApi:
    """GitHub with every App installed, each holding all that any client asks for and more."""
    everything: dict[str, str] = {**READ, **WRITE, "workflows": "write"}
    return GithubApi(
        {app_id: {OWNER.lower(): number} for app_id, number in INSTALLATIONS.items()},
        held=dict.fromkeys(INSTALLATIONS, everything),
    )


@dataclass
class FakeMcpServer:
    """Records what reaches it. It answers with a stream, as the real one does."""

    seen: list[httpx2.Request] = field(default_factory=list)
    down: bool = False

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            msg = "refused"
            raise httpx2.ConnectError(msg)
        self.seen.append(request)
        body = {"jsonrpc": "2.0", "id": 1, "result": {"path": request.url.path}}
        return httpx2.Response(
            200,
            headers={"Content-Type": "application/json", "X-From": "upstream"},
            stream=httpx2.ByteStream(json.dumps(body).encode()),
        )


def write_files(directory: Path, account: Account = ACCOUNT) -> None:
    """Every file the clients need, each ending in a newline as an editor would leave it."""
    directory.mkdir()
    for client_id in POLICIES:
        slug = account.app_for(client_id)
        values = (SECRETS[client_id], APP_IDS[slug], pem())
        for name, value in zip(file_names(client_id, slug), values, strict=True):
            (directory / name).write_text(f"{value}\n")


def settings_in(directory: Path, account: Account = ACCOUNT) -> GatewaySettings:
    return GatewaySettings(
        upstream=UPSTREAM,
        account=account,
        secrets_dir=directory / "files",
        state_path=directory / "state" / "issued.json",
    )
