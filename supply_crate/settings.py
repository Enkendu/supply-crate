"""Supply Crate's settings: every folder, port, address and environment variable it reads from its surroundings.

The rest of the code asks `load_settings()` instead of reading os.environ or naming these folders itself.

Environment variables (all optional):
    ARK_SERVERS_ROOT      the folder that holds the server folders
                          (default: Servers/ next to the repo folder if it exists, else the repo folder's parent)
    ARK_MANAGER_CONFIG    the manager's own settings folder (default: ~/.config/ark-server-manager)
    ARK_MANAGER_PASSWORD  the manager's password (default: none)
    ARK_SKIP_LAUNCH_CHECK 1: start a server even when its launch line can't load the saved world (control.py)

For tests and development (the tests point these at fakes or make them fast):
    ARK_STEAM_API         Steam's Web API address
    ARK_DISCORD_API       Discord's REST API address
    ARK_DISCORD_GATEWAY   Discord's Gateway address ("" asks Discord for it)
    ARK_DISCORD_POLL      seconds between the bot's checks while it waits for a start or stop (15)
    ARK_SCHEDULE_TICK     seconds between the scheduler's looks at the servers (30)
    ARK_COUNTDOWN_MINUTE  seconds in one minute of the in-game restart countdown (60)
    ARK_SAVE_SETTLE       seconds a world save file must stay unchanged before the save counts as written (15)
    ARK_PROC              the /proc folder: running processes, ports in use, free memory
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from . import REPO_DIR

DEFAULT_PORT = 8080  # the manager's web page: http://localhost:8080
MANAGER_HOST = "127.0.0.1"  # the bot reaches the manager on this PC


@dataclass(frozen=True)
class Settings:
    """Where Supply Crate finds things. See the module docstring for the environment variable behind each one."""

    servers_root: Path
    config_dir: Path
    password: str | None
    steam_api: str
    discord_api: str
    discord_gateway: str
    discord_poll: float
    schedule_tick: float
    countdown_minute: float
    save_settle: float
    proc: Path
    skip_launch_check: bool

    @property
    def proc_net(self) -> Path:
        """The open network ports of this PC (tcp, udp, tcp6, udp6)."""
        return self.proc / "net"

    @property
    def meminfo(self) -> Path:
        """This PC's memory use (MemAvailable)."""
        return self.proc / "meminfo"


def default_servers_root() -> Path:
    """Servers/ next to the repo folder if it exists, else the repo folder's parent.

    Works for both  ArkServers/{ark-server-manager, Servers/<server>...}
    and  ArkServers/{ark-server-manager, <server>...}.
    """
    parent = REPO_DIR.parent
    nested = parent / "Servers"
    return nested if nested.is_dir() else parent


def manager_url(port: int = DEFAULT_PORT) -> str:
    """The manager's address on this PC, as the Discord bot calls it."""
    return f"http://{MANAGER_HOST}:{port}"


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """The settings as they are now: from ENV (default: this process's environment variables), else the defaults.

    Read on each call, so a changed environment (as in the tests) is seen at once. Raises ValueError when one
    of the number settings isn't a number.
    """
    env = os.environ if env is None else env
    root = env.get("ARK_SERVERS_ROOT")
    config = env.get("ARK_MANAGER_CONFIG")
    return Settings(
        servers_root=Path(root) if root else default_servers_root(),
        config_dir=Path(config) if config else Path.home() / ".config" / "ark-server-manager",
        password=env.get("ARK_MANAGER_PASSWORD") or None,  # empty (as docker/compose.yaml passes it) = none
        steam_api=env.get("ARK_STEAM_API", "https://api.steampowered.com"),
        discord_api=env.get("ARK_DISCORD_API", "https://discord.com/api/v10"),
        discord_gateway=env.get("ARK_DISCORD_GATEWAY", ""),
        discord_poll=float(env.get("ARK_DISCORD_POLL", "15")),
        schedule_tick=float(env.get("ARK_SCHEDULE_TICK", "30")),
        countdown_minute=float(env.get("ARK_COUNTDOWN_MINUTE", "60")),
        save_settle=float(env.get("ARK_SAVE_SETTLE", "15")),
        proc=Path(env.get("ARK_PROC") or "/proc"),
        skip_launch_check=env.get("ARK_SKIP_LAUNCH_CHECK") == "1",
    )
