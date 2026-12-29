"""The token endpoint: who gets a token; and what this service asks GitHub for on their behalf.

Each refusal has its near miss beside it: a gate that is only proven to refuse could be refusing
everything.
"""

import base64
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app_github_mcp.modules.gateway.adapters.oauth import MAX_FORM
from app_github_mcp.modules.gateway.application.caller_tokens import EXPIRES_IN
from app_github_mcp.modules.gateway.domain.policy import READ, WRITE, ClientId
from tests.modules.gateway.conftest import World, ask, call_tool, failure
from tests.modules.gateway.fakes import ORG, SECRETS, USER
from tests.modules.github_app.fakes import pem

FORM = {"Content-Type": "application/x-www-form-urlencoded"}
WRONG = "made-up wrong " * 4
GRANT = {"grant_type": "client_credentials"}


def basic(client_id: ClientId) -> dict[str, str]:
    pair = f"{client_id}:{SECRETS[client_id]}"
    return {"Authorization": f"Basic {base64.b64encode(pair.encode()).decode()}"}


def test_a_client_gets_a_token_of_this_service(client: TestClient, world: World) -> None:
    r = ask(client, "github")
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "no-store"
    answer = r.json()
    assert answer.pop("access_token").startswith("agm1.github.")
    assert answer == {"token_type": "bearer", "expires_in": EXPIRES_IN.total_seconds()}
    # GitHub isn't involved, so an App that fails can't stop a client from getting one.
    assert world.github.mints == []


@pytest.mark.parametrize(
    ("client_id", "asked"),
    [
        ("github_readonly", {"permissions": dict(READ)}),
        ("github", {"permissions": dict(WRITE)}),
        ("github_admin", {}),
    ],
)
def test_github_is_asked_for_the_clients_fixed_permissions(
    client: TestClient, world: World, client_id: ClientId, asked: dict[str, dict[str, str]]
) -> None:
    call_tool(client, client_id, "get_commit", owner=ORG, repo="x")
    (mint,) = world.github.mints
    assert mint.body == asked


def test_clients_do_not_share_a_token_even_of_one_app(client: TestClient, world: World) -> None:
    for client_id in ("github", "github_admin"):
        call_tool(client, client_id, "get_commit", owner=ORG, repo="x")
    assert [(mint.app_id, mint.body) for mint in world.github.mints] == [
        ("201", {"permissions": dict(WRITE)}),
        ("201", {}),
    ]
    first, second = (request.headers["Authorization"] for request in world.server.seen)
    assert first != second


@pytest.mark.parametrize(
    ("client_id", "secret"),
    [
        ("github", SECRETS["github_readonly"]),
        ("github", ""),
        ("github-root", SECRETS["github"]),
        ("", ""),
        ("github", "\N{SNOWMAN}"),
    ],
)
def test_wrong_credentials_get_nothing(
    client: TestClient, world: World, client_id: str, secret: str
) -> None:
    r = ask(client, client_id, client_secret=secret)
    assert (r.status_code, r.json()["error"]) == (401, "invalid_client")
    assert r.headers["WWW-Authenticate"].startswith("Basic ")
    assert world.github.mints == []


def test_no_credentials_get_nothing(client: TestClient) -> None:
    assert client.post("/oauth/token", data=GRANT).status_code == 401


def test_http_basic_is_accepted(client: TestClient) -> None:
    assert client.post("/oauth/token", data=GRANT, headers=basic("github")).status_code == 200


@pytest.mark.parametrize("value", ["not base64!", base64.b64encode(b"no colon").decode()])
def test_malformed_http_basic_is_refused(client: TestClient, value: str) -> None:
    r = client.post("/oauth/token", data=GRANT, headers={"Authorization": f"Basic {value}"})
    assert r.status_code == 401


def test_http_basic_and_a_form_that_disagree_are_refused(client: TestClient) -> None:
    form = {**GRANT, "client_id": "github_admin", "client_secret": SECRETS["github_admin"]}
    assert client.post("/oauth/token", data=form, headers=basic("github")).status_code == 401
    assert client.post("/oauth/token", data=form, headers=basic("github_admin")).status_code == 200


def test_a_repeated_client_id_is_refused(client: TestClient) -> None:
    form = {**GRANT, "client_id": ["github", "github_admin"], "client_secret": SECRETS["github"]}
    assert client.post("/oauth/token", data=form).status_code == 401


def test_other_grants_are_refused(client: TestClient, world: World) -> None:
    r = ask(client, "github", grant_type="authorization_code")
    assert (r.status_code, r.json()["error"]) == (400, "unsupported_grant_type")
    assert world.github.mints == []


def test_a_json_body_is_refused(client: TestClient) -> None:
    r = client.post("/oauth/token", json={**GRANT, "client_id": "github"})
    assert (r.status_code, r.json()["error"]) == (400, "invalid_request")


def test_get_gives_no_token(client: TestClient) -> None:
    """It falls through to the MCP front, which wants a bearer that was issued here."""
    assert client.get("/oauth/token").status_code == 401


def test_a_declared_length_over_the_limit_is_refused(client: TestClient, world: World) -> None:
    headers = {**FORM, "Content-Length": str(MAX_FORM + 1)}
    assert client.post("/oauth/token", content=b"x", headers=headers).status_code == 413
    assert world.github.mints == []


def test_a_streamed_body_is_counted_as_it_arrives(client: TestClient) -> None:
    form = f"grant_type=client_credentials&client_id=github&client_secret={SECRETS['github']}"

    def chunks(padding: int) -> Iterator[bytes]:
        yield form.encode()
        yield b"&pad="
        for _ in range(padding):
            yield b"x" * 1024

    assert client.post("/oauth/token", content=chunks(1), headers=FORM).status_code == 200
    too_many = chunks(MAX_FORM // 1024)
    assert client.post("/oauth/token", content=too_many, headers=FORM).status_code == 413


@pytest.mark.parametrize(
    "carried",
    [{**WRITE, "workflows": "write"}, {"contents": "write"}],
    ids=["broader", "narrower"],
)
def test_a_token_that_differs_from_the_request_is_never_used(
    client: TestClient, world: World, carried: dict[str, str]
) -> None:
    world.github.granted["102"] = carried
    with capture_logs() as logs:
        text = failure(call_tool(client, "github", "get_commit", owner=USER, repo="x"))
    assert world.server.seen == []
    assert "ghs_" not in f"{text}{logs}"


def test_no_log_line_has_a_secret_a_token_or_a_key(client: TestClient, world: World) -> None:
    world.github.held["102"] = {"contents": "read"}
    with capture_logs() as logs:
        token = ask(client, "github").json()["access_token"]
        ask(client, "github", client_secret=WRONG)
        call_tool(client, "github", "get_commit", owner=USER, repo="x")
        world.github.mint_status = 500
        call_tool(client, "github_admin", "get_commit", owner=USER, repo="x")
    assert {line["event"] for line in logs} == {
        "call",
        "the App's installation lacks permissions",
        "no token from GitHub",
    }
    for private in (token, SECRETS["github"], WRONG, pem()):
        assert private not in str(logs)
