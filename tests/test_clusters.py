"""Clusters: the three files a cluster changes, the plan, applying it, and the requests."""

import json
import os
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from supply_crate import clusters, launchline
from supply_crate.web.app import App, ManagerServer

from .support import CheckCase
from .test_app import QuietHandler

REPO = Path(__file__).absolute().parent.parent
ALL: clusters.Transfers = {"survivors": True, "items": True, "dinos": True}
NO_DINOS: clusters.Transfers = {"survivors": True, "items": True, "dinos": False}
ARKMANAGER_CFG = """arkserverroot="/app/server"
[ -z "${CLUSTER_ID}" ] || arkflag_NoTransferFromFiltering=true
[ -z "${CLUSTER_ID}" ] || arkopt_ClusterDirOverride="/cluster"
[ -z "${CLUSTER_ID}" ] || arkopt_clusterid="${CLUSTER_ID}"
"""


def make_server(root: Path, sid: str, mods: str = "") -> Path:
    """A server folder made from the repo's template, with a server.env and the image's arkmanager.cfg."""
    d = root / sid
    shutil.copytree(REPO / "templates" / "server", d)
    (d / "server.env").write_text(f"SESSION_NAME={sid}\nADMIN_PASSWORD=pw\nGAME_MOD_IDS={mods}\n")
    (d / "data" / "arkmanager").mkdir(parents=True)
    (d / "data" / "arkmanager" / "arkmanager.cfg").write_text(ARKMANAGER_CFG)
    return d


def seen_of(p: clusters.ClusterPlan) -> dict[str, str]:
    """The plan's "before" texts, as the page sends them back."""
    return {f"{c['server']}/{c['file']}": c["before"] for c in p["changes"]}


class ClusterFileTest(CheckCase):
    """The text changes on their own."""

    def test_compose(self) -> None:
        """The volume goes at the end of the service's volumes; taking it out leaves the file as it was."""
        text = (REPO / "templates" / "server" / "compose.yaml").read_text()
        joined = clusters.compose_with_cluster(text, "PvE-1")
        self.check(
            "volume added after the others",
            "      - ./config:/config:ro\n      - ../clusters/PvE-1:/cluster\n    ports:" in joined,
            joined,
        )
        self.check("same again: no change", clusters.compose_with_cluster(joined, "PvE-1") == joined)
        moved = clusters.compose_with_cluster(joined, "Other")
        self.check("another cluster replaces it", moved.count(":/cluster") == 1 and "clusters/Other:" in moved)
        self.check("taken out: as before", clusters.compose_with_cluster(joined, "") == text)
        with self.assertRaises(clusters.ClusterError):
            clusters.compose_with_cluster("services:\n  ark:\n    image: x\n", "PvE-1")

    def test_env_and_transfers(self) -> None:
        """CLUSTER_ID in server.env; the six transfer settings in GameUserSettings.ini."""
        env = "SESSION_NAME=A\nADMIN_PASSWORD=pw\n"
        joined = clusters.env_with_cluster(env, "PvE-1")
        self.check("CLUSTER_ID added", joined == env + "CLUSTER_ID=PvE-1\n", joined)
        self.check("taken out", clusters.env_with_cluster(joined, "") == env)
        gus = "[ServerSettings]\nPreventUploadDinos=False\nDifficultyOffset=1\n"
        out = clusters.gus_with_transfers(gus, NO_DINOS)
        self.check("dinos blocked", clusters.transfers_of(out) == NO_DINOS, out)
        self.check("line changed in place", out.startswith("[ServerSettings]\nPreventUploadDinos=True\n"), out)
        self.check("survivors allowed", "PreventDownloadSurvivors=False" in out, out)
        self.check("missing section added", "[ServerSettings]" in clusters.gus_with_transfers("", ALL))


