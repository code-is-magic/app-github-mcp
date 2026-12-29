"""The tokens this service gives its clients: signed, so that nothing about them has to be kept.

A token names its client and when it expires, and is signed with a key derived from that client's
secret. So it survives a restart, stops working when the secret is changed, and says nothing about
GitHub. It is no use to GitHub, or to anyone who can't reach this service.
"""

import hashlib
import hmac
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from pydantic import SecretStr

from app_github_mcp.modules.gateway.domain.models import CallerToken
from app_github_mcp.modules.gateway.domain.policy import POLICIES, ClientId

# When a client is told to come back, and how much longer its token really works: enough for calls
# that are under way, and for clocks that differ.
EXPIRES_IN = timedelta(minutes=15)
GRACE = timedelta(minutes=5)
_PREFIX = "agm1"  # says what it is to whoever finds one; the number changes if the format does
_PARTS = 4


def issue(client_id: ClientId, secret: SecretStr, now: datetime) -> CallerToken:
    """A new token for ``client_id``."""
    expires = int((now + EXPIRES_IN + GRACE).timestamp())
    claim = f"{_PREFIX}.{client_id}.{expires}"
    token = SecretStr(f"{claim}.{_signature(claim, secret)}")
    return CallerToken(token=token, expires_in=int(EXPIRES_IN.total_seconds()))


def holder(token: str, secrets: Mapping[ClientId, SecretStr], now: datetime) -> ClientId | None:
    """The client that ``token`` was issued to; None if none was, or it has expired."""
    parts = token.split(".")
    if len(parts) != _PARTS:
        return None
    client_id = next((known for known in POLICIES if known == parts[1]), None)
    secret = secrets.get(client_id) if client_id is not None else None
    if client_id is None or secret is None:
        return None
    claim, _, signature = token.rpartition(".")
    if not hmac.compare_digest(signature.encode(), _signature(claim, secret).encode()):
        return None
    # Signed, so this service wrote it: the number is one.
    return client_id if datetime.fromtimestamp(int(parts[2]), UTC) > now else None


def _signature(claim: str, secret: SecretStr) -> str:
    key = hmac.digest(secret.get_secret_value().encode(), b"caller token", hashlib.sha256)
    return hmac.new(key, claim.encode(), hashlib.sha256).hexdigest()
