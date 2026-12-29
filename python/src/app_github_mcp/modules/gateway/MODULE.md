---
# Validated frontmatter (a flat YAML subset). Never edit `depends_on` by hand: `make deps-sync`
# writes it from the code's imports, so a new dependency shows up as a reviewed diff here.
name: gateway
summary: "The front of github-mcp-server: every call goes on with its owner's GitHub token."
owner: project
status: active
depends_on: [github_app]
interfaces: [rest]
scaffold: python/feature@v2.8.0
---

# Gateway

The front of github-mcp-server: every call goes on with its owner's GitHub token.

## Shape

- `domain/`: `calls.py`, reading one MCP message; `tools.py`, every tool and the argument that names
  its owner; `arguments.py`, the names of every tool's arguments; `searches.py`, whether a search is
  limited to one owner; `merging.py`, one answer out of several accounts'; `routing.py`, what a call
  is about; `policy.py`, the three clients and the permissions of each, fixed; `models.py`, what the
  ports speak.
- `ports/`: `inbound.py`, the use cases (issue a token, authorise a bearer, route a call,
  readiness); `outbound.py`, the accounts, and the server behind.
- `application/`: `service.py`, the use cases; `caller_tokens.py`, the signed tokens that clients
  get; `app_tokens.py`, GitHub's tokens, one for each client on each account.
- `adapters/`: `rest.py`, the routes; `mcp.py`, answering an MCP call; `oauth.py`, the token endpoint; `mcp_server.py`, passing calls
  on; `everyone.py`, asking every account; `tool_list.py`, the tool list with this service's own words
  for what it answers itself; `answers.py`, what this service answers itself; `bodies.py`, reading a body up to a limit.
- `settings.py`: the accounts, their Apps and the secret files (the README lists them).
- `module.py`: wires them; `registry.py` lists it.

## What must stay true

- A call that names a configured owner goes on with that owner's token or not at all.
- A request never chooses permissions: they follow from the client that authenticated.
- What goes on to github-mcp-server is this service's own writing of the message it read, and a
  message that two readers could understand differently is refused (`calls.py` says why).
- An answer that lacks an account's part says so before anything else.
- A tool that isn't in `tools.py`, or an argument that isn't in `arguments.py`, is refused before any
  token is chosen, and both tables are compared with the real server's.
- A client never gets a GitHub token, and its own token never goes on.
- Nothing secret is logged or shown, and no argument: names, statuses and permission levels only.
- `github_readonly` is read-only three times: its token can't write, the server hides its write
  tools, and this service refuses them.

[docs/github-mcp-server.md](../../../../../docs/github-mcp-server.md) has what this relies on.

## Rules

`make lint` enforces them: domain < ports < application < adapters inside the module; no framework
in `domain` or `application`; other modules only through their `ports` and only as declared in
`depends_on`; `common` freely.
