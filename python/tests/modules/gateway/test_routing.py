"""Whose token each call goes on with: for every tool, client and account."""

import json

import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import JsonValue

from app_github_mcp.modules.gateway.domain.policy import POLICIES, ClientId
from app_github_mcp.modules.gateway.domain.tools import TOOLS
from tests.modules.gateway.conftest import World, bearer, call_tool, failure, message
from tests.modules.gateway.fakes import ORG, RIGHT_INSTALLATION, STRANGER, USER
from tests.modules.gateway.test_tools import REAL
from tests.modules.gateway.valid_calls import OWNER, READS, WRITES, Arguments, about, every
from tests.modules.github_app.fakes import LIFETIME

CLIENTS = tuple(POLICIES)


@pytest.mark.parametrize("client_id", CLIENTS)
@pytest.mark.parametrize("owner", [USER, ORG])
@pytest.mark.parametrize(("tool", "arguments"), [*every(READS), *every(WRITES)])
def test_a_call_naming_an_owner_uses_only_that_owners_token(
    client: TestClient,
    world: World,
    tool: str,
    arguments: Arguments,
    owner: str,
    client_id: ClientId,
) -> None:
    refused = tool in WRITES and client_id == "github_readonly"
    for spelling in (owner, owner.upper(), owner.lower()):
        r = call_tool(client, client_id, tool, **about(arguments, spelling))
        if refused:
            assert r.json()["error"]["code"] == -32602
            assert "unknown tool" in r.json()["error"]["message"]
    if refused:
        assert world.server.seen == []
        assert world.github.mints == []
    else:
        right = RIGHT_INSTALLATION[client_id, owner]
        assert world.server.installations == [right] * 3
        # Not even asked for: no other account's token exists.
        assert [mint.path.split("/")[3] for mint in world.github.mints] == [right]


@pytest.mark.parametrize(("tool", "arguments"), every(READS))
def test_other_peoples_things_can_be_read(
    client: TestClient, world: World, tool: str, arguments: Arguments
) -> None:
    assert call_tool(client, "github", tool, **about(arguments, STRANGER)).status_code == 200
    assert world.server.installations == [RIGHT_INSTALLATION["github", USER]]


@pytest.mark.parametrize("client_id", ["github", "github_admin"])
@pytest.mark.parametrize(("tool", "arguments"), every(WRITES))
def test_other_peoples_things_cant_be_written(
    client: TestClient, world: World, tool: str, arguments: Arguments, client_id: ClientId
) -> None:
    text = failure(call_tool(client, client_id, tool, **about(arguments, STRANGER)))
    assert text == f"{STRANGER} can only be read: this server writes to {USER}, {ORG} alone"
    assert world.server.seen == []


def test_only_a_tools_own_arguments_are_accepted(client: TestClient, world: World) -> None:
    """For every tool: each name in another case, and one that it doesn't have."""
    calls = (*every(READS), *every(WRITES), ("get_me", {}), ("get_teams", {"user": OWNER}))
    for tool, arguments in calls:
        given = about(arguments, USER)
        for name in REAL[tool].arguments:
            for variant in (name.upper(), name.title(), f"{name} "):
                refused(client, world, tool, {**given, variant: ORG})
        refused(client, world, tool, {**given, "made_up": ORG})


@pytest.mark.parametrize("name", ["Parent_Owner", "PARENT_OWNER", "parent_owner ", "parentOwner"])
def test_a_parents_owner_cant_be_spelt_past_the_check(
    client: TestClient, world: World, name: str
) -> None:
    child: dict[str, JsonValue] = {"method": "create", "owner": USER, "repo": "x", "title": "t"}
    parent: dict[str, JsonValue] = {"parent_issue_number": 1, "parent_repo": "y"}
    refused(client, world, "issue_write", {**child, **parent, name: ORG})


@pytest.mark.parametrize("tool", ["search_code", "search_commits", "search_repositories"])
def test_a_search_without_an_owner_argument_refuses_one(
    client: TestClient, world: World, tool: str
) -> None:
    refused(client, world, tool, {"query": "a bug", "owner": ORG, "repo": "example"})


def refused(client: TestClient, world: World, tool: str, arguments: dict[str, JsonValue]) -> None:
    """Assert that the call is an error, with no token asked for and nothing passed on."""
    r = call_tool(client, "github_admin", tool, **arguments)
    assert r.json()["error"]["code"] == -32602, (tool, arguments)
    assert world.github.mints == []
    assert world.server.seen == []


@pytest.mark.parametrize("tool", sorted(name for name in READS if "search" in name))
def test_a_search_with_a_control_character_is_refused(
    client: TestClient, world: World, tool: str
) -> None:
    for code in (*range(0x20), *range(0x7F, 0xA0)):
        for query in (f"{chr(code)}org:{ORG}{chr(code)}", f"org:{ORG} a{chr(code)}b"):
            text = failure(call_tool(client, "github", tool, query=query))
            assert "control characters" in text
    assert world.github.mints == []
    assert world.server.seen == []


