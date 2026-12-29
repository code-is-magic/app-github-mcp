"""The HTTP adapter against MockTransport (D50): its requests, caches, and failures as errors."""

from collections.abc import Callable

import httpx2
import jwt
import pytest
from pydantic import SecretStr, ValidationError

from app_github_mcp.modules.github_app.adapters.http import GRANT_TTL, GithubAppHttp
from app_github_mcp.modules.github_app.adapters.signing import app_jwt, normalise_pem
from app_github_mcp.modules.github_app.ports.outbound import (
    App,
    GithubAppError,
    GithubAppNotFoundError,
    GithubAppRejectedError,
    GithubAppUnavailableError,
)
from app_github_mcp.modules.github_app.settings import GithubAppSettings
from tests.conftest import NOW, FixedClock
from tests.modules.github_app.contract import APP, HELD, OWNER
from tests.modules.github_app.fakes import GithubApi, Mint, pem, signing_key

pytestmark = pytest.mark.anyio


def pem_block(body: str) -> str:
    """A PEM block around ``body``, built here because a scanner takes a written one for a key."""
    label = "PRIVATE KEY"
    return f"-----BEGIN {label}-----{body}-----END {label}-----"


def api(**changes: object) -> GithubApi:
    made = GithubApi({APP.app_id: {OWNER: 9001}}, held={APP.app_id: dict(HELD)})
    for name, value in changes.items():
        setattr(made, name, value)
    return made


def adapter(
    handler: Callable[[httpx2.Request], httpx2.Response], clock: FixedClock | None = None
) -> GithubAppHttp:
    transport = httpx2.MockTransport(handler)
    return GithubAppHttp(GithubAppSettings(), clock or FixedClock(), transport=transport)


async def test_the_request_is_the_narrowed_set_for_the_owners_installation() -> None:
    github = api()
    await adapter(github.handler).mint(APP, OWNER, {"contents": "read", "issues": "write"})
    asked = {"permissions": {"contents": "read", "issues": "read"}}
    assert github.mints == [Mint("101", "/app/installations/9001/access_tokens", asked)]


async def test_everything_is_asked_for_by_asking_for_nothing_in_particular() -> None:
    github = api()
    await adapter(github.handler).mint(APP, OWNER, None)
    assert [mint.body for mint in github.mints] == [{}]
    assert github.grant_reads == 0


async def test_the_grant_is_cached_then_read_again() -> None:
    github, clock = api(), FixedClock()
    port = adapter(github.handler, clock)
    await port.mint(APP, OWNER, {"contents": "read"})
    await port.mint(APP, OWNER, {"contents": "write"})
    assert github.grant_reads == 1
    clock.at += GRANT_TTL
    await port.mint(APP, OWNER, {"contents": "read"})
    assert github.grant_reads == 2


async def test_a_failure_forgets_the_installation_and_its_grant() -> None:
    github = api(mint_status=404)
    port = adapter(github.handler)
    with pytest.raises(GithubAppNotFoundError):
        await port.mint(APP, OWNER, {"contents": "read"})
    # Reinstalled: another id.
    github.installations, github.mint_status = {APP.app_id: {OWNER: 9002}}, 201
    await port.mint(APP, OWNER, {"contents": "read"})
    assert github.mints[-1].path == "/app/installations/9002/access_tokens"


@pytest.mark.parametrize(
    "carried",
    [
        {"contents": "read", "workflows": "write"},
        {"contents": "write"},
        {"issues": "read"},
    ],
)
async def test_a_token_that_differs_from_the_request_is_discarded(carried: dict[str, str]) -> None:
    port = adapter(api(granted={APP.app_id: carried}).handler)
    with pytest.raises(GithubAppRejectedError, match="differs from the request") as caught:
        await port.mint(APP, OWNER, {"contents": "read"})
    assert "ghs_" not in str(caught.value)


async def test_a_token_without_permissions_is_discarded() -> None:
    port = adapter(api(held={APP.app_id: {}}).handler)
    with pytest.raises(GithubAppRejectedError, match="no permissions"):
        await port.mint(APP, OWNER, None)


async def test_more_installations_than_a_page_is_an_error_not_a_guess() -> None:
    logins = {f"user-{number}": number for number in range(100)}
    with pytest.raises(GithubAppError, match="too many"):
        await adapter(api(installations={APP.app_id: logins}).handler).mint(APP, "user-1", None)


@pytest.mark.parametrize(
    ("status", "raised"),
    [
        (401, GithubAppRejectedError),
        (404, GithubAppNotFoundError),
        (422, GithubAppRejectedError),
        (503, GithubAppUnavailableError),
    ],
)
async def test_an_error_status_is_the_ports_error(
    status: int, raised: type[GithubAppError]
) -> None:
    with pytest.raises(raised, match=f"HTTP {status}"):
        await adapter(lambda _: httpx2.Response(status)).mint(APP, OWNER, None)


async def test_an_answer_it_cant_read_is_the_ports_error_without_quoting_it() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            return httpx2.Response(200, json=[{"id": 1, "account": {"login": OWNER}}])
        return httpx2.Response(201, json={"token": "ghs_unreadable", "expires_at": "soon"})

    with pytest.raises(GithubAppError, match="unreadable answer") as caught:
        await adapter(handler).mint(APP, OWNER, None)
    assert "ghs_" not in str(caught.value)


async def test_a_timeout_is_unavailable() -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        msg = "no answer in time"
        raise httpx2.ReadTimeout(msg)

    with pytest.raises(GithubAppUnavailableError):
        await adapter(handler).mint(APP, OWNER, None)


@pytest.mark.parametrize(
    "damage",
    [
        lambda key: key.replace("\n", "\\n"),
        lambda key: key.replace("\n", " "),
        lambda key: f"\n\n{key}",
    ],
    ids=["escaped", "flattened", "padded"],
)
def test_a_key_that_lost_its_line_breaks_still_signs(damage: Callable[[str], str]) -> None:
    assert normalise_pem(damage(pem())) == pem()


@pytest.mark.parametrize(
    "key",
    [
        "not a key",
        pem_block(" "),
        pem_block("MADEUP"),
    ],
    ids=["no block", "empty block", "no key in it"],
)
def test_a_key_that_cant_sign_is_an_error_that_does_not_quote_it(key: str) -> None:
    app = App(slug="example-app", app_id="1", private_key=SecretStr(key))
    with pytest.raises(GithubAppError) as caught:
        app_jwt(app, NOW)
    assert "MADEUP" not in str(caught.value)


def test_the_jwt_names_the_app_and_is_short_lived() -> None:
    never_expired = {"verify_exp": False, "verify_iat": False}
    claims = jwt.decode(
        app_jwt(APP, NOW), signing_key().public_key(), algorithms=["RS256"], options=never_expired
    )
    assert claims["iss"] == APP.app_id
    assert claims["exp"] - NOW.timestamp() == 9 * 60  # GitHub allows 10 minutes
    assert NOW.timestamp() - claims["iat"] == 60


def test_a_mistyped_base_url_stops_the_app_without_showing_it() -> None:
    with pytest.raises(ValidationError, match="base_url") as caught:
        GithubAppSettings(base_url="https://user:made/up@host")
    assert "made" not in str(caught.value)
