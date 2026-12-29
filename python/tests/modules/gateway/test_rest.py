"""The MCP front: who gets through, on which paths, and what goes on and comes back."""

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app_github_mcp.modules.gateway.adapters import mcp
from app_github_mcp.modules.gateway.application.caller_tokens import EXPIRES_IN, GRACE
from tests.modules.gateway.conftest import World, ask, bearer, call_tool, message
from tests.modules.gateway.fakes import ORG, SECRETS, STRANGER, USER
from tests.modules.github_app.fakes import pem

LIST = message("tools/list")


@pytest.mark.parametrize(
    "path", ["/", "/mcp", "/readonly", "/x/repos", "/.well-known/oauth-protected-resource", "/docs"]
)
def test_every_path_wants_a_bearer(client: TestClient, world: World, path: str) -> None:
    for r in (client.get(path), client.post(path, json=LIST)):
        assert r.status_code == 401
        assert "invalid_token" in r.headers["WWW-Authenticate"]
    assert world.server.seen == []


def test_only_a_token_issued_here_gets_through(client: TestClient, world: World) -> None:
    good = bearer(client, "github")["Authorization"]
    head, _, signature = good.rpartition(".")
    client_id, expires = head.split(".")[1:]
    wrong = [
        "Bearer ghs_someoneelses",
        "Bearer ",
        "Bearer",
        good.replace("Bearer", "Basic"),
        f"{head}.{'0' * len(signature)}",
        good.replace(client_id, "github_admin"),
        good.replace(client_id, "root"),
        good.replace(expires, str(int(expires) + 1)),
        f"{good}.x",
    ]
    for header in wrong:
        assert client.post("/", json=LIST, headers={"Authorization": header}).status_code == 401
    assert world.server.seen == []
    assert client.post("/", json=LIST, headers={"Authorization": good}).status_code == 200


def test_a_token_expires(client: TestClient, world: World) -> None:
    headers = bearer(client, "github")
    world.clock.at += EXPIRES_IN + GRACE - timedelta(seconds=1)
    assert client.post("/", json=LIST, headers=headers).status_code == 200
    world.clock.at += timedelta(seconds=1)
    assert client.post("/", json=LIST, headers=headers).status_code == 401


def test_a_token_survives_a_restart_but_not_a_new_secret(client: TestClient, world: World) -> None:
    headers = bearer(client, "github")
    assert world.start().post("/", json=LIST, headers=headers).status_code == 200
    (world.files / "client_secret_github").write_text("another made-up secret " * 4)
    assert world.start().post("/", json=LIST, headers=headers).status_code == 401


def test_a_caller_never_sees_or_sends_a_github_token(client: TestClient, world: World) -> None:
    mine = bearer(client, "github")["Authorization"]
    assert "ghs_" not in mine
    r = call_tool(client, "github", "get_commit", owner=USER, repo="x")
    (seen,) = world.server.seen
    assert seen.headers["Authorization"] == "Bearer ghs_9002_1"
    assert mine.removeprefix("Bearer ") not in str(seen.headers)
    assert "ghs_" not in f"{r.headers}{r.text}"


@pytest.mark.parametrize(
    "path", ["/", "/mcp", "/mcp/", "/readonly", "/x/repos", "/x/repos/readonly"]
)
def test_the_servers_own_paths(client: TestClient, world: World, path: str) -> None:
    r = client.post(path, json=message("ping"), headers=bearer(client, "github"))
    assert (r.status_code, r.headers["Content-Type"]) == (200, "text/event-stream")
    assert json.loads(r.text.split("data: ")[1])["result"] == {"path": path}
    assert (r.headers["Mcp-Kept"], "X-Dropped" in r.headers) == ("yes", False)


@pytest.mark.parametrize(
    "path",
    ["/insiders", "/x/repos/insiders", "/x/repos/insiders/readonly", "/mcp%3Ffeatures=x", "/a"],
)
def test_no_other_path_exists(client: TestClient, world: World, path: str) -> None:
    assert client.post(path, json=LIST, headers=bearer(client, "github")).status_code == 404
    assert world.server.seen == []


