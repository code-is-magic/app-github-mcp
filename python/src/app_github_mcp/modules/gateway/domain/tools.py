"""Every tool of the pinned github-mcp-server: does it write, and which argument names its owner.

A tool that isn't here is refused. ``tests/modules/gateway/test_tools.py`` compares the table with
the tools that the pinned version really lists, so a new version can't add one unnoticed.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal


@dataclass(frozen=True)
class Tool:
    """How to route a call of one tool."""

    writes: bool = False
    owner: tuple[str, ...] = ("owner",)
    """The arguments that can name the owner; the first one given does."""
    same: tuple[str, ...] = ()
    """Arguments that can name another owner whose things it writes too: one token can't do both, so
    they have to agree."""
    kind: Literal["owned", "search", "teams", "me"] = "owned"
    """owned: about one owner's things. search: its query may name owners, or none. teams: about a
    person's teams, which any account can have. me: about the credential itself."""


_READ = Tool()
_WRITE = Tool(writes=True)
_SEARCH = Tool(kind="search")

TOOLS: Mapping[str, Tool] = MappingProxyType(
    {
        "actions_get": _READ,
        "actions_list": _READ,
        "actions_run_trigger": _WRITE,
        "add_comment_to_pending_review": _WRITE,
        "add_issue_comment": _WRITE,
        "add_reply_to_pull_request_comment": _WRITE,
        "create_branch": _WRITE,
        "create_or_update_file": _WRITE,
        "create_pull_request": _WRITE,
        "create_repository": Tool(writes=True, owner=("organization",)),
        "delete_file": _WRITE,
        # The fork is written where it goes, so the destination decides.
        "fork_repository": Tool(writes=True, owner=("organization", "owner")),
        "get_code_scanning_alert": _READ,
        "get_commit": _READ,
        "get_dependabot_alert": _READ,
        "get_file_contents": _READ,
        "get_job_logs": _READ,
        "get_label": _READ,
        "get_latest_release": _READ,
        "get_me": Tool(kind="me"),
        "get_release_by_tag": _READ,
        "get_tag": _READ,
        "get_team_members": Tool(owner=("org",)),
        "get_teams": Tool(owner=("user",), kind="teams"),
        "issue_read": _READ,
        "issue_write": Tool(writes=True, same=("parent_owner",)),
        "label_write": _WRITE,
        "list_branches": _READ,
        "list_code_scanning_alerts": _READ,
        "list_commits": _READ,
        "list_dependabot_alerts": _READ,
        "list_issue_fields": _READ,
        "list_issue_types": _READ,
        "list_issues": _READ,
        "list_label": _READ,
        "list_pull_requests": _READ,
        "list_releases": _READ,
        "list_repository_collaborators": _READ,
        "list_tags": _READ,
        "merge_pull_request": _WRITE,
        "pull_request_read": _READ,
        # Two of its methods take a thread's id and ignore the owner. GitHub lets the owner's token
        # act on the threads of that owner's repositories only, so another's can't be reached.
        "pull_request_review_write": _WRITE,
        "push_files": _WRITE,
        "search_code": _SEARCH,
        "search_commits": _SEARCH,
        "search_issues": _SEARCH,
        "search_pull_requests": _SEARCH,
        "search_repositories": _SEARCH,
        "search_users": _SEARCH,
        "sub_issue_write": _WRITE,
        "ui_get": _READ,
        "update_code_scanning_alert": _WRITE,
        "update_dependabot_alert": _WRITE,
        "update_issue_comment": _WRITE,
        "update_pull_request": _WRITE,
        "update_pull_request_branch": _WRITE,
    }
)
