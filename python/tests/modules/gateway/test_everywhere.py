"""Searches that cover every account, and who the caller is."""

import json

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, JsonValue
from structlog.testing import capture_logs

from app_github_mcp.modules.gateway.adapters import mcp_server
from app_github_mcp.modules.gateway.domain.policy import ClientId
from app_github_mcp.modules.gateway.domain.tools import TOOLS
from tests.modules.gateway.conftest import World, bearer, call_tool, failure, message
from tests.modules.gateway.fakes import ORG, USER, found, said

SEARCHES = sorted(name for name, tool in TOOLS.items() if tool.kind == "search")
SENT = "https://api.github.test/search/issues?q=a+bug"
OF_USER, OF_ORG = "9002", "9102"  # the installations of the client "github" on the two accounts


class Merged(BaseModel):
    note: str
    accounts: list[dict[str, JsonValue]]
    items: list[dict[str, JsonValue]]


def item(tool: str, name: str) -> dict[str, JsonValue]:
    """A result of ``tool``; two of the same name are the same thing."""
    match tool:
        case "search_code":
            return {"repository": f"{name}/x", "path": "a.py", "sha": "1", "name": "a.py"}
        case "search_repositories":
            return {"full_name": f"{name}/x", "id": 1}
        case "search_users":
            return {"login": name}
        case _:
            return {"html_url": f"https://github.test/{name}/x/1", "title": "same"}


def search(client: TestClient, tool: str = "search_issues", **arguments: JsonValue) -> Merged:
    r = call_tool(client, "github", tool, query="a bug", **arguments)
    assert r.status_code == 200
    result = r.json()["result"]
    assert result["isError"] is False
    (content,) = result["content"]
    return Merged.model_validate_json(content["text"])


@pytest.mark.parametrize("tool", SEARCHES)
def test_every_account_is_searched_and_each_result_is_there_once(
    client: TestClient, world: World, tool: str
) -> None:
    mine, theirs, public = (item(tool, name) for name in ("mine", "theirs", "public"))
    world.server.answers = {OF_USER: found(mine, public), OF_ORG: found(public, theirs, total=70)}
    answer = search(client, tool)
    assert sorted(world.server.installations) == [OF_USER, OF_ORG]
    assert answer.items == [mine, public, theirs]
    assert answer.accounts == [
        {"account": USER, "total_count": 2, "returned": 2, "more_pages": False},
        {"account": ORG, "total_count": 70, "returned": 2, "more_pages": True},
    ]
    assert "INCOMPLETE" not in answer.note
    assert "never add them up" in answer.note


@pytest.mark.parametrize("tool", SEARCHES)
@pytest.mark.parametrize(("owner", "installation"), [(USER, OF_USER), (ORG, OF_ORG)])
def test_a_search_of_one_owner_is_passed_on_as_it_is(
    client: TestClient, world: World, tool: str, owner: str, installation: str
) -> None:
    r = call_tool(client, "github", tool, query=f"a bug user:{owner}")
    assert world.server.installations == [installation]
    assert r.headers["Content-Type"] == "text/event-stream"


@pytest.mark.parametrize(
    "query", [f"org:{ORG} user:{USER}", f"-org:{ORG}", f"org:{ORG} OR a", f"NOT org:{USER}"]
)
def test_a_search_of_both_or_of_all_but_one_covers_both(
    client: TestClient, world: World, query: str
) -> None:
    world.server.answers = {OF_USER: found(), OF_ORG: found()}
    call_tool(client, "github", "search_issues", query=query)
    assert sorted(world.server.installations) == [OF_USER, OF_ORG]


@pytest.mark.parametrize("tool", ["search_issues", "search_pull_requests"])
@pytest.mark.parametrize("query", ["crash NOT hang", "foo()", "TypeError: x", '"a'])
def test_an_owner_argument_counts_with_unclear_text(
    client: TestClient, world: World, tool: str, query: str
) -> None:
    """What the text means isn't plain, so every account is asked, but for that owner's things."""
    world.server.answers = {OF_USER: found(), OF_ORG: found()}
    call_tool(client, "github", tool, query=query, owner=ORG)
    assert sorted(world.server.installations) == [OF_USER, OF_ORG]
    for sent in world.server.messages:
        assert sent["params"] == {
            "name": tool,
            "arguments": {"query": f"user:{ORG} {query}", "owner": ORG},
        }


