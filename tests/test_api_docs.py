"""docs/api.md is written from the route table (scripts/api_docs.py) and lists every request."""

import importlib.util
from types import ModuleType

from supply_crate import REPO_DIR
from supply_crate.web.base import Route
from supply_crate.web.handlers import ROUTES, Handler

from .support import CheckCase


def api_docs() -> ModuleType:
    """scripts/api_docs.py as a module."""
    spec = importlib.util.spec_from_file_location("api_docs", REPO_DIR / "scripts" / "api_docs.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ApiDocsTest(CheckCase):
    def test_the_file_is_up_to_date(self) -> None:
        docs = api_docs()
        text = (REPO_DIR / "docs" / "api.md").read_text(encoding="utf-8")
        self.check("docs/api.md matches the route table (run python3 scripts/api_docs.py)", text == docs.render(ROUTES))
        for r in ROUTES:
            self.check(f"{r.method} {r.path} listed", f"`{docs.cell(r.method + ' ' + docs.readable_path(r))}`" in text)

    def test_readable_paths(self) -> None:
        docs = api_docs()
        cases = {
            r"/(?:index\.html)?": "/",
            r"/api/servers/([^/]+)/backups/(create|restore|delete)": "/api/servers/{server}/backups/{create|restore|delete}",
            r"/api/workshop/search": "/api/workshop/search",
        }
        for pattern, want in cases.items():
            got = docs.readable_path(Route("GET", pattern, Handler.send_page))
            self.check(pattern, got == want, got)
        with self.assertRaises(ValueError):
            docs.readable_path(Route("GET", r"/api/x/(\d+)", Handler.send_page))
