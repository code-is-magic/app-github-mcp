"""A valid call of each tool, about ``OWNER``.

Written out from github-mcp-server's own schemas and source, not from this service's routing table:
the tests compare the two. Where an argument or a method changes whose things a call is about, there
is a call for each.
"""

from collections.abc import Mapping, Sequence

from pydantic import JsonValue

type Arguments = Mapping[str, JsonValue]

OWNER = "OWNER"
IN_REPO: Arguments = {"owner": OWNER, "repo": "example"}
PULL: Arguments = {**IN_REPO, "pullNumber": 1}
ISSUE: Arguments = {**IN_REPO, "issue_number": 1}
ALERT: Arguments = {**IN_REPO, "alertNumber": 1}
FILE: Arguments = {**IN_REPO, "path": "a.txt", "message": "m", "branch": "b"}
SEARCHES: Sequence[Arguments] = (
    {"query": f"a bug org:{OWNER}"},
    {"query": f"user:{OWNER} a bug"},
    {"query": f"repo:{OWNER}/example a bug"},
)
# These two have the arguments as well.
SEARCHES_WITH_OWNER: Sequence[Arguments] = (
    *SEARCHES,
    {"query": "a bug", "owner": OWNER, "repo": "example"},
    {"query": "a bug", "owner": OWNER},
)

READS: Mapping[str, Sequence[Arguments]] = {
    "actions_get": [{**IN_REPO, "method": "get_workflow_run", "resource_id": "1"}],
    "actions_list": [{**IN_REPO, "method": "list_workflows"}],
    "get_code_scanning_alert": [ALERT],
    "get_commit": [{**IN_REPO, "sha": "main"}],
    "get_dependabot_alert": [ALERT],
    "get_file_contents": [{**IN_REPO, "path": "README.md"}],
    "get_job_logs": [{**IN_REPO, "job_id": 1}],
    "get_label": [{**IN_REPO, "name": "bug"}],
    "get_latest_release": [IN_REPO],
    "get_release_by_tag": [{**IN_REPO, "tag": "v1"}],
    "get_tag": [{**IN_REPO, "tag": "v1"}],
    "get_team_members": [{"org": OWNER, "team_slug": "team"}],
    "issue_read": [{**ISSUE, "method": "get"}],
    "list_branches": [IN_REPO],
    "list_code_scanning_alerts": [IN_REPO],
    "list_commits": [IN_REPO],
    "list_dependabot_alerts": [IN_REPO],
    "list_issue_fields": [IN_REPO, {"owner": OWNER}],
    "list_issue_types": [IN_REPO, {"owner": OWNER}],
    "list_issues": [IN_REPO],
    "list_label": [IN_REPO],
    "list_pull_requests": [IN_REPO, {**IN_REPO, "head": "someone:branch"}],
    "list_releases": [IN_REPO],
    "list_repository_collaborators": [IN_REPO],
    "list_tags": [IN_REPO],
    "pull_request_read": [{**PULL, "method": "get"}],
    "search_code": SEARCHES,
    "search_commits": SEARCHES,
    "search_issues": SEARCHES_WITH_OWNER,
    "search_pull_requests": SEARCHES_WITH_OWNER,
    "search_repositories": SEARCHES,
    "search_users": SEARCHES,
    "ui_get": [{**IN_REPO, "method": "labels"}, {"owner": OWNER, "method": "issue_types"}],
}
WRITES: Mapping[str, Sequence[Arguments]] = {
    "actions_run_trigger": [{**IN_REPO, "method": "rerun_workflow_run", "run_id": 1}],
    "add_comment_to_pending_review": [
        {**PULL, "path": "a.txt", "body": "b", "subjectType": "FILE"}
    ],
    "add_issue_comment": [{**ISSUE, "body": "b"}],
    "add_reply_to_pull_request_comment": [{**PULL, "commentId": 1, "body": "b"}],
    "create_branch": [{**IN_REPO, "branch": "b"}],
    "create_or_update_file": [{**FILE, "content": "c"}],
    "create_pull_request": [{**IN_REPO, "title": "t", "head": "someone:b", "base": "main"}],
    "create_repository": [{"name": "example", "organization": OWNER}],
    "delete_file": [FILE],
    "fork_repository": [IN_REPO, {"owner": "someone", "repo": "example", "organization": OWNER}],
    "issue_write": [
        {**IN_REPO, "method": "create", "title": "t"},
        {**ISSUE, "method": "update", "state": "closed"},
        {
            **IN_REPO,
            "method": "create",
            "title": "t",
            "parent_issue_number": 1,
            "parent_owner": OWNER,
            "parent_repo": "other",
        },
    ],
    "label_write": [{**IN_REPO, "method": "create", "name": "bug", "color": "ff0000"}],
    "merge_pull_request": [PULL],
    "pull_request_review_write": [
        {**PULL, "method": "create", "event": "COMMENT", "body": "b"},
        {**PULL, "method": "resolve_thread", "threadId": "PRRT_made_up"},
    ],
    "push_files": [
        {
            **IN_REPO,
            "branch": "b",
            "message": "m",
            "files": [{"path": "a.txt", "content": "c"}],
        }
    ],
    "sub_issue_write": [{**ISSUE, "method": "add", "sub_issue_id": 1}],
    "update_code_scanning_alert": [{**ALERT, "state": "open"}],
    "update_dependabot_alert": [{**ALERT, "state": "open"}],
    "update_issue_comment": [{**IN_REPO, "comment_id": 1, "body": "b"}],
    "update_pull_request": [{**PULL, "title": "t"}],
    "update_pull_request_branch": [PULL],
}
# No owner is in these: who is asking, and a person's teams.
OF_NOBODY = {"get_me", "get_teams"}


def about(arguments: Arguments, owner: str) -> dict[str, JsonValue]:
    """``arguments`` with ``owner`` in place of ``OWNER``."""
    return {
        name: value.replace(OWNER, owner) if isinstance(value, str) else value
        for name, value in arguments.items()
    }


def every(calls: Mapping[str, Sequence[Arguments]]) -> list[tuple[str, Arguments]]:
    """Each call with its tool's name."""
    return [(tool, arguments) for tool, given in calls.items() for arguments in given]
