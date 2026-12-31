"""The RoboGame Gamemaster: the arena editor and the robot console on one page.

    ros2 run robogame_sim robogame_gamemaster
    ros2 run robogame_sim robogame_gamemaster --port 8768 --tab console
    ros2 run robogame_sim robogame_gamemaster --browser

Opens in a window of its own (app_window.py), and closing that window
quits the app as the Quit button does. --browser opens a browser tab
instead, and --no-browser neither.

Serves http://localhost:8766 with these tabs, and the Setup tab:

- Arena editor (#editor, or #editor/NAME to open a saved layout): maps the
  modules as they are set up on the table. arena_editor.py and
  arena_editor.html.
- Robot console (#console): every robot in the arena, who drives it and
  where it goes. robot_console.py and robot_console.html.
- Vision (#vision): the arena camera live, the AprilTags it finds, where
  each robot is and the detector's settings. vision.py and vision.html.
- Chase (#chase): the chase tests run from the app, the 2D chase_sim and
  the Gazebo chase suite, with their scores. chase_runs.py and
  chase.html.
- Logs (#logs): the log lines of the editor, the robot console, the
  controller nodes, the sim and the app, each on its own tab and all
  together on All. app_log.py and app_log.html.
- Teams (#teams): a QR code that phones scan to sign a team up, its name
  and how many points each token colour is worth to it, and the teams so
  far. The sign-up page is open to the network on port 8767 and the teams
  go out on /game/teams. teams.py, teams.html and signup.html.
- Scoring (#scoring): game day on one screen. The arena set up on the
  camera picture with or without tags (corners clicked and dragged,
  zones, bases and areas as boxes dragged and turned, token colours
  sampled by a click), each team's live score from the camera's token
  count (token value x zone multiplier) or counts tapped by hand, + and -
  by hand, undo, presets, the final results at 0:00, a projector
  scoreboard, a self-test, the printable tag sheet and each match's CSV.
  scoring.py, scoring.html and the shared sliders in controls.js.
- Robot lab (#lab): drop in a robot's STL, set its drive, see its
  footprint on the arena, drive it in the 2D sim and run fast matches.
  robot_lab.py, robot_lab.html, robot_cad.py and match_sim.py.
- 2D sim (#match): a whole match in 2D, watched or played with the
  keyboard against CPU robots, with speeds and the match log. The same
  page and API as the `sim` command. sim_server.py and sim.html.
- Gazebo (#gazebo): the running Gazebo world drawn live in the app, with
  Play, Pause, Step and Reset, and Start and Stop for a sim with no
  Gazebo window. Says how to get Gazebo when it is not installed.
  sim_view.py and gazebo.html.
- Upkeep (#upkeep): the repo's jobs, the Onshape export, the
  arena_perception copy and the colcon build, with their output.
  upkeep.py and upkeep.html.

Update, by Quit, gets the newest version (git pull and the colcon build,
as the Upkeep tab's update job) and starts the app again on the tab
shown, in the same window. With nothing new it says so and goes on.
When the code on disk changed under the running app (the installer or a
pull), a yellow bar says so with Restart now, as the old app would answer
the new pages "not found" (code_changed, replace_stale).

Right of the tabs a status bar shows, every 2 s from GET /api/app,
whether ROS is on, the sim's state, the BLE bridge's, how many robots
the console sees and the arena in use; each opens the tab that deals with it. The Logs tab
counts the errors not yet looked at, and a new one pops up in a corner
while another tab shows. Alt+1 to Alt+9 switch tabs, and a bare URL
opens the tab shown last.

Both tabs are live at once, so a layout saved in the editor is the one the
console draws and plans over at once (when no sim publishes its own), and
the console's Edit link opens the arena in use in the editor. Only this
computer can reach the page.

The editor's Launch buttons start the Gazebo sim on the layout open in it
and Stop stops it (sim_runner.py), with every sim.launch.py option from
its Launch options panel, and its Gazebo camera panel moves the Gazebo
window's view (sim_camera.py). Quitting the app stops the sim too.

Without ROS (no rclpy), as on a laptop only mapping the table, the editor
still works and the console tab says ROS is not sourced.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

from robogame_sim import (app_log, app_window, arena_editor, perception,
                          scoring as scoring_tab, teams as teams_tab,
                          vision as vision_tab)
from robogame_sim.chase_runs import ChaseRunner
from robogame_sim.ble_bridge import BridgeRunner
from robogame_sim import robot_calibrate
from robogame_sim.robot_connect import RobotConnector
from robogame_sim.robot_lab import RobotLab
from robogame_sim.sim_server import MatchTab, PAGE as MATCH_PAGE
from robogame_sim.sim_runner import SimRunner
from robogame_sim.sim_view import GazeboView
from robogame_sim.upkeep import UpkeepRunner

HERE = os.path.dirname(os.path.realpath(__file__))
SHELL = os.path.join(HERE, "gamemaster.html")
# Draws the modules, for both tabs.
DRAW = os.path.join(HERE, "arena_draw.js")
DIALOGS = os.path.join(HERE, "dialogs.js")
CONTROLS = os.path.join(HERE, "controls.js")
# three.js 0.160.0 (MIT) for the 3D pages, kept here so they need no
# internet: each file by the path the pages' import maps ask for.
THREE = os.path.join(HERE, "three")
THREE_FILES = {
    "/three/" + os.path.relpath(os.path.join(folder, name), THREE).replace(
        os.sep, "/"): os.path.join(folder, name)
    for folder, _, names in os.walk(THREE) for name in names
    if name.endswith(".js")}
LOGS_PAGE = os.path.join(HERE, "app_log.html")
VISION_PAGE = os.path.join(HERE, vision_tab.PAGE_NAME)
UPKEEP_PAGE = os.path.join(HERE, "upkeep.html")
CHASE_PAGE = os.path.join(HERE, "chase.html")
SETUP_PAGE = os.path.join(HERE, "setup.html")
GAZEBO_PAGE = os.path.join(HERE, "gazebo.html")
HOWTO_PAGE = os.path.join(HERE, "howto.html")
ROBOTS_PAGE = os.path.join(HERE, "robot_lab.html")
TABS = ("setup", "scoring", "editor", "console", "vision", "chase", "logs",
        "upkeep", "teams", "gazebo", "howto", "lab", "match")
# Changes the editor or Vision hover makes as it is used, not worth a log line each.
QUIET = ("/api/check", "/api/vision/outline/preview")
PORT = 8766
# When this app started: the page reloads when it changes, after an update.
BOOT = time.time()


def code_stamp(folder=HERE):
    """The app's Python files as they are on disk: name, size and change
    time of each. The pages are read from disk on each request but the
    Python only at start, so once a git pull (the installer, Upkeep or
    Update) changes the code under a running app, its pages ask for
    routes it does not have and get 404s. This tells when that is."""
    stamp = []
    for name in sorted(os.listdir(folder)):
        if name.endswith(".py"):
            info = os.stat(os.path.join(folder, name))
            stamp.append((name, info.st_size, info.st_mtime_ns))
    return tuple(stamp)


CODE = code_stamp()


def code_changed():
    """Whether this app's code on disk is not the code it is running."""
    try:
        return code_stamp() != CODE
    except OSError:
        return True

