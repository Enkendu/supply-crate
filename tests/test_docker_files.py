"""The optional container for the manager (docker/): the image has what the manager needs, the compose file keeps
it on this PC, and nothing about running it in a terminal changes. Also the GitHub workflow that checks it."""

import re
from pathlib import Path

from supply_crate import REPO_DIR

from .support import CheckCase

DOCKER = REPO_DIR / "docker"


class DockerFilesTest(CheckCase):
    """docker/Dockerfile, docker/compose.yaml and docker/manager.sh."""

    def test_image_has_what_the_manager_runs(self) -> None:
        """Every file the Dockerfile copies exists, and the repo path it sets is where it copies them."""
        text = (DOCKER / "Dockerfile").read_text()
        copied = [w for line in re.findall(r"^COPY (.+) \S+$", text, re.M) for w in line.split()]
        self.check("copies files", len(copied) >= 5, copied)
        for name in copied:
            self.check(f"{name} exists", (REPO_DIR / name).exists())
        for needed in ("supply_crate/", "scripts/", "templates/", "ark-manager.py", "ark-settings-editor.html"):
            self.check(f"{needed} copied", needed in copied, copied)
        workdir = re.search(r"^WORKDIR (\S+)", text, re.M)
        self.check(
            "ARK_MANAGER_DIR and PYTHONPATH are the copy",
            workdir is not None and f"ARK_MANAGER_DIR={workdir[1]}" in text and f"PYTHONPATH={workdir[1]}" in text,
            text,
        )
        self.check("bash and the docker command line installed", "bash docker-cli docker-compose" in text)
        ignored = (REPO_DIR / ".dockerignore").read_text().split()
        self.check("tests and node_modules left out", "tests" in ignored and "node_modules" in ignored, ignored)

    def test_compose_keeps_it_on_this_pc(self) -> None:
        """Host network (the page binds to 127.0.0.1 as in a terminal), no published ports, servers at their path."""
        text = (DOCKER / "compose.yaml").read_text()
        self.check("host network", "network_mode: host" in text)
        self.check("no published ports", "ports:" not in text)
        self.check("never --lan", "--lan" not in text)
        self.check("servers and Archive folder at the same path", '${ARK_HOME_DIR}"' in text, text)
        self.check("settings shared with a terminal manager", ":/config" in text)
        self.check("Docker socket", "/var/run/docker.sock:/var/run/docker.sock" in text)
        self.check("runs as the user, not root", 'user: "${PUID' in text and "group_add" in text)

    def test_script_refuses_a_second_manager(self) -> None:
        """manager.sh checks the port before starting, so a manager in a terminal and one in Docker never both run."""
        text = (DOCKER / "manager.sh").read_text()
        self.check("checks the port", "port_free" in text and "/dev/tcp/127.0.0.1/" in text)
        self.check("same default servers folder as settings.py", '"$parent/Servers"' in text)
        self.check("Archive found as worlds.ark_root does", '"$ARK_SERVERS_ROOT/Archive"' in text)
        self.check("terminal launcher unchanged", Path(REPO_DIR, "ark-manager.py").is_file())

    def test_plain_compose_reads_the_written_values(self) -> None:
        """manager.sh writes every value compose.yaml needs to docker/.env (never the password); git and the image
        leave that file out."""
        script = (DOCKER / "manager.sh").read_text()
        needed = set(re.findall(r"\$\{(\w+):\?", (DOCKER / "compose.yaml").read_text()))
        self.check("compose needs values", len(needed) >= 5, needed)
        for name in sorted(needed):
            self.check(f"{name} written", f'env_line {name} "${name}"' in script)
        self.check("password not written", "env_line ARK_MANAGER_PASSWORD" not in script)
        self.check("git ignores it", ".env" in (REPO_DIR / ".gitignore").read_text().split())
        self.check("the image leaves it out", "docker/.env" in (REPO_DIR / ".dockerignore").read_text().split())


class WorkflowTest(CheckCase):
    """The GitHub workflow: read-only, and every action pinned to a commit hash (a tag can be moved)."""

    def test_pinned_and_read_only(self) -> None:
        """Each `uses:` names a 40-character commit hash; the workflow may only read the repository."""
        for wf in sorted((REPO_DIR / ".github" / "workflows").glob("*.yml")):
            text = wf.read_text()
            uses = re.findall(r"uses:\s*(\S+)", text)
            self.check(f"{wf.name}: uses actions", bool(uses))
            for u in uses:
                self.check(
                    f"{wf.name}: {u} pinned to a commit", re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) is not None
                )
            self.check(f"{wf.name}: read-only", "permissions:\n  contents: read" in text)
