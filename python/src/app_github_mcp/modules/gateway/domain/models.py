"""What the module's ports speak."""

from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, SecretStr

from app_github_mcp.modules.gateway.domain.policy import ClientId


class CallerToken(BaseModel):
    """What a client that proved its secret gets: a token of this service, never one of GitHub's."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    token: SecretStr
    expires_in: int
    """Seconds after which the client should ask again."""


class AccountHealth(BaseModel):
    """How one client's access to one account is."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok", "lacks permissions", "no token"]
    lacking: Mapping[str, str] = {}
    """What the App's installation lacks: name to "wanted X, granted Y"."""


class Readiness(BaseModel):
    """What works and what doesn't: names only, never a value."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok", "degraded", "down"]
    """degraded: some calls can't be served. down: none can, or a secret file is missing."""
    upstream: Literal["ok", "unreachable"]
    missing_files: tuple[str, ...]
    """The secret files that are missing, empty or too short."""
    accounts: Mapping[str, Mapping[ClientId, AccountHealth]]