HTML = "text/html; charset=utf-8"
NO_ROS = b"""<!doctype html><meta charset="utf-8">
<body style="font: 15px system-ui, sans-serif; padding: 24px">
<h1>Robot console</h1>
<p>ROS is not sourced, so the console cannot see any robots. Source ROS,
<code>source /opt/ros/lyrical/setup.bash</code> and the workspace, and start
the app again. The arena editor works without it.</p>"""


def handler(console=None, sim=None, book=None, bridge=None, vision=None,
            upkeep=None, chase=None, tags=None, nodes=None, quit=None,
            teams=None, gazebo=None, robots=None, match=None,
            update=None, scoring=None, connector=None):
    """A request handler for the app. console is the RobotConsole node, or
    None to serve the editor alone. sim is the SimRunner behind the
    editor's Launch buttons, or None for none. book is the LogBook the
    Logs tab shows, which gets a line for each change asked. bridge
    is the BridgeRunner behind the console's Bridge buttons, or None.
    vision is the Vision tab's camera and tags. upkeep is the
    UpkeepRunner behind the Upkeep tab, or None. chase is the ChaseRunner
    behind the Chase tab, or None. tags is the robot tag map
    (perception.TagRobots) and nodes arena_perception's nodes
    (perception.Perception). quit, called with no arguments, stops the
    app, for the Quit button: POST /api/quit. teams is the Teams tab's
    teams_tab.Teams. gazebo is the Gazebo tab's GazeboView, made on sim
    when None. match is the 2D sim tab's sim_server.MatchTab. update
    is the Update button's Updater, or None. scoring is the Scoring
    tab's scoring.Scoring, made on vision and teams when None."""
    book = book or app_log.LogBook()
    vision = vision or vision_tab.Vision(book)
    tags = tags or perception.TagRobots(
        side=lambda: vision.settings["arena_cm"], book=book)
    nodes = nodes or perception.Perception(book=book)
    teams = teams or teams_tab.Teams(book=book)
    gazebo = gazebo or GazeboView(sim)
    robots = robots or RobotLab(book)
    match = match or MatchTab()
    scoring = scoring or scoring_tab.Scoring(vision, teams, book)
    if connector is None and bridge is not None:
        connector = RobotConnector(
            bridge=bridge, console=console, vision=vision,
            tags=tags, book=book)
        connector.register_calibrator(
            robot_calibrate.make_live_calibrator(
                connector, console=console, vision=vision, tags=tags))
    if connector is not None and vision.drive is None:
        vision.drive = connector.drive
    if console is not None:
        from robogame_sim import robot_console
        console_page = robot_console.PAGE

    class Handler(BaseHTTPRequestHandler):
        server_version = "robogame_gamemaster"

        def log_message(self, format, *args):
            pass

        def reply(self, status, body, kind="application/json"):
            data = body if isinstance(body, bytes) else \
                json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            self.status, self.body = status, body

        def file(self, path, kind):
            with open(path, "rb") as file:
                self.reply(200, file.read(), kind)

        def read_body(self):
            length = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(length) or b"{}")

        def answer(self, *routes):
            """Replies with the first route that takes the path. routes
            are (source, route): source names the Logs tab the
            request's log line goes to."""
            for source, route in routes:
                result = route()
                if result is not None:
                    self.reply(*result)
                    return source
            self.reply(404, {"error": "not found"})
            return "app"

        def note(self, source, path):
            """A log line for a change asked of the app."""
            if path in QUIET and self.status < 400:
                return
            error = isinstance(self.body, dict) and self.body.get("error")
            book.add(source, f"{self.command} {path}: {self.status}"
                     + (f" {error}" if error else ""),
                     "error" if self.status >= 400 else "info")

        def console_route(self, name, *args):
            if console is None:
                return None
            from robogame_sim import robot_console
            return getattr(robot_console, name)(console, *args)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                return self.file(SHELL, HTML)
            if path == "/editor":
                return self.file(arena_editor.PAGE, HTML)
            if path == "/console":
                if console is None:
                    return self.reply(200, NO_ROS, HTML)
                return self.file(console_page, HTML)
            if path == "/arena_draw.js":
                return self.file(DRAW, "text/javascript; charset=utf-8")
            if path == "/dialogs.js":
                return self.file(DIALOGS, "text/javascript; charset=utf-8")
            if path == "/controls.js":
                return self.file(CONTROLS, "text/javascript; charset=utf-8")
            if path == "/arena_view3d.js":
                return self.file(arena_editor.VIEW3D,
                                 "text/javascript; charset=utf-8")
            if path in THREE_FILES:
                return self.file(THREE_FILES[path],
                                 "text/javascript; charset=utf-8")
            if path == "/logs":
                return self.file(LOGS_PAGE, HTML)
            if path == "/vision":
                return self.file(VISION_PAGE, HTML)
            if path == "/upkeep":
                return self.file(UPKEEP_PAGE, HTML)
            if path == "/chase":
                return self.file(CHASE_PAGE, HTML)
            if path == "/setup":
                return self.file(SETUP_PAGE, HTML)
            if path == "/teams":
                return self.file(teams_tab.TAB_PAGE, HTML)
            if path == "/scoring":
                return self.file(scoring_tab.PAGE, HTML)
            if path == "/gazebo":
                return self.file(GAZEBO_PAGE, HTML)
            if path == "/howto":
                return self.file(HOWTO_PAGE, HTML)
            if path == "/lab":
                return self.file(ROBOTS_PAGE, HTML)
            if path == "/match":
                return self.file(MATCH_PAGE, HTML)
            if path == "/vision/stream.mjpg":
                return self.stream("clean=1" in self.path.partition("?")[2])
            if path == "/api/app":
                return self.reply(200, status(console, sim, book, bridge,
                                              upkeep, chase, vision, teams))
            if path == "/api/setup":
                return self.reply(200, self.setup_state())
            if path == "/api/update" and update is not None:
                return self.reply(200, update.status())
            source = self.answer(
                ("app", lambda: book.get(self.path)),
                ("sim", lambda: sim and sim.get(path)),
                ("sim", lambda: gazebo.get(self.path)),
                ("bridge", lambda: bridge and bridge.get(path)),
                ("bridge", lambda: connector and connector.get(path)),
                ("upkeep", lambda: upkeep and upkeep.get(path)),
                ("vision", lambda: vision.get(path)),
                ("vision", lambda: tags.get(path)),
                ("console", lambda: nodes.get(path)),
                ("chase", lambda: chase and chase.get(path)),
                ("teams", lambda: teams.get(path)),
                ("scoring", lambda: scoring.get(
                    path, self.path.partition("?")[2])),
                ("sim", lambda: robots.get(self.path)),
                ("sim", lambda: match.get(path)),
                ("console", lambda: self.console_route("get", path)),
                ("editor", lambda: arena_editor.get(path)))
            if self.status >= 400:
                self.note(source, path)

        def setup_state(self):
            """All the Setup tab checks, in one reply: None for a part
            this app does not have, such as the console without ROS."""
            console_get = (lambda p: (self.console_route("get", p)
                                      or (0, None))[1])
            state = console_get("/api/state") if console else None
            return {
                "upkeep": upkeep.status() if upkeep else None,
                "bridge": bridge.status() if bridge else None,
                "pairing": console_get("/api/pairing") if console else None,
                "vision": vision.state(),
                "tags": tags.state(),
                "perception": nodes.status(),
                "robots": (state or {}).get("robots", [])
                if console else None}

        def stream(self, clean=False):
            """The Vision tab's picture, live, as MJPEG; clean, with no
            marks drawn on it."""
            if not vision.running.is_set():
                return self.reply(503, {"error": "the camera is not on"})
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; "
                             f"boundary={vision_tab.BOUNDARY}")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                vision.stream(self.wfile.write, clean)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def read_raw(self, limit):
            length = int(self.headers.get("Content-Length", 0))
            if length > limit:
                raise ValueError(f"that is over {limit // 2 ** 20} MB")
            return self.rfile.read(length)

        def do_PUT(self):
            self.note(self.answer(
                ("editor", lambda: arena_editor.put(
                    self.path, self.read_body, self.read_raw))),
                unquote(self.path.split("?")[0]))

        def do_POST(self):
            path = unquote(self.path)
            if path == "/api/quit" and quit is not None:
                # Answer first: the page then says the app has stopped.
                self.reply(200, {"stopping": True})
                say(book, "Quit from the page: stopping the app.")
                quit()
                return
            self.note(self.answer(
                ("sim", lambda: sim and sim.post(path, self.read_body)),
                ("sim", lambda: gazebo.post(path, self.read_body)),
                ("bridge", lambda: bridge and bridge.post(
                    path, self.read_body)),
                ("bridge", lambda: connector and connector.post(
                    path, self.read_body)),
                ("upkeep", lambda: upkeep and upkeep.post(
                    path, self.read_body)),
                ("vision", lambda: vision.post(path, self.read_body)),
                ("vision", lambda: tags.post(path, self.read_body)),
                ("console", lambda: nodes.post(path, self.read_body)),
                ("chase", lambda: chase and chase.post(path, self.read_body)),
                ("teams", lambda: teams.post(path, self.read_body)),
                ("scoring", lambda: scoring.post(path, self.read_body)),
                ("sim", lambda: robots.post(path, self.read_body)),
                ("sim", lambda: match.post(path, self.read_body)),
                ("upkeep", lambda: update and update.post(
                    path, self.read_body)),
                ("console", lambda: self.console_route(
                    "post", path, self.read_body)),
                ("editor", lambda: arena_editor.post(path, self.read_body))),
                path)
            if path == "/api/sim" and self.status == 200 and sim:
                # A new run: its log file starts again.
                book.follow("sim", sim.log, 0)
            if (path in ("/api/upkeep", "/api/update")
                    and self.status == 200 and upkeep):
                book.follow("upkeep", upkeep.log, 0)
            if (chase and self.status == 200
                    and path in ("/api/chase/2d", "/api/chase/gazebo")):
                job = chase.flat if path.endswith("2d") else chase.gazebo
                book.follow("chase", job.log, 0)

    return Handler


