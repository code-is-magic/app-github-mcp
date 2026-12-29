"""The token endpoint: RFC 6749 section 4.4, the client credentials grant."""

import base64
import binascii
from collections.abc import Awaitable, Callable
from http import HTTPStatus
from urllib.parse import parse_qs, unquote_plus

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from app_github_mcp.modules.gateway.adapters.bodies import bounded_body
from app_github_mcp.modules.gateway.ports.inbound import (
    GatewayUseCases,
    InvalidClientError,
    NoTokenError,
)

REALM = "app-github-mcp"
MAX_FORM = 64 * 1024
FORM = "application/x-www-form-urlencoded"
# No client has this id, so these are refused as any wrong credentials are.
NOBODY = ("", "")
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def token_endpoint(use_cases: GatewayUseCases) -> Callable[[Request], Awaitable[Response]]:
    """Build the endpoint over ``use_cases``."""

    async def token(request: Request) -> Response:
        """Exchange a client's id and secret for a short-lived bearer token."""
        body = await bounded_body(request, MAX_FORM)
        if body is None:
            return _refusal(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "invalid_request", "request body too large"
            )
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != FORM:
            return _refusal(HTTPStatus.BAD_REQUEST, "invalid_request", f"use {FORM}")
        form = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
        if form.get("grant_type") != ["client_credentials"]:
            return _refusal(
                HTTPStatus.BAD_REQUEST,
                "unsupported_grant_type",
                "only client_credentials is supported",
            )
        try:
            issued = await use_cases.issue(
                *_credentials(request.headers.get("authorization", ""), form)
            )
        except InvalidClientError:
            return _unauthenticated()
        except NoTokenError:
            return _refusal(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "temporarily_unavailable",
                "GitHub did not issue a token",
            )
        answer = {
            "access_token": issued.token.get_secret_value(),
            "token_type": "bearer",
            "expires_in": issued.expires_in,
        }
        return JSONResponse(answer, headers=NO_STORE)

    return token


def _refusal(
    status: HTTPStatus, error: str, description: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    body = {"error": error, "error_description": description}
    return JSONResponse(body, status, headers={**NO_STORE, **(headers or {})})


def _unauthenticated() -> JSONResponse:
    return _refusal(
        HTTPStatus.UNAUTHORIZED,
        "invalid_client",
        "client authentication failed",
        {"WWW-Authenticate": f'Basic realm="{REALM}"'},
    )


def _credentials(authorization: str, form: dict[str, list[str]]) -> tuple[str, str]:
    """The client's id and secret, from HTTP Basic or the form; NOBODY if they disagree."""
    ids, secrets = form.get("client_id", []), form.get("client_secret", [])
    if len(ids) > 1 or len(secrets) > 1:
        return NOBODY
    posted = (ids[0], secrets[0]) if ids and secrets else None
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != "basic" or not value:
        return posted or NOBODY
    basic = _basic(value.strip())
    return basic if posted in {None, basic} else NOBODY


def _basic(value: str) -> tuple[str, str]:
    try:
        decoded = base64.b64decode(value, validate=True).decode()
    except binascii.Error, UnicodeDecodeError:
        return NOBODY
    client_id, colon, secret = decoded.partition(":")
    return (unquote_plus(client_id), unquote_plus(secret)) if colon else NOBODY
