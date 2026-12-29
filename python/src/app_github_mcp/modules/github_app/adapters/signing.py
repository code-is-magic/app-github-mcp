"""The JWT a GitHub App proves itself with."""

import re
from datetime import datetime, timedelta

import jwt

from app_github_mcp.modules.github_app.domain.models import App
from app_github_mcp.modules.github_app.ports.outbound import GithubAppError

ALGORITHM = "RS256"  # the only one GitHub accepts from an App
# GitHub refuses a JWT that lasts more than 10 minutes; the start is backdated for clock skew.
LIFETIME = timedelta(minutes=9)
BACKDATE = timedelta(minutes=1)
PEM_LINE = 64
_PEM = re.compile(r"-----BEGIN ([A-Z ]*PRIVATE KEY)-----(.*?)-----END \1-----", re.DOTALL)


def normalise_pem(text: str) -> str:
    r"""Rebuild a PEM block that lost its line breaks (or has a literal ``\n``) on its way here.

    Raises:
        GithubAppError: there is no private-key block in ``text``, or it is empty.
    """
    found = _PEM.search(text.replace("\\n", "\n"))
    if found is None:
        msg = "the private key is not a PEM private-key block"
        raise GithubAppError(msg)
    label, body = found.group(1), "".join(found.group(2).split())
    if not body:
        msg = "the private key's PEM block is empty"
        raise GithubAppError(msg)
    lines = [body[start : start + PEM_LINE] for start in range(0, len(body), PEM_LINE)]
    return "\n".join([f"-----BEGIN {label}-----", *lines, f"-----END {label}-----", ""])


def app_jwt(app: App, now: datetime) -> str:
    """Sign a short-lived JWT as ``app``.

    Raises:
        GithubAppError: the private key can't be used; the message never quotes it.
    """
    claims = {"iat": now - BACKDATE, "exp": now + LIFETIME, "iss": app.app_id}
    pem = normalise_pem(app.private_key.get_secret_value())
    try:
        return jwt.encode(claims, pem, algorithm=ALGORITHM)
    except (ValueError, TypeError, jwt.PyJWTError) as error:
        msg = f"the private key of {app.slug} could not be loaded: {type(error).__name__}"
        raise GithubAppError(msg) from None
