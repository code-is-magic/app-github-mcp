"""Driven ports: what this module needs from the outside world, implemented in ``adapters/``."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from pydantic import SecretStr

from app_github_mcp.modules.gateway.domain.policy import ClientId
from app_github_mcp.modules.github_app.ports.outbound import App


@dataclass(frozen=True)
class Account:
    """One GitHub account and the Apps to use on it."""

    owner: str
    apps: Mapping[ClientId, App]
    """Per client. One whose files are missing isn't here."""


@dataclass(frozen=True)
class Deployment:
    """Everything the secret files gave."""

    secrets: Mapping[ClientId, SecretStr]
    """Each client's own secret. A client without one isn't here, and is refused."""
    accounts: tuple[Account, ...]
    missing: tuple[str, ...] = ()
    """Names of the files that are missing, empty or too short."""


class McpServer(Protocol):
    """The github-mcp-server behind this service."""

    async def answers(self) -> bool:
        """Whether it can be reached."""
        ...
