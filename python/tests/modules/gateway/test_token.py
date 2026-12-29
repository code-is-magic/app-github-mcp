"""The token endpoint: who gets a token, with which permissions, and what the answer looks like.

Each refusal has its near miss beside it: a gate that is only proven to refuse could be refusing
everything.
"""

import base64
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app_github_mcp.modules.gateway.adapters.oauth import MAX_FORM
from app_github_mcp.modules.gateway.application.service import (
    EXPIRY_SAFETY,
    MAX_EXPIRES_IN,
    REFRESH_MARGIN,
)
from app_github_mcp.modules.gateway.domain.policy import READ, WRITE, ClientId
from tests.modules.gateway.conftest import World, ask
from tests.modules.gateway.fakes import ACCOUNT, SECRETS, WRITER
from tests.modules.github_app.fakes import LIFETIME, Mint, pem

FORM = {"Content-Type": "application/x-www-form-urlencoded"}
WRONG = "made-up wrong " * 4
GRANT = {"grant_type": "client_credentials"}


def basic(client_id: ClientId) -> dict[str, str]:
    pair = f"{client_id}:{SECRETS[client_id]}"
    return {"Authorization": f"Basic {base64.b64encode(pair.encode()).decode()}"}


@pytest.mark.parametrize(
    ("client_id", "app_id", "asked"),
    [
        ("github_readonly", "101", {"permissions": dict(READ)}),
        ("github", "102", {"permissions": dict(WRITE)}),
        ("github_admin", "103", {}),
    ],
)
def test_a_client_gets_its_own_apps_token_with_its_fixed_permissions(
    client: TestClient, world: World, client_id: str, app_id: str, asked: dict[str, dict[str, str]]
) -> None:
    r = ask(client, client_id)
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "no-store"
    assert r.json() == {
        "access_token": f"ghs_fake{app_id}_1",
        "token_type": "bearer",
        "expires_in": MAX_EXPIRES_IN.total_seconds(),
    }
    path = f"/app/installations/90{app_id[1:]}/access_tokens"
    assert world.github.mints == [Mint(app_id, path, asked)]


def test_expires_in_follows_the_real_expiry_at_the_end(client: TestClient, world: World) -> None:
    first = ask(client, "github").json()
    world.clock.at += LIFETIME - REFRESH_MARGIN - timedelta(minutes=1)
    later = ask(client, "github").json()
    assert later["access_token"] == first["access_token"]
    left = REFRESH_MARGIN + timedelta(minutes=1) - EXPIRY_SAFETY
    assert later["expires_in"] == left.total_seconds()


def test_a_token_is_reused_until_it_is_about_to_expire(client: TestClient, world: World) -> None:
    first = ask(client, "github").json()["access_token"]
    assert ask(client, "github").json()["access_token"] == first
    world.clock.at += LIFETIME - REFRESH_MARGIN
    assert ask(client, "github").json()["access_token"] != first
    assert len(world.github.mints) == 2


def test_asking_all_at_once_mints_one_token(client: TestClient, world: World) -> None:
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda _: ask(client, "github").json()["access_token"], range(16)))
    assert len(set(answers)) == 1
    assert len(world.github.mints) == 1


def test_clients_do_not_share_a_token_even_of_one_app(world: World) -> None:
    client = world.start(ACCOUNT.model_copy(update={"readonly_app": WRITER}))
    answers = [ask(client, client_id).json()["access_token"] for client_id in SECRETS]
    assert len(set(answers)) == 3
    asked = [(mint.app_id, mint.body) for mint in world.github.mints]
    assert asked[:2] == [
        ("102", {"permissions": dict(READ)}),
        ("102", {"permissions": dict(WRITE)}),
    ]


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


def test_a_body_of_no_declared_length_is_counted_too(client: TestClient) -> None:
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
def test_a_token_that_differs_from_the_request_is_never_given_out(
    client: TestClient, world: World, carried: dict[str, str]
) -> None:
    world.github.granted["102"] = carried
    with capture_logs() as logs:
        r = ask(client, "github")
    assert (r.status_code, r.json()["error"]) == (503, "temporarily_unavailable")
    assert "ghs_" not in f"{r.text}{logs}"


def test_github_refusing_is_said_and_is_not_kept(client: TestClient, world: World) -> None:
    world.github.mint_status = 422
    assert ask(client, "github").status_code == 503
    world.github.mint_status = 201
    assert ask(client, "github").status_code == 200


def test_a_client_whose_files_are_missing_is_refused_and_the_others_work(world: World) -> None:
    (world.files / "example_admin_private_key").unlink()
    client = world.start()
    assert ask(client, "github_admin").status_code == 401
    assert ask(client, "github").status_code == 200
    r = client.get("/readyz")
    assert (r.status_code, r.json()["status"]) == (503, "degraded")
    assert r.json()["missing_secrets"] == ["example_admin_private_key"]
    assert r.json()["clients"] == ["github", "github_readonly"]


@pytest.mark.parametrize("content", [b"short", b"", b"\xff" * 40])
def test_a_client_secret_that_cant_be_right_counts_as_missing(world: World, content: bytes) -> None:
    (world.files / "client_secret_github").write_bytes(content)
    client = world.start()
    assert client.get("/readyz").json()["missing_secrets"] == ["client_secret_github"]
    assert ask(client, "github", client_secret=content.decode("latin-1")).status_code == 401


def test_the_record_holds_hashes_never_tokens(client: TestClient, world: World) -> None:
    token = ask(client, "github").json()["access_token"]
    raw = (world.directory / "state" / "issued.json").read_text()
    assert token not in raw
    (entry,) = json.loads(raw).values()
    assert entry["client_id"] == "github"


def test_no_log_line_has_a_secret_a_token_or_a_key(client: TestClient, world: World) -> None:
    world.github.held["102"] = {"contents": "read"}
    with capture_logs() as logs:
        token = ask(client, "github").json()["access_token"]
        ask(client, "github", client_secret=WRONG)
        world.github.mint_status = 500
        ask(client, "github_admin")
    assert {line["event"] for line in logs} == {
        "the App's installation lacks permissions",
        "no token from GitHub",
    }
    for private in (token, SECRETS["github"], WRONG, pem()):
        assert private not in str(logs)
