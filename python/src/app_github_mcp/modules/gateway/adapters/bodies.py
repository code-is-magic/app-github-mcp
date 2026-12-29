"""Reading a request's body without ever holding more of it than allowed."""

from fastapi import Request


async def bounded_body(request: Request, limit: int) -> bytes | None:
    """The body, or None once it is longer than ``limit``.

    A declared length over the limit is refused before anything is read; a body without one is
    counted as it arrives.
    """
    declared = request.headers.get("content-length", "0")
    if not declared.isdecimal() or int(declared) > limit:
        return None
    received = bytearray()
    async for chunk in request.stream():
        received += chunk
        if len(received) > limit:
            return None
    return bytes(received)
