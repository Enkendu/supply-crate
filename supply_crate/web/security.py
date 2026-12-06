"""Browser security for the manager's answers: the headers every answer carries and the same-origin check.

The settings page is one built file with one inline script and one inline style block. Its Content-Security-Policy
allows exactly those two by their SHA-256 hashes, so no other script or style can run in the page, even if some
text got into it as markup. Every other answer (the JSON API, downloads, the log stream) is data, not a page: its
policy allows nothing at all.
"""

import base64
import hashlib
import re
from urllib.parse import urlparse

# Sent with every answer.
COMMON_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),  # a JSON answer is never read as a script or a page
    ("Referrer-Policy", "no-referrer"),  # links out of the page don't tell other sites its address
)

# The policy for anything that isn't the page: nothing may load or run, and no other site may frame it.
DATA_POLICY = "default-src 'none'; frame-ancestors 'none'"

_SCRIPT = re.compile(rb"<script\b[^>]*>(.*?)</script>", re.DOTALL)
_STYLE = re.compile(rb"<style\b[^>]*>(.*?)</style>", re.DOTALL)


def _hashes(pattern: re.Pattern[bytes], page: bytes) -> str:
    """The CSP sources for every inline block PATTERN finds in PAGE: 'sha256-...' each."""
    return " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(m.group(1)).digest()).decode()}'" for m in pattern.finditer(page)
    )


def page_policy(page: bytes) -> str:
    """The Content-Security-Policy for the settings page PAGE (the built HTML).

    Its own inline script and style, by hash; pictures from the manager and over https (Workshop previews);
    requests only to the manager; no plugins, frames, forms or <base>; and no other site may frame the page.
    """
    scripts = _hashes(_SCRIPT, page) or "'none'"
    styles = _hashes(_STYLE, page) or "'none'"
    return "; ".join(
        (
            "default-src 'none'",
            f"script-src {scripts}",
            f"style-src {styles}",
            "img-src 'self' https:",
            "connect-src 'self'",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        )
    )


def is_same_origin(origin: str | None, host: str, fetch_site: str | None) -> bool:
    """True unless the request's headers show it comes from another website's page.

    ORIGIN, HOST and FETCH_SITE are the request's Origin, Host and Sec-Fetch-Site headers. Browsers send Origin
    with every POST and PUT, and Sec-Fetch-Site with every request: either one that names another site means a
    page elsewhere is trying to change something here (cross-site request forgery). A request with neither comes
    from a program such as curl, not a browser, and needs the password like any other.
    """
    if origin is not None:
        return origin != "null" and urlparse(origin).netloc == host
    return fetch_site in (None, "same-origin", "none")
