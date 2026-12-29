"""Which GitHub accounts this serves and through which Apps, read from the environment.

Each field is the variable named by the prefix in ``model_config`` and the field, upper case. No
secret is among them: those are files in ``secrets_dir``, read by ``load_deployment``.
"""

from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from pydantic_settings import BaseSettings, SettingsConfigDict

from app_github_mcp.modules.gateway.domain.policy import POLICIES, ClientId
from app_github_mcp.modules.gateway.ports import outbound as ports
from app_github_mcp.modules.gateway.ports.outbound import Deployment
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


def _distinct(accounts: tuple[Account, ...]) -> tuple[Account, ...]:
    if len({account.owner.lower() for account in accounts}) != len(accounts):
        msg = "each owner can be listed once"
        raise ValueError(msg)
    return accounts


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
    accounts: Annotated[tuple[Account, ...], Field(min_length=1), AfterValidator(_distinct)]
    """As JSON: a list of owner, readonly_app, write_app, admin_app."""
    secrets_dir: Path = Path("/run/secrets")


def file_names(client_id: ClientId, slug: str) -> tuple[str, str, str]:
    """The files a client needs: its own secret, and its App's id and private key.

    Clients of one App share its two files.
    """
    app = slug.replace("-", "_")
    return f"client_secret_{client_id}", f"{app}_app_id", f"{app}_private_key"


def load_deployment(accounts: tuple[Account, ...], directory: Path) -> Deployment:
    """Read every file that the clients and the accounts' Apps need, once.

    A file that isn't there doesn't stop the service. Without a client's secret that client is
    refused; without an App's files the calls that need that App are. Readiness names the file.
    """
    names = {client_id: file_names(client_id, "")[0] for client_id in POLICIES}
    values = {
        client_id: _read(directory / name, MIN_CLIENT_SECRET) for client_id, name in names.items()
    }
    missing = {names[client_id] for client_id, value in values.items() if value is None}
    served: list[ports.Account] = []
    for account in accounts:
        apps: dict[ClientId, App] = {}
        for client_id in POLICIES:
            slug = account.app_for(client_id)
            id_file, key_file = file_names(client_id, slug)[1:]
            app_id, key = _read(directory / id_file), _read(directory / key_file)
            if app_id is None or key is None:
                missing.update(n for n, v in ((id_file, app_id), (key_file, key)) if v is None)
                continue
            apps[client_id] = App(slug=slug, app_id=app_id.get_secret_value(), private_key=key)
        served.append(ports.Account(account.owner, apps))
    secrets = {client_id: value for client_id, value in values.items() if value is not None}
    return Deployment(secrets, tuple(served), tuple(sorted(missing)))


def _read(path: Path, shortest: int = 1) -> SecretStr | None:
    """The file's text; None if it can't be read or is too short, which the caller reports."""
    try:
        value = path.read_text().strip()
    except OSError, UnicodeDecodeError:
        return None
    return SecretStr(value) if len(value) >= shortest else None
