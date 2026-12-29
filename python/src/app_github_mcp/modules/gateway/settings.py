"""Whose GitHub account this serves and through which Apps, read from the environment.

Each field is the variable named by the prefix in ``model_config`` and the field, upper case. No
secret is among them: those are files in ``secrets_dir``, read by ``load_clients``.
"""

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, SecretStr, StringConstraints
from pydantic_settings import BaseSettings, SettingsConfigDict

from app_github_mcp.modules.gateway.domain.policy import POLICIES, ClientId
from app_github_mcp.modules.gateway.ports.outbound import Client, Clients
from app_github_mcp.modules.github_app.ports.outbound import App
from app_github_mcp.outbound.http import BaseUrl

Login = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,38}$")]
# The slug names files too: hyphens become underscores there, so it may have none of its own.
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=100)]

# A client secret any shorter is a placeholder or was cut off.
MIN_CLIENT_SECRET = 32


class Account(BaseModel):
    """One GitHub account, and the App that backs each client on it."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    owner: Login
    readonly_app: Slug
    write_app: Slug
    admin_app: Slug

    def app_for(self, client_id: ClientId) -> str:
        """The slug of the App that backs ``client_id``."""
        match client_id:
            case "github_readonly":
                return self.readonly_app
            case "github":
                return self.write_app
            case "github_admin":
                return self.admin_app


class GatewaySettings(BaseSettings):
    """This module's configuration: the only place it is read from the environment."""

    model_config = SettingsConfigDict(
        env_prefix="APP_GITHUB_MCP_GATEWAY_",
        frozen=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    upstream: BaseUrl
    """The github-mcp-server this fronts; nothing else should be able to reach it."""
    account: Account
    """As JSON: owner, readonly_app, write_app, admin_app."""
    secrets_dir: Path = Path("/run/secrets")
    state_path: Path = Path("/data/issued.json")
    """Where the record of issued tokens is kept: hashes and expiry times, never a token."""


def file_names(client_id: ClientId, slug: str) -> tuple[str, str, str]:
    """The files a client needs: its own secret, and its App's id and private key.

    Clients of one App share its two files.
    """
    app = slug.replace("-", "_")
    return f"client_secret_{client_id}", f"{app}_app_id", f"{app}_private_key"


def load_clients(account: Account, directory: Path) -> Clients:
    """Read every client's files, once.

    A file that isn't there doesn't stop the service: the client that needs it is refused, readiness
    names the file, and the clients that are complete keep working.
    """
    ready: dict[ClientId, Client] = {}
    missing: set[str] = set()
    for client_id, policy in POLICIES.items():
        slug = account.app_for(client_id)
        names = file_names(client_id, slug)
        secret = _read(directory / names[0], MIN_CLIENT_SECRET)
        app_id, key = _read(directory / names[1]), _read(directory / names[2])
        if secret is None or app_id is None or key is None:
            found = zip(names, (secret, app_id, key), strict=True)
            missing.update(name for name, value in found if value is None)
            continue
        app = App(slug=slug, app_id=app_id.get_secret_value(), private_key=key)
        ready[client_id] = Client(policy, secret, app)
    return Clients(account.owner, ready, tuple(sorted(missing)))


def _read(path: Path, shortest: int = 1) -> SecretStr | None:
    """The file's text; None if it can't be read or is too short, which the caller reports."""
    try:
        value = path.read_text().strip()
    except OSError, UnicodeDecodeError:
        return None
    return SecretStr(value) if len(value) >= shortest else None
