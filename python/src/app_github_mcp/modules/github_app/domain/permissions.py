"""Which permissions to ask GitHub for, and whether it granted exactly those."""

from collections.abc import Mapping

from app_github_mcp.modules.github_app.domain.models import Level, Permissions

# Lowest first. A granted level outside this table counts as not granted.
RANK: Mapping[str, int] = {"read": 1, "write": 2, "admin": 3}
# GitHub adds this to every token, asked for or not.
IMPLICIT: Permissions = {"metadata": "read"}


def narrow(
    wanted: Permissions, granted: Mapping[str, str]
) -> tuple[dict[str, Level], dict[str, str]]:
    """Intersect ``wanted`` with what an installation holds: never wider than either.

    GitHub refuses the whole token when one permission is more than the installation holds, which
    happens whenever its owner hasn't accepted an App's new permissions yet.

    Returns:
        What to ask for (each permission at the lower of the two levels), and what was lowered or
        dropped, as name to "wanted X, granted Y".
    """
    request: dict[str, Level] = {}
    degraded: dict[str, str] = {}
    for name, level in sorted(wanted.items()):
        have = granted.get(name)
        match have:
            case "read" | "write" | "admin" if RANK[have] < RANK[level]:
                request[name] = have
                degraded[name] = f"wanted {level}, granted {have}"
            case "read" | "write" | "admin":
                request[name] = level
            case _:
                degraded[name] = f"wanted {level}, granted nothing"
    return request, degraded


def grants_something(request: Permissions) -> bool:
    """Whether ``request`` has anything beyond what every token has."""
    return any(IMPLICIT.get(name) != level for name, level in request.items())


def differences(requested: Permissions, granted: Mapping[str, str]) -> list[str]:
    """How a token's permissions differ from the request, in either direction; empty when equal.

    The lines are logged, so of GitHub's answer they have only the levels that this service knows.
    """
    missing = [
        f"{name}: wanted {level}, granted {_known(granted.get(name))}"
        for name, level in sorted(requested.items())
        if granted.get(name) != level
    ]
    extra = [
        f"EXTRA {_known(level)} permission that was not asked for"
        for name, level in sorted(granted.items())
        if name not in requested and IMPLICIT.get(name) != level
    ]
    return missing + extra


def _known(level: str | None) -> str:
    if level is None:
        return "nothing"
    return level if level in RANK else "an unknown level"
