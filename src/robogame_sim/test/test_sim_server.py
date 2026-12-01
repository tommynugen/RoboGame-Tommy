"""The browser sim: the step API, the human input path, the server and a
headless run of the page's script (node, with a stub for the page)."""

import json
import math
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request

import pytest

from robogame_sim import match_sim, sim_server
from robogame_sim.match_sim import Arena, Match, run_match
from robogame_sim.sim_server import Session


def idle_pair():
    return [match_sim.Idle(), match_sim.Idle()]


# The step API

def test_match_stepping_matches_run_match():
    arena = Arena("default")
    flat = run_match(arena, [match_sim.Greedy(), match_sim.RandomDriver()],
                     seed=3, seconds=20)
    match = Match(arena, [match_sim.Greedy(), match_sim.RandomDriver()],
                  seed=3, seconds=20)
    steps = 0
    while match.step():
        steps += 1
    assert steps == match.steps == flat["steps"]
    assert match.result() == flat
    assert match.step() is False  # over stays over


def test_scores_freeze_at_the_end():
    session = Session(policies=("greedy", "greedy"), seconds=10)
    session.advance(10 ** 6)
    first = session.state()
    assert first["done"] and first["time"] == 10
    session.advance(50)
    assert session.state()["scores"] == first["scores"]
    assert session.state()["time"] == 10


@pytest.mark.parametrize("ruleset", ["V1", "V2"])
def test_state_scores_are_teams_score(ruleset):
    session = Session(policies=("greedy", "greedy"), ruleset=ruleset,
                      seconds=30)
    session.advance(10 ** 6)
    state = session.state()
    teams = match_sim.scorer(ruleset)
    teams.counts = state["zone_tokens"]
    assert state["scores"] == [teams.score(t) or 0 for t in state["teams"]]
    assert state["scores"] == session.match.result()["scores"]


# The human input path

def test_human_input_drives_a_robot():
    session = Session(policies=("human", "idle"))
    before = session.state()["robots"][0]
    session.set_input(0, 1, 0)
    session.advance(8)
    after = session.state()["robots"][0]
    assert math.hypot(after["x"] - before["x"], after["y"] - before["y"]) > 0.05
    assert after["speed"] > 0
    session.set_input(0, 0, 1)
    h = after["heading"]
    session.advance(10)
    assert session.state()["robots"][0]["heading"] != pytest.approx(h)
    # The CPU robot did not move.
    idle = session.state()["robots"][1]
    assert idle["speed"] == 0


def test_human_grab_and_drop_happen_once():
    session = Session(policies=("human",))
    robot = session.match.robots[0]
    # Put a puck right in front of the robot.
    reach = match_sim.ROBOT_RADIUS + match_sim.GRAB_REACH / 2
    session.match.tokens.append({
        "colour": "red", "x": robot.x + math.cos(robot.heading) * reach,
        "y": robot.y + math.sin(robot.heading) * reach})
    n = len(session.match.tokens)
    session.set_input(0, 0, 0, "grab")
    session.advance(3)
    assert robot.carrying == ["red"] and len(session.match.tokens) == n - 1
    session.set_input(0, 0, 0, "drop")
    session.advance(3)
    assert robot.carrying == [] and len(session.match.tokens) == n


def test_input_is_clamped_and_cpu_robots_refuse_it():
    session = Session(policies=("human", "greedy"))
    session.set_input(0, 50, -50)
    human = session.match.policies[0]
    assert human.forward == 1 and human.turn == -1
    with pytest.raises(ValueError):
        session.set_input(1, 1, 0)
    with pytest.raises(ValueError):
        session.set_input(7, 1, 0)


def test_held_key_stops_when_the_page_goes_quiet(monkeypatch):
    session = Session(policies=("human",))
    session.set_speed("1")
    session.set_input(0, 1, 0)
    session.heard[0] -= sim_server.INPUT_HOLD + 1
    session.tick(0.05)
    assert session.match.policies[0].forward == 0


# Speeds

def test_speeds():
    session = Session(policies=("idle", "idle"))
    session.tick(1.0)
    assert session.state()["time"] == 0  # paused
    session.set_speed("1")
    session.tick(1.0)
    assert session.state()["time"] == pytest.approx(1.0)
    session.set_speed("4")
    session.tick(1.0)
    assert session.state()["time"] == pytest.approx(5.0)
    session.set_speed("fast")
    for _ in range(200):
        session.tick(0.01)
    assert session.state()["done"]
    with pytest.raises(ValueError):
        session.set_speed("warp")


def test_replay_and_fast_share_one_path():
    """The same seed gives the same match whether stepped, ticked at 4x
    or run fast."""
    scores = []
    for speed in ("1", "4", "fast"):
        session = Session(policies=("greedy", "random"), seconds=20, seed=5)
        session.set_speed(speed)
        while not session.state()["done"]:
            session.tick(0.5)
        scores.append(session.state()["scores"])
    flat = run_match(Arena("default"), [match_sim.Greedy(),
                     match_sim.RandomDriver()], seed=5, seconds=20)
    assert scores == [flat["scores"]] * 3


