"""Schedules and crash alerts: overview, saving settings, check now, cancel, test alert."""

from ... import discordbot
from ..base import HandlerBase, Route
from ..discovery import servers


class ScheduleHandlers(HandlerBase):
    """Schedules and crash alerts: overview, saving settings, check now, cancel, test alert."""

    def schedules_overview(self) -> None:
        """GET /api/schedules: the Schedules page."""
        if not self.app.scheduler:
            return self.send_json(503, {"error": "Schedules aren't running."})
        return self.send_json(200, self.app.scheduler.overview())

    def schedules_save(self, what: str) -> None:
        """PUT /api/schedules/<server id or "alerts">: save schedule or alert settings."""
        if not self.app.scheduler:
            return self.send_json(503, {"error": "Schedules aren't running."})
        data = self.request_json()
        try:
            if what == "alerts":
                self.app.scheduler.set_alerts(data)
            else:
                if what not in servers(self.root):
                    return self.send_json(404, {"error": "Unknown server"})
                self.app.scheduler.set_settings(what, data)
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        except OSError as e:
            return self.send_json(500, {"error": f"Couldn't save the schedule: {e}"})
        return self.send_json(200, self.app.scheduler.overview())

    def schedules_post(self, sid: str, action: str) -> None:
        """POST /api/schedules/<id>/check|cancel|test: check for updates, cancel, test alert."""
        if not self.app.scheduler:
            return self.send_json(503, {"error": "Schedules aren't running."})
        if sid == "alerts" and action == "test":
            try:
                self.app.scheduler.test_alert()
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
            except discordbot.DiscordError as e:
                hint = " Give the bot View Channel and Send Messages in that channel." if e.status in (403, 404) else ""
                return self.send_json(400, {"error": f"{e}{hint}"})
            return self.send_json(200, {"ok": True})
        if sid not in servers(self.root):
            return self.send_json(404, {"error": "Unknown server"})
        if action == "check":
            started = self.app.scheduler.check_now(sid, auto=False)
            return self.send_json(202, {"checking": True, "already": not started})
        if action == "cancel":
            r = self.app.scheduler.cancel(sid)
            if not r:
                return self.send_json(
                    409, {"error": "There's no scheduled restart to cancel (stopping may already have begun)."}
                )
            return self.send_json(200, {"result": r})
        return self.send_json(404, {"error": "Not found"})


ROUTES = [
    Route("GET", r"/api/schedules", ScheduleHandlers.schedules_overview),
    Route("PUT", r"/api/schedules/([^/]+)", ScheduleHandlers.schedules_save),
    Route("POST", r"/api/schedules/([^/]+)/(check|cancel|test)", ScheduleHandlers.schedules_post),
]
