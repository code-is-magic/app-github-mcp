<!-- Seeded by template-core: this file is yours. -->
# app-github-mcp

GitHub MCP for several accounts: every call uses the right GitHub App token

A small service in front of GitHub's own
[github-mcp-server](https://github.com/github/github-mcp-server) that turns GitHub App keys into
MCP servers an MCP client or gateway can use:

- **Clients never hold a GitHub credential of their own.** A client proves itself with a secret at
  an OAuth `client_credentials` endpoint and gets a token that lasts minutes.
- **Three fixed levels of access.** `github_readonly` can only read, `github` can also write to
  contents, issues, pull requests and Actions, and `github_admin` has all that its App holds. What a
  level asks GitHub for is code, never a request's choice, and a token whose permissions differ from
  what was asked for is thrown away.
- **Nobody else gets through.** github-mcp-server passes on any GitHub token it is given; this
  service passes on only tokens that it issued itself.

## Run it

github-mcp-server listens where only this service reaches it, and this service listens on port 8000:

| Path | For |
| --- | --- |
| `POST /oauth/token` | OAuth 2.0 client credentials (HTTP Basic or form), for the three client ids above |
| `GET /healthz` | whether the process is alive: always 200 |
| `GET /readyz` | what works, by name, without any value: 503 when a file is missing or github-mcp-server is down; `ok-degraded` when an installation lacks a permission |
| anything else | MCP, with the bearer from `/oauth/token` |

Configuration is environment variables:

| Variable | Meaning |
| --- | --- |
| `APP_GITHUB_MCP_GATEWAY_UPSTREAM` | base URL of github-mcp-server, run as `http` |
| `APP_GITHUB_MCP_GATEWAY_ACCOUNT` | the GitHub account and the App behind each level, as JSON: `{"owner": "example-user", "readonly_app": "example-reader", "write_app": "example-writer", "admin_app": "example-admin"}`. One App can back several levels |
| `APP_GITHUB_MCP_GATEWAY_SECRETS_DIR` | the directory of the files below; `/run/secrets` if unset |
| `APP_GITHUB_MCP_GATEWAY_STATE_PATH` | where the hashes of issued tokens are kept, so that a restart refuses nobody; `/data/issued.json` if unset. Mount a volume that uid 10001 can write |

Secrets are files, one value each. `<app>` is the App's slug with `_` for `-`:

| File | Holds |
| --- | --- |
| `client_secret_github_readonly`, `client_secret_github`, `client_secret_github_admin` | each client's secret, at least 32 characters |
| `<app>_app_id` | the App's id |
| `<app>_private_key` | the App's private key (PEM) |

A missing file stops only the clients that need it.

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