def status(console, sim, book, bridge=None, upkeep=None, chase=None,
           vision=None, teams=None):
    """What the shell's status bar shows: whether ROS is on, the sim's
    state, the robots and arena the console sees, the upkeep job's, the
    arena camera's, the match timer's and the newest error line. stale
    says the code on disk changed since the app started (code_changed),
    so the page asks to start it again."""
    reply = {"boot": BOOT, "stale": code_changed(),
             "console": console is not None, "sim": None, "robots": None,
             "arena": None, "bridge": None, "upkeep": None, "camera": None,
             "timer": teams.timer_state() if teams is not None else None,
             "logs": book.summary()}
    if vision is not None:
        state = vision.state()
        reply["camera"] = {key: state[key] for key in
                           ("running", "arena_found", "error", "tags_from")}
    if upkeep is not None and upkeep.job:
        reply["upkeep"] = {"job": upkeep.job, "running": upkeep.running(),
                           "stopped": upkeep.stopped,
                           "exit": upkeep.process.poll()}
    if chase is not None:
        reply["chase"] = chase.brief()
    if bridge is not None:
        state = bridge.status()
        reply["bridge"] = {"state": state["state"],
                           "robots": len(state["robots"]),
                           "error": state["error"],
                           "exit": state["exit"]}
    if sim is not None:
        state = sim.status()
        reply["sim"] = {key: state.get(key)
                        for key in ("running", "ready", "layout", "exit",
                                    "stopped")}
    if console is not None:
        snapshot = console.state() or {}
        reply["robots"] = len(snapshot.get("robots", []))
        reply["arena"] = (snapshot.get("arena") or {}).get("name")
    return reply