@pytest.mark.parametrize("tool", SEARCHES)
@pytest.mark.parametrize(
    ("broken", "reason"),
    [
        (
            said(f"failed: GET {SENT}: 403 API rate limit exceeded []", failed=True),
            "GitHub answered with HTTP status 403 (rate limit)",
        ),
        (
            said(f"failed with query 'a bug': GET {SENT}: 422 Validation Failed []", failed=True),
            "GitHub answered with HTTP status 422",
        ),
        (
            said("Resource not accessible by integration", failed=True),
            "the account's GitHub App lacks a permission for it",
        ),
        (
            {"error": {"code": -32603, "message": "it broke on 'a bug'"}},
            "github-mcp-server could not do it",
        ),
        (500, "github-mcp-server answered with HTTP status 500"),
        (said("not json"), "github-mcp-server's answer is not of the expected kind"),
        ({"result": 1}, "github-mcp-server's answer can't be read"),
    ],
    ids=[
        "rate-limit",
        "tool-failed",
        "permission",
        "rpc-error",
        "http-error",
        "not-a-page",
        "not-an-answer",
    ],
)
def test_one_side_failing_is_said_first(
    client: TestClient,
    world: World,
    tool: str,
    broken: dict[str, JsonValue] | int,
    reason: str,
) -> None:
    mine = item(tool, "mine")
    world.server.answers = {OF_USER: found(mine), OF_ORG: broken}
    answer = search(client, tool)
    assert answer.items == [mine]
    assert answer.note.startswith(f"INCOMPLETE: nothing from {ORG} is here")
    assert answer.accounts[1] == {"account": ORG, "error": reason}
    assert "a bug" not in answer.note


def test_an_account_without_a_token_is_said_to_be_missing(world: World) -> None:
    world.github.installations["201"].clear()
    world.server.answers = {OF_USER: found()}
    answer = search(world.start())
    assert answer.note.startswith(f"INCOMPLETE: nothing from {ORG} is here")
    assert "no token" in str(answer.accounts[1]["error"])


def test_github_giving_up_early_is_said(client: TestClient, world: World) -> None:
    world.server.answers = {OF_USER: found(cut=True), OF_ORG: found()}
    assert f"ran out of time in {USER}'s search" in search(client).note


def test_every_side_failing_is_a_failure(client: TestClient, world: World) -> None:
    world.server.answers = {OF_USER: said("no 'secret words'", failed=True), OF_ORG: 500}
    text = failure(call_tool(client, "github", "search_code", query="secret words"))
    assert "secret" not in text
    assert text.startswith("it failed for every account.")
    assert f"{USER}: github-mcp-server could not do it; {ORG}: github-mcp-server answered" in text
    world.github.mint_status = 500
    text = failure(call_tool(client, "github_admin", "search_code", query="x"))
    assert text == "no account can be asked right now: GitHub gave this server no token"


def test_github_mcp_server_being_down_is_a_failure(client: TestClient, world: World) -> None:
    headers = bearer(client, "github")
    world.server.down = True
    body = message("tools/call", name="search_code", arguments={"query": "x"})
    assert "is unreachable" in failure(client.post("/", json=body, headers=headers))


@pytest.mark.parametrize("tool", SEARCHES)
@pytest.mark.parametrize(
    ("paging", "total", "more"),
    [
        ({}, 30, False),
        ({}, 31, True),
        ({"page": 2, "perPage": 10}, 20, False),
        ({"page": 2, "perPage": 10}, 21, True),
        ({"page": 9, "perPage": 100}, 5000, True),
        ({"page": 10, "perPage": 100}, 5000, False),  # GitHub shows only the first 1000
    ],
)
def test_whether_there_are_more_pages(
    client: TestClient,
    world: World,
    tool: str,
    paging: dict[str, JsonValue],
    total: int,
    *,
    more: bool,
) -> None:
    world.server.answers = {OF_USER: found(total=total), OF_ORG: found()}
    answer = search(client, tool, **paging)
    assert (f"Only the first 1000 of {USER}'s" in answer.note) == (total > 1000)
    assert [side["more_pages"] for side in answer.accounts] == [more, False]
    for sent in world.server.messages:
        assert sent["params"] == {
            "name": tool,
            "arguments": {"query": "a bug", **paging},
        }


