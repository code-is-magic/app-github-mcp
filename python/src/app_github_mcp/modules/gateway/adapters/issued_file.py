"""The tokens this service gave out, in a file, by their SHA-256 only.

github-mcp-server passes any bearer it is given on to GitHub, so without this record anyone who can
reach the service could use it as a relay with a GitHub token of their own.

It is a file because a client keeps a token until ``expires_in``: a restart that forgot them would
refuse every client until then. An unreadable file counts as empty, never as "accept anything".
"""

import hashlib
import tempfile
from datetime import datetime
from pathlib import Path

import structlog
from pydantic import TypeAdapter

from app_github_mcp.modules.gateway.domain.models import IssuedToken
from app_github_mcp.modules.gateway.ports.outbound import IssuedTokens

_RECORDS = TypeAdapter(dict[str, IssuedToken])


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class IssuedFile(IssuedTokens):
    """The record in memory, written to ``path`` with each new token."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._records = self._load()

    def add(self, token: str, issued: IssuedToken, now: datetime) -> None:
        kept = {digest: old for digest, old in self._records.items() if old.expires_at > now}
        self._records = {**kept, _digest(token): issued}
        self._save()

    def find(self, token: str, now: datetime) -> IssuedToken | None:
        issued = self._records.get(_digest(token))
        return issued if issued is not None and issued.expires_at > now else None

    def _load(self) -> dict[str, IssuedToken]:
        if not self._path.exists():
            return {}
        try:
            return _RECORDS.validate_json(self._path.read_bytes())
        except (OSError, ValueError) as error:
            log = structlog.get_logger(__name__)
            log.warning("record of issued tokens unreadable", reason=type(error).__name__)
            return {}

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                dir=self._path.parent, prefix=".issued.", delete=False
            ) as file:
                file.write(_RECORDS.dump_json(self._records))
            Path(file.name).replace(self._path)
        except OSError as error:
            # The record in memory still decides; only a restart would miss the file.
            log = structlog.get_logger(__name__)
            log.warning("record of issued tokens not saved", reason=type(error).__name__)
