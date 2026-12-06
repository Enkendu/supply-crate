# 4. The manager in Docker is an option

Status: accepted (recorded 2026-12-06)

## Context

The manager is started in a terminal (`python3 ark-manager.py`). Some people would rather have it in a container:
it then runs in the background, starts after a reboot, and needs no Python on the PC. Others want to keep running
it by hand. The manager drives Docker, Bash scripts and RCON on the same PC, and reads that PC's processes, ports
and memory.

## Decision

Running the manager in a container is an option next to the terminal, not a replacement. `docker/Dockerfile`
copies the manager's code into a small Python image with Bash and the Docker command line; `docker/compose.yaml`
runs it with the PC's network and process list, as the user (with the `docker` group), with the Docker socket,
the folder that holds the servers and `Archive/` at the same path as on the PC, the same settings folder as the
terminal, and the PC's time zone. `docker/manager.sh` fills in those values for the PC and runs docker compose.
Nothing in the manager's code knows whether it runs in a container.

## Consequences

- One code base and one settings folder: switching between the terminal and the container needs no change.
- The page stays on `127.0.0.1` and no port is published (decision 2 holds).
- The container can use Docker, which is as much as the user can do anyway; the image adds no dependency to the
  manager itself (decision 1 holds: Debian's packages, built from open source).
- After a `git pull` the image must be rebuilt (`docker/manager.sh update`).
- Two managers must not run at once (both would run the schedules and the Discord bot): `manager.sh` refuses to
  start while something answers on the manager's port.
