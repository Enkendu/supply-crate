"""Schedules and crash alerts: overview, saving settings, check now, cancel, test alert."""

from ... import discordbot
from ..base import HandlerBase, Route
from ..discovery import servers
from ..errors import BadRequestError, ConflictError, NotFoundError, ServerFaultError, UnavailableError


class ScheduleHandlers(HandlerBase):
    """Schedules and crash alerts: overview, saving settings, check now, cancel, test alert."""

    def schedules_overview(self) -> None:
        """Everything the Schedules page shows."""
        if not self.app.scheduler:
            raise UnavailableError("Schedules aren't running.")
        return self.send_json(200, self.app.scheduler.overview())

    def schedules_save(self, what: str) -> None:
        """Save a server's schedule, or the alert settings (server "alerts")."""
        if not self.app.scheduler:
            raise UnavailableError("Schedules aren't running.")
        data = self.request_json()
        try:
            if what == "alerts":
                self.app.scheduler.set_alerts(data)
            else:
                if what not in servers(self.root):
                    raise NotFoundError("Unknown server")
                self.app.scheduler.set_settings(what, data)
        except ValueError as e:
            raise BadRequestError(str(e)) from e
        except OSError as e:
            raise ServerFaultError(f"Couldn't save the schedule: {e}") from e
        return self.send_json(200, self.app.scheduler.overview())

    def schedules_post(self, sid: str, action: str) -> None:
        """Check a server for updates now, cancel its scheduled restart, or send a test alert ("alerts"/test)."""
        if not self.app.scheduler:
            raise UnavailableError("Schedules aren't running.")
        if sid == "alerts" and action == "test":
            try:
                self.app.scheduler.test_alert()
            except ValueError as e:
                raise BadRequestError(str(e)) from e
            except discordbot.DiscordError as e:
                hint = " Give the bot View Channel and Send Messages in that channel." if e.status in (403, 404) else ""
                raise BadRequestError(f"{e}{hint}") from e
            return self.send_json(200, {"ok": True})
        if sid not in servers(self.root):
            raise NotFoundError("Unknown server")
        if action == "check":
            started = self.app.scheduler.check_now(sid, auto=False)
            return self.send_json(202, {"checking": True, "already": not started})
        if action == "cancel":
            r = self.app.scheduler.cancel(sid)
            if not r:
                raise ConflictError("There's no scheduled restart to cancel (stopping may already have begun).")
            return self.send_json(200, {"result": r})
        raise NotFoundError("Not found")


ROUTES = [
    Route("GET", r"/api/schedules", ScheduleHandlers.schedules_overview),
    Route("PUT", r"/api/schedules/([^/]+)", ScheduleHandlers.schedules_save),
    Route("POST", r"/api/schedules/([^/]+)/(check|cancel|test)", ScheduleHandlers.schedules_post),
]
