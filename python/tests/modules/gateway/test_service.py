"""``/readyz``: what works and what doesn't, by name."""

import pytest
from fastapi.testclient import TestClient

from tests.modules.gateway.conftest import World, ask, call_tool
from tests.modules.gateway.fakes import ORG, USER

OK = {"status": "ok", "lacking": {}}
NO_TOKEN = {"status": "no token", "lacking": {}}
EVERY_CLIENT = ("github_readonly", "github", "github_admin")


def test_all_is_well(client: TestClient) -> None:
    r = client.get("/readyz")
    assert (r.status_code, r.json()) == (
        200,
        {
            "status": "ok",
            "upstream": "ok",
            "missing_files": [],
            "accounts": {owner: dict.fromkeys(EVERY_CLIENT, OK) for owner in (USER, ORG)},
        },
    )
    assert "ghs_" not in r.text


def test_asking_again_mints_nothing_new(client: TestClient, world: World) -> None:
    client.get("/readyz")
    client.get("/readyz")
    assert len(world.github.mints) == 6


def test_one_accounts_app_failing_is_named_and_the_rest_is_ready(world: World) -> None:
    world.github.installations["201"].clear()
    r = world.start().get("/readyz")
    assert (r.status_code, r.json()["status"]) == (200, "degraded")
    assert r.json()["accounts"] == {
        USER: dict.fromkeys(EVERY_CLIENT, OK),
        ORG: {"github_readonly": OK, "github": NO_TOKEN, "github_admin": NO_TOKEN},
    }


def test_no_account_working_is_down(client: TestClient, world: World) -> None:
    world.github.mint_status = 500
    r = client.get("/readyz")
    assert (r.status_code, r.json()["status"]) == (503, "down")


def test_github_mcp_server_being_down_is_down(client: TestClient, world: World) -> None:
    world.server.down = True
    r = client.get("/readyz")
    assert (r.status_code, r.json()["upstream"]) == (503, "unreachable")
    # Still alive: a restart would not help.
    assert client.get("/healthz").status_code == 200


def test_a_permission_the_installation_lacks_is_named(client: TestClient, world: World) -> None:
    world.github.held["102"] = {"contents": "read", "metadata": "read"}
    r = client.get("/readyz")
    assert (r.status_code, r.json()["status"]) == (200, "degraded")
    health = r.json()["accounts"][USER]["github"]
    assert health["status"] == "lacks permissions"
    assert health["lacking"]["contents"] == "wanted write, granted read"
    assert health["lacking"]["issues"] == "wanted write, granted nothing"


def test_an_apps_missing_file_stops_only_the_calls_that_need_it(world: World) -> None:
    (world.files / "example_agent_private_key").unlink()
    client = world.start()
    r = client.get("/readyz")
    # A mistake in the deployment, which it should notice.
    assert (r.status_code, r.json()["missing_files"]) == (503, ["example_agent_private_key"])
    assert r.json()["accounts"][ORG]["github"] == NO_TOKEN
    for owner, client_id in ((USER, "github"), (ORG, "github_readonly")):
        assert call_tool(client, client_id, "get_commit", owner=owner, repo="x").status_code == 200
    assert world.server.installations == ["9002", "9101"]


@pytest.mark.parametrize("content", [b"short", b"", b"\xff" * 40])
def test_a_client_secret_that_cant_be_right_counts_as_missing(world: World, content: bytes) -> None:
    (world.files / "client_secret_github").write_bytes(content)
    client = world.start()
    r = client.get("/readyz")
    assert (r.status_code, r.json()["missing_files"]) == (503, ["client_secret_github"])
    assert ask(client, "github", client_secret=content.decode("latin-1")).status_code == 401
    assert ask(client, "github_admin").status_code == 200
