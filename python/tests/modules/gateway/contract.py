"""What every implementation of the module's driven ports must do.

``test_contract.py`` runs it against each of them.
"""

from datetime import timedelta

from app_github_mcp.modules.gateway.domain.models import IssuedToken
from app_github_mcp.modules.gateway.ports.outbound import IssuedTokens, McpServer
from tests.conftest import NOW
from tests.outbound import ContractSuite

HOUR = timedelta(hours=1)
RECORD = IssuedToken(client_id="github", identity="a/b", expires_at=NOW + HOUR)


class IssuedTokensContract(ContractSuite):
    """The suite; each ``port`` starts empty."""

    async def test_only_what_was_added_is_found(self, port: IssuedTokens) -> None:
        port.add("made-up", RECORD, NOW)
        assert port.find("made-up", NOW) == RECORD
        assert port.find("another", NOW) is None
        assert port.find("", NOW) is None

    async def test_what_has_expired_is_not_found(self, port: IssuedTokens) -> None:
        port.add("made-up", RECORD, NOW)
        assert port.find("made-up", RECORD.expires_at) is None

    async def test_adding_keeps_the_others(self, port: IssuedTokens) -> None:
        port.add("first", RECORD, NOW)
        port.add("second", RECORD, NOW)
        assert port.find("first", NOW) == RECORD


class McpServerContract(ContractSuite):
    """The suite; the server behind each ``port`` is up."""

    async def test_it_answers(self, port: McpServer) -> None:
        assert await port.answers()
