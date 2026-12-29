---
# Validated frontmatter (a flat YAML subset). Never edit `depends_on` by hand: `make deps-sync`
# writes it from the code's imports, so a new dependency shows up as a reviewed diff here.
name: gateway
summary: "The authenticated front of github-mcp-server: issues tokens to clients and forwards their MCP calls."
owner: project
status: active
depends_on: [github_app]
interfaces: [rest]
scaffold: python/feature@v2.8.0
---

# Gateway

The authenticated front of github-mcp-server: issues tokens to clients and forwards their MCP calls.

## Shape

- `domain/`: `policy.py`, the three clients and the permissions of each, fixed; `models.py`, what the
  ports speak.
- `ports/`: `inbound.py`, the use cases (issue a token, authorise a bearer, readiness);
  `outbound.py`, the record of issued tokens and the server behind.
- `application/`: `service.py`, the use cases over the driven ports and `github_app`'s port.
- `adapters/`: `rest.py`, the routes; `oauth.py`, the token endpoint; `mcp_server.py`, passing calls
  on; `issued_file.py`, the record of issued tokens; `bodies.py`, reading a body up to a limit.
- `settings.py`: the account, its Apps and the secret files (the README lists them).
- `module.py`: wires them; `registry.py` lists it.

## What must stay true

- A request never chooses permissions: they follow from the client that authenticated.
- A bearer that was not issued here never reaches github-mcp-server.
- Nothing secret is logged or shown: names, statuses and permission levels only.
- `github_readonly` is read-only twice: its token can't write, and the server hides its write tools.

## Rules

`make lint` enforces them: domain < ports < application < adapters inside the module; no framework
in `domain` or `application`; other modules only through their `ports` and only as declared in
`depends_on`; `common` freely.
