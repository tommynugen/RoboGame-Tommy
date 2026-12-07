"""The Upkeep tab's jobs, run on a stand-in checkout."""

import json
import os
import shutil
import stat
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from robogame_sim import app_log, gamemaster, upkeep


def wait(runner):
    for _ in range(100):
        if not runner.running():
            return runner.status()
        time.sleep(0.05)
    raise AssertionError("the job did not end")


@pytest.fixture
def runner(tmp_path, monkeypatch):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "export_onshape_arena.py").write_text("print('exported')\n")
    (scripts / "sync_arena_perception.sh").write_text(
        "echo copied from \"${1:-default}\"\n")
    colcon = tmp_path / "colcon"
    colcon.write_text("#!/bin/sh\necho built \"$@\"\nexec sleep 30\n")
    colcon.chmod(colcon.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(upkeep, "KEYS", str(tmp_path / "keys.env"))
    monkeypatch.delenv("ONSHAPE_ACCESS_KEY", raising=False)
    jobs = upkeep.UpkeepRunner(root=str(tmp_path), colcon=str(colcon))
    jobs.log = str(tmp_path / "upkeep.log")
    yield jobs
    jobs.stop()


def test_finds_this_checkout():
    root = upkeep.find_root()
    assert root and (upkeep.os.path.isdir(upkeep.os.path.join(root, "src")))


def test_onshape_needs_keys(runner, tmp_path):
    code, body = runner.post("/api/upkeep", lambda: {"job": "onshape"})
    assert code == 400 and "keys" in body["error"]
    (tmp_path / "keys.env").write_text("ONSHAPE_ACCESS_KEY=a\n")
    assert runner.status()["keys"]
    runner.start("onshape")
    status = wait(runner)
    assert status["exit"] == 0 and "exported" in status["tail"]


def test_perception_path(runner, tmp_path):
    with pytest.raises(ValueError, match="arena_perception"):
        runner.start("perception", str(tmp_path / "nowhere"))
    checkout = tmp_path / "ROBOGAME-2.0"
    (checkout / "src" / "arena_perception").mkdir(parents=True)
    runner.start("perception", str(checkout))
    assert f"copied from {checkout}" in wait(runner)["tail"]
    runner.start("perception")
    assert "copied from default" in wait(runner)["tail"]


def test_one_at_a_time_and_stop(runner):
    status = runner.start("build")
    assert status["running"] and "--symlink-install" in status["command"]
    with pytest.raises(ValueError, match="still running"):
        runner.start("perception")
    status = runner.stop()
    assert not status["running"] and status["stopped"]
    code, body = runner.post("/api/upkeep", lambda: {"job": "nope"})
    assert code == 400


def test_no_checkout():
    jobs = upkeep.UpkeepRunner(root=None)
    jobs.root = None
    with pytest.raises(ValueError, match="checkout"):
        jobs.start("build")
    assert jobs.status()["cad"] is None


def test_app_routes(runner):
    book = app_log.LogBook()
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), gamemaster.handler(book=book, upkeep=runner))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urllib.request.urlopen(base + "/upkeep") as reply:
            assert b"Export from Onshape" in reply.read()
        request = urllib.request.Request(
            base + "/api/upkeep", data=b'{"job": "perception"}',
            method="POST")
        assert json.load(urllib.request.urlopen(request))["job"] == \
            "perception"
        wait(runner)
        with urllib.request.urlopen(base + "/api/app") as reply:
            app = json.load(reply)
        assert app["upkeep"]["job"] == "perception"
        assert app["upkeep"]["exit"] == 0
        texts = [line["text"] for line in book.since()["lines"]
                 if line["source"] == "upkeep"]
        assert any("copied from default" in text for text in texts)
    finally:
        server.shutdown()
        server.server_close()


# The Update button: upkeep's update job and gamemaster.Updater.

UPDATE_SCRIPT = os.path.join(upkeep.find_root(), "scripts",
                             "gamemaster_update.sh")


def tool(path, script):
    path.write_text("#!/bin/sh\n" + script)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


