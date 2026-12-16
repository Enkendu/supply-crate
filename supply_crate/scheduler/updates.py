"""Update checks: mod updates from the Steam Workshop, game updates from arkmanager, and the restart for them."""

import logging
import threading

from ..interfaces import Clock, Docker, Steam
from ..schedules import BOOT_GRACE, ModUpdate, ServerState, UpdateCheck, UpdateSettings, update_on_start, update_text
from .alerts import Alerter
from .protocol import SchedulerHost, job_running
from .restarts import RestartLauncher
from .store import ScheduleStore

logger = logging.getLogger(__name__)


class UpdateChecker:
    """Looks for updates in the background (one check per server at a time) and restarts for a new one.

    Args:
        store: the servers' settings and state (the last check, the update last restarted for).
        alerts: where updates are reported.
        host: the manager: folders, containers, states, jobs.
        launcher: starts the restart.
        docker, steam, clock: the outside world.
        bases: server id -> container start time (shared with the Scheduler, which keeps it current).
    """

    def __init__(
        self,
        store: ScheduleStore,
        alerts: Alerter,
        host: SchedulerHost,
        launcher: RestartLauncher,
        *,
        docker: Docker,
        steam: Steam,
        clock: Clock,
        bases: dict[str, float | None],
    ) -> None:
        self.store = store
        self.alerts = alerts
        self.host = host
        self.launcher = launcher
        self.docker = docker
        self.steam = steam
        self.clock = clock
        self.bases = bases
        self.checking: set[str] = set()

    def due(
        self, sid: str, u: UpdateSettings, ss: ServerState, state: str | None, base: float | None, now: float
    ) -> bool:
        """True when the automatic update check U is due: running, nothing else going on, and its time has come."""
        return bool(
            u["on"]
            and state == "running"
            and not job_running(self.host, sid)
            and not ss.get("pending")
            and not ss.get("active")
            and not ss.get("awaitUp")
            and sid not in self.checking
            and not (base and now - base < BOOT_GRACE)
            and now - ss.get("lastCheck", 0) >= u["every"] * 60
        )

    def check_now(self, sid: str, auto: bool = False) -> bool:
        """Look for game and mod updates in the background. auto: restart if found (and switched on)."""
        with self.store.lock:
            if sid in self.checking:
                return False
            self.checking.add(sid)
        threading.Thread(target=self._check, args=(sid, auto), daemon=True).start()
        return True

    def _check(self, sid: str, auto: bool) -> None:
        """Thread body of check_now: check mods (Workshop) and game (arkmanager), maybe restart."""
        try:
            res, running = self._look_for_updates(sid)
            found_game = bool(res["game"])
            if not res["updateOnStart"] or not (found_game or res["mods"]) or not running:
                self.store.save_state()  # a restart wouldn't install it
                return
            if not (auto or self.store.settings(sid)["updates"]["on"]):
                self.store.save_state()
                return
            key = ("game:" + res["gameText"] + ";" if found_game else "") + ",".join(
                sorted(m["id"] for m in res["mods"])
            )
            what = update_text(res)
            if not self._new_update(sid, key, what):
                return
            self.alerts.alert(sid, "update", "⬆️", f"Update for {{name}}: {what}.")
            self.launcher.trigger(
                sid, "update", "for an update" if found_game else "for mod updates", self.clock.time()
            )
            self.store.save_state()
        except Exception:  # a failed check is tried again at the next one
            logger.exception("%s: update check failed", sid)
        finally:
            with self.store.lock:
                self.checking.discard(sid)

    def _look_for_updates(self, sid: str) -> tuple[UpdateCheck, bool]:
        """(the check's result, saved as the server's last check; whether the server is running)."""
        d, ctr = self.host.folder(sid), self.host.container(sid)
        at = self.clock.time()
        mods: list[ModUpdate] = []
        try:
            found = self.steam.server_mods(d, refresh=True)
            mods = [
                {"id": m["id"], "title": m.get("title") or m["id"]} for m in found["mods"] if m["status"] == "update"
            ]
            error = found.get("error")
        except Exception as e:  # shown with the check's result; the game is still checked
            logger.exception("%s: mod update check failed", sid)
            error = f"Couldn't check the mods: {e}"
        running = self.host.states().get(sid) == "running"
        game: bool | None = None
        if running and ctr:
            game, game_text = self.docker.check_game_update(ctr)
        else:
            game_text = "The game can only be checked while the server is running."
        res: UpdateCheck = {
            "at": at,
            "game": game,
            "gameText": game_text,
            "mods": mods,
            "error": error,
            "updateOnStart": update_on_start(d),
        }
        with self.store.lock:
            ss = self.store.sst(sid)
            ss["lastCheck"] = res["at"]
            ss["lastCheckResult"] = res
        return res, running

    def _new_update(self, sid: str, key: str, what: str) -> bool:
        """True (and remembered) when the update KEY should restart the server now.

        False for the update it already restarted for (alerting once if that restart didn't install it), or while
        a restart is waiting or a job runs.
        """
        with self.store.lock:
            ss = self.store.sst(sid)
            base = self.bases.get(sid)
            if key == ss.get("lastUpdateKey"):
                if base and base > ss.get("lastUpdateAt", 0) and ss.get("stuckKey") != key:
                    ss["stuckKey"] = key
                    self.alerts.alert(
                        sid,
                        "update",
                        "🟡",
                        f"{{name}} still shows an update after restarting for it ({what}). "
                        "Not restarting again for the same update; check the Mods page.",
                    )
                self.store.save_state()
                return False
            if ss.get("pending") or ss.get("active") or job_running(self.host, sid):
                return False
            ss["lastUpdateKey"], ss["lastUpdateAt"] = key, self.clock.time()
            return True
