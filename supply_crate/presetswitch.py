"""Switching a server to a preset and back on the manager itself (the preset calendar), as the page's switch does.

The page's header switch changes the files in the editor and saves them; the calendar does the same here: the
preset's settings are written into config/GameUserSettings.ini and config/Game.ini (the old files are copied into
config-backups/ first, lines are edited in place) and the settings it replaced are kept in presets-active.json,
so the page shows the active preset and its Switch back works as usual. Only these two files change: server.env
(launch options such as -newsaveformat, passwords, ports) never does.
"""

from pathlib import Path
from typing import TypedDict

from . import presets
from .configfiles import INI_FILES, back_up_and_write_paths
from .inifile import IniLines
from .presets import PresetSetting


class Change(TypedDict):
    """One setting a switch changes: where it is, its values now and after."""

    file: str
    section: str
    key: str
    now: list[str]
    after: list[str]


def read_files(d: Path) -> dict[str, IniLines]:
    """The server's two INI files as lines (a missing file is empty)."""
    out = {}
    for fid, rel in INI_FILES.items():
        p = d / rel
        out[fid] = IniLines(p.read_text(encoding="utf-8-sig", errors="replace") if p.is_file() else "")
    return out


def changes(files: dict[str, IniLines], settings: list[PresetSetting]) -> list[Change]:
    """The settings whose values differ from the files', with their values now and after."""
    out: list[Change] = []
    for s in settings:
        now = files[s["file"]].get_all(s["section"], s["key"])
        if now != s["values"]:
            out.append({"file": s["file"], "section": s["section"], "key": s["key"], "now": now, "after": s["values"]})
    return out


def settings_to_switch_back(earlier: list[PresetSetting], made: list[Change]) -> list[PresetSetting]:
    """What a switch back restores: what an earlier switch replaced, plus what this one changes for the first time."""

    def ident(s: PresetSetting | Change) -> str:
        return "\n".join((s["file"], s["section"], s["key"])).lower()

    known = {ident(s) for s in earlier}
    added: list[PresetSetting] = [
        {"file": c["file"], "section": c["section"], "key": c["key"], "values": c["now"]}
        for c in made
        if ident(c) not in known
    ]
    return [*earlier, *added]


def _write(d: Path, files: dict[str, IniLines], made: list[Change]) -> str:
    """Make the changes in FILES and write the files they touch (backed up first). Returns the backup stamp."""
    for c in made:
        files[c["file"]].put(c["section"], c["key"], c["after"])
    touched = {c["file"] for c in made}
    return back_up_and_write_paths(d, {INI_FILES[f]: files[f].text() for f in sorted(touched)})


def switch_to(d: Path, sid: str, preset: presets.Preset) -> list[Change]:
    """Write PRESET's settings into server SID's files (folder D) and remember the switch; the changes made.

    Nothing is written or remembered when the server already has the settings ([]).
    """
    files = read_files(d)
    made = changes(files, preset["settings"])
    if not made:
        return []
    _write(d, files, made)
    earlier = presets.load_active().get(sid)
    previous = settings_to_switch_back(earlier["previous"] if earlier else [], made)
    presets.set_active(sid, {"preset": preset["name"], "previous": previous})
    return made


def edited_since(d: Path, applied: list[PresetSetting]) -> list[str]:
    """The keys of APPLIED (what a switch wrote) whose values in the files are no longer what it wrote."""
    files = read_files(d)
    return [s["key"] for s in applied if files[s["file"]].get_all(s["section"], s["key"]) != s["values"]]


def switch_back(d: Path, sid: str) -> list[Change]:
    """Put back the settings server SID's switch replaced and forget the switch; the changes made."""
    record = presets.load_active().get(sid)
    if record is None:
        return []
    files = read_files(d)
    made = changes(files, record["previous"])
    if made:
        _write(d, files, made)
    presets.clear_active(sid)
    return made
