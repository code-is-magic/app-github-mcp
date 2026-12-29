"""What every implementation of the module's driven ports must do.

``test_contract.py`` runs it against each of them.
"""

from app_github_mcp.modules.gateway.ports.outbound import McpServer
from tests.outbound import ContractSuite


class McpServerContract(ContractSuite):
    """The suite; the server behind each ``port`` is up."""

    async def test_it_answers(self, port: McpServer) -> None:
        assert await port.answers()
