"""Every module the app serves, in the order clients list them. ``make module`` adds new ones.

Seeded by template-core: yours.
"""

from app_github_mcp.module import Module

# module:imports (`make module` adds an import above this line)


def build_modules() -> tuple[Module, ...]:
    """Build every module with its real adapters."""
    return (
        # module:modules (`make module` adds a call above this line)
    )
