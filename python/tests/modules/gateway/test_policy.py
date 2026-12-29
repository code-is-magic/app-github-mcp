"""What each client asks for, against made-up Apps that hold just enough for it."""

import pytest
from pydantic import ValidationError

from app_github_mcp.modules.gateway.domain.policy import POLICIES, READ, WRITE
from app_github_mcp.modules.gateway.settings import Account, GatewaySettings, file_names
from app_github_mcp.modules.github_app.domain.permissions import RANK, narrow
from tests.modules.gateway.fakes import ACCOUNTS, ADMIN, READER, UPSTREAM, WRITER

# A made-up App that backs both the read-only and the write client: the widest either may ask for.
# Written out, so that a change of what a client asks for has to be made here too.
EXAMPLE_APP = {
    "actions": "write",
    "actions_variables": "read",
    "administration": "read",
    "artifact_metadata": "read",
    "checks": "read",
    "code_quality": "read",
    "contents": "write",
    "deployments": "read",
    "environments": "read",
    "issues": "write",
    "merge_queues": "read",
    "metadata": "read",
    "packages": "read",
    "pull_requests": "write",
    "repository_custom_properties": "read",
    "repository_projects": "read",
    "security_events": "read",
    "statuses": "read",
    "vulnerability_alerts": "read",
}
# No token of the first two clients reads or changes secrets, workflows or the account itself.
NEVER = {
    "agent_secrets",
    "codespaces_secrets",
    "dependabot_secrets",
    "secret_scanning_alerts",
    "secrets",
    "workflows",
}


def test_the_three_clients() -> None:
    assert {client_id: policy.readonly for client_id, policy in POLICIES.items()} == {
        "github_readonly": True,
        "github": False,
        "github_admin": False,
    }
    assert POLICIES["github_readonly"].permissions == READ
    assert POLICIES["github"].permissions == WRITE
    assert POLICIES["github_admin"].permissions is None


def test_the_read_only_client_only_reads() -> None:
    assert set(READ.values()) == {"read"}


def test_the_write_client_writes_to_these_and_reads_two_more() -> None:
    writes = {name for name, level in EXAMPLE_APP.items() if level == "write"}
    assert {name for name, level in WRITE.items() if level == "write"} == writes
    assert {name for name, level in WRITE.items() if level != "write"} == {
        "checks",
        "metadata",
        "statuses",
    }


def test_neither_client_asks_for_what_it_must_never_have() -> None:
    assert not NEVER & {*READ, *WRITE}
    assert not {"administration", "environments"} & set(WRITE)


@pytest.mark.parametrize("wanted", [READ, WRITE])
def test_one_app_can_back_both(wanted: dict[str, str]) -> None:
    """Nothing is asked for that the example App lacks, so neither token is ever narrowed."""
    assert all(RANK[EXAMPLE_APP[name]] >= RANK[level] for name, level in wanted.items())


def test_the_read_only_client_reads_all_that_the_example_app_holds() -> None:
    assert set(READ) == set(EXAMPLE_APP)
    assert narrow(READ, EXAMPLE_APP) == (dict(READ), {})


def test_clients_of_one_app_share_its_files_and_nothing_else() -> None:
    assert file_names("github", "an-app") == (
        "client_secret_github",
        "an_app_app_id",
        "an_app_private_key",
    )
    assert file_names("github_readonly", "an-app")[1:] == file_names("github", "an-app")[1:]
    assert file_names("github_readonly", "an-app")[0] != file_names("github", "an-app")[0]


def test_each_client_has_its_own_app() -> None:
    assert [ACCOUNTS[0].app_for(client_id) for client_id in POLICIES] == [READER, WRITER, ADMIN]


@pytest.mark.parametrize(
    "wrong",
    [
        {"owner": ""},
        {"owner": "two words"},
        {"owner": "a/b"},
        {"write_app": "../elsewhere"},
        {"write_app": "Example_App"},
        {"unknown": "x"},
    ],
)
def test_an_account_that_cant_be_right_stops_the_app(wrong: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        Account.model_validate({**ACCOUNTS[0].model_dump(), **wrong})


def test_an_owner_can_be_listed_once() -> None:
    again = ACCOUNTS[0].model_copy(update={"owner": ACCOUNTS[0].owner.upper()})
    for accounts in ((), (*ACCOUNTS, again)):
        with pytest.raises(ValidationError):
            GatewaySettings.model_validate({"upstream": UPSTREAM, "accounts": accounts})
