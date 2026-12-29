"""What the port speaks: this app's types, never GitHub's wire format."""

from collections.abc import Mapping
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, SecretStr

type Level = Literal["read", "write", "admin"]
type Permissions = Mapping[str, Level]
"""GitHub App permission names and the level of each."""


class App(BaseModel):
    """One GitHub App and what it signs with."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    slug: str
    """Names the App in messages and caches."""
    app_id: str
    private_key: SecretStr


class InstallationToken(BaseModel):
    """A token GitHub issued for one installation, whose permissions were checked."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    token: SecretStr
    expires_at: AwareDatetime
    degraded: Mapping[str, str] = {}
    """What was asked for and the installation lacks: name to "wanted X, granted Y"."""