def say(book, text, level="info"):
    """Prints text and puts it on the Logs tab's app log."""
    print(text, flush=True)
    book.add("app", text, level)


def start_console(args, book):
    """The robot console's node, or None without ROS."""
    try:
        import rclpy
        from robogame_sim.robot_console import RobotConsole
    except ImportError as error:
        say(book, f"No ROS ({error}): the robot console tab is off.",
            "warn")
        return None

    rclpy.init(args=args)
    node = RobotConsole()
    try:
        app_log.watch_rosout(node, book)
    except ImportError as error:
        say(book, f"No ROS log ({error}).", "warn")
    return node


class Updater:
    """The Update button: runs upkeep's update job, then, if the checkout
    moved to a new commit, calls restart(tab) to start the app again on
    that tab. It also starts again when the pull found nothing new but
    the code on disk is newer than the app's (changed(), code_changed by
    default), as after the installer pulled under a running app. state
    is idle, running, restarting, current (nothing new), or failed with
    detail saying why.

    POST /api/restart starts the app again on the tab given, with no
    pull: the page's button when it finds the app stale."""

    def __init__(self, upkeep, book, restart, changed=code_changed):
        self.upkeep, self.book, self.restart = upkeep, book, restart
        self.changed = changed
        self.state, self.detail = "idle", ""

    def status(self):
        return {"state": self.state, "detail": self.detail}

    def post(self, path, read_body):
        if path not in ("/api/update", "/api/restart"):
            return None
        body = read_body()
        tab = body.get("tab") if isinstance(body, dict) else None
        tab = tab if tab in TABS else "editor"
        if self.state in ("running", "restarting"):
            return 400, {"error": "an update is already running"}
        if path == "/api/restart":
            self.state, self.detail = "restarting", ""
            say(self.book, "Starting the app again on its newer code.")
            # After the reply goes out, so the page hears it.
            threading.Timer(0.3, self.restart, [tab]).start()
            return 200, self.status()
        before = self.upkeep.head() if self.upkeep.root else None
        try:
            self.upkeep.start("update")
        except ValueError as error:
            self.state, self.detail = "failed", str(error)
            return 400, {"error": str(error)}
        self.state, self.detail = "running", ""
        say(self.book, "Updating: git pull and build.")
        threading.Thread(target=self.finish, args=(before, tab),
                         daemon=True).start()
        return 200, self.status()

    def finish(self, before, tab):
        code = self.upkeep.process.wait()
        if self.upkeep.stopped:
            self.state, self.detail = "failed", "the update was stopped"
        elif code != 0:
            self.state = "failed"
            self.detail = f"the update failed (code {code}): see Upkeep"
            say(self.book, f"Update failed (code {code}): see the Upkeep "
                "tab.", "error")
        elif (before is not None and self.upkeep.head() == before
              and not self.changed()):
            self.state, self.detail = "current", "already the newest version"
            say(self.book, "Update: already the newest version.")
        else:
            self.state, self.detail = "restarting", ""
            say(self.book, "Updated: starting the app again.")
            self.restart(tab)