# Setup and the log

def test_new_validates_and_starts_paused():
    session = Session()
    with pytest.raises(ValueError):
        session.new(policies=["nope"])
    with pytest.raises(ValueError):
        session.new(policies=[])
    with pytest.raises(ValueError):
        session.new(ruleset="V9")
    with pytest.raises(ValueError):
        session.new(seconds=1)
    with pytest.raises(ValueError):
        session.new(layout="no such layout")
    session.new(policies=["human", "idle", "random"], ruleset="V2")
    state = session.state()
    assert len(state["robots"]) == 3 and state["speed"] == "pause"
    assert state["ruleset"] == "V2" and state["colours"] == match_sim.V2_COLOURS


def test_log_has_the_match_sim_format(tmp_path):
    session = Session(policies=("greedy", "idle"), seconds=10,
                      log_dir=str(tmp_path), seed=9)
    session.advance(10 ** 6)
    path = tmp_path / "match-9.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert {"t", "robot", "x", "y", "vx", "vy", "heading", "carrying",
            "zone", "zone_tokens"} <= set(rows[0])
    reference = []
    run_match(Arena("default"), [match_sim.Greedy(), match_sim.Idle()],
              seed=9, seconds=10, log=reference)
    assert rows == reference
    assert session.log_text() == path.read_text()


def test_zones_are_configured_in_one_place():
    zones = match_sim.default_zones(0.6)
    assert Arena("default").zones == match_sim.default_zones(
        Arena("default").side)
    assert set(zones) == {"1", "2", "3"}


# The server

