"""The admin console's own buttons: commands the user runs often, saved with a label to run in one click.

One list for all servers, kept in console-buttons.json in the manager's settings folder. A button holds only the
command's text: running it goes through the console like a typed command, so commands that change things still ask
first on the page, and shutdown commands (BLOCKED_COMMANDS) can't be saved at all.
"""

import threading
from pathlib import Path
from typing import Any, TypedDict

from ..jsonfiles import read_json, write_json
from ..settings import load_settings
from .players import BLOCKED_COMMANDS, MAX_COMMAND

MAX_BUTTONS = 40
MAX_LABEL = 40  # characters in a button's label
_LOCK = threading.Lock()  # one change to the file at a time


class ConsoleButton(TypedDict):
    """One button: what it says and the console command it runs."""

    label: str
    command: str


def buttons_path() -> Path:
    """Path of the console buttons file."""
    return load_settings().config_dir / "console-buttons.json"


def clean_button(b: object) -> ConsoleButton:
    """One button checked and tidied (spaces and line breaks folded); ValueError with a reason if it isn't valid."""
    if not isinstance(b, dict):
        raise ValueError("Each button must be an object.")
    command = " ".join(str(b.get("command") or "").split())
    label = " ".join(str(b.get("label") or "").split()) or command
    if not command:
        raise ValueError("A button needs a command.")
    if len(command) > MAX_COMMAND:
        raise ValueError("The command is too long.")
    if len(label) > MAX_LABEL:
        raise ValueError(f"A button's label can be at most {MAX_LABEL} characters.")
    hint = BLOCKED_COMMANDS.get(command.split()[0].lower())
    if hint:
        raise ValueError(f"{command.split()[0]} can't be a button. {hint}")
    return {"label": label, "command": command}


def load_buttons() -> list[ConsoleButton]:
    """The saved buttons, in their order ([] when none; broken entries are left out)."""
    raw = read_json(buttons_path()).get("buttons")
    out: list[ConsoleButton] = []
    for b in raw if isinstance(raw, list) else []:
        try:
            out.append(clean_button(b))
        except ValueError:
            continue
    return out


def save_buttons(data: Any) -> list[ConsoleButton]:
    """Replace the whole list with DATA (a list of buttons, in order); ValueError if any of it isn't valid."""
    if not isinstance(data, list):
        raise ValueError("Send the list of buttons.")
    if len(data) > MAX_BUTTONS:
        raise ValueError(f"There can be at most {MAX_BUTTONS} buttons.")
    buttons = [clean_button(b) for b in data]
    with _LOCK:
        write_json(buttons_path(), {"buttons": buttons})
    return buttons
