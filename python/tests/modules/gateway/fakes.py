"""What stands in for the outside world: a github-mcp-server, and the secret files."""

import json
from dataclasses import dataclass, field
from pathlib import Path

import httpx2
from pydantic import JsonValue

from app_github_mcp.modules.gateway.domain.policy import POLICIES, READ, WRITE, ClientId
from app_github_mcp.modules.gateway.settings import Account, GatewaySettings, file_names
from tests.modules.github_app.fakes import GithubApi, pem

UPSTREAM = "http://mcp.test:8082"
USER, ORG, STRANGER = "Example-User", "Example-Org", "Someone-Else"
READER, WRITER, ADMIN, AGENT = "example-reader", "example-writer", "example-admin", "example-agent"
ACCOUNTS = (
    Account(owner=USER, readonly_app=READER, write_app=WRITER, admin_app=ADMIN),
    # The reader backs both accounts, and the agent two clients of one: neither may mix them up.
    Account(owner=ORG, readonly_app=READER, write_app=AGENT, admin_app=AGENT),
)
APP_IDS = {READER: "101", WRITER: "102", ADMIN: "103", AGENT: "201"}
INSTALLATIONS = {
    "101": {USER.lower(): 9001, ORG.lower(): 9101},
    "102": {USER.lower(): 9002},
    "103": {USER.lower(): 9003},
    "201": {ORG.lower(): 9102},
}
# Which installation a client's calls about each account have to use.
RIGHT_INSTALLATION: dict[tuple[ClientId, str], str] = {
    ("github_readonly", USER): "9001",
    ("github", USER): "9002",
    ("github_admin", USER): "9003",
    ("github_readonly", ORG): "9101",
    ("github", ORG): "9102",
    ("github_admin", ORG): "9102",
}
# Built, not written out: a scanner takes a long literal for a real secret.
SECRETS: dict[ClientId, str] = {
    client_id: " ".join([f"made-up {client_id}"] * 4) for client_id in POLICIES
}


def github_api() -> GithubApi:
    """GitHub with every App installed, each holding all that any client asks for and more."""
    everything: dict[str, str] = {**READ, **WRITE, "workflows": "write"}
    return GithubApi(
        {app_id: dict(where) for app_id, where in INSTALLATIONS.items()},
        held=dict.fromkeys(INSTALLATIONS, everything),
    )


@dataclass
class FakeMcpServer:
    """Records what reaches it. It answers with one event in a stream, as the real one does."""

    seen: list[httpx2.Request] = field(default_factory=list)
    down: bool = False
    answers: dict[str, dict[str, JsonValue] | int] = field(default_factory=dict)
    """Per installation (whose token came), the answer's result or error, or its HTTP status."""

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            msg = "refused"
            raise httpx2.ConnectError(msg)
        if request.method == "GET":
            return httpx2.Response(405)
        self.seen.append(request)
        answer = self.answers.get(self.installations[-1], {"result": {"path": request.url.path}})
        if isinstance(answer, int):
            return httpx2.Response(answer, text="made-up private text")
        body = {"jsonrpc": "2.0", "id": 1, **answer}
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream", "Mcp-Kept": "yes", "X-Dropped": "yes"},
            stream=httpx2.ByteStream(f"event: message\ndata: {json.dumps(body)}\n\n".encode()),
        )

    @property
    def installations(self) -> list[str]:
        """The installation of each token it was given, in order."""
        tokens = [request.headers["Authorization"] for request in self.seen]
        return [token.removeprefix("Bearer ghs_").split("_")[0] for token in tokens]

    @property
    def messages(self) -> list[dict[str, JsonValue]]:
        return [json.loads(request.content) for request in self.seen]


def write_files(directory: Path) -> None:
    """Every file the clients need, each ending in a newline as an editor would leave it."""
    directory.mkdir()
    for account in ACCOUNTS:
        for client_id in POLICIES:
            slug = account.app_for(client_id)
            values = (SECRETS[client_id], APP_IDS[slug], pem())
            for name, value in zip(file_names(client_id, slug), values, strict=True):
                (directory / name).write_text(f"{value}\n")


def settings_in(directory: Path, accounts: int = len(ACCOUNTS)) -> GatewaySettings:
    """The settings for the first ``accounts``."""
    return GatewaySettings(
        upstream=UPSTREAM, accounts=ACCOUNTS[:accounts], secrets_dir=directory / "files"
    )


def found(
    *items: dict[str, JsonValue], total: int | None = None, cut: bool = False
) -> dict[str, JsonValue]:
    """github-mcp-server's answer to a search."""
    page = {
        "total_count": len(items) if total is None else total,
        "incomplete_results": cut,
        "items": [*items],
    }
    return said(json.dumps(page))


def said(text: str, *, failed: bool = False) -> dict[str, JsonValue]:
    """github-mcp-server's answer to a tool call."""
    return {"result": {"content": [{"type": "text", "text": text}], "isError": failed}}
