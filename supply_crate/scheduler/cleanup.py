"""The undo-point clean-up: when a server has more undo points than its setting keeps, the oldest are deleted.

Off unless switched on per server. Only undo points (saves-set-aside/) are deleted, never the newest one, and each
deletion is written to the server's admin log (and saves-set-aside/HISTORY.txt).
"""

import logging

from .. import backups
from ..schedules import CleanupSettings
from .protocol import SchedulerHost

logger = logging.getLogger(__name__)


class UndoCleanup:
    """Deletes the oldest undo points of servers whose clean-up is on, while no job runs for them."""

    def __init__(self, host: SchedulerHost) -> None:
        self.host = host

    def check(self, sid: str, c: CleanupSettings, busy: bool) -> None:
        """Clean up the server's undo points if it has more than it keeps."""
        if not c["on"] or busy:
            return
        folder = self.host.folder(sid)
        if backups.undo_point_count(folder) <= max(1, c["keep"]):
            return

        def note(line: str) -> None:
            logger.info("%s: clean-up: %s", sid, line)
            self.host.admin_log(sid, f"clean-up: {line}")

        try:
            backups.clean_up_undo_points(folder, c["keep"], note)
        except (backups.BackupError, OSError) as e:
            logger.warning("%s: undo-point clean-up failed: %s", sid, e)
