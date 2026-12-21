"""The request handlers, one module per area, joined into the Handler class the HTTP server uses.

Each module has a handler class (on top of base.HandlerBase) and its ROUTES. A new area is a new module here,
added to Handler's bases and to ROUTES below.
"""

from typing import ClassVar

from ..base import HandlerBase, Route
from . import (
    backups,
    clusters,
    discord,
    files,
    gamedata,
    logs,
    mods,
    players,
    presets,
    resources,
    schedules,
    servers,
    worlds,
)


class Handler(
    servers.ServerHandlers,
    files.FileHandlers,
    presets.PresetHandlers,
    logs.LogHandlers,
    players.PlayerHandlers,
    backups.BackupHandlers,
    worlds.WorldHandlers,
    clusters.ClusterHandlers,
    gamedata.GameDataHandlers,
    mods.ModHandlers,
    discord.DiscordHandlers,
    schedules.ScheduleHandlers,
    resources.ResourceHandlers,
):
    """Answers the settings editor: the page itself and the JSON API (see ROUTES)."""

    routes: ClassVar[list[Route]] = [
        Route("GET", r"/(?:index\.html)?", HandlerBase.send_page),
        *servers.ROUTES,
        *files.ROUTES,
        *presets.ROUTES,
        *logs.ROUTES,
        *players.ROUTES,
        *backups.ROUTES,
        *worlds.ROUTES,
        *clusters.ROUTES,
        *gamedata.ROUTES,
        *mods.ROUTES,
        *discord.ROUTES,
        *schedules.ROUTES,
        *resources.ROUTES,
    ]


ROUTES = Handler.routes