@pytest.mark.parametrize("tool", ["create_pull_request", "issue_write", "update_pull_request"])
def test_a_form_can_say_that_it_was_filled_in(client: TestClient, world: World, tool: str) -> None:
    call_tool(client, "github", tool, **about(WRITES[tool][0], USER), _ui_submitted=True)
    assert world.server.installations == ["9002"]


@pytest.mark.parametrize("tool", sorted({n for n in (*READS, *WRITES) if "search" not in n}))
def test_a_call_that_names_no_owner_is_refused(client: TestClient, world: World, tool: str) -> None:
    for nothing in ({}, {TOOLS[tool].owner[-1]: ""}, {TOOLS[tool].owner[-1]: None}):
        assert "say whose" in failure(call_tool(client, "github", tool, **nothing))
    assert world.server.seen == []


def test_a_parent_issue_has_to_be_of_the_same_account(client: TestClient, world: World) -> None:
    child = {"method": "create", "owner": USER, "repo": "x", "title": "t"}
    for parent in (ORG, STRANGER):
        r = call_tool(client, "github", "issue_write", **child, parent_owner=parent)
        assert "no token covers two accounts" in failure(r)
    assert world.server.seen == []
    call_tool(client, "github", "issue_write", **child, parent_owner=USER.upper())
    assert world.server.installations == ["9002"]


def test_an_owner_alone_limits_a_search_of_issues(client: TestClient, world: World) -> None:
    call_tool(client, "github", "search_issues", query="a bug", owner=ORG)
    assert world.server.installations == ["9102"]
    assert json.dumps(world.server.messages).count(f"user:{ORG} a bug") == 1


def test_a_fork_goes_to_its_destination(client: TestClient, world: World) -> None:
    call_tool(client, "github", "fork_repository", owner=STRANGER, repo="x", organization=ORG)
    call_tool(client, "github", "fork_repository", owner=USER, repo="x")
    assert world.server.installations == ["9102", "9002"]
    r = call_tool(client, "github", "fork_repository", owner=USER, repo="x", organization=STRANGER)
    assert "can only be read" in failure(r)


@pytest.mark.parametrize(
    "arguments",
    [
        {"owner": "example-user/../example-org", "repo": "x"},
        {"owner": USER, "repo": "../example-org/x"},
        {"owner": USER, "repo": ".."},
        {"owner": f"{USER}\n", "repo": "x"},
        {"owner": 1, "repo": "x"},
        {"owner": [USER], "repo": "x"},
        {"Owner": ORG, "owner": USER, "repo": "x"},
    ],
)
def test_a_name_that_could_mean_another_owner_is_refused(
    client: TestClient, world: World, arguments: dict[str, JsonValue]
) -> None:
    r = call_tool(client, "github", "get_commit", **arguments)
    assert r.json()["error"]["code"] == -32602
    assert world.server.seen == []


def test_two_equal_keys_are_refused(client: TestClient, world: World) -> None:
    raw = json.dumps(message("tools/call", name="get_commit", arguments={"owner": USER}))
    raw = raw.replace('"owner":', f'"owner": "{ORG}", "owner":')
    r = client.post("/", content=raw, headers=bearer(client, "github"))
    assert (r.status_code, r.json()["error"]["code"]) == (400, -32700)
    assert world.server.seen == []


@pytest.mark.parametrize("tool", ["delete_repository", "", "GET_ME", "get_me ", 1, None])
def test_an_unknown_tool_is_refused(client: TestClient, world: World, tool: JsonValue) -> None:
    body = message("tools/call", name=tool, arguments={"owner": USER, "repo": "x"})
    r = client.post("/", json=body, headers=bearer(client, "github_admin"))
    assert r.json()["error"]["code"] == -32602
    assert world.server.seen == []


def test_a_search_of_everything_and_get_me_wait_for_their_own_answer(client: TestClient) -> None:
    assert "limit a search" in failure(call_tool(client, "github", "search_code", query="x"))
    assert "all accounts" in failure(call_tool(client, "github", "get_teams", user=USER))
    assert "'user' is needed" in failure(call_tool(client, "github", "get_teams"))
    assert f"covers {USER}, {ORG}" in failure(call_tool(client, "github", "get_me"))


@pytest.mark.parametrize(
    "method",
    ["initialize", "ping", "tools/list", "prompts/list", "prompts/get", "server/discover"],
)
def test_what_is_about_no_owner_goes_on_without_a_real_token(
    client: TestClient, world: World, method: str
) -> None:
    client.post("/", json=message(method), headers=bearer(client, "github"))
    (seen,) = world.server.seen
    assert set(seen.headers["Authorization"].removeprefix("Bearer ghs_")) == {"0"}
    assert world.github.mints == []


