"""The real Docker, asked with the docker command: what the scheduler and the server start and stop need.

DockerCli implements interfaces.Docker (the scheduler's questions) and interfaces.ContainerControl (control.py's
start and stop); the tests hand in fakes with the same methods, or put a fake `docker` program on PATH.
"""

import datetime
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from .interfaces import Shown

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
AS_STEAM = ("-u", "steam")  # commands inside the container run as the game's user, never as root


def container_started(ctr: str) -> tuple[float | None, int]:
    """(container start time as epoch or None, Docker restart count)."""
    try:
        r = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.StartedAt}} {{.RestartCount}}", ctr],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None, 0
    parts = r.stdout.split() if r.returncode == 0 else []
    if len(parts) != 2:
        return None, 0
    m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z", parts[0])
    if not m or parts[0].startswith("0001"):
        return None, 0
    t = datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc).timestamp()
    t += float("0" + (m.group(2) or ".0")[:7])
    return t, int(parts[1]) if parts[1].isdigit() else 0


def check_game_update(ctr: str) -> tuple[bool | None, str]:
    """(True/False/None, words): asks arkmanager inside the running container. None = couldn't tell."""
    try:
        r = subprocess.run(
            ["docker", "exec", "-u", "steam", ctr, "arkmanager", "checkupdate", "@main"],
            check=False,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return None, "arkmanager took too long to answer"
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"Couldn't ask arkmanager: {e}"
    out = ANSI.sub("", r.stdout + r.stderr)
    cur = re.search(r"Current version:\s*(\S+)", out)
    av = re.search(r"Available version:\s*(\S+)", out)
    if re.search(r"needs to be restarted in order to receive", out, re.I):
        return True, (f"game build {cur.group(1)} → {av.group(1)}" if cur and av else "a game update")
    if re.search(r"up to date", out, re.I):
        return False, "game is up to date"
    last = [line.strip() for line in out.splitlines() if line.strip()]
    return None, (last[-1][:200] if last else f"arkmanager exited with {r.returncode}")


def _streams(shown: Shown) -> tuple[int | None, int | None]:
    """(stdout, stderr) for subprocess.run: None passes the output on, DEVNULL throws it away."""
    out = None if shown is Shown.ALL else subprocess.DEVNULL
    err = subprocess.DEVNULL if shown is Shown.NOTHING else None
    return out, err


def run_docker(args: Sequence[str], shown: Shown, cwd: Path | None = None) -> int:
    """Run `docker ARGS`, showing the output SHOWN says; returns docker's exit code (127: docker isn't there).

    Our own printed lines are flushed first, so they stay in order with docker's output in a job's log.
    """
    sys.stdout.flush()
    out, err = _streams(shown)
    try:
        return subprocess.run(["docker", *args], check=False, cwd=cwd, stdout=out, stderr=err).returncode
    except OSError as e:
        if shown is not Shown.NOTHING:
            _say_error(f"docker: {e.strerror or e}")
        return 127


def _say_error(text: str) -> None:
    """Print TEXT on the error output, as a shell does when a command can't run."""
    print(text, file=sys.stderr, flush=True)


class DockerCli:
    """The real Docker (see interfaces.Docker and interfaces.ContainerControl)."""

    def container_started(self, ctr: str) -> tuple[float | None, int]:
        """(container start time as epoch or None, Docker restart count)."""
        return container_started(ctr)

    def check_game_update(self, ctr: str) -> tuple[bool | None, str]:
        """Whether a game update is out (see check_game_update)."""
        return check_game_update(ctr)

    def is_running(self, ctr: str) -> bool:
        """True when `docker ps` lists the container; its error output, if any, is shown."""
        sys.stdout.flush()
        try:
            r = subprocess.run(
                ["docker", "ps", "--format", "{{.Names}}"], check=False, stdout=subprocess.PIPE, text=True
            )
        except OSError as e:
            _say_error(f"docker: {e.strerror or e}")
            return False
        return r.returncode == 0 and ctr in r.stdout.splitlines()

    def exec(self, ctr: str, command: Sequence[str], shown: Shown = Shown.NOTHING) -> int:
        """`docker exec -u steam CTR COMMAND...`."""
        return run_docker(["exec", *AS_STEAM, ctr, *command], shown)

    def compose_up(self, folder: Path) -> int:
        """`docker compose up -d --force-recreate` in the server's folder, with its output shown."""
        return run_docker(["compose", "up", "-d", "--force-recreate"], Shown.ALL, cwd=folder)

    def set_restart(self, ctr: str, policy: str, shown: Shown = Shown.ERRORS) -> int:
        """`docker update --restart POLICY CTR`."""
        return run_docker(["update", "--restart", policy, ctr], shown)

    def stop(self, ctr: str, timeout: int, shown: Shown = Shown.ERRORS) -> int:
        """`docker stop -t TIMEOUT CTR`."""
        return run_docker(["stop", "-t", str(timeout), ctr], shown)
