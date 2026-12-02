# Roadmap

ARK Server Manager for Linux: a free, self-hosted web app for running **ARK: Survival Evolved** dedicated
servers on Linux with Docker ([hermsi/ark-server](https://hub.docker.com/r/hermsi/ark-server), arkmanager inside).
The goal is the feature set of the Windows "Ark Server Manager", as a web page you can open from any PC or phone.

This is a living document: ✅ = done, **bold** = being worked on next.

## Principles
- **100% free.** No paid tools, services, tiers or licensing strings. Only code and data we write ourselves or that
  is clearly under a permissive license compatible with this project. When in doubt, build our own.
- **Never lose a world.** Safety rules below come before features.
- **Your files stay yours.** The manager edits your INI files in place and never regenerates them.
- **Few dependencies.** Python 3 standard library, Bash, Docker.

## Folder layout
```
<ArkServers>/                    any folder you choose, e.g. ~/ArkServers or /srv/ark
    ark-server-manager/          this repo: code only
    Servers/                     one folder per server (never committed)
        <Server-Name>/
            compose.yaml         container, map, ports
            server.env           session name, passwords, mods, launch options
            config/              GameUserSettings.ini + Game.ini (copied into the server at every start)
            start.sh, stop.sh    wrappers that call the repo's scripts/
            data/                game files, saves, backups, logs
    Archive/                     optional: old installs you're not ready to delete
```
- The manager finds servers in `<ArkServers>/Servers/*`, or directly in `<ArkServers>/*` if there is no `Servers`
  folder (a server folder needs `compose.yaml` + `config/`). Override with `--root` or `ARK_SERVERS_ROOT`.
- Per-server `start.sh`/`stop.sh` find the repo at `../ark-server-manager` or `../../ark-server-manager`
  (override with `ARK_MANAGER_DIR`) and call `scripts/start.sh|stop.sh <server-folder>`.
- Never in Git: `server.env`, `config/` INIs (they contain passwords), `data/`, `config-backups/`, logs.
  `.gitignore` guards these.
- Settings editor source: `editor/template.html` + `editor/catalog.txt` → `python3 editor/build.py` →
  `ark-settings-editor.html` (commit both).

## Feature map
| Windows Ark Server Manager | This project | Status |
|---|---|---|
| Server profiles | One folder per server; the app discovers them | ✅ |
| Install / update | Container image + arkmanager (`UPDATE_ON_START`) | ✅ |
| Settings editor | Named settings in categories, launch options, per-stat grid, list editor, custom settings, raw text | ✅ |
| Start / stop / restart | Safe stop with in-game countdown (see safety rules) | ✅ |
| Manual world save | Save button, rate-limited | ✅ |
| Auto-save interval | `AutoSavePeriodMinutes` | ✅ |
| Launch options | `server.env` toggles; Launch line page: running / next-start command line, changes at restart, save-format check (editor and `start.sh` refuse to drop `-newsaveformat` from a world that needs it) | ✅ |
| Live server log | Server log panel | ✅ |
| RCON / players | Player list, kick/ban/unban, broadcast, RCON console, admin log | ✅ |
| Backups | Backups page: back up now, list (arkmanager backups, ARK's own copies, settings backups), download, restore with undo | ✅ |
| Scheduled restarts / updates | App scheduler → safe stop with warning → start | planned |
| Crash-loop detection | N restarts in M minutes, or a new `FailedAndRestored.bak` → stop + alert | planned |
| Mods | `GAME_MOD_IDS` | ✅ — Workshop name lookup planned |
| Crafting costs / stack sizes / loot | Visual editors | planned |
| Clusters | Shared cluster folder + `CLUSTER_ID` | planned |
| Discord | Webhook notifications, optional bot | planned |
| Multi-user | Per-user logins + per-server permissions | planned |

## Safety rules (non-negotiable)
1. **Never kill a server mid-save.** Stop = `SaveWorld` → wait until the save file has finished writing →
   switch off arkmanager's auto-restart → end the game process. Never `DoExit`: arkmanager treats it as a crash
   and restarts the server, and ARK's own exit save gets cut off after 20 s. `stop_grace_period: 5m`.
2. Edit `config/*.ini` (copied in at container start), never the live server INIs.
3. Line-preserving INI edits: comments, order, unknown keys and duplicate/list keys survive.
4. Back up INIs before every save; back up worlds before update or restore.
5. One scheduler only; one server action at a time; manual saves rate-limited.
6. No memory cap below ~12 GB per ASE server.
7. **Worlds saved with `-newsaveformat` (all Windows Ark Server Manager servers) only load with `-newsaveformat`.**
   When moving a server, compare the old log's `Commandline:` line with the new one; never drop launch flags.
   The manager reads the save version (first two bytes of `<Map>.ark`: 9 = classic, 11 = new format); the editor
   refuses to save and `start.sh` refuses to start when a new-format world would launch without the switch.

## Phases
1. ✅ Per-server folders, safe start/stop scripts, settings editor.
2. ✅ App shell: server list, start/stop/restart, status, manual save.
3. **Operations:** ✅ live log viewer. ✅ players + RCON console + broadcast. ✅ safe stop without a second save
   or auto-restart. ✅ backups page (back up now; list / download / restore = safe stop → prepare and check the
   backup → move current world aside as an undo point → put backup in place → start). ✅ launch-line view +
   `-newsaveformat` guard. **Next:** force stop for a crash-looping server that can't answer RCON; warn before
   restoring a backup whose save format doesn't match the launch line.
4. **Schedules:** daily restart/update with in-game countdown, optionally skipped while players are online;
   crash-loop detector.
5. **Sharing:** per-user logins + per-server permissions; Discord webhook + bot.
6. **Open-source release:** pick a license (MIT or GPL-3.0); LICENSE; README with screenshots; new-server wizard;
   confirm all bundled data is our own or permissively licensed; automated tests (fake docker + fake RCON harness)
   in the repo; publish (GitHub / Codeberg / GitLab / Bitbucket); optional Docker image for the manager.
7. **Polish:** mod names from the Workshop, presets / copy settings between servers, cluster wizard,
   diff view before save, run the manager itself in Docker.

## Backlog — settings editor
- **A. Coverage** ✅ Common settings by name; anything else via **Add a custom setting**.
- **B. Crafting cost override helper** (`ConfigOverrideItemCraftingCosts`)
  - B1 visual editor over existing lines; flag duplicate entries.
  - B2 item and resource dropdowns from our own data file; free text for mod items.
  - B3 "Load default recipe". B4 bulk tools.
  - Same pattern later for stack sizes, loot crates, engram overrides, dino spawns.

## Other tools we looked at
arkmanager CLI (powerful, no UI — we use it inside the container), LinuxGSM (CLI), Beacon (advanced editors are
paid), AMP (paid), ark-manager-web (unmaintained).
