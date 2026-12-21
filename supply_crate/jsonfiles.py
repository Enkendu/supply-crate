"""Small JSON files in the manager's settings folder: read leniently, written atomically and privately."""

import json
import os
from pathlib import Path
from typing import Any


def read_json(path: Path) -> dict[str, Any]:
    """A JSON object from a file ({} if missing, unreadable or not an object)."""
    try:
        with path.open(encoding="utf-8") as f:
            j = json.load(f)
        return j if isinstance(j, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json(path: Path, obj: object) -> None:
    """Write OBJ as JSON, atomically, readable only by the user (0600)."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    tmp.chmod(0o600)
    tmp.replace(path)
