"""The disk watch: an alert when free space on the servers' drive drops below the warning level.

One alert each time it drops (not again until it is back above the level, plus 1 GB so it doesn't flap). The
event is always listed on the Schedules page; it is posted in Discord only when the low disk space alert is on.
"""

from collections.abc import Callable

from ..resources import DISK_DEFAULT, GB, Space
from .alerts import Alerter
from .store import ScheduleStore

CHECK_EVERY = 300  # seconds between looks at the drive


class DiskWatch:
    """Looks at the servers' drive every few minutes and alerts once when it runs low.

    Args:
        store: the alert settings (diskGb, the warning level).
        alerts: where the alert goes.
        space: free and total bytes of the servers' drive (None when it can't be read).
    """

    def __init__(self, store: ScheduleStore, alerts: Alerter, space: Callable[[], Space | None]) -> None:
        self.store = store
        self.alerts = alerts
        self.space = space
        self.low = False
        self.last_check = float("-inf")

    def check(self, now: float) -> None:
        """Alert when free space is under the level for the first time since it was last above it."""
        if now - self.last_check < CHECK_EVERY:
            return
        self.last_check = now
        space = self.space()
        if not space:
            return
        level = self.store.cfg["alerts"].get("diskGb", DISK_DEFAULT) * GB
        if space["free"] >= level + GB:
            self.low = False
        elif space["free"] < level and not self.low:
            self.low = True
            self.alerts.alert(
                "",
                "disk",
                "💾",
                f"Low disk space: {space['free'] / GB:.1f} GB free on the servers' drive (the warning is below "
                f"{level // GB} GB). Saves, backups and updates need room: free some space soon.",
            )
