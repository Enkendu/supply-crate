"""Settings presets: named sets of INI settings, saved on the manager and applied to any server from the page.

A preset holds settings of GameUserSettings.ini ("G") and Game.ini ("M"): for each, its section, key and values
(a key such as ConfigOverrideItemCraftingCosts has one value per line). Applying one is done by the page, which
changes the open server's files in the editor; nothing is written until the user saves them.

What makes one server that server is never part of a preset or a copy: passwords, ports, the session name, mods,
RCON and cluster settings (see EXCLUDED_KEYS, EXCLUDED_SECTIONS). server.env isn't part of it either, so a
preset can't change launch options such as -newsaveformat.

Presets are kept in presets.json in the manager's settings folder. When the page switches a server to a preset
in one go, the preset's name and the settings it replaced are kept per server in presets-active.json, so the page
can show which preset is active and switch back.
"""

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, TypedDict

from .settings import load_settings

EXCLUDED_KEYS = (  # never in a preset or a copy (compared without case); any key with "password" in it too
    "SessionName",
    "ServerPassword",
    "ServerAdminPassword",
    "SpectatorPassword",
    "Port",
    "QueryPort",
    "RCONPort",
    "RCONEnabled",
    "MultiHome",
    "ActiveMods",
    "ClusterDirOverride",
)
EXCLUDED_SECTIONS = ("SessionSettings",)  # GameUserSettings.ini's [SessionSettings]: the server's name and ports
FILES = ("G", "M")  # GameUserSettings.ini, Game.ini
MAX_NAME = 60  # characters in a preset's name
MAX_PRESETS = 100
MAX_SETTINGS = 5000  # settings in one preset
MAX_VALUES = 5000  # lines of one key
MAX_TEXT = 20000  # characters in one section, key or value
_LOCK = threading.Lock()  # one change to the presets file at a time


class PresetSetting(TypedDict):
    """One setting of a preset: which file and section, the key and its values (one per line in the file)."""

    file: str
    section: str
    key: str
    values: list[str]


class Preset(TypedDict):
    """A saved preset: its name, when it was saved, which server it was made from, and its settings."""

    name: str
    saved: float
    source: str
    settings: list[PresetSetting]


class ActivePreset(TypedDict):
    """The preset a server was switched to, when, and the settings it replaced (values [] = the key wasn't set)."""

    preset: str
    switched: float
    previous: list[PresetSetting]


def is_excluded(section: str, key: str) -> bool:
    """Whether a setting is never copied: it belongs to one server (password, port, name, mods ...)."""
    k = key.strip().lower()
    return (
        "password" in k
        or k in {x.lower() for x in EXCLUDED_KEYS}
        or section.strip().lower() in {x.lower() for x in EXCLUDED_SECTIONS}
    )


def presets_path() -> Path:
    """Path of the presets file."""
    return load_settings().config_dir / "presets.json"


def load_presets() -> list[Preset]:
    """The saved presets, by name ([] when there are none or the file can't be read)."""
    try:
        with presets_path().open(encoding="utf-8") as f:
            raw = json.load(f).get("presets") or []
    except (OSError, ValueError, AttributeError):
        return []
    out: list[Preset] = []
    for p in raw:
        try:
            out.append(clean_preset(p))
        except ValueError:
            continue  # a broken entry is left out, not fatal
    return sorted(out, key=lambda p: p["name"].lower())


def _text(value: object, what: str, allow_empty: bool = True) -> str:
    """VALUE as a single-line string of at most MAX_TEXT characters; ValueError otherwise."""
    if not isinstance(value, str):
        raise ValueError(f"{what} must be text.")
    if "\n" in value or "\r" in value or len(value) > MAX_TEXT or (not allow_empty and not value.strip()):
        raise ValueError(f"{what} isn't valid.")
    return value


def clean_setting(s: object) -> PresetSetting:
    """One setting checked and tidied; ValueError if it isn't a valid setting."""
    if not isinstance(s, dict):
        raise ValueError("Each setting must be an object.")
    file = s.get("file")
    if file not in FILES:
        raise ValueError(f"Unknown settings file {file!r}.")
    section = _text(s.get("section"), "A section", allow_empty=False).strip()
    key = _text(s.get("key"), "A key", allow_empty=False).strip()
    if "=" in key or key.startswith(("[", ";", "#")) or "[" in section or "]" in section:
        raise ValueError(f"{key} isn't a valid key.")  # keys like PerLevelStatsMultiplier_Player[0] are fine
    values = s.get("values")
    if not isinstance(values, list) or len(values) > MAX_VALUES:
        raise ValueError(f"{key} needs a list of values.")
    return {"file": file, "section": section, "key": key, "values": [_text(v, key) for v in values]}


