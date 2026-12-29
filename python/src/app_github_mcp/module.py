"""What a module hands the composition root: its interfaces over one use-case port (D64).

managed by template-core.
"""

import re
from dataclasses import dataclass

from fastapi import APIRouter

# First of the package's imports: it makes structlog's defaults safe before project code can log.
from app_github_mcp import observability  # ruff: ignore[unused-import] imported for that

NAME = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")


@dataclass(frozen=True)
class Module:
    """One group of related capabilities, served over each of the app's interfaces.

    ``main.py`` serves ``router`` under ``/api/<name>``.
    """

    name: str
    """snake_case: the URL segment, the MCP tool prefix and the command group."""
    description: str
    """One sentence for clients: what this module is for."""
    router: APIRouter

    def __post_init__(self) -> None:
        """Reject a name that is not valid everywhere it is used."""
        if NAME.fullmatch(self.name) is None:
            msg = f"module name {self.name!r} must be snake_case: {NAME.pattern}"
            raise ValueError(msg)
