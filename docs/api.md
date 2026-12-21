# The manager's HTTP API

The settings editor page talks to the manager with these requests. They answer JSON (except the page, the live log
and backup downloads) and are meant for the page and the Discord bot on the same PC, not as a public API: they may
change between versions.

- **Password:** when the manager runs with a password, every request needs it as HTTP Basic authentication (any
  user name); without it the answer is 401.
- **Changes** (PUT and POST) are refused with 403 when a browser marks them as coming from another website.
- **Errors** answer `{"error": "what went wrong"}`, sometimes with more fields (such as `"code"`), and a status:
  400 the request can't be done as asked, 404 unknown server or item, 409 it clashes with what is going on (a job
  is running, a file changed meanwhile), 429 too soon after the last one, 500 the manager couldn't do it, 502 Steam
  or the game server didn't answer, 503 that part of the manager isn't running. See `supply_crate/web/errors.py`.
- **Jobs:** start, stop, restart, backups, restores, imports and removals run in the background as the server's
  one job: the request answers 202 with the job, and `GET /api/jobs/{server}` follows it.
- `{server}` is a server's folder name, as `GET /api/servers` lists it.

This file is written by `scripts/api_docs.py` from the route table; don't edit it by hand.


## The page

| Request | What it does |
|---|---|
| `GET /` | The settings editor page. |

## Servers and jobs

| Request | What it does |
|---|---|
| `GET /api/servers` | Every server's summary, and whether Docker answers. |
| `GET /api/jobs/{server}` | A server's current or last job; also works after the server was removed (its folder is gone). |
| `GET /api/servers/{server}/job` | The server's current or last job. |
| `POST /api/servers/{server}/{start\|stop\|restart\|save\|forcestop}` | Start, stop, restart, save or force stop the server, as its job. |
| `GET /api/all-servers` | The current or last all-server action (save, backup or restart of every server) and each result. |
| `POST /api/all-servers/{save\|backup\|restart}` | Save, back up or restart every server, one after another (busy or stopped servers are skipped). |

## Settings files

| Request | What it does |
|---|---|
| `GET /api/servers/{server}/files` | The settings files' text, plus compose.yaml override warnings. |
| `PUT /api/servers/{server}/files` | Back up and write changed settings files (refused if changed on disk meanwhile). |

## Settings presets

| Request | What it does |
|---|---|
| `GET /api/presets` | The saved presets, and which settings are never copied. |
| `PUT /api/presets` | Save a preset (replaces one of the same name); passwords, ports and the like are left out. |
| `POST /api/presets/delete` | Delete a preset by name. |
| `PUT /api/servers/{server}/active-preset` | Remember that the server was switched to a preset, and the settings it replaced. |
| `POST /api/servers/{server}/active-preset/clear` | Forget the server's preset switch (after switching back). |

## Server log

| Request | What it does |
|---|---|
| `GET /api/servers/{server}/logs` | Server-Sent Events: live `docker logs -f` plus the manager's action log (see LogStream). |
| `POST /api/servers/{server}/terminal` | Open a terminal window with the server log (only from this PC). |

## Players and RCON

| Request | What it does |
|---|---|
| `GET /api/servers/{server}/players` | Who is online. |
| `POST /api/servers/{server}/{rcon\|broadcast\|kick\|ban\|unban}` | One admin command over RCON (console, message to everyone, kick, ban, unban), logged. |
| `GET /api/servers/{server}/player-lists` | The join list (no password needed) and the admin list, with the names of players seen on the server. |
| `GET /api/servers/{server}/player-history` | Players seen on the server (last seen, playtime), recent joins and leaves, and hourly peaks. |
| `PUT /api/servers/{server}/player-lists/{whitelist\|admins}` | Save one list (the old file is backed up to config-backups/ first); it applies from the next start. |
| `POST /api/servers/{server}/motd` | Show the saved Message of the day in game now (SetMessageOfTheDay), without a restart. |
| `GET /api/console-buttons` | The admin console's own buttons (one list for all servers). |
| `PUT /api/console-buttons` | Replace the console's own buttons with the list sent (shutdown commands are refused). |

## Backups

| Request | What it does |
|---|---|
| `GET /api/servers/{server}/backups` | The current world and everything that can be restored. |
| `GET /api/servers/{server}/backups/format` | Does the backup's save format fit the launch options? Query: id. |
| `GET /api/servers/{server}/backups/download` | The backup file, or a folder as .tar.gz. Query: id. |
| `POST /api/servers/{server}/backups/{create\|restore\|delete}` | Create a backup, restore one, or delete undo points. |

## New servers, world import, removal

| Request | What it does |
|---|---|
| `GET /api/worlds` | Every world that can be imported. |
| `POST /api/servers/{server}/import` | Stop (with warning) -> import a world (current one moved aside as an undo point) -> optional start. |
| `GET /api/new-server` | What the new-server wizard starts with. |
| `POST /api/new-server` | Wizard: {..., dryRun} -> problems only; otherwise create the folder (and optionally start it). |
| `POST /api/servers/{server}/remove` | Stop (with warning) -> remove the stopped container -> move the folder to Archive/. Nothing deleted. |

## Clusters

| Request | What it does |
|---|---|
| `GET /api/clusters` | Every cluster and every server's cluster. |
| `POST /api/clusters/plan` | What a cluster change would write, file by file, with warnings; writes nothing. |
| `POST /api/clusters/apply` | Write a planned cluster change (refused if a file changed since, or a server's job is running). |

## Launch line and game data

| Request | What it does |
|---|---|
| `GET /api/servers/{server}/launch` | The launch line report. |
| `GET /api/servers/{server}/gamedata` | Item names, recipes and stack sizes (scanned in the background). Query: rescan=1. |

## Mods and the Steam Workshop

| Request | What it does |
|---|---|
| `GET /api/steamkey` | Whether a Steam Web API key is saved (only its last 4 characters). |
| `PUT /api/steamkey` | Check the key with Steam and save it, or clear it. |
| `GET /api/workshop/search` | Search the Workshop. Query: q, sort, cursor. |
| `GET /api/workshop` | Workshop details for mod IDs. Query: ids. |
| `GET /api/servers/{server}/mods` | The server's mods with Workshop details and status. Query: ids (an unsaved list). |

## Discord bot

| Request | What it does |
|---|---|
| `GET /api/discord` | The Discord bot's settings and status. |
| `PUT /api/discord` | Check and save the bot's settings, then restart the bot. |
| `POST /api/discord/test` | Check the saved bot token with Discord. |

## Schedules and alerts

| Request | What it does |
|---|---|
| `GET /api/schedules` | Everything the Schedules page shows. |
| `PUT /api/schedules/{server}` | Save a server's schedule, or the alert settings (server "alerts"). |
| `POST /api/schedules/{server}/{check\|cancel\|test}` | Check a server for updates now, cancel its scheduled restart, or send a test alert ("alerts"/test). |

## Disk and memory

| Request | What it does |
|---|---|
| `GET /api/resources` | Free disk space, free memory, and the memory each running server uses (from docker stats). |