class ClusterPlanTest(CheckCase):
    """Planning and applying on server folders."""

    def setUp(self) -> None:
        """Two servers with different mods, and a third one."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = make_server(self.root, "alpha", "111")
        self.b = make_server(self.root, "beta", "222")
        self.c = make_server(self.root, "gamma")

    def test_join_and_leave(self) -> None:
        """Two servers join; the files change only as shown; one leaves again; the folder stays."""
        p = clusters.plan(self.root, "PvE-1", ["alpha", "beta"], NO_DINOS)
        files = sorted((c["server"], c["file"]) for c in p["changes"])
        self.check(
            "three files per server",
            files == [(s, f) for s in ("alpha", "beta") for f in sorted(clusters.FILES)],
            files,
        )
        self.check("different mods: a warning", any("different mods" in w for w in p["warnings"]), p["warnings"])
        self.check("nothing written by a plan", "CLUSTER_ID" not in (self.a / "server.env").read_text())
        clusters.apply(self.root, "PvE-1", ["alpha", "beta"], NO_DINOS, seen_of(p))
        self.check("cluster folder made", (self.root / "clusters" / "PvE-1").is_dir())
        line = launchline.next_line(self.a)
        self.check(
            "the next start has the cluster options",
            "-clusterid=PvE-1" in line
            and "-ClusterDirOverride=/cluster" in line
            and "-NoTransferFromFiltering" in line,
            line,
        )
        o = clusters.overview(self.root)
        self.check("listed with its members", o["clusters"][0]["members"] == ["alpha", "beta"], o["clusters"])
        backed = list((self.a / "config-backups").iterdir())
        self.check("old files kept", len(backed) == 1 and (backed[0] / "server.env").is_file(), backed)
        self.check(
            "nothing left to change", clusters.plan(self.root, "PvE-1", ["alpha", "beta"], NO_DINOS)["changes"] == []
        )

        p = clusters.plan(self.root, "PvE-1", ["alpha"], NO_DINOS)
        self.check(
            "beta leaves: its server.env and compose.yaml",
            sorted((c["server"], c["file"]) for c in p["changes"])
            == [("beta", "compose.yaml"), ("beta", "server.env")],
            p["changes"],
        )
        clusters.apply(self.root, "PvE-1", ["alpha"], NO_DINOS, seen_of(p))
        self.check(
            "beta has no cluster",
            clusters.cluster_of(self.b) == "" and "-clusterid" not in " ".join(launchline.next_line(self.b)),
        )
        clusters.apply(self.root, "PvE-1", [], NO_DINOS, seen_of(clusters.plan(self.root, "PvE-1", [], NO_DINOS)))
        self.check(
            "cluster gone, folder kept",
            clusters.cluster_of(self.a) == "" and (self.root / "clusters" / "PvE-1").is_dir(),
        )

    def test_refused(self) -> None:
        """Bad names, unknown servers, CLUSTER_ID in compose.yaml, and a file changed since the plan."""
        for cid in ("", "has space", "-x", "x" * 41, "../up"):
            with self.subTest(cid), self.assertRaises(clusters.ClusterError):
                clusters.plan(self.root, cid, ["alpha"], ALL)
        with self.assertRaises(clusters.ClusterError):
            clusters.plan(self.root, "PvE", ["nope"], ALL)
        compose = (self.c / "compose.yaml").read_text().replace("      PUID:", "      CLUSTER_ID: x\n      PUID:")
        (self.c / "compose.yaml").write_text(compose)
        with self.assertRaises(clusters.ClusterError):
            clusters.plan(self.root, "PvE", ["gamma"], ALL)
        p = clusters.plan(self.root, "PvE", ["alpha"], ALL)
        (self.a / "server.env").write_text((self.a / "server.env").read_text() + "MAX_PLAYERS=5\n")
        with self.assertRaises(clusters.ChangedOnDiskError):
            clusters.apply(self.root, "PvE", ["alpha"], ALL, seen_of(p))
        self.check("nothing written", clusters.cluster_of(self.a) == "")


class ClusterRequestTest(CheckCase):
    """The requests, through the manager's web server."""

    def call(self, url: str, body: object = None) -> tuple[int, Any]:
        """GET (or POST body as JSON) and return (status, JSON answer)."""
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_requests(self) -> None:
        """List, plan, apply; refused while a server's job runs."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        make_server(root, "alpha")
        make_server(root, "beta")
        app = App(root)
        httpd = ManagerServer(("127.0.0.1", 0), QuietHandler, app)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        url = f"http://127.0.0.1:{httpd.server_address[1]}/api/clusters"
        status, j = self.call(url)
        self.check("no clusters yet", status == 200 and j["clusters"] == [] and len(j["servers"]) == 2, j)
        body = {"id": "PvE", "members": ["alpha", "beta"], "transfers": ALL}
        status, p = self.call(url + "/plan", body)
        self.check("plan", status == 200 and len(p["changes"]) >= 4, p)
        status, j = self.call(url + "/plan", {**body, "id": "bad name"})
        self.check("bad name: 400", status == 400, j)
        seen = {f"{c['server']}/{c['file']}": c["before"] for c in p["changes"]}
        app.jobs.launch("beta", root / "beta", "start", ["sleep", "2"])
        status, j = self.call(url + "/apply", {**body, "seen": seen})
        self.check("a server's job runs: 409", status == 409 and "beta (start)" in j["error"], j)
        end = time.time() + 10
        while app.jobs.running("beta") and time.time() < end:
            time.sleep(0.05)
        status, j = self.call(url + "/apply", {**body, "seen": seen})
        self.check("applied", status == 200 and j["clusters"][0]["members"] == ["alpha", "beta"], j)
        self.check("answer has no file texts", "before" not in json.dumps(j["written"]), j["written"])
        self.check("admin log", "cluster: joined PvE" in (root / "alpha" / "manager-admin.log").read_text())
        status, j = self.call(url + "/apply", {**body, "seen": seen})
        self.check("again: nothing to write", status == 200 and j["written"] == [], j)
        self.check("no stray files", not list(root.glob("*/*.cluster-tmp")))
        self.check("server.env still private where it was", os.access(root / "alpha" / "server.env", os.R_OK))
