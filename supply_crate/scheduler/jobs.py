"""Following the jobs the scheduler started: how a restart or a crash-guard stop ended."""

from ..interfaces import Job
from ..schedules import EXIT_CANCELLED, STOPPED_GRACE, UP_TIMEOUT, ServerState
from .alerts import Alerter
from .crashguard import CrashGuard
from .protocol import SchedulerHost


class JobFollower:
    """Alerts on how each scheduled restart and crash-guard stop ended, and waits for a restarted server.

    Args:
        alerts: where the outcome is reported.
        host: the manager: players online (a restarted server answers again).
        guard: the crash guard, which forces a stop when its safe stop failed.
    """

    def __init__(self, alerts: Alerter, host: SchedulerHost, guard: CrashGuard) -> None:
        self.alerts = alerts
        self.host = host
        self.guard = guard

    def watch_jobs(self, sid: str, ss: ServerState, job: Job | None, state: str | None, now: float) -> None:
        """Follow restart and crash-guard jobs this scheduler launched, and alert on how they ended."""
        self._follow_restart_job(sid, ss, job, now)
        self._await_up(sid, ss, state, now)
        self._follow_guard_job(sid, ss, job)

    def _follow_restart_job(self, sid: str, ss: ServerState, job: Job | None, now: float) -> None:
        """The restart this scheduler launched: when it ends, wait for the server to come up, or alert."""
        a = ss.get("active")
        if not a:
            return
        if not job or job.get("started") != a["started"]:
            ss.pop("active")  # the manager was restarted meanwhile; nothing left to follow
            return
        if job.get("running"):
            return
        ss.pop("active")
        code = job.get("exitCode")
        if code == 0:
            ss["awaitUp"] = {"since": now, "reason": a["reason"]}
        elif code == EXIT_CANCELLED:
            self.alerts.alert(sid, "restart", "✋", f"The restart of {{name}} ({a['reason']}) was cancelled.")
        else:
            tail = "\n".join((job.get("log") or "").strip().splitlines()[-4:])
            self.alerts.alert(
                sid,
                "restart",
                "🔴",
                f"Restarting {{name}} failed (exit code {code}). "
                "It may still be running or stopped; check it in the manager.",
                f"\n```\n{tail[-1500:]}\n```" if tail else "",
            )

    def _await_up(self, sid: str, ss: ServerState, state: str | None, now: float) -> None:
        """After a restart: alert when the server answers again, or when it doesn't come back."""
        w = ss.get("awaitUp")
        if not w:
            return
        online, _count = self.host.players(sid) if state == "running" else (False, 0)
        if online:
            ss.pop("awaitUp")
            mins = max(1, round((now - w["since"]) / 60))
            self.alerts.alert(
                sid,
                "restart",
                "🟢",
                f"{{name}} is back up after the {w['reason']} (took about {mins} min to start).",
            )
        elif now - w["since"] > UP_TIMEOUT:
            ss.pop("awaitUp")
            self.alerts.alert(
                sid,
                "restart",
                "🟡",
                f"{{name}} still isn't answering {UP_TIMEOUT // 60} minutes after the "
                f"{w['reason']}. It may still be updating; check it in the manager.",
            )
        elif state not in ("running", "restarting") and now - w["since"] > STOPPED_GRACE:
            ss.pop("awaitUp")
            self.alerts.alert(
                sid, "restart", "🔴", f"{{name}} didn't come back after the {w['reason']}: it is stopped."
            )

    def _follow_guard_job(self, sid: str, ss: ServerState, job: Job | None) -> None:
        """The crash guard's stop: if a safe stop failed, force it; if a forced stop failed, alert."""
        g = ss.get("guardJob")
        if not (g and job and job.get("started") == g["started"] and not job.get("running")):
            return
        ss.pop("guardJob")
        if job.get("exitCode") != 0 and not g["force"]:
            self.guard.guard_stop(sid, True, "the normal stop failed")
        elif job.get("exitCode") != 0:
            self.alerts.alert(
                sid, "crash", "🔴", "Couldn't stop {name} after it kept crashing. Check it in the manager."
            )
