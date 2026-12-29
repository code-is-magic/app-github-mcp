"""Wires the module: its service, the driven adapters it needs, and its interface over it."""

import httpx2
import structlog

from app_github_mcp.module import Module
from app_github_mcp.modules.common.ports.outbound import Clock
from app_github_mcp.modules.gateway.adapters.mcp_server import McpServerHttp
from app_github_mcp.modules.gateway.adapters.rest import build_router
from app_github_mcp.modules.gateway.application.service import GatewayService
from app_github_mcp.modules.gateway.settings import GatewaySettings, load_deployment
from app_github_mcp.modules.github_app.ports.outbound import GithubAppPort

NAME = "gateway"
DESCRIPTION = "The front of github-mcp-server: every call goes on with its owner's GitHub token."


def build_module(
    settings: GatewaySettings,
    github: GithubAppPort,
    clock: Clock,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> Module:
    """Build the module (``registry.py`` calls this); ``transport`` stands in for the MCP server."""
    deployment = load_deployment(settings.accounts, settings.secrets_dir)
    if deployment.missing:
        log = structlog.get_logger(__name__)
        log.warning("secret files missing or too short", files=deployment.missing)
    server = McpServerHttp(settings.upstream, transport=transport)
    service = GatewayService(deployment, github, server, clock)
    return Module(name=NAME, description=DESCRIPTION, router=build_router(service, server))
