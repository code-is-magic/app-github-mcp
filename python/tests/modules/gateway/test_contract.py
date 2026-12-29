"""The contract suites against every implementation of the module's driven ports."""

from pathlib import Path

import httpx2
import pytest

from app_github_mcp.modules.gateway.adapters.issued_file import IssuedFile
from app_github_mcp.modules.gateway.adapters.mcp_server import McpServerHttp
from app_github_mcp.modules.gateway.ports.outbound import IssuedTokens, McpServer
from tests.modules.gateway.contract import IssuedTokensContract, McpServerContract
from tests.modules.gateway.fakes import UPSTREAM, FakeMcpServer


class TestIssuedFile(IssuedTokensContract):
    implementation = IssuedFile

    @pytest.fixture
    def port(self, tmp_path: Path) -> IssuedTokens:
        return IssuedFile(tmp_path / "issued.json")


class TestMcpServerHttp(McpServerContract):
    implementation = McpServerHttp

    @pytest.fixture
    def port(self) -> McpServer:
        return McpServerHttp(UPSTREAM, transport=httpx2.MockTransport(FakeMcpServer().handler))
