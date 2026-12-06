"""Clusters: list them, plan a change (every file before and after) and apply it."""

from typing import Any

from ... import clusters
from ..base import HandlerBase, Route
from ..discovery import admin_log
from ..errors import BadRequestError, ConflictError, ServerFaultError


def cluster_request(data: Any) -> tuple[str, list[str], clusters.Transfers]:
    """(cluster ID, member servers, transfers) from a request body; BadRequestError if they aren't there."""
    if not isinstance(data, dict):
        raise BadRequestError("Send the cluster as a JSON object.")
    cid, members, t = data.get("id"), data.get("members"), data.get("transfers") or {}
    if not isinstance(cid, str) or not isinstance(members, list) or not all(isinstance(m, str) for m in members):
        raise BadRequestError("Say which cluster (id) and which servers (members).")
    if not isinstance(t, dict):
        raise BadRequestError("transfers must be an object.")
    transfers: clusters.Transfers = {
        "survivors": bool(t.get("survivors")),
        "items": bool(t.get("items")),
        "dinos": bool(t.get("dinos")),
    }
    return cid, members, transfers


class ClusterHandlers(HandlerBase):
    """Clusters: list them, plan a change (every file before and after) and apply it."""

    def list_clusters(self) -> None:
        """Every cluster and every server's cluster."""
        return self.send_json(200, clusters.overview(self.root))

    def plan_cluster(self) -> None:
        """What a cluster change would write, file by file, with warnings; writes nothing."""
        cid, members, transfers = cluster_request(self.request_json())
        try:
            return self.send_json(200, clusters.plan(self.root, cid, members, transfers))
        except clusters.ClusterError as e:
            raise BadRequestError(str(e)) from e

    def apply_cluster(self) -> None:
        """Write a planned cluster change (refused if a file changed since, or a server's job is running)."""
        data = self.request_json()
        cid, members, transfers = cluster_request(data)
        seen = data.get("seen")
        if not isinstance(seen, dict) or not all(isinstance(v, str) for v in seen.values()):
            raise BadRequestError("seen must map each file to its text before the change.")
        jobs = self.app.jobs
        with jobs.lock:  # no start, stop or restore may read these files while they change
            try:
                affected = {c["server"] for c in clusters.plan(self.root, cid, members, transfers)["changes"]}
                busy = [f"{sid} ({jobs.running(sid)})" for sid in sorted(affected) if jobs.running(sid)]
                if busy:
                    raise ConflictError(f"Wait until this is done: {', '.join(busy)}.")
                done = clusters.apply(self.root, cid, members, transfers, seen)
            except clusters.ChangedOnDiskError as e:
                raise ConflictError(str(e)) from e
            except clusters.ClusterError as e:
                raise BadRequestError(str(e)) from e
            except OSError as e:
                raise ServerFaultError(f"Couldn't change the files: {e}") from e
        for sid in sorted({c["server"] for c in done["changes"]}):
            joined = sid in members
            admin_log(self.root / sid, "manager", f"cluster: {'joined ' + cid if joined else 'left ' + cid}")
        written = [{"server": c["server"], "file": c["file"]} for c in done["changes"]]
        return self.send_json(200, {"written": written, **clusters.overview(self.root)})


ROUTES = [
    Route("GET", r"/api/clusters", ClusterHandlers.list_clusters),
    Route("POST", r"/api/clusters/plan", ClusterHandlers.plan_cluster),
    Route("POST", r"/api/clusters/apply", ClusterHandlers.apply_cluster),
]
