# How Supply Crate is built

Supply Crate is one Python program (the **manager**) and one web page (the **settings editor**). The manager runs
on the PC that hosts the game servers, serves the page, and does everything the page asks: it reads and writes each
server's files, runs Docker, talks to the game servers over RCON, and runs the schedules and the optional Discord
bot. Each game server is a Docker container described by its own folder; the manager only works on those folders and
containers, and a server folder also works on its own with its `start.sh` and `stop.sh`. The manager runs in a
terminal, or optionally in a container of its own ([docker.md](docker.md)); both run the same code.

The big choices behind this are in [decisions/](decisions/): the standard library only, nothing exposed to the
internet, a page that is one file, and Docker as an option for the manager. The requests the page makes are listed in [api.md](api.md).

## The parts

```mermaid
flowchart LR
    page["Settings editor page<br/>(ark-settings-editor.html)"]
    subgraph manager["Manager (python3 -m supply_crate)"]
        web["Web server<br/>web/base.py, web/handlers/"]
        app["App<br/>web/app.py"]
        jobs["Jobs<br/>web/jobs.py"]
        sched["Scheduler<br/>scheduler/"]
        bot["Discord bot<br/>discordbot.py"]
    end
    tools["Command-line tools<br/>backups, rcon, worlds, newserver, ..."]
    folders[("Server folders<br/>compose.yaml, server.env, config/")]
    docker["Docker: one container per server"]
    discord["Discord"]
    steam["Steam Workshop"]

    page -- "HTTP + JSON" --> web
    web --> app
    app --> jobs
    sched -- "Host (web/host.py)" --> app
    bot -- "HTTP on this PC" --> web
    jobs -- "runs as a process" --> tools
    tools --> folders
    tools --> docker
    web --> folders
    web -- "RCON, docker logs" --> docker
    sched -- "docker, RCON" --> docker
    bot -- "outgoing only" --> discord
    sched -- "alerts" --> discord
    web --> steam
    sched -- "mod updates" --> steam
```

| Part | Where | What it does |
|---|---|---|
| Start-up | `supply_crate/manager.py` | Reads the command line and the settings, builds the App, starts the bot and the scheduler, serves. |
| Settings | `supply_crate/settings.py` | Every folder, port, address and environment variable, read in one place. |
| Web server | `supply_crate/web/base.py` | Password and same-origin checks, security headers (`security.py`), JSON in and out, routing. |
| Request handlers | `supply_crate/web/handlers/` | The API, one module per area; each lists its routes in `ROUTES`. |
| App | `supply_crate/web/app.py` | What the handlers share, made once: the servers folder, password, jobs, players, game data, bot, scheduler. |
| Jobs | `supply_crate/web/jobs.py` | Each server's one background job (start, stop, backup, restore, import, remove): a process and its log. |
| All-server actions | `supply_crate/web/all_servers.py` | Save, back up or restart every server: each server's normal job (commands from `web/actions.py`, shared with the server buttons), one server after another, busy or stopped servers skipped, restarts 3 minutes apart. |
| Scheduler | `supply_crate/scheduler/` | A thread that looks at every server every 30 seconds: daily restarts, update restarts, the crash guard, alerts, the preset calendar, timed messages, the undo-point clean-up, the player polling, the low disk space alert. `Scheduler` (`core.py`) coordinates one part per job: `ScheduleStore` (settings and state), `Alerter`, `RestartLauncher` and `DailyRestarts`, `UpdateChecker`, `CrashGuard`, `JobFollower`, `PresetCalendar` (preset switches on a plan, written by `supply_crate/presetswitch.py` with `supply_crate/inifile.py`), `TimedMessages` (in-game messages), `UndoCleanup` (the undo-point clean-up), `PlayerPoll` (who is online once a minute, for the player history in `web/player_history.py`), `PlayerAlerts` (join and leave alerts from each look at the players), `DiskWatch` (low disk space; sizes read by `supply_crate/resources.py`). The rules and data shapes they follow, and the restart job, are in `supply_crate/schedules.py`. |
| Discord bot | `supply_crate/discordbot.py` | `/status`, `/players`, `/start`, `/stop`, `/restart`, `/save` and `/backup`; it uses the manager's own API like the page does. Its parts: `discordapi.py` (Discord's REST API and WebSocket), `discordgateway.py` (staying connected), `discordcommands.py` (the slash commands, each declared once with `@slash_command`, and following their jobs). |
| Clusters | `supply_crate/clusters.py` | Puts servers in a cluster: CLUSTER_ID, the shared /cluster volume and the transfer settings, planned first, then written. |
| Console buttons | `supply_crate/web/console_buttons.py` | The admin console's own one-click buttons (one list for all servers); a button runs its command like a typed one. |
| Presets | `supply_crate/presets.py` | Saved sets of settings (never passwords, ports or names); the page applies them to a server's files, and remembers per server which preset it was switched to and what that replaced (`presets-active.json`). |
| Interfaces | `supply_crate/interfaces.py` | Small protocols for Docker, RCON, Discord, Steam and the clock, and for the parts the web App uses (game-data scanner, Discord bot runner, scheduler), so tests can hand in fakes; the real Docker is `dockercli.py`. |
| Tools | `backups.py`, `rcon.py`, `launchline.py`, `newserver.py`, `worlds.py`, `workshop.py`, `gamedata.py` | The work itself; each also runs on its own as `python3 -m supply_crate.<module>`. |
| The page | `editor/` | `index.html`, `style.css` and one JavaScript module per area, joined by `editor/build.py` into one file. |
| Start and stop | `supply_crate/control.py` | Safe start and stop for one server folder (warning, save, wait for the save, forced stop); run by jobs and the scheduler. `scripts/start.sh` and `scripts/stop.sh` are its wrappers for the server folders' own `./start.sh` and `./stop.sh`. |

