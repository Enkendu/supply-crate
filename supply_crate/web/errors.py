"""The errors a request handler raises to refuse a request; the router answers each with its HTTP status.

A handler raises one of these instead of writing an error answer itself:

    raise NotFoundError("Unknown server")              -> 404 {"error": "Unknown server"}
    raise ConflictError(problem, code="newsaveformat")  -> 409 {"error": problem, "code": "newsaveformat"}

Keyword arguments are added to the JSON answer next to "error".
"""

from typing import ClassVar


class HttpError(Exception):
    """A request the manager can't answer as asked. The router answers STATUS with {"error": message, **extra}."""

    status: ClassVar[int] = 500

    def __init__(self, message: str, **extra: object) -> None:
        super().__init__(message)
        self.extra = extra

    def answer(self) -> dict[str, object]:
        """The JSON answer: the message as "error", plus the extra fields."""
        return {"error": str(self), **self.extra}


class BadRequestError(HttpError):
    """The request can't be done as asked (body too large, not JSON, a wrong value): 400."""

    status = 400


class NotFoundError(HttpError):
    """The server, backup or page asked for doesn't exist: 404."""

    status = 404


class ConflictError(HttpError):
    """The request clashes with what is going on (a job is running, a file changed meanwhile): 409."""

    status = 409


class TooSoonError(HttpError):
    """The same request was made a moment ago and must wait (a manual save): 429."""

    status = 429


class ServerFaultError(HttpError):
    """The manager couldn't do it (a file it can't read or write): 500."""

    status = 500


class UpstreamError(HttpError):
    """Something the manager asked for it didn't answer (Steam, the game server's RCON): 502."""

    status = 502


class UnavailableError(HttpError):
    """A part of the manager that the request needs isn't running: 503."""

    status = 503
