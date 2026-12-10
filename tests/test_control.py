"""Tests for control.py: reading a server folder, starting it and stopping it safely.

Docker, RCON and the clock are fakes handed in, so nothing here touches a real container or waits.
"""

import os
import shutil
import tempfile
from pathlib import Path

from supply_crate.control import EXIT_USAGE, FolderError, ServerFolder

from .support import CheckCase

COMPOSE = """services:
  ark:
    image: hermsi/ark-server:latest
    container_name: "ark-test"
    env_file: server.env
    environment:
      SERVER_MAP: "LostIsland"
      BACKUP_ON_STOP: "true"
"""

tmp: str


def setUpModule():
    global tmp
    tmp = tempfile.mkdtemp()


def tearDownModule():
    shutil.rmtree(tmp, ignore_errors=True)


def make_folder(name, compose=COMPOSE, env="SESSION_NAME=Test Island\nADMIN_PASSWORD=x\n"):
    d = Path(tmp, name)
    d.mkdir()
    if compose is not None:
        (d / "compose.yaml").write_text(compose)
    if env is not None:
        (d / "server.env").write_text(env)
    return d


def folder_error(folder):
    try:
        ServerFolder.read(folder)
    except FolderError as e:
        return e
    return None


class ServerFolderTest(CheckCase):
    def test_reads_what_start_and_stop_need(self):
        d = make_folder("full")
        f = ServerFolder.read(d)
        self.check("container name without quotes", f.container == "ark-test", f)
        self.check("session name from server.env", f.session == "Test Island", f)
        self.check("map from compose.yaml", f.map == "LostIsland", f)
        self.check("compose setting", f.compose_setting("BACKUP_ON_STOP") == "true", f)
        self.check("missing compose setting is None", f.compose_setting("NOT_THERE") is None)
        self.check("save folder", f.save_dir == d / "data/server/ShooterGame/Saved/SavedArks", f.save_dir)
        self.check("server.env", f.server_env == d / "server.env")

    def test_path_like_cd_and_pwd(self):
        d = make_folder("pwd")
        os.makedirs(Path(tmp, "other"), exist_ok=True)
        f = ServerFolder.read(f"{tmp}/other/../pwd/")
        self.check("'..' and the trailing slash are worked out", f.path == d, f.path)
        link = Path(tmp, "link")
        link.symlink_to(d)
        self.check("a symbolic link is kept", ServerFolder.read(link).path == link)
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            self.check("a relative folder becomes absolute", ServerFolder.read("pwd").path == d)
        finally:
            os.chdir(cwd)

    def test_session_name_falls_back_to_the_container(self):
        no_env = ServerFolder.read(make_folder("noenv", env=None))
        self.check("no server.env -> container name", no_env.session == "ark-test", no_env)
        empty = ServerFolder.read(make_folder("emptyname", env="SESSION_NAME=\n"))
        self.check("empty SESSION_NAME -> container name", empty.session == "ark-test", empty)
        first = ServerFolder.read(make_folder("twice", env="# SESSION_NAME=no\nSESSION_NAME=One  \nSESSION_NAME=Two\n"))
        self.check("the first SESSION_NAME line counts, as written", first.session == "One  ", first)

    def test_no_map(self):
        f = ServerFolder.read(make_folder("nomap", compose="services:\n  ark:\n    container_name: ark-nomap\n"))
        self.check("no SERVER_MAP -> empty map", f.map == "" and f.container == "ark-nomap", f)

    def test_refuses_what_is_not_a_server_folder(self):
        e = folder_error(os.path.join(tmp, "missing"))
        self.check(
            "no folder: exit 2 on the error output",
            e and e.exit_code == EXIT_USAGE and e.to_stderr and str(e).startswith("No server folder: "),
            e,
        )
        e = folder_error("")
        self.check("no folder given", e and str(e) == "No server folder: (none given)", e)
        d = make_folder("nocompose", compose=None)
        e = folder_error(d)
        self.check("no compose.yaml: exit 1", e and e.exit_code == 1 and str(e) == f"No compose.yaml in {d}", e)
        d = make_folder("noname", compose="services:\n  ark:\n    image: x\n")
        e = folder_error(d)
        self.check("no container_name", e and str(e) == f"compose.yaml in {d} has no container_name", e)