@pytest.mark.parametrize("method", ["subscriptions/listen", "resources/subscribe", "made/up"])
def test_any_other_method_is_refused(client: TestClient, world: World, method: str) -> None:
    r = client.post("/", json=message(method), headers=bearer(client, "github"))
    assert r.json()["error"]["code"] == -32601
    assert world.server.seen == []


def read(client: TestClient, uri: str) -> httpx2.Response:
    return client.post(
        "/", json=message("resources/read", uri=uri), headers=bearer(client, "github")
    )


def test_a_resource_names_its_owner(client: TestClient, world: World) -> None:
    read(client, f"repo://{ORG}/x/contents/README.md")
    read(client, f"repo://{USER}/x/sha/abc/contents/a%20b")
    assert world.server.installations == ["9102", "9002"]
    read(client, "ui://github-mcp-server/get-me")
    assert set(world.server.installations[-1]) == {"0"}


@pytest.mark.parametrize(
    "uri",
    [
        "",
        "repo://",
        f"repo://{USER}",
        f"repo://{USER}/../{ORG}/x/contents/",
        "repo://example%2Duser/x/contents/",
        f"REPO://{USER}/x/contents/",
        "file:///etc/passwd",
    ],
)
def test_any_other_resource_is_refused(client: TestClient, world: World, uri: str) -> None:
    assert read(client, uri).json()["error"]["code"] == -32602
    assert world.server.seen == []


def complete(client: TestClient, name: str, value: str, **resolved: str) -> httpx2.Response:
    body = message(
        "completion/complete",
        ref={"type": "ref/resource", "uri": "repo://{owner}/{repo}/contents{/path*}"},
        argument={"name": name, "value": value},
        context={"arguments": {**resolved}},
    )
    return client.post("/", json=body, headers=bearer(client, "github"))


def test_completions(client: TestClient, world: World) -> None:
    owners = {"values": [USER, ORG], "total": 2, "hasMore": False}
    assert complete(client, "owner", "exam").json()["result"] == {"completion": owners}
    assert complete(client, "owner", "example-o").json()["result"]["completion"]["total"] == 1
    assert complete(client, "repo", "").json()["error"]["code"] == -32602
    assert world.server.seen == []
    complete(client, "repo", "to", owner=ORG)
    assert world.server.installations == ["9102"]
    prompt = message("completion/complete", ref={"type": "ref/prompt", "name": "x"})
    client.post("/", json=prompt, headers=bearer(client, "github"))
    assert set(world.server.installations[-1]) == {"0"}


def test_one_accounts_app_failing_leaves_the_other_working(world: World) -> None:
    world.github.installations["101"].pop(ORG.lower())
    client = world.start()
    text = failure(call_tool(client, "github_readonly", "get_commit", owner=ORG, repo="x"))
    assert text == f"no access to {ORG} right now: GitHub gave this server no token for it"
    r = call_tool(client, "github_readonly", "get_commit", owner=USER, repo="x")
    assert r.status_code == 200
    assert world.server.installations == ["9001"]


def test_strangers_are_read_with_whichever_token_works(world: World) -> None:
    world.github.installations["102"].clear()
    client = world.start()
    call_tool(client, "github", "get_commit", owner=STRANGER, repo="x")
    assert world.server.installations == ["9102"]
    world.github.installations["201"].clear()
    text = failure(call_tool(world.start(), "github", "get_commit", owner=STRANGER, repo="x"))
    assert text == f"{STRANGER} can't be read right now: GitHub gave this server no token"


def test_no_access_to_a_resource_is_an_error_not_a_tools_result(world: World) -> None:
    world.github.installations["201"].clear()
    r = read(world.start(), f"repo://{ORG}/x/contents/")
    assert r.json()["error"]["code"] == -32603


def test_a_token_is_reused_until_it_is_about_to_expire(client: TestClient, world: World) -> None:
    for _ in range(2):
        call_tool(client, "github", "get_commit", owner=USER, repo="x")
    assert len(world.github.mints) == 1
    world.clock.at += LIFETIME
    call_tool(client, "github", "get_commit", owner=USER, repo="x")
    assert len(world.github.mints) == 2


def test_github_is_left_alone_for_a_while_after_a_failure(client: TestClient, world: World) -> None:
    world.github.mint_status = 500
    for _ in range(3):
        failure(call_tool(client, "github", "get_commit", owner=USER, repo="x"))
    assert len(world.github.mints) == 1
    world.github.mint_status = 201
    world.clock.at += LIFETIME
    assert "result" in call_tool(client, "github", "get_commit", owner=USER, repo="x").text
    assert len(world.server.seen) == 1
