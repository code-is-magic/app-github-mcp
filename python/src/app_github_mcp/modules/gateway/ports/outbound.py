"""Driven ports: what this module needs from the outside world, implemented in ``adapters/``."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from pydantic import SecretStr

from app_github_mcp.modules.gateway.domain.models import IssuedToken
from app_github_mcp.modules.gateway.domain.policy import ClientId, Policy
from app_github_mcp.modules.github_app.ports.outbound import App


@dataclass(frozen=True)
class Client:
    """One client, with everything needed to serve it."""

    policy: Policy
    secret: SecretStr
    app: App


@dataclass(frozen=True)
class Clients:
    """The clients that can be served, and what kept the others out."""

    owner: str
    """The GitHub account whose installations the tokens are for."""
    ready: Mapping[ClientId, Client]
    missing: tuple[str, ...]
    """Names of the secret files that are missing, empty or too short."""


class IssuedTokens(Protocol):
    """The tokens this service gave out, so that only those are accepted."""

    def add(self, token: str, issued: IssuedToken, now: datetime) -> None:
        """Remember ``token``, and forget what expired before ``now``."""
        ...

    def find(self, token: str, now: datetime) -> IssuedToken | None:
        """What is known about ``token``; None if it wasn't issued here or has expired."""
        ...


class McpServer(Protocol):
    """The github-mcp-server behind this service."""

    async def answers(self) -> bool:
        """Whether it can be reached."""
        ...
