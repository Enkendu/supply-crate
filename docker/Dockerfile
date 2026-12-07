# Supply Crate's manager in a container: an optional way to run it. Running `python3 ark-manager.py` in a terminal
# works just the same. Build and run it with docker/manager.sh (see docs/docker.md).
FROM python:3.13-slim

# The manager drives the game servers with Bash and the Docker command line (docker and docker compose).
# Not pinned to exact versions: Debian's stable packages only get fixes, and `docker/manager.sh update` picks them up.
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install -y --no-install-recommends bash docker-cli docker-compose \
    && rm -rf /var/lib/apt/lists/*

# Only what running the manager needs; the tests, the editor's sources and the docs stay out (.dockerignore).
WORKDIR /opt/supply-crate
COPY ark-manager.py ark-settings-editor.html LICENSE ./
COPY supply_crate/ supply_crate/
COPY scripts/ scripts/
COPY templates/ templates/

# Each server folder's start.sh and stop.sh look for the repo next to the folder; here it is in the image.
ENV ARK_MANAGER_DIR=/opt/supply-crate \
    PYTHONPATH=/opt/supply-crate \
    ARK_MANAGER_CONFIG=/config \
    DOCKER_CONFIG=/tmp/docker-cli \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

ENTRYPOINT ["python3", "/opt/supply-crate/ark-manager.py"]
