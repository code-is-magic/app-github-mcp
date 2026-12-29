# What github-mcp-server does in HTTP mode

This service relies on how github-mcp-server v2.3.0
(`ghcr.io/github/github-mcp-server:v2.3.0@sha256:f8ee4dedc7d5c8cb32854ab91cc92a31c55a8a5510708cf8742e9f9427588ca6`)
behaves with
`http --port=8082 --toolsets=context,repos,issues,pull_requests,users,actions,code_security,dependabot,labels`.
All of it was read in that version's source and tried against that image, unless a line says
otherwise. Check it again before changing the version.

## Sessions and streaming

- It is stateless. It gives out no `Mcp-Session-Id`, ignores one that it is sent, and wants no
  `initialize` first. So every request can have a different token, and nothing has to be remembered
  between two.
- `GET` and `DELETE` are answered 405 with `Allow: POST`: there is no stream to listen to and no
  session to end. This service answers them the same way itself.
- A request is answered with `text/event-stream` holding one `message` event, a notification with an
  empty 202. A request's `Accept` has to allow both JSON and event streams, or it is a 400.
- MCP is served on every path. `/readonly` and `/x/<toolset>` narrow the tools; `/insiders` adds some.

## Batches

A batch is accepted when the request names no protocol version or `2025-03-26`, and is a 400 from
`2025-06-18` on, which removed batches from MCP. One batch has one token, and its calls can name
different owners. This service refuses every batch rather than taking it apart: no current client
sends them.

## Tokens

- The token is that request's `Authorization`; there is none in the server's own configuration.
  Without one the answer is 401, and one that doesn't look like GitHub's is a 400.
- Listing tools, prompts and resources, `initialize` and `ping` ask GitHub nothing for a token that
  looks like an App's (`ghs_`). So this service sends a made-up one with those.
- `completion/complete` does ask GitHub: for owners through the user's own account, which an App
  doesn't have, and for repositories with a search in the chosen owner. This service completes
  owners itself.

## What a request can change

- `X-MCP-Readonly`, `X-MCP-Toolsets`, `X-MCP-Tools`, `X-MCP-Exclude-Tools` and `X-MCP-Lockdown`
  narrow what is offered, within `--toolsets`. They are passed on.
- `X-MCP-Insiders`, `X-MCP-Features` and `?features=` add tools that this service doesn't know. They
  are not passed on.
- From protocol `2026-07-28` on, `Mcp-Method`, `Mcp-Name` and `Mcp-Param-*` headers repeat parts of
  the body, and the server refuses a request whose headers and body differ. They are passed on.

## Reading JSON

It is written in Go, whose JSON decoder takes the last of two equal keys and matches a field's name
in any case. A reader that chose otherwise would see another owner than the server does, so this
service refuses such messages and passes on its own writing of what it read
(`python/src/app_github_mcp/modules/gateway/domain/calls.py`).

## Tools

56 tools, 35 of them read-only. `python/tests/modules/gateway/github_mcp_server_tools.json` has their
names and arguments as the server listed them; the tests compare this service's routing table with
it, and `make e2e` compares it with the running server. A tool that doesn't exist, or writes on a
read-only request, is JSON-RPC error -32602.

An `owner` argument doesn't always mean what it says. `domain/tools.py`, `domain/searches.py` and
their tests follow what the source does:

- `search_issues` and `search_pull_requests` use `owner` only together with `repo`, and neither when
  the text has something like `repo:` anywhere. This service adds `user:<owner>` to the text when
  `owner` comes alone, so that the search is limited as its caller meant.
- `search_issues` drops the quotes around free text, so a quoted qualifier or `OR` can come to life.
- The other searches have no `owner` or `repo` and ignore them silently.
- `issue_write` can give a new issue a parent of another owner (`parent_owner`).
- `pull_request_review_write` ignores `owner` when it resolves or reopens a thread: the thread's id
  decides. GitHub lets an App's token act on its own account's repositories only, so a thread of
  another account is refused there.
- `get_teams` takes a person, not an owner, and answers with the teams that the token can see.

What this service does about it:

- It accepts only the argument names of each tool's schema, spelt the same
  (`domain/arguments.py`), and refuses a call with any other before it chooses a token. The schemas
  are the same for old and new protocols. None of their nested objects names an owner, so names
  inside those aren't checked. One name is accepted that no schema has: `_ui_submitted`, which the
  server's own forms send with `create_pull_request`, `update_pull_request` and `issue_write`.
- It refuses a search with a control character. `search_issues` turns a NUL into a quote.
- It calls a search limited to one owner only if a qualifier stands alone between spaces and the text
  has none of what it knows to be read in different ways: brackets, `OR`, `NOT`, `|`, a backslash, a
  regular expression, an owner's qualifier in or at quotes, a qualifier that isn't in
  `domain/searches.py`'s list of those that only narrow a search, or any character beyond ASCII that
  isn't a letter, a mark or a number. Every other search counts as one of all accounts. This is a
  rule about the text, not a copy of GitHub's parser, which isn't public.
  GitHub takes `or` and `not` in lower case for plain words, in every mode that the server uses
  (tried on 2026-12-29).
- It puts an `owner` that the server would ignore into the text as `user:`. It refuses an `owner`
  with a text that has an `OR` or names another owner: in GitHub's advanced mode, which the server
  uses for `field.` qualifiers, `repo:a/b x OR y` also finds things outside `a/b`. A `repo` without
  an `owner` is refused as well: the server would ignore it.

From protocol `2026-07-28` on, every tool has an output schema and its result `structuredContent`.
An answer merged from several accounts and this service's `get_me` don't fit theirs, so the tool list
that this service passes on leaves those schemas out and says in the descriptions what the answers
are. An older client gets neither from the server.

A search is `{"total_count", "incomplete_results", "items"}` as JSON text. `fields` leaves only the
chosen fields in the items. Its error texts can repeat the search, so a merged answer gives reasons in
this service's words. `get_teams` reads the first 100 organisations, and 100 teams of each.
