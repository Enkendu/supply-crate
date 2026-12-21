"""Disk and memory: free space on the servers' drive, the PC's memory and each running server's memory use."""

from typing import Any

from ... import resources, schedules
from ..base import HandlerBase, Route
from ..discovery import container_name, read_env, servers


class ResourceHandlers(HandlerBase):
    """Disk and memory: free space on the servers' drive, the PC's memory and each running server's memory use."""

    def show_resources(self) -> None:
        """Free disk space, free memory, and the memory each running server uses (from docker stats)."""
        used = resources.container_memory()
        rows: list[dict[str, Any]] = []
        for sid in servers(self.root):
            d = self.root / sid
            ctr = container_name(d)
            if used and ctr in used:
                name = read_env(d / "server.env").get("SESSION_NAME") or sid
                rows.append({"id": sid, "name": name, "memory": used[ctr]})
        return self.send_json(
            200,
            {
                "disk": resources.disk_space(self.root),
                "diskGb": schedules.load()["alerts"]["diskGb"],
                "memory": resources.memory_info(),
                "servers": rows,
                "docker": used is not None,
            },
        )


ROUTES = [
    Route("GET", r"/api/resources", ResourceHandlers.show_resources),
]
