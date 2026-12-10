# 5. Starting and stopping a server is Python

Status: accepted (recorded 2026-12-10)

## Context

Starting and stopping a server were Bash scripts (`scripts/start.sh`, `scripts/stop.sh` and the `common.sh` they
shared). The stop carries the most important safety rules in Supply Crate: never cut off a save, save and wait for
the save to be written, turn off arkmanager's auto-restart, end the game without a second save, and a forced stop
that never saves. The scripts could only be tested end to end through a fake `docker` and a fake `python3`, and
the manager ran them as Bash jobs, a restart as two of them chained in a shell.

## Decision

The work moves to `supply_crate/control.py`: `ServerFolder` reads the folder, `start()` starts it and `Stopper`
stops it, safely or forced. Docker, RCON and the clock come in through `interfaces.py` (`ContainerControl`, `Rcon`,
`Clock`), so the tests hand in fakes and check every safety rule without waiting. The manager's jobs and the
scheduler run `python3 -m supply_crate.control start|stop|restart <folder>` or call it directly.
`scripts/start.sh` and `scripts/stop.sh` stay as one-line wrappers, because every server folder's own `start.sh`
and `stop.sh` call them; the same options, messages and exit codes as before.

## Consequences

- One language for the safety rules, with unit tests, type checks and the same code standards as the rest.
- Server folders made before this keep working unchanged: `./start.sh` and `./stop.sh` still run.
- `start.sh` now needs `python3` (the old script skipped the launch line check without it; the rest of Supply Crate
  needs Python anyway).
- The manager no longer runs a server folder's own `start.sh` / `stop.sh` for Start, Stop, Restart and the crash
  guard: changes made by hand to those two files are not used by the manager any more (they still are when run
  from a terminal). Backups, world imports and removing a server still stop and start through them.
