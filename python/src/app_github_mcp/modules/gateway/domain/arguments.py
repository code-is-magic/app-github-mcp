"""The arguments of every tool of the pinned github-mcp-server, spelt as it spells them.

Its decoder takes ``Parent_Owner`` for ``parent_owner`` and drops what it doesn't know. This service
does neither: a call with any name that isn't here is refused, so there is nothing in a call that
this service overlooked. ``tests/modules/gateway/test_tools.py`` compares the names with the pinned
version's own schemas.
"""

from collections.abc import Mapping
from types import MappingProxyType


def _names(text: str) -> frozenset[str]:
    return frozenset(text.split())


ARGUMENTS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "actions_get": _names("method owner repo resource_id"),
        "actions_list": _names(
            "method owner page perPage repo resource_id workflow_jobs_filter workflow_runs_filter"
        ),
        "actions_run_trigger": _names("inputs method owner ref repo run_id workflow_id"),
        "add_comment_to_pending_review": _names(
            "body line owner path pullNumber repo side startLine startSide subjectType"
        ),
        "add_issue_comment": _names("body comment_id issue_number owner reaction repo"),
        "add_reply_to_pull_request_comment": _names(
            "body commentId owner pullNumber reaction repo"
        ),
        "create_branch": _names("branch from_branch owner repo"),
        "create_or_update_file": _names(
            "allow_symlink_write branch content message owner path repo sha"
        ),
        "create_pull_request": _names(
            "base body draft head maintainer_can_modify owner repo reviewers title"
        ),
        "create_repository": _names("autoInit description name organization private"),
        "delete_file": _names("branch message owner path repo"),
        "fork_repository": _names("organization owner repo"),
        "get_code_scanning_alert": _names("alertNumber owner repo"),
        "get_commit": _names("detail owner page perPage repo sha"),
        "get_dependabot_alert": _names("alertNumber owner repo"),
        "get_file_contents": _names("fields owner path ref repo sha"),
        "get_job_logs": _names("failed_only job_id owner repo return_content run_id tail_lines"),
        "get_label": _names("name owner repo"),
        "get_latest_release": _names("owner repo"),
        "get_me": _names(""),
        "get_release_by_tag": _names("owner repo tag"),
        "get_tag": _names("owner repo tag"),
        "get_team_members": _names("org team_slug"),
        "get_teams": _names("user"),
        "issue_read": _names("issue_number method owner page perPage repo"),
        "issue_write": _names(
            "assignees body duplicate_of issue_fields issue_number labels method milestone "
            "owner parent_issue_number parent_owner parent_repo repo state state_reason "
            "title type"
        ),
        "label_write": _names("color description method name new_name owner repo"),
        "list_branches": _names("owner page perPage repo"),
        "list_code_scanning_alerts": _names("owner page perPage ref repo severity state tool_name"),
        "list_commits": _names("author fields owner page path perPage repo sha since until"),
        "list_dependabot_alerts": _names("after owner perPage repo severity state"),
        "list_issue_fields": _names("owner repo"),
        "list_issue_types": _names("owner repo"),
        "list_issues": _names(
            "after direction field_filters fields labels orderBy owner perPage repo since state"
        ),
        "list_label": _names("after owner perPage repo"),
        "list_pull_requests": _names(
            "base direction fields head owner page perPage repo sort state"
        ),
        "list_releases": _names("fields owner page perPage repo"),
        "list_repository_collaborators": _names("affiliation owner page perPage repo"),
        "list_tags": _names("owner page perPage repo"),
        "merge_pull_request": _names(
            "commit_message commit_title expectedHeadSha merge_method owner pullNumber repo"
        ),
        "pull_request_read": _names("after method owner page perPage pullNumber repo"),
        "pull_request_review_write": _names(
            "body commitID event method owner pullNumber repo resolutionReason threadId"
        ),
        "push_files": _names("branch files message owner repo"),
        "search_code": _names("fields order page perPage query sort"),
        "search_commits": _names("order page perPage query sort"),
        "search_issues": _names("fields order owner page perPage query repo sort"),
        "search_pull_requests": _names("fields order owner page perPage query repo sort"),
        "search_repositories": _names("minimal_output order page perPage query sort"),
        "search_users": _names("order page perPage query sort"),
        "sub_issue_write": _names(
            "after_id before_id issue_number method owner replace_parent repo sub_issue_id"
        ),
        "ui_get": _names("method owner repo"),
        "update_code_scanning_alert": _names(
            "alertNumber assignees create_request dismissed_comment dismissed_reason owner "
            "repo state"
        ),
        "update_dependabot_alert": _names(
            "alertNumber assignees dismissed_comment dismissed_reason owner repo state"
        ),
        "update_issue_comment": _names("body comment_id owner repo"),
        "update_pull_request": _names(
            "base body draft maintainer_can_modify owner pullNumber repo reviewers state title"
        ),
        "update_pull_request_branch": _names("expectedHeadSha owner pullNumber repo"),
    }
)
# In no schema: the forms that github-mcp-server serves to clients with a UI send it with their
# call, to say that the user has filled them in.
FROM_FORMS: Mapping[str, frozenset[str]] = MappingProxyType(
    dict.fromkeys(
        ("create_pull_request", "issue_write", "update_pull_request"), _names("_ui_submitted")
    )
)
