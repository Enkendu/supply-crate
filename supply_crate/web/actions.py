"""The commands of a server's jobs: start, stop, restart, save, force stop and backup.

Shared by the server buttons and the all-server actions.
"""

import sys
from pathlib import Path

from .. import module, module_command
from .discovery import container_name, container_state
from .errors import BadRequestError, TooSoonError
from .jobs import Jobs

# The server folder's own scripts an action needs (the page shows Start and Stop only for folders that have them).
SCRIPTS_NEEDED = {
    "start": ("start.sh",),
    "stop": ("stop.sh",),
    "forcestop": ("stop.sh",),
    "restart": ("start.sh", "stop.sh"),
}


def action_command(jobs: Jobs, sid: str, d: Path, action: str, warn: str) -> list[str]:
    """The command for start/stop/forcestop/save/restart. Raises an HttpError when it can't run now.

    Start, stop and restart run control.py (as the server folder's start.sh and stop.sh do); a server folder
    without those scripts still can't be started or stopped from here, as before.
    """
    if action == "save":
        wait = jobs.save_wait(sid)
        if wait > 0:
            raise TooSoonError(f"A save was just made. You can save again in {int(wait) + 1} seconds.")
        jobs.saved_now(sid)
        return module_command("rcon", d, "--save-and-wait")
    for s in SCRIPTS_NEEDED[action]:
        if not (d / s).is_file():
            raise BadRequestError(f"{s} not found in {sid}")
    if action == "start":
        return module_command("control", "start", d)
    if action == "forcestop":
        return module_command("control", "stop", d, "--force")
    return module_command("control", action, d, warn)  # stop or restart


def backup_command(jobs: Jobs, sid: str, d: Path) -> list[str]:
    """The command for a backup: save first if the server is running, then write the archive."""
    ctr = container_name(d)
    if (container_state(ctr) if ctr else None) == "running":
        script = 'set -e; "$1" -m "$2" . --save-and-wait; "$1" -m "$3" create .'
        jobs.saved_now(sid)
        return ["bash", "-c", script, "backup", sys.executable, module("rcon"), module("backups")]
    return module_command("backups", "create", ".")