@pytest.mark.parametrize("method", ["GET", "DELETE", "PUT"])
def test_there_is_nothing_but_post(client: TestClient, method: str) -> None:
    r = client.request(method, "/mcp", headers=bearer(client, "github"))
    assert (r.status_code, r.headers["Allow"]) == (405, "POST")


def test_nothing_that_adds_tools_goes_on(client: TestClient, world: World) -> None:
    headers = {
        **bearer(client, "github"),
        "X-MCP-Insiders": "true",
        "X-MCP-Features": "x",
        "Cookie": "made=up",
        "X-MCP-Toolsets": "repos",
        "MCP-Protocol-Version": "2025-06-18",
    }
    client.post("/mcp?features=x", json=LIST, headers=headers)
    (seen,) = world.server.seen
    assert str(seen.url) == "http://mcp.test:8082/mcp"
    assert not {"x-mcp-insiders", "x-mcp-features", "cookie"} & set(seen.headers)
    assert (seen.headers["X-MCP-Toolsets"], seen.headers["MCP-Protocol-Version"]) == (
        "repos",
        "2025-06-18",
    )


def test_read_only_is_forced_whatever_the_caller_says(client: TestClient, world: World) -> None:
    headers = {**bearer(client, "github_readonly"), "X-MCP-Readonly": "false"}
    client.post("/", json=LIST, headers=headers)
    client.post("/", json=LIST, headers=bearer(client, "github"))
    forced, not_forced = world.server.seen
    assert forced.headers.get_list("X-MCP-Readonly") == ["true"]
    assert "X-MCP-Readonly" not in not_forced.headers


def test_a_batch_is_refused(client: TestClient, world: World) -> None:
    r = client.post("/", json=[LIST, LIST], headers=bearer(client, "github"))
    assert (r.status_code, r.json()["error"]["code"]) == (400, -32600)
    assert "batches" in r.json()["error"]["message"]
    assert world.server.seen == []


def test_a_new_protocols_result_says_what_it_is(client: TestClient) -> None:
    headers = {**bearer(client, "github"), "MCP-Protocol-Version": "2026-07-28"}
    r = client.post("/", json=message("tools/call", name="get_me"), headers=headers)
    assert r.json()["result"]["resultType"] == "complete"


def test_github_mcp_server_being_down_is_a_502(client: TestClient, world: World) -> None:
    headers = bearer(client, "github")
    world.server.down = True
    for method in ("ping", "tools/list"):
        assert client.post("/", json=message(method), headers=headers).status_code == 502


def test_a_body_over_the_limit_is_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp, "MAX_BODY", 10)
    headers = bearer(client, "github")
    assert client.post("/", content=b"x" * 11, headers=headers).status_code == 413
    assert client.post("/", content=b"x" * 10, headers=headers).status_code == 400


def test_the_log_says_who_did_what_and_nothing_private(client: TestClient, world: World) -> None:
    private = "made-up private text"
    with capture_logs() as logs:
        token = ask(client, "github").json()["access_token"]
        call_tool(
            client,
            "github",
            "issue_write",
            owner=ORG,
            repo="made-up-repo",
            body=private,
        )
        call_tool(client, "github", "get_commit", owner=STRANGER, repo="x", sha=private)
        call_tool(client, "github", "create_branch", owner=STRANGER, repo="x", branch=private)
        call_tool(client, "github", private, owner=USER)
        client.post("/", content=private, headers=bearer(client, "github"))
        client.post("/", json=message(private), headers=bearer(client, "github"))
        client.post("/", json=LIST, headers=bearer(client, "github"))
        world.github.mint_status = 500
        call_tool(client, "github_admin", "get_commit", owner=USER, repo="x")
    calls = [
        (line.get("call"), line.get("owner"), line["result"])
        for line in logs
        if line["event"] == "call"
    ]
    assert calls == [
        ("issue_write", ORG, 200),
        ("get_commit", USER, 200),  # whose token it was
        ("create_branch", None, "refused"),
        ("unknown tool", None, "invalid"),
        (None, None, "malformed"),
        ("unknown method", None, "invalid"),
        ("tools/list", "-", "ok"),
        ("get_commit", None, "refused"),
    ]
    everything = str(logs)
    for secret in (private, "made-up-repo", STRANGER, token, "ghs_", SECRETS["github"], pem()):
        assert secret not in everything
