"""Which client gets which permissions: fixed here, reviewed with the code, never from a request.

A client is one MCP server as its users know it; its id is what it authenticates with. Which GitHub
App backs a client is deployment configuration (``settings.py``). What the App is asked for is not.

No token is limited to a list of repositories: it covers all that the App is installed on.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

type ClientId = Literal["github_readonly", "github", "github_admin"]
type Level = Literal["read", "write", "admin"]

READ: Mapping[str, Level] = MappingProxyType(
    {
        "actions": "read",
        "actions_variables": "read",
        "administration": "read",
        "artifact_metadata": "read",
        "checks": "read",
        "code_quality": "read",
        "contents": "read",
        "deployments": "read",
        "environments": "read",
        "issues": "read",
        "merge_queues": "read",
        "metadata": "read",
        "packages": "read",
        "pull_requests": "read",
        "repository_custom_properties": "read",
        "repository_projects": "read",
        "security_events": "read",
        "statuses": "read",
        "vulnerability_alerts": "read",
    }
)

WRITE: Mapping[str, Level] = MappingProxyType(
    {
        "contents": "write",
        "pull_requests": "write",
        "issues": "write",
        "actions": "write",
        "checks": "read",
        "statuses": "read",
        "metadata": "read",
    }
)


@dataclass(frozen=True)
class Policy:
    """What one client may do."""

    client_id: ClientId
    permissions: Mapping[str, Level] | None
    """What its tokens ask for; None is everything the App's installation holds."""
    readonly: bool
    """Whether github-mcp-server is told to hide its write tools, whatever the caller sent. The
    token can't write either way."""


POLICIES: Mapping[ClientId, Policy] = MappingProxyType(
    {
        "github_readonly": Policy("github_readonly", READ, readonly=True),
        "github": Policy("github", WRITE, readonly=False),
        "github_admin": Policy("github_admin", None, readonly=False),
    }
)
