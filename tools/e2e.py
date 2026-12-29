"""The end-to-end check: this service's own image in front of the real, pinned github-mcp-server.

Run it with ``make e2e``, which builds the image, or name one that is already built:
``python3 tools/e2e.py IMAGE``, as CI does with the image it is about to publish.

It needs Docker and no credential: the two containers share a network that leads nowhere else, so
nothing here can reach GitHub. It checks what the unit tests take for granted about the other server
(its tools, above all), and that the image runs as it is meant to be deployed: not root, no
capabilities, nothing writable.
"""

import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LISTED = ROOT / "python/tests/modules/gateway/github_mcp_server_tools.json"
SERVER = (
    "ghcr.io/github/github-mcp-server:v2.3.0"
    "@sha256:f8ee4dedc7d5c8cb32854ab91cc92a31c55a8a5510708cf8742e9f9427588ca6"
)
HARDENED = ("--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges")
ACCOUNT = {"owner": "example-user"} | dict.fromkeys(
    ("readonly_app", "write_app", "admin_app"), "example-app"
)
START_S = 60

# Runs in the service's own container, which has Python and is on the network. Reads the secrets
# from its files, asks, and prints what it was told.
PROBE = """
import json, os, pathlib, sys, urllib.error, urllib.parse, urllib.request

def post(path, body, **headers):
    request = urllib.request.Request("http://127.0.0.1:8000" + path, body, headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()

def ask(client, method, params, path="/mcp"):
    secret = pathlib.Path("/run/secrets/client_secret_" + client).read_text()
    form = {"grant_type": "client_credentials", "client_id": client, "client_secret": secret}
    token = json.loads(post("/oauth/token", urllib.parse.urlencode(form).encode())[1])
    message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    status, text = post(path, json.dumps(message).encode(), **{
        "Authorization": "Bearer " + token["access_token"],
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    })
    data = [line[6:] for line in text.splitlines() if line.startswith("data: ")]
    return status, json.loads(data[0] if data else text)

def writable(path):
    try:
        pathlib.Path(path, "x").write_text("x")
    except OSError:
        return False
    return True

print(json.dumps({
    "uid": os.getuid(),
    "writable": [path for path in ("/", "/app", "/tmp", "/run/secrets") if writable(path)],
    "tools": {c: ask(c, "tools/list", {}) for c in ("github_readonly", "github", "github_admin")},
    "narrowed": ask("github", "tools/list", {}, "/readonly"),
    "write": ask("github_readonly", "tools/call",
                 {"name": "create_branch", "arguments": {"owner": "example-user", "repo": "x"}}),
    "read": ask("github", "tools/call",
                {"name": "get_commit", "arguments": {"owner": "example-user", "repo": "x"}}),
    "me": ask("github", "tools/call", {"name": "get_me", "arguments": {}}),
    "search": ask("github", "tools/call", {"name": "search_code", "arguments": {"query": "x"}}),
}))
"""


def docker(*argv: str, stdin: str | None = None) -> str:
    """Run a docker command and return what it printed; its errors go to stderr."""
    done = subprocess.run(  # noqa: S603  # fixed arguments
        ["docker", *argv],  # noqa: S607  # the devcontainer's docker
        input=stdin,
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def check(answers: dict, listed: dict) -> list[str]:
    """What is wrong with the probe's ``answers``."""
    every = {name: tool["readonly"] for name, tool in listed["tools"].items()}
    reads = {name for name, readonly in every.items() if readonly}
    offered = {
        client: {tool["name"] for tool in answer["result"]["tools"]}
        for client, (_, answer) in {**answers["tools"], "narrowed": answers["narrowed"]}.items()
    }
    arguments = {
        tool["name"]: sorted(tool["inputSchema"].get("properties", {}))
        for tool in answers["tools"]["github"][1]["result"]["tools"]
    }
    refused = answers["write"][1].get("error", {}).get("message", "")
    unreadable = answers["read"][1].get("result", {})
    checks = {
        "it does not run as root": answers["uid"] != 0,
        "nothing is writable": answers["writable"] == [],
        "github_readonly is offered the reads": offered["github_readonly"] == reads,
        "github is offered every tool": offered["github"] == set(every),
        "github_admin is offered every tool": offered["github_admin"] == set(every),
        "/readonly narrows github to the reads": offered["narrowed"] == reads,
        "the tools have the arguments on record": arguments
        == {name: tool["arguments"] for name, tool in listed["tools"].items()},
        "github_readonly can't call a write tool": "unknown tool" in refused,
        "get_me names the account": ACCOUNT["owner"] in json.dumps(answers["me"]),
        "a search without any token fails": answers["search"][1]["result"]["isError"] is True,
        "an owner without a token is refused": unreadable.get("isError") is True,
    }
    for name, passed in checks.items():
        print("ok  " if passed else "FAIL", name)
    return [name for name, passed in checks.items() if not passed]


def wait_until_healthy(container: str) -> None:
    """Return once ``container`` is.

    Raises:
        TimeoutError: it isn't in time.
    """
    for _ in range(START_S):
        if docker("inspect", "--format", "{{.State.Health.Status}}", container) == "healthy":
            return
        time.sleep(1)
    print(docker("logs", container), file=sys.stderr)
    msg = f"{container} was not healthy after {START_S}s"
    raise TimeoutError(msg)


def main() -> int:
    """Build unless given an image, start, ask, compare, and remove what was made here."""
    listed = json.loads(LISTED.read_text())
    name = f"app-github-mcp-e2e-{secrets.token_hex(4)}"
    server, service = f"{name}-server", f"{name}-service"
    given = sys.argv[1] if len(sys.argv) > 1 else None
    image = given or name
    fill = (
        "import pathlib, secrets\n"
        "for c in ('github_readonly', 'github', 'github_admin'):\n"
        "    pathlib.Path('/s/client_secret_' + c).write_text(secrets.token_hex(24))\n"
    )
    try:
        if given is None:
            docker("build", "--quiet", "--tag", image, str(ROOT / "python"))
        docker("network", "create", "--internal", name)
        docker("volume", "create", name)
        docker("run", "--rm", "--user=0", f"--volume={name}:/s", image, "python", "-c", fill)
        docker(
            *("run", "--detach", f"--name={server}", f"--network={name}", *HARDENED, SERVER),
            *("http", "--port=8082", f"--toolsets={listed['toolsets']}"),
        )
        docker(
            *("run", "--detach", f"--name={service}", f"--network={name}", *HARDENED),
            f"--volume={name}:/run/secrets:ro",
            f"--env=APP_GITHUB_MCP_GATEWAY_UPSTREAM=http://{server}:8082",
            f"--env=APP_GITHUB_MCP_GATEWAY_ACCOUNTS={json.dumps([ACCOUNT])}",
            image,
        )
        wait_until_healthy(service)
        answers = json.loads(docker("exec", "--interactive", service, "python", "-", stdin=PROBE))
        return 1 if check(answers, listed) else 0
    finally:
        for left in (
            ("rm", "--force", "--volumes", server, service),
            ("network", "rm", name),
            ("volume", "rm", "--force", name),
            *([("image", "rm", "--force", image)] if given is None else []),
        ):
            # What was never made can't be removed; docker says so, and the rest still goes.
            subprocess.run(["docker", *left], stdout=subprocess.DEVNULL, check=False)  # noqa: S603, S607  # as above


if __name__ == "__main__":
    sys.exit(main())
