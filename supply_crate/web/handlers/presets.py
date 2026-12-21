"""Settings presets: list, save and delete them (the page applies them to the open server's files)."""

from pathlib import Path
from typing import Any

from ... import presets
from ..base import SERVER, HandlerBase, Route
from ..errors import BadRequestError, NotFoundError, ServerFaultError


class PresetHandlers(HandlerBase):
    """Settings presets: list, save and delete them (the page applies them to the open server's files)."""

    def list_presets(self) -> None:
        """The saved presets, and which settings are never copied."""
        return self.send_json(200, presets_answer())

    def save_preset(self) -> None:
        """Save a preset (replaces one of the same name); passwords, ports and the like are left out."""
        try:
            preset = presets.save_preset(self.request_json())
        except ValueError as e:
            raise BadRequestError(str(e)) from e
        except OSError as e:
            raise ServerFaultError(f"Couldn't save the preset: {e}") from e
        return self.send_json(200, {"preset": preset, **presets_answer()})

    def delete_preset(self) -> None:
        """Delete a preset by name."""
        name = self.request_json().get("name")
        if not isinstance(name, str) or not name.strip():
            raise BadRequestError("Say which preset to delete.")
        try:
            found = presets.delete_preset(name)
        except OSError as e:
            raise ServerFaultError(f"Couldn't delete the preset: {e}") from e
        if not found:
            raise NotFoundError(f"There's no preset called {name}.")
        return self.send_json(200, presets_answer())

    def switch_preset(self, sid: str, _d: Path) -> None:
        """Remember that the server was switched to a preset, and the settings it replaced."""
        try:
            presets.set_active(sid, self.request_json())
        except ValueError as e:
            raise BadRequestError(str(e)) from e
        except OSError as e:
            raise ServerFaultError(f"Couldn't remember the switch: {e}") from e
        return self.send_json(200, presets_answer())

    def clear_switch(self, sid: str, _d: Path) -> None:
        """Forget the server's preset switch (after switching back)."""
        try:
            presets.clear_active(sid)
        except OSError as e:
            raise ServerFaultError(f"Couldn't forget the switch: {e}") from e
        return self.send_json(200, presets_answer())


def presets_answer() -> dict[str, Any]:
    """The presets, the rule for what is never copied and each server's preset switch, as the page gets them."""
    return {
        "presets": presets.load_presets(),
        "excluded": {"keys": list(presets.EXCLUDED_KEYS), "sections": list(presets.EXCLUDED_SECTIONS)},
        "active": presets.load_active(),
    }


ROUTES = [
    Route("GET", r"/api/presets", PresetHandlers.list_presets),
    Route("PUT", r"/api/presets", PresetHandlers.save_preset),
    Route("POST", r"/api/presets/delete", PresetHandlers.delete_preset),
    Route("PUT", SERVER + r"/active-preset", PresetHandlers.switch_preset, server=True),
    Route("POST", SERVER + r"/active-preset/clear", PresetHandlers.clear_switch, server=True),
]