## How a request flows

Every request goes through the same steps. Here the page asks for a server's backups:

```mermaid
sequenceDiagram
    participant P as Page (api.js)
    participant B as HandlerBase (web/base.py)
    participant H as BackupHandlers (handlers/backups.py)
    participant L as backups.py
    P->>B: GET /api/servers/{server}/backups
    B->>B: password, then the route table (handlers/__init__.py)
    B->>B: unknown server? NotFoundError
    B->>H: list_backups(server id, server folder)
    H->>L: list_items(folder), current_world(folder)
    L-->>H: typed records (BackupItem, ...)
    H-->>P: 200 JSON
    Note over B,H: A handler refuses with an error from web/errors.py<br/>(BadRequestError, ConflictError, ...): the router answers it with its status.
```

1. `HandlerBase` checks the password (HTTP Basic) and, for PUT and POST, that the request doesn't come from another
   website (`web/security.py`).
2. `dispatch()` finds the route in the table that `web/handlers/__init__.py` joins from each area's `ROUTES`. A route
   below `/api/servers/{server}` gets the server's folder, or a 404 for an unknown server.
3. The handler reads the request (`request_json()`, `query_value()`), calls the module that does the work, and answers
   with `send_json()`. When it can't do what was asked it raises an `HttpError`; the router turns that into
   `{"error": ...}` with the error's status.
4. Every answer carries the security headers; the page also gets a Content-Security-Policy that lets only its own
   script and style run.

## Jobs: anything slow or risky

Starting, stopping, restarting, saving, backups, restores, world imports and removals can take minutes and must never run
twice at once for a server. A handler hands them to `Jobs.launch()`, which runs a command (a tool such as
`python3 -m supply_crate.control stop <folder> 5` or `python3 -m supply_crate.backups ...`) as a separate process with its output in a log file, and answers 202
straight away. Each server has one job at a time: a second one is refused with 409, so nothing can stop a server
while it saves. (The RCON console refuses `SaveWorld` for the same reason: every save is a job.) The page follows the job with
`GET /api/jobs/{server}` and shows its log. The same tools work from a terminal.

## The scheduler and the bot

The scheduler runs in a thread inside the manager. It doesn't import the web server: it sees the manager only
through `Host` (`web/host.py`), which lists the servers, their states and jobs and starts jobs on the App, and it
reaches Docker, Discord, Steam and the clock through the interfaces. Its settings and state are JSON files in the
manager's settings folder.

The Discord bot also runs in a thread, started and restarted by `discordbot.Runner` when its settings change. It
keeps one outgoing connection to Discord (nothing listens for Discord) and does everything through the manager's own
HTTP API on `127.0.0.1` for its server work, so the bot can't do anything the page can't. `Bot` joins two
parts that share the bot's account, status and stop flag: the `Gateway` (log in, heartbeats, reconnect and resume)
hands each interaction to `SlashCommands`, which answers it and follows the job it starts. A new command is one
`SlashCommands` method with `@slash_command(name, description, options...)`.

## The page

The settings editor is plain JavaScript in ES modules (`editor/js/`), with types in JSDoc comments that the
TypeScript compiler checks. `startup.js` imports every page module and calls each one's `init...()`; every page
registers itself with `registerPage()` (`pages.js`), which builds the menu. Requests go through `api.js`, HTML is
only set with `` setHtml(el, html`...`) `` (`html.js`, which escapes every value), and questions to the user go
through `dialog.js`. `editor/build.py` joins the modules (following their imports), the CSS and the settings list
(`catalog.txt`) into `ark-settings-editor.html`, which the manager serves. The page can also open INI files from
the PC without a manager.

## Errors and logs

- A handler refuses a request with an error from `supply_crate/web/errors.py`; the router answers with its status.
- The manager logs with Python's `logging` (one logger per module, to stderr, which is the journal when it runs as a
  service). An unexpected error in the scheduler, the bot or a scan is logged with its traceback and the manager
  carries on.
- Each job keeps its own log file, which the page shows; the command-line tools print to it.
- `manager-admin.log` in each server's folder records the admin actions on it: console commands, messages, kicks
  and bans, world imports, deleted undo points, and the scheduler's events.

## Tests

`tests/` uses Python's unittest. The manager runs for real in the tests, on a free port, with fakes for Docker (a
shell script on `PATH`), RCON, Discord and Steam (small local servers), and `ARK_PROC` pointing at a fake `/proc`.
Code that depends on the outside world takes it as an argument (the interfaces above), so most tests build a
`Scheduler`, `Bot` or `App` with fakes and no patching. Each test sets up its own state, so the tests pass in any
order (`python3 -m tests.shuffled` runs them shuffled). The page has unit tests (`tests/js/`) and a browser test
(`tests/browser/`) that opens every page against a fake manager. See [CONTRIBUTING.md](../CONTRIBUTING.md).
