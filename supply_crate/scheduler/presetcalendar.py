"""The preset calendar: each server switches to a preset at its plan's time and back at the plan's end."""

import logging
from pathlib import Path

from .. import presets, presetswitch
from ..schedules import PresetOn, PresetPlan, ServerState, fmt_time, plan_window
from .alerts import Alerter
from .protocol import SchedulerHost
from .restarts import RestartLauncher
from .store import ScheduleStore

logger = logging.getLogger(__name__)


class PresetCalendar:
    """Switches servers to presets and back on their plans' times (see schedules.PresetPlan).

    A switch waits while a job runs for the server. A plan's switch is skipped (with an alert) when the server is
    already on a preset, or the preset is gone. The switch back is skipped (with an alert) when any setting the
    switch wrote was changed since, or the switch was undone or replaced by hand: nothing is switched back blindly.
    New settings apply when the server next starts: with apply "restart" a running server restarts at each switch
    (the scheduled restart, with its countdown).
    """

    def __init__(self, store: ScheduleStore, alerts: Alerter, host: SchedulerHost, launcher: RestartLauncher) -> None:
        self.store = store
        self.alerts = alerts
        self.host = host
        self.launcher = launcher

    def check(
        self, sid: str, plans: list[PresetPlan], ss: ServerState, state: str | None, busy: bool, now: float
    ) -> None:
        """Switch back when the switch in effect has ended, else switch on for a plan whose time has come."""
        if busy:
            return
        on = ss.get("presetOn")
        if on:
            if now >= on["end"]:
                with self.store.lock:
                    ss.pop("presetOn", None)
                self.switch_back(sid, on, state, now)
            return
        last = ss.get("presetLast") or {}
        with self.store.lock:  # forget the plans that were deleted
            ss["presetLast"] = {k: v for k, v in last.items() if any(p["id"] == k for p in plans)}
        for plan in plans:
            start, end = plan_window(plan, now)
            if start <= now < end and ss["presetLast"].get(plan["id"]) != start:
                with self.store.lock:
                    ss["presetLast"][plan["id"]] = start
                self.switch_on(sid, plan, end, ss, state, now)
                return

    def _alert(self, sid: str, emoji: str, text: str) -> None:
        """A preset calendar alert (its own Discord switch)."""
        self.alerts.alert(sid, "preset", emoji, text)

    def switch_on(self, sid: str, plan: PresetPlan, end: float, ss: ServerState, state: str | None, now: float) -> None:
        """Switch the server to PLAN's preset until END, and restart it if the plan says so."""
        name = plan["preset"]
        active = presets.load_active().get(sid)
        if active:
            self._alert(sid, "⏭️", f"{{name}} wasn't switched to {name}: it is on the preset {active['preset']}.")
            return
        preset = next((p for p in presets.load_presets() if p["name"].lower() == name.lower()), None)
        if preset is None:
            self._alert(sid, "⏭️", f"{{name}} wasn't switched to {name}: there is no preset of that name any more.")
            return
        try:
            made = presetswitch.switch_to(Path(self.host.folder(sid)), sid, preset)
        except (OSError, ValueError) as e:
            logger.warning("%s: preset switch failed: %s", sid, e)
            self._alert(sid, "🔴", f"Couldn't switch {{name}} to {name}: {e}")
            return
        if not made:
            self._alert(sid, "📋", f"{{name}} already has the settings of {name}: nothing to switch.")
            return
        on: PresetOn = {
            "plan": plan["id"],
            "preset": preset["name"],
            "end": end,
            "apply": plan["apply"],
            "applied": [
                {"file": c["file"], "section": c["section"], "key": c["key"], "values": c["after"]} for c in made
            ],
        }
        with self.store.lock:
            ss["presetOn"] = on
        count = f"{len(made)} setting{'s' if len(made) != 1 else ''}"
        what = f"Switched {{name}} to {preset['name']} ({count}) until {fmt_time(end, now)}"
        self._apply(sid, what, f"switch to {preset['name']}", plan["apply"], state, now)

    def switch_back(self, sid: str, on: PresetOn, state: str | None, now: float) -> None:
        """Switch back from ON's preset, unless its settings were changed or the switch was undone since."""
        name = on["preset"]
        active = presets.load_active().get(sid)
        if not active or active["preset"].lower() != name.lower():
            self._alert(
                sid, "⏭️", f"{{name}} wasn't switched back from {name}: that switch was undone or replaced by hand."
            )
            return
        d = Path(self.host.folder(sid))
        try:
            edited = presetswitch.edited_since(d, on["applied"])
            if edited:
                keys = ", ".join(edited[:5]) + (f" and {len(edited) - 5} more" if len(edited) > 5 else "")
                self._alert(
                    sid,
                    "🟠",
                    f"{{name}} wasn't switched back from {name}: its settings were changed since ({keys}). "
                    "Use Switch back under Presets in the manager when you're ready.",
                )
                return
            made = presetswitch.switch_back(d, sid)
        except (OSError, ValueError) as e:
            logger.warning("%s: preset switch back failed: %s", sid, e)
            self._alert(sid, "🔴", f"Couldn't switch {{name}} back from {name}: {e}")
            return
        what = f"Switched {{name}} back from {name} ({len(made)} setting{'s' if len(made) != 1 else ''})"
        self._apply(sid, what, f"switch back from {name}", on["apply"], state, now)

    def _apply(self, sid: str, what: str, reason: str, apply: str, state: str | None, now: float) -> None:
        """Say WHAT was switched and when it applies; restart a running server for a plan with apply "restart"."""
        if state != "running":
            self._alert(sid, "🎛️", f"{what}. The settings apply when it next starts.")
        elif apply == "restart":
            self._alert(sid, "🎛️", f"{what}. Restarting so the settings apply.")
            self.launcher.trigger(sid, reason, f"({reason})", now)
        else:
            self._alert(sid, "🎛️", f"{what}. The settings apply at the next restart.")
