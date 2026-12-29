"""The contract suites against every implementation of the module's driven ports."""

import httpx2
import pytest

from app_github_mcp.modules.gateway.adapters.mcp_server import McpServerHttp
from app_github_mcp.modules.gateway.ports.outbound import McpServer
from tests.modules.gateway.contract import McpServerContract
from tests.modules.gateway.fakes import UPSTREAM, FakeMcpServer


class TestMcpServerHttp(McpServerContract):
    implementation = McpServerHttp

    @pytest.fixture
    def port(self) -> McpServer:
        return McpServerHttp(UPSTREAM, transport=httpx2.MockTransport(FakeMcpServer().handler))