@pytest.mark.parametrize("tool", SEARCHES)
def test_paging_is_read_as_github_mcp_server_reads_it(
    client: TestClient, world: World, tool: str
) -> None:
    world.server.answers = {OF_USER: found(total=31), OF_ORG: found(total=40)}
    first = search(client, tool, page=0, perPage="0")
    assert [side["more_pages"] for side in first.accounts] == [True, True]
    second = search(client, tool, page="2", perPage="20")
    assert [side["more_pages"] for side in second.accounts] == [False, False]
    sent = [arguments_of(message) for message in world.server.messages]
    assert sent[:2] == [{"query": "a bug", "page": 1, "perPage": 30}] * 2
    assert sent[2:] == [{"query": "a bug", "page": 2, "perPage": 20}] * 2


def arguments_of(sent: dict[str, JsonValue]) -> JsonValue:
    params = sent["params"]
    assert isinstance(params, dict)
    return params["arguments"]


@pytest.mark.parametrize("page", ["x", "nan", -1, 1.5, True, [1], 1001])
def test_paging_that_is_no_number_is_refused(
    client: TestClient, world: World, page: JsonValue
) -> None:
    r = call_tool(client, "github", "search_code", query="x", page=page)
    assert "'page' has to be a whole number" in r.json()["error"]["message"]
    assert world.server.seen == []


def test_files_whose_paths_differ_in_case_are_two(client: TestClient, world: World) -> None:
    upper: dict[str, JsonValue] = {"repository": "a/x", "path": "src/Foo.py"}
    lower: dict[str, JsonValue] = {"repository": "a/x", "path": "src/foo.py"}
    world.server.answers = {OF_USER: found(upper), OF_ORG: found(lower, upper)}
    assert search(client, "search_code").items == [upper, lower]


def test_chosen_fields_still_tell_results_apart(client: TestClient, world: World) -> None:
    one: dict[str, JsonValue] = {"title": "same", "html_url": "https://github.test/1"}
    two: dict[str, JsonValue] = {"title": "same", "html_url": "https://github.test/2"}
    world.server.answers = {OF_USER: found(one, two), OF_ORG: found(two)}
    answer = search(client, fields=["title"])
    assert answer.items == [{"title": "same"}, {"title": "same"}]
    for sent in world.server.messages:
        assert json.dumps(sent).count('"fields": ["title", "html_url"]') == 1


def test_results_that_cant_be_told_apart_are_all_kept(client: TestClient, world: World) -> None:
    world.server.answers = {OF_USER: found({"title": "same"}), OF_ORG: found({"title": "same"})}
    assert len(search(client).items) == 2


def test_a_persons_teams_come_from_every_account(client: TestClient, world: World) -> None:
    def teams(*orgs: tuple[str, list[JsonValue]]) -> dict[str, JsonValue]:
        return said(json.dumps([{"org": org, "teams": of} for org, of in orgs]))

    both: list[JsonValue] = [{"name": "a"}, {"name": "b"}]
    world.server.answers = {OF_USER: teams((ORG, []), ("other", [])), OF_ORG: teams((ORG, both))}
    r = call_tool(client, "github", "get_teams", user=USER)
    answer = Merged.model_validate_json(r.json()["result"]["content"][0]["text"])
    assert sorted(world.server.installations) == [OF_USER, OF_ORG]
    assert answer.items == [{"org": ORG, "teams": both}, {"org": "other", "teams": []}]
    assert answer.accounts == [{"account": USER, "returned": 2}, {"account": ORG, "returned": 1}]
    assert "total_count" not in answer.note
    world.server.answers = {OF_USER: said("null"), OF_ORG: 500}
    r = call_tool(client, "github", "get_teams", user=USER)
    answer = Merged.model_validate_json(r.json()["result"]["content"][0]["text"])
    assert (answer.items, answer.note[:10]) == ([], "INCOMPLETE")