@pytest.fixture
def server():
    session = Session(policies=("human", "greedy"), seconds=10)
    httpd = sim_server.make_server(session, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield session, base
    httpd.shutdown()
    httpd.server_close()


def call(base, path, body=None):
    request = urllib.request.Request(
        base + path, None if body is None else json.dumps(body).encode(),
        {"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def test_server_pages_and_state(server):
    session, base = server
    code, page = call(base, "/")
    assert code == 200 and b"<canvas" in page
    code, arena = call(base, "/api/arena")
    arena = json.loads(arena)
    assert arena["side"] > 0.5 and arena["cells"] and arena["zones"]
    code, state = call(base, "/api/state")
    state = json.loads(state)
    assert state["policies"] == ["human", "greedy"] and len(state["tokens"]) == 18
    assert call(base, "/api/layouts")[0] == 200
    assert call(base, "/nothing")[0] == 404


def test_server_input_step_and_new(server):
    session, base = server
    assert call(base, "/api/input", {"robot": 0, "forward": 1})[0] == 200
    code, body = call(base, "/api/step", {"n": 8})
    assert json.loads(body) == {"ran": 8}
    state = json.loads(call(base, "/api/state")[1])
    assert state["robots"][0]["speed"] > 0
    code, body = call(base, "/api/input", {"robot": 1, "forward": 1})
    assert code == 400 and "CPU" in json.loads(body)["error"]
    assert call(base, "/api/speed", {"speed": "warp"})[0] == 400
    assert call(base, "/api/speed", {"speed": "4"})[0] == 200
    assert call(base, "/api/new", {"policies": ["human", "random", "idle"],
                                   "ruleset": "V2", "tokens": 3})[0] == 200
    state = json.loads(call(base, "/api/state")[1])
    assert len(state["robots"]) == 3 and state["speed"] == "pause"
    assert state["time"] == 0 and len(state["tokens"]) == 12
    assert call(base, "/api/new", {"policies": ["bogus"]})[0] == 400
    # Bad JSON is a 400, not a crash.
    request = urllib.request.Request(base + "/api/input", b"{nope", {})
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request)
    assert error.value.code == 400


def test_server_log_download(server):
    session, base = server
    call(base, "/api/step", {"n": 100000})
    code, body = call(base, "/api/log")
    rows = [json.loads(line) for line in body.decode().splitlines()]
    assert code == 200 and rows[-1]["t"] == 10


def test_page_api_is_under_match(server):
    # The page calls /api/match/NAME, so it works the same in the
    # Gamemaster, where /api/state is the robot console's.
    session, base = server
    assert call(base, "/api/match/input", {"robot": 0, "forward": 1})[0] == 200
    assert json.loads(call(base, "/api/match/step", {"n": 4})[1]) == {"ran": 4}
    assert json.loads(call(base, "/api/match/state")[1])["time"] > 0
    assert call(base, "/api/match/nope")[0] == 404
    with open(sim_server.PAGE) as f:
        page = f.read()
    assert 'replace("/api/", "/api/match/")' in page
    assert 'href="/api/match/log"' in page


def test_gamemaster_has_a_2d_sim_tab():
    from http.server import ThreadingHTTPServer
    from robogame_sim import app_log, gamemaster, shared_gamemaster
    assert "match" in gamemaster.TABS
    assert shared_gamemaster.PAGES["match"][0] == "sim.html"
    with open(gamemaster.SHELL) as f:
        assert 'data-tab="match"' in f.read()
    app = ThreadingHTTPServer(("127.0.0.1", 0), gamemaster.handler(
        book=app_log.LogBook()))
    threading.Thread(target=app.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{app.server_address[1]}"
    try:
        code, page = call(base, "/match")
        assert code == 200 and b"2D match sim" in page
        assert call(base, "/api/match/speed", {"speed": "pause"})[0] == 200
        assert json.loads(call(base, "/api/match/arena")[1])["side"] > 0
        state = json.loads(call(base, "/api/match/state")[1])
        assert state["policies"] == ["human", "greedy"]
        assert call(base, "/api/match/speed", {"speed": "warp"})[0] == 400
    finally:
        app.shutdown()
        app.server_close()


def test_play_flag_starts_the_server(monkeypatch):
    seen = {}
    monkeypatch.setattr(sim_server, "serve", lambda *a: seen.update(a=a))
    match_sim.main(["default", "--play", "--port", "9999", "--ruleset", "V2"])
    layout, names, ruleset, seconds, seed, tokens, port, log = seen["a"]
    assert names == ["human", "greedy"] and ruleset == "V2" and port == 9999


def test_sim_command_is_declared():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    setup = open(os.path.join(here, "setup.py")).read()
    assert "sim = robogame_sim.sim_server:main" in setup
    assert "sim.html" in setup


# The page's script, run headless with node and a stub for the page

HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const html = fs.readFileSync(process.argv[2], "utf8");
const data = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const js = html.match(/<script>([\s\S]*)<\/script>/)[1];
const ids = {};
const el = (id) => ids[id] || (ids[id] = {
  id, style: {}, dataset: {}, hidden: false, textContent: "", innerHTML: "",
  classList: {toggle() {}}, addEventListener() {}, setPointerCapture() {},
  getBoundingClientRect: () => ({left: 0, top: 0, width: 800, height: 600}),
  getContext: () => new Proxy({}, {get: (t, k) => k in t ? t[k] : (...a) => { calls[k] = (calls[k] || 0) + 1; },
                                    set: (t, k, v) => { t[k] = v; return true; }}),
  width: 800, height: 600, matches: () => false});
const calls = {};
const sandbox = {
  __TEST__: true, console, Math, JSON, performance: {now: () => 1000},
  devicePixelRatio: 1, addEventListener() {}, setInterval() {},
  requestAnimationFrame() {}, fetch: async () => ({json: async () => ({})}),
  document: {getElementById: el, querySelectorAll: () => []},
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(js + "\nthis.t = {fmtTime, axes, show, draw, setState(a, s) { arena = a; state = s; stateAt = 1000; }};", sandbox);
const t = sandbox.t, out = {};
out.fmt = [t.fmtTime(120), t.fmtTime(0.01), t.fmtTime(65.2), t.fmtTime(0)];
out.axes = [t.axes(new Set(["w"]), {x: 0, y: 0}), t.axes(new Set(["arrowleft", "s"]), {x: 0, y: 0}),
            t.axes(new Set(), {x: 0.5, y: -1})];
t.setState(data.arena, data.state);
t.show(); t.draw();
out.timer = el("timer").textContent;
out.scores = el("scores").innerHTML;
out.zones = el("zones").innerHTML;
out.arcs = calls.arc || 0;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_page_script_runs_and_draws(tmp_path):
    session = Session(policies=("human", "greedy"), ruleset="V2", seconds=60)
    session.set_input(0, 1, 0)
    session.advance(300)
    data = tmp_path / "data.json"
    data.write_text(json.dumps({"arena": session.arena_info(),
                                "state": session.state()}))
    harness = tmp_path / "harness.js"
    harness.write_text(HARNESS)
    page = os.path.join(os.path.dirname(sim_server.__file__), "sim.html")
    run = subprocess.run(["node", str(harness), page, str(data)],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert out["fmt"] == ["2:00", "0:01", "1:06", "0:00"]
    assert out["axes"][0] == {"forward": 1, "turn": 0}
    assert out["axes"][1] == {"forward": -1, "turn": 1}
    assert out["axes"][2] == {"forward": 1, "turn": -0.5}
    assert out["timer"] == "0:45"
    assert out["scores"].count("<tr") == 2 and "You" in out["scores"]
    for colour in match_sim.V2_COLOURS:
        assert colour in out["zones"]
    assert out["arcs"] >= 18  # every puck and robot is drawn
