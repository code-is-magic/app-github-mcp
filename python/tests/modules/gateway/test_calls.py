"""Reading a message: one way to understand it, or none."""

import json

import pytest

from app_github_mcp.modules.gateway.domain.calls import BadCallError, Code, parse

GOOD = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_me"}}


def test_a_request() -> None:
    call = parse(json.dumps(GOOD).encode())
    assert (call.id, call.method, call.tool, call.arguments) == (1, "tools/call", "get_me", {})
    assert json.loads(call.body) == GOOD


def test_a_notification_has_no_id() -> None:
    call = parse(b'{"jsonrpc": "2.0", "method": "notifications/initialized"}')
    assert (call.id, call.tool) == (None, None)


def test_text_is_passed_on_as_it_was() -> None:
    text = 'na\N{LATIN SMALL LETTER I WITH DIAERESIS} \\n \u2028 {"owner": 1}'
    call = parse(json.dumps({**GOOD, "params": {"arguments": {"body": text}}}).encode())
    assert call.arguments == {"body": text}
    assert json.loads(call.body)["params"]["arguments"] == {"body": text}


def test_a_workflows_own_inputs_can_have_any_name() -> None:
    inputs = {"Owner": "x", "NAME": "y"}
    call = parse(json.dumps({**GOOD, "params": {"arguments": {"inputs": inputs}}}).encode())
    assert call.arguments == {"inputs": inputs}


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("", Code.PARSE),
        ("{", Code.PARSE),
        ("\udcff", Code.PARSE),
        ('{"id": NaN}', Code.PARSE),
        ('{"id": 1e999, "method": "ping"}', Code.PARSE),
        ("[" * 100_000, Code.PARSE),
        ('"\\ud800"', Code.PARSE),
        # Two readers could disagree about these.
        ('{"id": 1, "id": 2, "method": "ping"}', Code.PARSE),
        (
            '{"id": 1, "method": "tools/call", "params": {"owner": "a", "owner": "b"}}',
            Code.PARSE,
        ),
        ('{"id": 1, "method": "ping", "Method": "tools/call"}', Code.INVALID_PARAMS),
        ('{"id": 1, "method": "ping", "param\u017f": {}}', Code.INVALID_PARAMS),
        # A batch, whatever is in it.
        ("[]", Code.INVALID_REQUEST),
        ('[{"jsonrpc": "2.0", "id": 1, "method": "ping"}]', Code.INVALID_REQUEST),
        # Not a request or a notification.
        ("1", Code.INVALID_PARAMS),
        ('{"id": 1, "result": {}}', Code.INVALID_REQUEST),
        ('{"id": true, "method": "ping"}', Code.INVALID_REQUEST),
        ('{"id": {}, "method": "ping"}', Code.INVALID_REQUEST),
        ('{"method": "tools/call"}', Code.INVALID_REQUEST),
        ('{"id": 1, "method": "notifications/initialized"}', Code.INVALID_REQUEST),
        ('{"id": 1, "method": "ping", "params": []}', Code.INVALID_PARAMS),
    ],
)
def test_anything_else_is_refused(body: str, code: Code) -> None:
    with pytest.raises(BadCallError) as caught:
        parse(body.encode("utf-8", "surrogateescape"))
    assert caught.value.code == code


@pytest.mark.parametrize("name", ["Owner", "OWNER", "u\u017fer", "Repo", "ORG", "Organization"])
def test_an_argument_that_names_an_owner_is_spelt_one_way(name: str) -> None:
    body = json.dumps({**GOOD, "params": {"arguments": {name: "x"}}})
    with pytest.raises(BadCallError, match="another case"):
        _ = parse(body.encode()).arguments