@pytest.mark.parametrize(("orgs", "teams"), [(100, 1), (1, 100)], ids=["orgs", "teams"])
def test_teams_that_may_be_cut_off_are_said(
    client: TestClient, world: World, orgs: int, teams: int
) -> None:
    of: list[JsonValue] = [{"name": str(i)} for i in range(teams)]
    many = said(json.dumps([{"org": f"o{i}", "teams": of} for i in range(orgs)]))
    world.server.answers = {OF_USER: many, OF_ORG: said("null")}
    r = call_tool(client, "github", "get_teams", user=USER)
    note = Merged.model_validate_json(r.json()["result"]["content"][0]["text"]).note
    assert note.startswith("INCOMPLETE: only the first 100 organisations")
    assert f"{USER}'s access, and there may be more" in note
    assert f"{ORG}'s access, and there may be more" not in note


def test_whose_teams_has_to_be_said(client: TestClient, world: World) -> None:
    assert "'user' is needed" in failure(call_tool(client, "github", "get_teams"))
    assert world.server.seen == []


def test_one_account_alone_is_not_merged(world: World) -> None:
    client = world.start(accounts=1)
    call_tool(client, "github", "search_code", query="x")
    assert world.server.installations == [OF_USER]


def test_the_log_has_each_side(client: TestClient, world: World) -> None:
    world.server.answers = {
        OF_USER: found({"title": "private"}),
        OF_ORG: said("private", failed=True),
    }
    with capture_logs() as logs:
        search(client)
    calls = sorted((line["owner"], line["result"]) for line in logs if line["event"] == "call")
    assert calls == [(ORG, "failed"), (USER, "ok")]
    assert "private" not in str(logs)


@pytest.mark.parametrize(
    ("client_id", "access"),
    [
        ("github_readonly", "read only"),
        ("github", "read; write contents, issues, pull requests and Actions"),
        ("github_admin", "everything that each account's GitHub App may do"),
    ],
)
def test_get_me_says_what_is_covered_and_asks_nobody(
    client: TestClient, world: World, client_id: ClientId, access: str
) -> None:
    r = call_tool(client, client_id, "get_me")
    answer = json.loads(r.json()["result"]["content"][0]["text"])
    assert (answer["accounts"], answer["access"]) == ([USER, ORG], access)
    assert (world.server.seen, world.github.mints) == ([], [])


def test_the_tool_list_describes_the_answers_given_here(client: TestClient, world: World) -> None:
    schema: JsonValue = {"type": "object"}
    tools: list[JsonValue] = [
        {"name": name, "description": "theirs", "outputSchema": schema}
        for name in ("get_me", "search_code", "get_teams", "get_commit")
    ]
    listed: dict[str, JsonValue] = {"tools": tools, "ttlMs": 0, "resultType": "complete"}
    nobody = "0" * 36
    world.server.answers = {nobody: {"result": listed}}
    result = client.post("/", json=message("tools/list"), headers=bearer(client, "github")).json()
    me, code, teams, commit = result["result"]["tools"]
    assert "which GitHub accounts" in me["description"]
    assert code["description"].startswith("theirs This server covers several accounts")
    assert "user is required" in teams["description"]
    assert not any("outputSchema" in tool for tool in (me, code, teams))
    assert commit == tools[3]
    assert (result["result"]["ttlMs"], result["result"]["resultType"]) == (0, "complete")


@pytest.mark.parametrize(
    ("answer", "status"),
    [(500, 502), ({"error": {"code": 1, "message": "x"}}, 200)],
    ids=["http-error", "rpc-error"],
)
def test_no_tool_list_is_an_error(
    client: TestClient, world: World, answer: dict[str, JsonValue] | int, status: int
) -> None:
    world.server.answers = {"0" * 36: answer}
    r = client.post("/", json=message("tools/list"), headers=bearer(client, "github"))
    assert r.status_code == status
    assert "error" in r.json()


def test_an_answer_without_end_is_given_up_on(
    client: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_server, "MAX_ANSWER", 200)
    world.server.answers = {OF_USER: found(), OF_ORG: said("x" * 300)}
    assert search(client).accounts[1]["error"] == "github-mcp-server's answer is too large"
