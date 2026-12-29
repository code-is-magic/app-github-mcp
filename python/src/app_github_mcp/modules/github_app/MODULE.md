---
# Validated frontmatter (a flat YAML subset). Never edit `depends_on` by hand: `make deps-sync`
# writes it from the code's imports, so a new dependency shows up as a reviewed diff here.
name: github_app
summary: "Mints short-lived GitHub App installation tokens with a fixed, checked set of permissions."
owner: project
status: active
depends_on: []
interfaces: []
scaffold: python/integration@v2.8.0
---

# GitHub App

Mints short-lived GitHub App installation tokens with a fixed, checked set of permissions.

An integration: the port to one other system and its adapters. It serves no interface (no
`module.py`): a feature imports `ports/outbound.py` (`make deps-sync` then lists this module in its
`depends_on`) and takes the port as an argument, and `registry.py` wires the real adapter in.

## Shape

- `domain/`: `models.py`, an App and the token minted for it; `permissions.py`, the rules: ask for
  what is wanted at no more than what the installation holds, and accept exactly what was asked for.
- `ports/outbound.py`: the async port, and how it fails: `GithubAppError` and one subclass per kind,
  from the shared taxonomy in `app_github_mcp.outbound`. Its messages are safe to log.
- `adapters/http.py`: the port over GitHub's REST API; `adapters/signing.py`, the App's JWT.
- `settings.py`: where GitHub's API is (`APP_GITHUB_MCP_GITHUB_APP_BASE_URL`, github.com's if unset).

## Why it narrows

An App's owner can give it a new permission, but each installation keeps the old set until its
account accepts. Asking for more than the installation holds makes GitHub refuse the whole token, so
the adapter reads the installation's permissions first (kept for ten minutes) and asks for the
overlap. What is left out comes back as `degraded`, for the caller to report.

## Tests

- `contract.py`: what every `GithubAppPort` must do. `test_contract.py` runs it against the fake and
  the adapter; add a class there for every new adapter.
- `test_permissions.py`: the rules alone, with hypothesis.
- `test_http.py`: the adapter against httpx2's MockTransport: requests, caches, errors.
- `test_live.py`: mints one read-only token with a real App, `make test-live` with
  `LIVE_APP_OWNER`, `LIVE_APP_ID` and `LIVE_APP_PRIVATE_KEY` set; skipped without them.

## Rules

`make lint` enforces them: domain < ports < adapters inside the module; no framework in `domain`;
other modules use it only through `ports`, as declared in their `depends_on`.
