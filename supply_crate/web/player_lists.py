"""A server's player lists: who may join without the server password, and who are admins.

ARK reads them from the server's own files when it starts (the image doesn't copy them in from config/, as it does
the INI files), one Steam or Epic ID per line:
    data/server/ShooterGame/Binaries/Linux/PlayersJoinNoCheckList.txt   join without the password ("whitelist")
    data/server/ShooterGame/Saved/AllowedCheaterSteamIDs.txt            admins (may use admin commands in game)
Saving one copies the old file to config-backups/<time>/ first (restorable on the Backups page).
"""

from pathlib import Path
from typing import TypedDict

from .. import backups
from .players import PLAYER_ID

LISTS = {  # kind -> file name (its place in the server folder is in backups.SETTINGS_FILES)
    "whitelist": "PlayersJoinNoCheckList.txt",
    "admins": "AllowedCheaterSteamIDs.txt",
}
MAX_IDS = 500


class PlayerList(TypedDict):
    """One list: its IDs in file order, its path in the server folder, and whether the file is there yet."""

    ids: list[str]
    path: str
    exists: bool


def list_path(kind: str) -> str:
    """The list's path in the server folder."""
    return backups.SETTINGS_FILES[LISTS[kind]]


def read_list(d: Path, kind: str) -> PlayerList:
    """One list of server folder D (IDs once each, in file order; other lines left out)."""
    p = d / list_path(kind)
    try:
        text = p.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return {"ids": [], "path": list_path(kind), "exists": False}
    ids = [w for w in (line.strip() for line in text.splitlines()) if PLAYER_ID.fullmatch(w)]
    return {"ids": list(dict.fromkeys(ids)), "path": list_path(kind), "exists": True}


def clean_ids(ids: object) -> list[str]:
    """The IDs from the page checked (Steam or Epic IDs only), once each; ValueError with a reason."""
    if not isinstance(ids, list):
        raise ValueError("Send the list of player IDs.")
    out = [str(i).strip() for i in ids]
    bad = [i for i in out if not PLAYER_ID.fullmatch(i)]
    if bad:
        raise ValueError(f"{bad[0][:40]} doesn't look like a player ID (Steam or Epic).")
    if len(out) > MAX_IDS:
        raise ValueError(f"At most {MAX_IDS} players in a list.")
    return list(dict.fromkeys(out))


def can_write(d: Path, kind: str) -> bool:
    """Whether the list's folder is there (the game has been installed by a first start)."""
    return (d / list_path(kind)).parent.is_dir()
