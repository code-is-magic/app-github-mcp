"""What the module's ports speak."""

from collections.abc import Mapping
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, SecretStr

from app_github_mcp.modules.gateway.domain.policy import ClientId


class CallerToken(BaseModel):
    """What a client that proved its secret gets."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    token: SecretStr
    expires_in: int
    """Seconds after which the client should ask again."""


class IssuedToken(BaseModel):
    """The record of a token given to a client."""

    model_config = ConfigDict(frozen=True)

    client_id: ClientId
    identity: str
    """The account and the App it is a token of, as they were configured then."""
    expires_at: AwareDatetime


class Readiness(BaseModel):
    """What works and what doesn't: names only, never a value."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok", "ok-degraded", "degraded"]
    """ok-degraded: everything answers, but a token lacks a permission it should have."""
    clients: tuple[ClientId, ...]
    """The clients whose secrets are all there."""
    missing_secrets: tuple[str, ...]
    """The files that are missing, empty or too short."""
    upstream: Literal["ok", "unreachable"]
    degraded_permissions: Mapping[ClientId, Mapping[str, str]]
    """Per client, what its App's installation lacks: name to "wanted X, granted Y"."""