def restart_command(argv, tab, window_pid=None):
    """The command that starts this app again on tab, from the arguments
    it was started with (sys.argv). window_pid is the open window's
    process, which the new app takes over rather than open another."""
    args, skip = [], False
    for arg in argv[1:]:
        if skip:
            skip = False
        elif arg in ("--tab", "--window-pid"):
            skip = True
        elif arg.startswith(("--tab=", "--window-pid=")) or arg in (
                "--browser", "--no-browser"):
            pass
        else:
            args.append(arg)
    args += ["--tab", tab]
    # A browser tab reloads by itself, so open none; a window is kept.
    args += (["--window-pid", str(window_pid)] if window_pid
             else ["--no-browser"])
    if os.path.basename(argv[0]) == "gamemaster.py":  # python3 -m
        return [sys.executable, "-m", "robogame_sim.gamemaster", *args]
    return [sys.executable, argv[0], *args]


class KeptWindow:
    """The window the app had before it started again: still this
    process's child, as exec keeps the process, so it is waited for as
    one. Has what main uses of a Popen."""

    def __init__(self, pid):
        self.pid, self.returncode = pid, None

    def wait(self):
        try:
            _, status = os.waitpid(self.pid, 0)
            self.returncode = os.waitstatus_to_exitcode(status)
        except ChildProcessError:
            self.returncode = 0
        return self.returncode

    def poll(self):
        return self.returncode

    def terminate(self):
        try:
            os.kill(self.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def window_command(url):
    return [sys.executable, app_window.__file__, url]


def open_window(url, book, quitting, kept=None):
    """Open the app's own window on url and set quitting (an Event) when
    the user closes it. If there is no way to show a window, open a
    browser tab instead. kept is the pid of a window to take over, after
    an update. Returns the window's process, or None."""
    if kept:
        window = KeptWindow(kept)
    elif not app_window.available():
        say(book, "No pywebview or Chromium for the app's own window "
            "(sudo apt install python3-webview): opening the browser.")
        webbrowser.open(url)
        return None
    else:
        window = subprocess.Popen(window_command(url))

    def watch():
        if window.wait() == 2:  # it found no way to show one after all
            webbrowser.open(url)
        elif window.returncode == 0 and not quitting.is_set():
            say(book, "The Gamemaster window was closed: stopping the app.")
            quitting.set()
    threading.Thread(target=watch, daemon=True).start()
    return window


def running_app(port, timeout=2):
    """What a Gamemaster already on port says to GET /api/app, or None
    when nothing there answers like one."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/app",
                                    timeout=timeout) as reply:
            app = json.load(reply)
    except (OSError, ValueError):
        return None
    return app if isinstance(app, dict) and "boot" in app else None


def replace_stale(port, wait=15):
    """When the Gamemaster already on port runs older code than this one
    (its /api/app says stale, or is from before it said so), asks it to
    quit and takes the port: a server, or None to leave the running app
    be. Its pages would otherwise be the new ones on disk, calling routes
    its old code does not have (the 404s after an install or update)."""
    app = running_app(port)
    if app is None:
        # Held but not answering: maybe an app still stopping (asked to
        # quit by the installer), so give it a few seconds.
        return take_port(port, min(wait, 5))
    if app.get("stale") is False:
        return None
    print("An older RoboGame Gamemaster is running on port "
          f"{port}: stopping it and starting this one.", flush=True)
    try:
        urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{port}/api/quit", data=b"{}",
            method="POST"), timeout=5).close()
    except OSError:
        pass
    server = take_port(port, wait)
    if server is None:
        print("It did not stop: run  pkill -f robogame_gamemaster  and "
              "start the app again.", flush=True)
    return server


def take_port(port, wait):
    """A server on port once it is free, trying for wait seconds, or
    None."""
    end = time.monotonic() + wait
    while True:
        try:
            return ThreadingHTTPServer(("127.0.0.1", port), None)
        except OSError:
            if time.monotonic() >= end:
                return None
            time.sleep(0.25)


def main(args=None):
    parser = argparse.ArgumentParser(description="RoboGame Gamemaster")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true",
                        help="open no window or browser tab")
    parser.add_argument("--browser", action="store_true",
                        help="open a browser tab, not the app's own window")
    parser.add_argument("--tab", choices=TABS, default="editor",
                        help="the tab it opens on")
    parser.add_argument("--signup-port", type=int, default=teams_tab.PORT,
                        help="port of the phones' team sign-up page")
    # After an update: the window to keep, not a new one.
    parser.add_argument("--window-pid", type=int, help=argparse.SUPPRESS)
    # ros2 run passes --ros-args on, which rclpy takes.
    options, _ = parser.parse_known_args(args)
    url = f"http://localhost:{options.port}/#{options.tab}"

    try:
        server = ThreadingHTTPServer(("127.0.0.1", options.port), None)
    except OSError:
        server = replace_stale(options.port)
    if server is None:
        # Already running: show it and stop.
        print(f"The RoboGame Gamemaster is already on {url}.", flush=True)
        if options.no_browser:
            return
        if options.browser or not app_window.available():
            webbrowser.open(url)
        else:
            # A window of its own, left open after this ends.
            subprocess.Popen(window_command(url), start_new_session=True)
        return

    book = app_log.LogBook()
    console = start_console(args, book)
    sim = SimRunner()
    book.follow("sim", sim.log)
    bridge = BridgeRunner(book=book)
    vision = vision_tab.Vision(book)
    tags = perception.TagRobots(
        side=lambda: vision.settings["arena_cm"], book=book)
    nodes = perception.Perception(book=book)
    connector = RobotConnector(
        bridge=bridge, console=console, vision=vision, tags=tags, book=book)
    connector.register_calibrator(
        robot_calibrate.make_live_calibrator(
            connector, console=console, vision=vision, tags=tags))
    if console is not None:
        console.bridge = bridge
        console.connector = connector
        vision.attach(console)
        tags.attach(console)
        nodes.attach(console)
        console.tag_robots = tags
    upkeep = UpkeepRunner()
    chase = ChaseRunner()
    teams = teams_tab.Teams(book=book, path=teams_tab.teams_file(),
                            port=options.signup_port)
    if console is not None:
        teams.attach(console)
    vision.on_counts = teams.camera_counts
    scoring = scoring_tab.Scoring(vision, teams, book,
                                  path=scoring_tab.config_file(),
                                  folder=scoring_tab.log_folder())
    scoring.run()
    teams.serve()
    # The page's Quit button sets this; the finally below then stops it all.
    quitting = threading.Event()
    # The Update button sets the tab to start again on, then quits.
    restart = {}

    def restart_on(tab):
        restart["tab"] = tab
        quitting.set()
    update = Updater(upkeep, book, restart_on)
    server.RequestHandlerClass = handler(console, sim, book, bridge, vision,
                                         upkeep, chase, tags, nodes,
                                         quitting.set, teams, update=update,
                                         scoring=scoring, connector=connector)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    say(book, f"RoboGame Gamemaster on {url}, saving layouts to "
        f"{arena_editor.arena_layout.layout_dirs()[0]}. Ctrl-C to stop.")

    window = None
    if options.browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    elif options.window_pid:
        window = open_window(url, book, quitting, kept=options.window_pid)
    elif not options.no_browser:
        window = open_window(url, book, quitting)

    try:
        if console is None:
            quitting.wait()
        else:
            import rclpy
            from rclpy.executors import ExternalShutdownException
            try:
                while rclpy.ok() and not quitting.is_set():
                    rclpy.spin_once(console, timeout_sec=0.25)
            except ExternalShutdownException:
                pass
    except KeyboardInterrupt:
        pass
    finally:
        keep = "tab" in restart and window is not None \
            and window.poll() is None
        if window is not None and window.poll() is None and not keep:
            window.terminate()  # Quit from the page or Ctrl-C
        server.shutdown()
        server.server_close()
        sim.stop()
        chase.stop()
        connector.stop()
        bridge.stop()
        upkeep.stop()
        scoring.stop()
        vision.stop()
        nodes.stop()
        teams.stop()
        if console is not None:
            import rclpy
            if rclpy.ok():
                # The firmware's 750 ms timeout stops them otherwise.
                console.stop_all()
            console.destroy_node()
            rclpy.try_shutdown()
    if "tab" in restart:
        command = restart_command(sys.argv, restart["tab"],
                                  window.pid if keep else None)
        print("Starting again: " + " ".join(command), flush=True)
        os.execv(command[0], command)


if __name__ == "__main__":
    main()