def clean_preset(p: Any) -> Preset:
    """A preset (JSON from the page or the file) checked and tidied, without excluded settings; ValueError."""
    if not isinstance(p, dict):
        raise ValueError("A preset must be an object.")
    name = " ".join(_text(p.get("name"), "The name", allow_empty=False).split())
    if len(name) > MAX_NAME:
        raise ValueError(f"The name can be at most {MAX_NAME} characters.")
    settings = p.get("settings")
    if not isinstance(settings, list) or len(settings) > MAX_SETTINGS:
        raise ValueError("A preset needs a list of settings.")
    cleaned = [clean_setting(s) for s in settings]
    kept = [s for s in cleaned if not is_excluded(s["section"], s["key"])]
    if not kept:
        raise ValueError("There are no settings to keep in this preset.")
    saved = p.get("saved")
    return {
        "name": name,
        "saved": float(saved) if isinstance(saved, (int, float)) else time.time(),
        "source": str(p.get("source") or "")[: MAX_NAME * 2],
        "settings": kept,
    }


def _write_json(path: Path, data: object) -> None:
    """Write DATA as JSON to PATH (via a temporary file, so a crash can't leave half a file)."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".presets-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        Path(name).replace(path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def write_presets(presets: list[Preset]) -> None:
    """Write the presets file."""
    _write_json(presets_path(), {"presets": presets})


def save_preset(data: Any) -> Preset:
    """Save a preset from the page, replacing one of the same name (any case). ValueError if it isn't valid."""
    preset = clean_preset({**data, "saved": time.time()} if isinstance(data, dict) else data)
    with _LOCK:
        others = [p for p in load_presets() if p["name"].lower() != preset["name"].lower()]
        if len(others) >= MAX_PRESETS:
            raise ValueError(f"There can be at most {MAX_PRESETS} presets. Delete one first.")
        write_presets(sorted([*others, preset], key=lambda p: p["name"].lower()))
    return preset


def delete_preset(name: str) -> bool:
    """Delete the preset called NAME (any case); False if there is none."""
    with _LOCK:
        presets = load_presets()
        kept = [p for p in presets if p["name"].lower() != " ".join(name.split()).lower()]
        if len(kept) == len(presets):
            return False
        write_presets(kept)
    return True


def active_path() -> Path:
    """Path of the file that keeps which preset each server was switched to."""
    return load_settings().config_dir / "presets-active.json"


def clean_active(data: Any) -> ActivePreset:
    """A switch record (JSON from the page or the file) checked and tidied; ValueError if it isn't valid.

    The settings it replaced follow the same rules as a preset's: excluded settings are dropped.
    """
    if not isinstance(data, dict):
        raise ValueError("A switch must be an object.")
    name = " ".join(_text(data.get("preset"), "The preset's name", allow_empty=False).split())
    previous = data.get("previous")
    if not isinstance(previous, list) or len(previous) > MAX_SETTINGS:
        raise ValueError("A switch needs the list of settings it replaced.")
    kept = [s for s in (clean_setting(x) for x in previous) if not is_excluded(s["section"], s["key"])]
    switched = data.get("switched")
    return {
        "preset": name[:MAX_NAME],
        "switched": float(switched) if isinstance(switched, (int, float)) else time.time(),
        "previous": kept,
    }


def load_active() -> dict[str, ActivePreset]:
    """Which preset each server was switched to, by server id ({} when none or the file can't be read)."""
    try:
        with active_path().open(encoding="utf-8") as f:
            raw = json.load(f).get("servers") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    out: dict[str, ActivePreset] = {}
    for sid, data in raw.items() if isinstance(raw, dict) else ():
        try:
            out[str(sid)] = clean_active(data)
        except ValueError:
            continue  # a broken entry is left out, not fatal
    return out


def set_active(sid: str, data: Any) -> ActivePreset:
    """Remember that server SID was switched to a preset and what it replaced. ValueError if it isn't valid."""
    record = clean_active({**data, "switched": time.time()} if isinstance(data, dict) else data)
    with _LOCK:
        _write_json(active_path(), {"servers": {**load_active(), sid: record}})
    return record


def clear_active(sid: str) -> bool:
    """Forget server SID's switch (after switching back); False if there was none."""
    with _LOCK:
        active = load_active()
        if active.pop(sid, None) is None:
            return False
        _write_json(active_path(), {"servers": active})
    return True
