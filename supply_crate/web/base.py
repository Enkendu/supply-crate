"""The HTTP server's base: request checks, security headers, JSON, routing and the page."""

import base64
import contextlib
import functools
import hmac
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, ClassVar, cast
from urllib.parse import parse_qs, urlparse

from .. import REPO_DIR, StrPath
from .app import App, ManagerServer
from .discovery import servers
from .jobs import JobBusyError
from .security import COMMON_HEADERS, DATA_POLICY, is_same_origin, page_policy

MAX_BODY = 5 * 1024 * 1024


class BadRequestError(Exception):
    """The request can't be done as asked (body too large, not JSON, a wrong value).

    The router answers 400 with this message.
    """


def requested_by(data: object) -> str:
    """Who asked for a start/stop/restart: the Discord bot sends {"by": name}; "" means the manager page."""
    by = data.get("by") if isinstance(data, dict) else None
    if not isinstance(by, str):
        return ""
    return re.sub(r"[\x00-\x1f*_`~|<>@\\]", "", by).strip()[:64]


def warn_minutes(data: object) -> str:
    """The players' warning time before a stop, from a request body: 0 to 60 minutes, 5 if not given.

    Raises BadRequestError (answered with 400, before anything is started) when it isn't a number.
    """
    value = data.get("warnMinutes", 5) if isinstance(data, dict) else 5
    try:
        minutes = int(value or 0)
    except (TypeError, ValueError, OverflowError):
        raise BadRequestError("warnMinutes must be a number of minutes (0 to 60).") from None
    return str(max(0, min(60, minutes)))


@dataclass(frozen=True)
class Route:
    """One kind of request: its method, its path and the handler method that answers it.

    The path is a regular expression that must match the whole path.

    server=True: the path's first group is a server id. Unknown servers get a 404 before the handler is called;
    the handler gets (server id, server folder, the path's other groups).
    """

    method: str
    path: str
    handler: Callable[..., None]
    server: bool = False


SERVER = r"/api/servers/([^/]+)"  # a path below one server; the group is the server id


class HandlerBase(BaseHTTPRequestHandler):
    """The HTTP side of the manager: password and origin checks, JSON in and out, routing, the page.

    The request handlers (handlers/) add the API on top; handlers.Handler joins them and sets routes.
    """

    server_version = "ArkManager/1"
    routes: ClassVar[list["Route"]] = []  # set by handlers.Handler
    policy: str | None = None  # this answer's Content-Security-Policy, when it isn't DATA_POLICY (the page sets it)

    @property
    def app(self) -> App:
        """The running manager's shared parts (see app.App), from the web server (app.ManagerServer)."""
        return cast(ManagerServer, self.server).app

    @property
    def root(self) -> Path:
        """The folder that holds the server folders."""
        return self.app.root

    # ---------- helpers ----------
    def end_headers(self) -> None:
        """Add the security headers every answer carries (see security.py), then end the headers."""
        for name, value in COMMON_HEADERS:
            self.send_header(name, value)
        self.send_header("Content-Security-Policy", self.policy or DATA_POLICY)
        self.policy = None
        super().end_headers()

    def log_message(self, fmt: str, *args: Any) -> None:
        """Log each request to stderr (the journal when run as a service)."""
        sys.stderr.write(f"{self.address_string()} {fmt % args}\n")

    def send_json(self, code: int, obj: object) -> None:
        """Answer with status CODE and OBJ as JSON."""
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authed(self) -> bool:
        """True if no password is set or the request has it; otherwise answer 401 and return False."""
        password = self.app.password
        if not password:
            return True
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            # A malformed header (bad base64, not UTF-8, non-ASCII password) is a wrong password.
            with contextlib.suppress(ValueError, TypeError):
                _user, _, pw = base64.b64decode(h[6:]).decode().partition(":")
                if hmac.compare_digest(pw, password):
                    return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Supply Crate"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def same_origin(self) -> bool:
        """False when the request comes from another website's page (cross-origin): see security.py."""
        return is_same_origin(
            self.headers.get("Origin"), self.headers.get("Host", ""), self.headers.get("Sec-Fetch-Site")
        )

    def server_dir(self, sid: str) -> Path | None:
        """The server's folder, or None after answering 404 for an unknown server."""
        if sid not in servers(self.root):
            self.send_json(404, {"error": "Unknown server"})
            return None
        return self.root / sid

    def body_json(self) -> Any:
        """The request body parsed as JSON ({} when empty). Raises ValueError if too large or not JSON."""
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("Request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def request_json(self) -> Any:
        """The request body as JSON. Raises BadRequestError (answered with 400) if it is too large or not JSON."""
        try:
            return self.body_json()
        except (ValueError, json.JSONDecodeError) as e:
            raise BadRequestError(str(e)) from e

    def query(self, keep_blank_values: bool = False) -> dict[str, list[str]]:
        """The URL's query string, parsed: {name: [values]}."""
        return parse_qs(urlparse(self.path).query, keep_blank_values=keep_blank_values)

    def query_value(self, name: str, default: str | None = "") -> str | None:
        """The first value of one query string parameter, or default if it's missing or empty."""
        return (self.query().get(name) or [default])[0]  # type: ignore[list-item]  # default may be None on purpose

    def start_job(
        self, sid: str, d: Path, action: str, cmd: list[str], note: str = "", log: StrPath | None = None
    ) -> None:
        """Start a job and answer 202 with it, or 409 if the server is busy."""
        try:
            return self.send_json(202, {"job": self.app.jobs.launch(sid, d, action, cmd, note=note, log=log)})
        except JobBusyError as e:
            return self.send_json(409, {"error": str(e)})

    # ---------- routing ----------
    def do_GET(self) -> None:
        """Answer a GET request (after the password check)."""
        if not self.authed():
            return
        self.dispatch("GET")

    def do_PUT(self) -> None:
        """Answer a PUT request (after the password and same-origin checks)."""
        if not self.authed():
            return None
        if not self.same_origin():
            return self.send_json(403, {"error": "Cross-origin request blocked"})
        self.dispatch("PUT")
        return None

    def do_POST(self) -> None:
        """Answer a POST request (after the password and same-origin checks)."""
        if not self.authed():
            return None
        if not self.same_origin():
            return self.send_json(403, {"error": "Cross-origin request blocked"})
        self.dispatch("POST")
        return None

    def dispatch(self, method: str) -> None:
        """Find the request's route in routes and call its handler; 404 if there is none.

        A route for one server gets the server id and its folder (unknown servers get a 404 here), then the
        rest of the path's groups. A BadRequestError from reading the body is answered with 400.
        """
        path = urlparse(self.path).path
        for route in self.routes:
            m = re.fullmatch(route.path, path) if route.method == method else None
            if not m:
                continue
            args = m.groups()
            try:
                if route.server:
                    d = self.server_dir(args[0])
                    if d:
                        route.handler(self, args[0], d, *args[1:])
                else:
                    route.handler(self, *args)
            except BadRequestError as e:
                self.send_json(400, {"error": str(e)})
            return
        self.send_json(404, {"error": "Not found"})

    # ---------- the page ----------
    def send_page(self) -> None:
        """The settings editor page."""
        try:
            body = (REPO_DIR / "ark-settings-editor.html").read_bytes()
        except OSError:
            return self.send_json(500, {"error": "ark-settings-editor.html not found in the repo folder"})
        self.send_response(200)
        self.policy = _page_policy(body)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return None


@functools.lru_cache(maxsize=2)
def _page_policy(page: bytes) -> str:
    """security.page_policy, worked out once for each version of the page."""
    return page_policy(page)
