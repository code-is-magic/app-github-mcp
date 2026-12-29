"""``/readyz``: what works and what doesn't, by name; and tokens narrowed to an installation."""

from fastapi.testclient import TestClient

from app_github_mcp.modules.gateway.domain.policy import READ, WRITE
from tests.modules.gateway.conftest import World, ask
from tests.modules.github_app.fakes import LIFETIME

# An installation whose owner hasn't accepted the App's new permissions yet.
LAGGING = {"actions": "read", "contents": "write", "pull_requests": "write", "metadata": "read"}


def test_all_is_well(client: TestClient) -> None:
    assert ask(client, "github").status_code == 200
    r = client.get("/readyz")
    assert (r.status_code, r.json()) == (
        200,
        {
            "status": "ok",
            "clients": ["github", "github_admin", "github_readonly"],
            "missing_secrets": [],
            "upstream": "ok",
            "degraded_permissions": {},
        },
    )


def test_github_mcp_server_being_down_is_not_ready(client: TestClient, world: World) -> None:
    world.server.down = True
    r = client.get("/readyz")
    assert (r.status_code, r.json()["upstream"]) == (503, "unreachable")
    # Still alive: a restart would not help.
    assert client.get("/healthz").status_code == 200


def test_a_lagging_installation_narrows_the_token_and_shows(
    client: TestClient, world: World
) -> None:
    world.github.held["102"] = LAGGING
    assert ask(client, "github").status_code == 200
    assert [mint.body for mint in world.github.mints] == [{"permissions": LAGGING}]
    r = client.get("/readyz")
    assert (r.status_code, r.json()["status"]) == (200, "ok-degraded")
    assert r.json()["degraded_permissions"] == {
        "github": {
            "actions": "wanted write, granted read",
            "checks": "wanted read, granted nothing",
            "issues": "wanted write, granted nothing",
            "statuses": "wanted read, granted nothing",
        }
    }


def test_an_owner_accepting_the_permissions_ends_the_lag(client: TestClient, world: World) -> None:
    everything, world.github.held["102"] = world.github.held["102"], LAGGING
    ask(client, "github")
    assert client.get("/readyz").json()["status"] == "ok-degraded"
    world.github.held["102"] = everything
    world.clock.at += LIFETIME
    ask(client, "github")
    assert client.get("/readyz").json()["status"] == "ok"


def test_the_read_only_client_stays_read_only_on_a_writing_app(
    client: TestClient, world: World
) -> None:
    world.github.held["101"] = LAGGING
    assert ask(client, "github_readonly").status_code == 200
    assert [mint.body for mint in world.github.mints] == [
        {"permissions": dict.fromkeys(LAGGING, "read")}
    ]
    lacking = client.get("/readyz").json()["degraded_permissions"]["github_readonly"]
    assert set(lacking) == set(READ) - set(LAGGING)


def test_nothing_but_metadata_is_no_token(client: TestClient, world: World) -> None:
    world.github.held["102"] = {"metadata": "read", "workflows": "write"}
    assert ask(client, "github").status_code == 503
    assert world.github.mints == []
    # One real permission is enough.
    world.github.held["102"] = {"metadata": "read", "contents": "read"}
    assert ask(client, "github").status_code == 200


def test_a_token_wider_than_the_narrowed_request_is_discarded(
    client: TestClient, world: World
) -> None:
    world.github.held["102"] = LAGGING
    world.github.granted["102"] = dict(WRITE)
    assert ask(client, "github").status_code == 503
