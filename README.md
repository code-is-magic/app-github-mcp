<!-- Seeded by template-core: this file is yours. -->
# app-github-mcp

GitHub MCP for several accounts: every call uses the right GitHub App token

A small service in front of GitHub's own
[github-mcp-server](https://github.com/github/github-mcp-server). A GitHub App's token works for one
account only, so an MCP server that is given one covers one account. This service holds the Apps of
several accounts and picks the token by the owner that each call names:

- **One set of tools for all accounts.** `owner: example-user` uses that user's App and
  `owner: example-org` that organisation's, in any case. A call that names a configured owner goes
  on with that owner's token or not at all.
- **Everyone else's public things can be read**, never written.
- **Clients never hold a GitHub credential.** A client proves itself with a secret at an OAuth
  `client_credentials` endpoint and gets a token of this service that lasts minutes and is worth
  nothing at GitHub.
- **Three fixed levels of access.** `github_readonly` can only read, `github` can also write to
  contents, issues, pull requests and Actions, and `github_admin` has all that its App holds. What a
  level asks GitHub for is code, never a request's choice, and a token whose permissions differ from
  what was asked for is thrown away.
- **One account failing stops only its own calls**, and `/readyz` says which.

## Run it

github-mcp-server v2.3.0 listens where only this service reaches it, run as `http` with
`--toolsets=context,repos,issues,pull_requests,users,actions,code_security,dependabot,labels`. A
tool this service doesn't know is refused, so change the version of both together
([docs/github-mcp-server.md](docs/github-mcp-server.md)). This service listens on port 8000:

| Path | For |
| --- | --- |
| `POST /oauth/token` | OAuth 2.0 client credentials (HTTP Basic or form), for the three client ids above |
| `GET /healthz` | whether the process is alive: always 200 |
| `GET /readyz` | what works, by name, without any value: `ok`, `degraded` (some account's calls fail or lack a permission) or, with a 503, `down` (nothing works, or a secret file is missing) |
| `POST /`, `/mcp`, `/readonly`, `/x/<toolset>`, `/x/<toolset>/readonly` | MCP, with the bearer from `/oauth/token` |

Every merge to `main` publishes the image, for linux/amd64, as
`ghcr.io/code-is-magic/app-github-mcp:sha-<commit>`; the summary page of the
[`image` run](.github/workflows/image.yml) has the reference with its digest, to pin.

It keeps no state and writes no file, so its container can be read-only. Configuration is
environment variables:

| Variable | Meaning |
| --- | --- |
| `APP_GITHUB_MCP_GATEWAY_UPSTREAM` | base URL of github-mcp-server |
| `APP_GITHUB_MCP_GATEWAY_ACCOUNTS` | the GitHub accounts and the App behind each level, as a JSON list: `[{"owner": "example-user", "readonly_app": "example-reader", "write_app": "example-writer", "admin_app": "example-admin"}, ...]`. One App can back several levels, and several accounts if it is installed on each |
| `APP_GITHUB_MCP_GATEWAY_SECRETS_DIR` | the directory of the files below; `/run/secrets` if unset |

Secrets are files, one value each. `<app>` is the App's slug with `_` for `-`:

| File | Holds |
| --- | --- |
| `client_secret_github_readonly`, `client_secret_github`, `client_secret_github_admin` | each client's secret, at least 32 random characters: it also signs that client's tokens |
| `<app>_app_id` | the App's id |
| `<app>_private_key` | the App's private key (PEM) |

A missing file stops only the calls that need it.

## What a call may be about

| Call | Whose token |
| --- | --- |
| a tool with an `owner` (or `org`, `organization`) | that owner's; a fork's destination decides; a parent issue has to be of the same owner |
| the same, with an owner that isn't configured | reads: any configured account's, enough for public things; writes: refused |
| the same, without the owner | refused, saying which argument is needed |
| a search limited to one owner (`owner`, `repo:`, `org:`, `user:`) | that owner's |
| any other search, `get_teams` (its `user` is a person, whose teams any account can have) | every account's, and the answers merged |
| `get_me` | none: this service answers which accounts it covers and what it may do |
| a `repo://owner/...` resource, a completion | that owner's; owners are completed from the configured ones |
| listing tools or prompts, `initialize`, `ping` | none |
| a batch, an unknown tool, method or argument | refused |

A merged answer has the `items` of every account, a public result found through several once;
`accounts`, with each account's own `total_count` and whether it has `more_pages`; and a `note`. The
totals overlap, so they are not added up, and `page` applies to each account. If asking an account
fails, the note starts with `INCOMPLETE` and says whose results are missing; if all fail, so does the
call.

Logs have the client, the tool, whose token was used and the status, never an argument or a token.

Generated from [template-core](https://github.com/Richard-Lynch/template-core):
`.copier-answers.yml` records the version and answers; Renovate opens a PR for each template release
(or `make update` takes it locally, and `make drift` says whether you are behind). Start with
[REPO.md](REPO.md), the map of this repo.

## Develop

Host needs: docker (with compose), python3 and node (for the devcontainer CLI). Everything else runs
in this checkout's devcontainer, the same one CI uses. Each checkout and git worktree gets its own.

```bash
make bootstrap # once, after `copier copy`: git init, devcontainer, first commit, GitHub repo, CI
make up         # build/start the devcontainer (postCreate: `make setup` = deps + git hooks)
make            # list targets; on the host every target runs in this checkout's container
make check      # the gate: every hook and linter, types, tests
make fix        # format + autofix
make clean      # remove all this checkout made in Docker (`make down` keeps the volumes)
make urls       # host addresses of the dev servers (ports are Docker-assigned per checkout)
```

Each layer of this repo (a stack or a service) adds its own targets: `make` lists them, and
[docs/template/README.md](docs/template/README.md) indexes the layers this repo has, each with its
doc (how to work in it, its targets, its rules). Every lifecycle (add a stack or a module, take a
template release, clean up) is a make target with a Claude Code skill:
[docs/template/lifecycles.md](docs/template/lifecycles.md).

Commit and push as usual from the host or the container: the git hooks run in the devcontainer.
`main` is protected: changes land by squash-merged PR once CI is green. Repository settings
(rulesets, environments, Pages) are code in `.github/`: `make repo-check`, `make repo-apply`.
