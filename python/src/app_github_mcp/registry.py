"""Every module the app serves, in the order clients list them. ``make module`` adds new ones.

Seeded by template-core: yours.
"""

from app_github_mcp.module import Module
from app_github_mcp.modules.common.adapters.clock import SystemClock
from app_github_mcp.modules.gateway.module import build_module as build_gateway
from app_github_mcp.modules.gateway.settings import GatewaySettings
from app_github_mcp.modules.github_app.adapters.http import GithubAppHttp
from app_github_mcp.modules.github_app.settings import GithubAppSettings

# module:imports (`make module` adds an import above this line)


def build_modules() -> tuple[Module, ...]:
    """Build every module with its real adapters."""
    clock = SystemClock()
    github = GithubAppHttp(GithubAppSettings(), clock)
    return (
        build_gateway(GatewaySettings(), github, clock),
        # module:modules (`make module` adds a call above this line)
    )