@pytest.fixture
def checkout(tmp_path):
    """A stand-in checkout whose git pull moves HEAD from one to two."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "export_onshape_arena.py").write_text("")
    shutil.copy(UPDATE_SCRIPT, tmp_path / "scripts")
    (tmp_path / ".git").mkdir()
    (tmp_path / "head").write_text("one\n")
    git = tool(tmp_path / "git", 'case "$1" in\n'
               'rev-parse) cat head ;;\n'
               'pull) echo pulled "$@"; [ ! -f next ] || cp next head ;;\n'
               'esac\n')
    colcon = tool(tmp_path / "colcon", 'echo built "$@"\n')
    jobs = upkeep.UpkeepRunner(root=str(tmp_path), colcon=colcon, git=git)
    jobs.log = str(tmp_path / "upkeep.log")
    yield tmp_path, jobs
    jobs.stop()


def finished(updater):
    for _ in range(100):
        if updater.state not in ("running",):
            return updater.status()
        time.sleep(0.05)
    raise AssertionError("the update did not end")


def test_update_job_pulls_then_builds(checkout):
    root, jobs = checkout
    assert jobs.head() == "one"
    status = jobs.start("update")
    assert "gamemaster_update.sh" in status["command"]
    tail = wait(jobs)["tail"]
    assert "pulled pull --ff-only" in tail
    assert tail.index("pulled pull --ff-only") < tail.index("built build")


def upkeep_args(jobs):
    return jobs.command_for("update")


def test_update_without_colcon_only_pulls(checkout):
    root, jobs = checkout
    jobs.colcon = str(root / "no-colcon")
    assert len(upkeep_args(jobs)) == 3
    assert "built" not in wait(jobs)["tail"]


def test_update_needs_a_git_checkout(checkout):
    root, jobs = checkout
    (root / ".git").rmdir()
    with pytest.raises(ValueError, match="installer"):
        jobs.start("update")
    restarts = []
    updater = gamemaster.Updater(jobs, app_log.LogBook(), restarts.append)
    code, body = updater.post("/api/update", lambda: {"tab": "lab"})
    assert code == 400 and "installer" in body["error"]
    assert updater.status()["state"] == "failed" and not restarts


def test_updater_restarts_only_on_a_new_version(checkout):
    root, jobs = checkout
    restarts = []
    updater = gamemaster.Updater(jobs, app_log.LogBook(), restarts.append)
    assert updater.post("/api/other", lambda: {}) is None
    # Nothing new: no restart.
    assert updater.post("/api/update", lambda: {"tab": "lab"})[0] == 200
    assert finished(updater)["state"] == "current" and not restarts
    # A new commit: starts again on the tab asked, or the editor.
    (root / "next").write_text("two\n")
    updater.post("/api/update", lambda: {"tab": "lab"})
    assert finished(updater)["state"] == "restarting"
    assert restarts == ["lab"]
    # No second update while it starts again.
    assert updater.post("/api/update", lambda: {})[0] == 400
    updater.state = "idle"
    (root / "next").write_text("three\n")
    updater.post("/api/update", lambda: {"tab": "nope"})
    finished(updater)
    assert restarts == ["lab", "editor"]


def test_updater_says_when_it_failed(checkout):
    root, jobs = checkout
    jobs.git = tool(root / "git", 'case "$1" in\n'
                    'rev-parse) cat head ;;\n'
                    'pull) echo "not possible to fast-forward"; exit 1 ;;\n'
                    'esac\n')
    restarts = []
    updater = gamemaster.Updater(jobs, app_log.LogBook(), restarts.append)
    updater.post("/api/update", lambda: {})
    status = finished(updater)
    assert status["state"] == "failed" and "Upkeep" in status["detail"]
    assert not restarts


def test_restart_command():
    restart = gamemaster.restart_command
    # ros2 run: the same script, on the tab shown, keeping the window.
    command = restart(["/x/robogame_gamemaster", "--tab", "editor",
                       "--port", "8770"], "lab", window_pid=42)
    assert command[1:] == ["/x/robogame_gamemaster", "--port", "8770",
                           "--tab", "lab", "--window-pid", "42"]
    # A browser tab reloads by itself: open none.
    command = restart(["/x/robogame_gamemaster", "--browser",
                       "--tab=teams", "--window-pid", "7"], "teams")
    assert command[2:] == ["--tab", "teams", "--no-browser"]
    # python3 -m robogame_sim.gamemaster
    command = restart(["/src/robogame_sim/gamemaster.py"], "setup")
    assert command[1:3] == ["-m", "robogame_sim.gamemaster"]


def test_update_route_and_boot(checkout):
    root, jobs = checkout
    restarts = []
    updater = gamemaster.Updater(jobs, app_log.LogBook(), restarts.append)
    server = ThreadingHTTPServer(("127.0.0.1", 0), gamemaster.handler(
        book=app_log.LogBook(), upkeep=jobs, update=updater))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        request = urllib.request.Request(
            base + "/api/update", data=b'{"tab": "match"}', method="POST")
        assert json.load(urllib.request.urlopen(request))["state"] == \
            "running"
        finished(updater)
        with urllib.request.urlopen(base + "/api/update") as reply:
            assert json.load(reply)["state"] == "current"
        with urllib.request.urlopen(base + "/api/app") as reply:
            assert json.load(reply)["boot"] == gamemaster.BOOT
        with open(gamemaster.SHELL) as f:
            assert 'id="update"' in f.read()
    finally:
        server.shutdown()
        server.server_close()


# A running app whose code changed on disk (the installer or Upkeep pulled
# under it): its pages are new, its routes old, so they get 404s.

def test_code_stamp_sees_a_changed_file(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("one\n")
    (tmp_path / "page.html").write_text("<p>")
    before = gamemaster.code_stamp(str(tmp_path))
    (tmp_path / "page.html").write_text("<p>new")  # pages are read live
    assert gamemaster.code_stamp(str(tmp_path)) == before
    (tmp_path / "a.py").write_text("one and two\n")
    assert gamemaster.code_stamp(str(tmp_path)) != before
    # /api/app says so.
    assert gamemaster.status(None, None, app_log.LogBook())["stale"] is False
    monkeypatch.setattr(gamemaster, "CODE", before)
    assert gamemaster.status(None, None, app_log.LogBook())["stale"] is True


def test_updater_restarts_when_the_code_on_disk_is_newer(checkout):
    # The pull finds nothing new, but the installer already pulled under
    # the running app: it starts again all the same.
    root, jobs = checkout
    restarts = []
    updater = gamemaster.Updater(jobs, app_log.LogBook(), restarts.append,
                                 changed=lambda: True)
    updater.post("/api/update", lambda: {"tab": "scoring"})
    assert finished(updater)["state"] == "restarting"
    assert restarts == ["scoring"]


def test_restart_route(checkout):
    root, jobs = checkout
    restarts = []
    updater = gamemaster.Updater(jobs, app_log.LogBook(), restarts.append)
    code, body = updater.post("/api/restart", lambda: {"tab": "scoring"})
    assert code == 200 and body["state"] == "restarting"
    for _ in range(40):
        if restarts:
            break
        time.sleep(0.05)
    assert restarts == ["scoring"]
    assert updater.post("/api/restart", lambda: {})[0] == 400


def old_app(stale):
    """A stand-in Gamemaster on a free port: its /api/app has stale, or
    none if stale is None (from before it said), and POST /api/quit stops
    it."""
    from http.server import BaseHTTPRequestHandler

    class Old(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            app = {"boot": 1.0} if stale is None else \
                {"boot": 1.0, "stale": stale}
            data = json.dumps(app).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            threading.Thread(target=self.server.shutdown).start()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Old)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


@pytest.mark.parametrize("stale", [None, True])
def test_an_older_app_on_the_port_is_replaced(stale):
    old, thread = old_app(stale)
    port = old.server_port

    def close_when_stopped():
        thread.join()
        old.server_close()
    threading.Thread(target=close_when_stopped, daemon=True).start()
    new = gamemaster.replace_stale(port, wait=5)
    assert new is not None and new.server_port == port
    new.server_close()


def test_an_app_still_stopping_is_waited_for():
    # The installer asked it to quit: the port is held, nothing answers,
    # and a moment later it is free.
    import socket
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen()
    port = held.getsockname()[1]
    threading.Timer(1.0, held.close).start()
    new = gamemaster.replace_stale(port, wait=5)
    assert new is not None and new.server_port == port
    new.server_close()


def test_a_current_app_on_the_port_is_kept():
    old, thread = old_app(False)
    try:
        assert gamemaster.replace_stale(old.server_port, wait=1) is None
        assert thread.is_alive()
    finally:
        old.shutdown()
        old.server_close()
    # Nothing that answers like the app: left alone too.
    assert gamemaster.running_app(1, timeout=0.5) is None


def test_kept_window_is_waited_for_by_pid():
    # After exec the window is still this process's child, known by pid.
    import subprocess
    import sys
    child = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(3)"])
    window = gamemaster.KeptWindow(child.pid)
    assert window.poll() is None
    assert window.wait() == 3 and window.poll() == 3
    child = subprocess.Popen([sys.executable, "-c",
                              "import time; time.sleep(30)"])
    window = gamemaster.KeptWindow(child.pid)
    window.terminate()
    assert window.wait() != 0
    window.terminate()  # gone already: no error


# The update job over local edits, with real git: an upstream repo, a clone
# one commit behind.

def git(folder, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=folder, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def clone(tmp_path):
    upstream, work = tmp_path / "upstream", tmp_path / "work"
    upstream.mkdir()
    git(upstream, "init", "-q", "-b", "main")
    (upstream / "scripts").mkdir()
    (upstream / "scripts" / "export_onshape_arena.py").write_text("")
    shutil.copy(UPDATE_SCRIPT, upstream / "scripts")
    (upstream / "notes.md").write_text("one\ntwo\nthree\n")
    (upstream / "other.md").write_text("a\n")
    git(upstream, "add", ".")
    git(upstream, "commit", "-qm", "first")
    git(tmp_path, "clone", "-q", str(upstream), str(work))
    jobs = upkeep.UpkeepRunner(root=str(work), colcon=str(tmp_path / "none"))
    jobs.log = str(tmp_path / "upkeep.log")
    yield upstream, work, jobs
    jobs.stop()


def test_update_keeps_local_edits(clone):
    upstream, work, jobs = clone
    (upstream / "other.md").write_text("a\nb\n")
    git(upstream, "commit", "-qam", "second")
    (work / "notes.md").write_text("one\ntwo\nthree\nmine\n")
    (work / "scratch.txt").write_text("untracked\n")
    jobs.start("update")
    status = wait(jobs)
    assert status["exit"] == 0, status["tail"]
    assert (work / "other.md").read_text() == "a\nb\n"
    assert (work / "notes.md").read_text().endswith("mine\n")
    assert (work / "scratch.txt").exists()
    assert git(work, "stash", "list") == ""


def test_update_clash_keeps_upstream_and_the_stash(clone):
    upstream, work, jobs = clone
    (upstream / "notes.md").write_text("one\nTWO\nthree\n")
    git(upstream, "commit", "-qam", "second")
    (work / "notes.md").write_text("one\n2\nthree\n")
    (work / "scratch.txt").write_text("untracked\n")
    jobs.start("update")
    status = wait(jobs)
    assert status["exit"] == 0, status["tail"]
    assert (work / "notes.md").read_text() == "one\nTWO\nthree\n"
    assert "notes.md" in status["tail"]
    assert "gamemaster-update" in status["tail"]
    assert "gamemaster-update" in git(work, "stash", "list")
    assert git(work, "diff", "--name-only", "--diff-filter=U") == ""


def test_update_pull_failure_is_clear_and_restores_edits(clone):
    upstream, work, jobs = clone
    (upstream / "other.md").write_text("upstream\n")
    git(upstream, "commit", "-qam", "second")
    (work / "other.md").write_text("local commit\n")
    git(work, "commit", "-qam", "local")  # diverged: no fast-forward
    (work / "notes.md").write_text("edited\n")
    jobs.start("update")
    status = wait(jobs)
    assert status["exit"] == 1 and "UPDATE FAILED" in status["tail"]
    assert (work / "notes.md").read_text() == "edited\n"
