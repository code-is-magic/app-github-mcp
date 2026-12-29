"""A body over the limit is given up on as soon as that is known."""

import pytest
from fastapi import Request
from starlette.types import Message

from app_github_mcp.modules.gateway.adapters.bodies import bounded_body

pytestmark = pytest.mark.anyio


class Sender:
    """A caller that sends 10 bytes at a time, and counts how often it was asked for more."""

    def __init__(self, chunks: int, declared: str | None = None) -> None:
        self.chunks = chunks
        self.asked = 0
        headers = [] if declared is None else [(b"content-length", declared.encode())]
        self.request = Request({"type": "http", "headers": headers}, self.receive)

    async def receive(self) -> Message:
        self.asked += 1
        more = self.asked < self.chunks
        return {"type": "http.request", "body": b"x" * 10, "more_body": more}


async def test_a_body_within_the_limit_is_read_whole() -> None:
    assert await bounded_body(Sender(3).request, 30) == b"x" * 30


async def test_reading_stops_at_the_limit() -> None:
    sender = Sender(1000)
    assert await bounded_body(sender.request, 29) is None
    assert sender.asked == 3


@pytest.mark.parametrize("declared", ["31", "-1", "x", ""])
async def test_a_declared_length_that_wont_do_is_refused_unread(declared: str) -> None:
    sender = Sender(1, declared)
    assert await bounded_body(sender.request, 30) is None
    assert sender.asked == 0
