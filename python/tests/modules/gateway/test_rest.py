"""The MCP front: only a bearer issued here reaches github-mcp-server, and read-only is forced."""

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app_github_mcp.modules.gateway.adapters import rest
from tests.modules.gateway.conftest import World, ask, bearer
from tests.modules.gateway.fakes import ACCOUNT
from tests.modules.github_app.fakes import LIFETIME

INITIALIZE = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}


@pytest.mark.parametrize(
    "path", ["/", "/mcp", "/readonly", "/x/repos", "/.well-known/oauth-protected-resource", "/docs"]
)
def test_every_path_wants_a_bearer(client: TestClient, world: World, path: str) -> None:
    for r in (client.get(path), client.post(path, json=INITIALIZE)):
        assert r.status_code == 401
        assert "invalid_token" in r.headers["WWW-Authenticate"]
    assert world.server.seen == []


@pytest.mark.parametrize("header", ["Bearer ghs_someoneelses", "Bearer ", "Basic x", "Bearer"])
def test_a_token_that_was_not_issued_here_is_refused(
    client: TestClient, world: World, header: str
) -> None:
    ask(client, "github")
    r = client.post("/", json=INITIALIZE, headers={"Authorization": header})
    assert r.status_code == 401
    assert world.server.seen == []


def test_an_issued_bearer_is_passed_on(client: TestClient, world: World) -> None:
    headers = bearer(client, "github")
    r = client.post("/mcp?x=1", json=INITIALIZE, headers={**headers, "TE": "trailers"})
    assert (r.status_code, r.json()["result"]) == (200, {"path": "/mcp"})
    assert r.headers["X-From"] == "upstream"
    (seen,) = world.server.seen
    assert str(seen.url) == "http://mcp.test:8082/mcp?x=1"
    assert seen.headers["Authorization"] == headers["Authorization"]
    assert seen.headers["Host"] == "mcp.test:8082"
    assert "TE" not in seen.headers


def test_an_escaped_question_mark_stays_in_the_path(client: TestClient, world: World) -> None:
    client.post("/mcp%3Fx=1", json=INITIALIZE, headers=bearer(client, "github"))
    (seen,) = world.server.seen
    assert (seen.url.path, seen.url.query) == ("/mcp?x=1", b"")


def test_read_only_is_forced_whatever_the_caller_says(client: TestClient, world: World) -> None:
    world.github.held["101"] = {"contents": "write", "metadata": "read"}  # narrowed or not
    headers = {**bearer(client, "github_readonly"), "X-MCP-Readonly": "false"}
    assert client.post("/", json=INITIALIZE, headers=headers).status_code == 200
    (seen,) = world.server.seen
    assert seen.headers.get_list("X-MCP-Readonly") == ["true"]


def test_the_write_client_is_not_made_read_only(client: TestClient, world: World) -> None:
    client.post("/", json=INITIALIZE, headers=bearer(client, "github"))
    (seen,) = world.server.seen
    assert "X-MCP-Readonly" not in seen.headers


def test_an_expired_token_is_refused(client: TestClient, world: World) -> None:
    headers = bearer(client, "github")
    world.clock.at += LIFETIME
    assert client.post("/", json=INITIALIZE, headers=headers).status_code == 401
    assert world.server.seen == []


def test_issued_tokens_survive_a_restart(client: TestClient, world: World) -> None:
    headers = bearer(client, "github")
    assert world.start().post("/", json=INITIALIZE, headers=headers).status_code == 200


def test_a_token_ends_with_the_app_or_account_it_was_issued_for(
    client: TestClient, world: World
) -> None:
    headers = bearer(client, "github")
    for change in ({"write_app": "example-admin"}, {"owner": "another-user"}):
        again = world.start(ACCOUNT.model_copy(update=change))
        assert again.post("/", json=INITIALIZE, headers=headers).status_code == 401
    # The same name for another App.
    (world.files / "example_writer_app_id").write_text("999")
    assert world.start().post("/", json=INITIALIZE, headers=headers).status_code == 401
    assert world.server.seen == []


def test_no_argument_token_or_answer_is_logged(
    client: TestClient, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    private = "made-up private text"
    call = {**INITIALIZE, "method": "tools/call", "params": {"arguments": {"body": private}}}
    headers = {**bearer(client, "github"), "X-Private": private}
    with capture_logs() as logs:
        client.post("/", params={"q": private}, json=call, headers=headers)
        world.server.down = True
        client.post("/", params={"q": private}, json=call, headers=headers)
    everything = f"{logs}{''.join(capfd.readouterr())}"
    assert private not in everything
    assert "ghs_" not in everything


def test_an_unreadable_record_counts_as_empty(client: TestClient, world: World) -> None:
    headers = bearer(client, "github")
    (world.directory / "state" / "issued.json").write_text("{not json")
    with capture_logs() as logs:
        again = world.start()
    assert [line["event"] for line in logs] == ["record of issued tokens unreadable"]
    assert again.post("/", json=INITIALIZE, headers=headers).status_code == 401


def test_a_record_that_cant_be_saved_is_said_and_still_counts(world: World) -> None:
    (world.directory / "state").write_text("a file where the directory should be")
    client = world.start()
    with capture_logs() as logs:
        headers = bearer(client, "github")
    assert [line["event"] for line in logs] == ["record of issued tokens not saved"]
    assert client.post("/", json=INITIALIZE, headers=headers).status_code == 200


def test_github_mcp_server_being_down_is_a_502(client: TestClient, world: World) -> None:
    headers = bearer(client, "github")
    world.server.down = True
    assert client.post("/", json=INITIALIZE, headers=headers).status_code == 502


def test_a_body_over_the_limit_is_refused(
    client: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rest, "MAX_BODY", 10)
    headers = bearer(client, "github")
    assert client.post("/", content=b"x" * 11, headers=headers).status_code == 413
    assert client.post("/", content=b"x" * 10, headers=headers).status_code == 200
    assert len(world.server.seen) == 1
