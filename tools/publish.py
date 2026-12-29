"""Push an image that is already built, and prove that the registry has that one.

CI runs it on ``main`` (``.github/workflows/image.yml``): ``python3 tools/publish.py NAME:TAG``, with
``GITHUB_TOKEN`` and ``GITHUB_ACTOR`` in the environment. It prints the reference to pin,
``NAME:TAG@sha256:<digest>``, and puts it on the run's summary page.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

REGISTRY = "ghcr.io"
PUSHED = re.compile(r"^\S+: digest: (sha256:[0-9a-f]{64}) size: \d+$", re.MULTILINE)


def docker(*argv: str, stdin: str | None = None) -> str:
    """Run a docker command and return what it printed; its errors go to stderr."""
    done = subprocess.run(  # noqa: S603  # fixed arguments
        ["docker", *argv],  # noqa: S607  # the runner's docker
        input=stdin,
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def configuration(image: str) -> str:
    """What identifies an image's content, whoever built or pulled it: its layers and its settings."""
    return docker(
        "image", "inspect", "--format", "{{json .RootFS}} {{json .Config}}", image
    )


def publish(image: str) -> str:
    """Push ``image``; return its reference with the digest the registry gave it.

    Raises:
        ValueError: docker named no digest, or the registry's image is not the one that was built.
    """
    built = configuration(image)
    pushed = PUSHED.search(docker("push", image))
    if pushed is None:
        msg = f"docker push did not say which digest {image} got"
        raise ValueError(msg)
    pinned = f"{image}@{pushed[1]}"
    # Without the local copy, so that what is compared comes from the registry.
    docker("image", "rm", "--force", image)
    docker("pull", "--quiet", "--platform=linux/amd64", pinned)
    if configuration(pinned) != built:
        msg = f"{pinned} is not the image that was built here"
        raise ValueError(msg)
    return pinned


def main() -> int:
    """Log in, push, log out, and say what to pin."""
    names = ("GITHUB_TOKEN", "GITHUB_ACTOR")
    if missing := [name for name in names if not os.environ.get(name)]:
        print(f"publish: {' and '.join(missing)} not set", file=sys.stderr)
        return 2
    if len(sys.argv) != 2 or not sys.argv[1].startswith(f"{REGISTRY}/"):  # noqa: PLR2004  # itself and the image
        print(f"usage: publish.py {REGISTRY}/NAME:TAG", file=sys.stderr)
        return 2
    token, actor = (os.environ[name] for name in names)
    docker("login", REGISTRY, f"--username={actor}", "--password-stdin", stdin=token)
    try:
        pinned = publish(sys.argv[1])
    finally:
        docker("logout", REGISTRY)
    print(pinned)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a") as page:
            page.write(f"Published, linux/amd64:\n\n```\n{pinned}\n```\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
