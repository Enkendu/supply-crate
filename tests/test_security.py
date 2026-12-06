"""Security headers and the same-origin check: the rules (security.py) and what the running manager sends."""

import base64
import hashlib
import tempfile
import threading
import urllib.error
import urllib.request
from email.message import Message
from typing import Any

from supply_crate import REPO_DIR
from supply_crate.web.app import App, ManagerServer
from supply_crate.web.handlers import Handler
from supply_crate.web.security import DATA_POLICY, is_same_origin, page_policy

from .support import CheckCase

PASSWORD = "secret"  # the test manager's password


def sha(text: bytes) -> str:
    """A CSP hash source for TEXT."""
    return "'sha256-" + base64.b64encode(hashlib.sha256(text).digest()).decode() + "'"


class PolicyTest(CheckCase):
    """page_policy and is_same_origin on their own."""

    def test_page_policy_allows_only_the_pages_own_script_and_style(self) -> None:
        """The inline script and style are allowed by their hashes; everything else is shut."""
        page = b'<html><style>\nb{}\n</style><script type="module">\nrun();\n</script></html>'
        policy = dict(p.split(" ", 1) for p in page_policy(page).split("; "))
        self.check("script by hash", policy["script-src"] == sha(b"\nrun();\n"), policy)
        self.check("style by hash", policy["style-src"] == sha(b"\nb{}\n"), policy)
        self.check("nothing else by default", policy["default-src"] == "'none'", policy)
        self.check("pictures from here and https", policy["img-src"] == "'self' https:", policy)
        self.check("requests only to the manager", policy["connect-src"] == "'self'", policy)
        self.check("no framing", policy["frame-ancestors"] == "'none'", policy)
        self.check("no base or forms", policy["base-uri"] == "'none'" and policy["form-action"] == "'none'", policy)

    def test_page_policy_without_inline_blocks(self) -> None:
        """A page with no script or style allows none."""
        policy = page_policy(b"<html></html>")
        self.check("no script", "script-src 'none'" in policy and "style-src 'none'" in policy, policy)

    def test_same_origin(self) -> None:
        """Requests from the manager's own page and from programs pass; other sites' pages don't."""
        host = "manager.lan:8080"
        cases = [
            ("own page", "http://manager.lan:8080", None, True),
            ("other site", "http://evil.example", None, False),
            ("same host, other port", "http://manager.lan:9999", None, False),
            ("opaque origin", "null", None, False),
            ("program (no headers)", None, None, True),
            ("browser, same origin", None, "same-origin", True),
            ("browser, typed address", None, "none", True),
            ("browser, other site", None, "cross-site", False),
            ("browser, same site other origin", None, "same-site", False),
        ]
        for name, origin, fetch_site, expected in cases:
            self.check(name, is_same_origin(origin, host, fetch_site) is expected, (origin, fetch_site))


class QuietHandler(Handler):
    """The manager's handler without the request log on stderr."""

    def log_message(self, fmt: str, *args: Any) -> None:
        """Log nothing."""


class HeadersTest(CheckCase):
    """The running manager (in this process) sends the headers and refuses other sites' requests."""

    def setUp(self) -> None:
        """A manager on an empty servers folder, with or without a password."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        httpd = ManagerServer(("127.0.0.1", 0), QuietHandler, App(tmp.name, PASSWORD))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.url = f"http://127.0.0.1:{httpd.server_address[1]}"

    def request(
        self, path: str, method: str = "GET", headers: dict[str, str] | None = None, password: str = PASSWORD
    ) -> tuple[int, Message]:
        """Send a request; returns (status, response headers)."""
        req = urllib.request.Request(
            self.url + path, data=b"{}" if method != "GET" else None, method=method, headers=headers or {}
        )
        req.add_header("Authorization", "Basic " + base64.b64encode(f"x:{password}".encode()).decode())
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                r.read()
                return r.status, r.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers

    def test_every_answer_has_the_common_headers(self) -> None:
        """nosniff, no-referrer and a policy on the page, the API, 404s and the password prompt."""
        for name, (status, headers) in {
            "page": self.request("/"),
            "api": self.request("/api/servers"),
            "not found": self.request("/api/nothing"),
            "password prompt": self.request("/api/servers", password="wrong"),
        }.items():
            self.check(f"{name}: nosniff", headers["X-Content-Type-Options"] == "nosniff", status)
            self.check(f"{name}: no referrer", headers["Referrer-Policy"] == "no-referrer", status)
            self.check(f"{name}: one policy", len(headers.get_all("Content-Security-Policy") or []) == 1, status)

    def test_the_page_runs_only_its_own_script(self) -> None:
        """The page's policy is page_policy of the built page; data answers allow nothing."""
        page = (REPO_DIR / "ark-settings-editor.html").read_bytes()
        _, headers = self.request("/")
        self.check("page policy", headers["Content-Security-Policy"] == page_policy(page))
        self.check("the page's script is allowed", "script-src 'sha256-" in headers["Content-Security-Policy"])
        _, headers = self.request("/api/servers")
        self.check("data policy", headers["Content-Security-Policy"] == DATA_POLICY)

    def test_other_sites_cannot_change_anything(self) -> None:
        """POST and PUT from another site's page are refused with 403; the own page and programs get through."""
        own = self.url.removeprefix("http://")
        for method in ("POST", "PUT"):
            st, _ = self.request("/api/servers", method, {"Origin": "http://evil.example"})
            self.check(f"{method} from another site: 403", st == 403, st)
            st, _ = self.request("/api/servers", method, {"Sec-Fetch-Site": "cross-site"})
            self.check(f"{method} cross-site without Origin: 403", st == 403, st)
            st, _ = self.request("/api/servers", method, {"Origin": "http://" + own})
            self.check(f"{method} from the own page: not refused", st == 404, st)
            st, _ = self.request("/api/servers", method)
            self.check(f"{method} from a program: not refused", st == 404, st)
