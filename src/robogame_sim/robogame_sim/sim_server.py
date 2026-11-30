"""The 2D match sim in a browser: watch it, or drive a robot yourself.

    python3 -m robogame_sim.sim_server [LAYOUT] [--policy human,greedy]
        [--ruleset V1] [--port 8768] [--log DIR]

(also the `sim` command after a build, or `match_sim --play`). No ROS and
no Gazebo. It serves one page, sim.html, and a small JSON API. The match is
a match_sim.Match, the same class FAST mode steps, so a replay in the page
and a headless run share one code path. A human is the policy "human": the
page sends its keys or thumb to /api/input and Match asks it through act(obs)
like any CPU robot.

The server owns the game state, and the page only draws it and sends input.
That keeps one host in charge, so a remote player could send input to the
same API later.

API (JSON): GET /api/arena, /api/state, /api/log (JSON lines, as
match_sim --log), /api/layouts; POST /api/input {robot, forward, turn,
action}, /api/speed {speed: pause | 1 | 4 | fast}, /api/step {n},
/api/new {layout, policies, ruleset, seconds, seed, tokens}.
Units: metres, seconds, radians; heading 0 is +x, counter-clockwise.
"""

import argparse
import json
import os
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from robogame_sim import arena_layout, match_sim
from robogame_sim.match_sim import DT

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sim.html")
SPEEDS = {"pause": 0, "1": 1, "4": 4, "fast": None}
MAX_ROBOTS = 4
FAST_SLICE = 0.03  # seconds of wall time a fast tick may spend stepping
INPUT_HOLD = 0.6  # a held key stops after this long with no word from the page


class Session:
    """The current match and how fast it runs. All methods are safe to call
    from the server's threads."""

    def __init__(self, layout="default", policies=("human", "greedy"),
                 ruleset="V1", seconds=120.0, seed=1, per_colour=6,
                 log_dir=None):
        self.lock = threading.RLock()
        self.log_dir = log_dir
        self.speed = "pause"
        self.owed = 0.0  # simulated seconds still to run
        self.heard = {}  # robot index -> when its input last arrived
        self.arenas = {}
        self.new(layout, policies, ruleset, seconds, seed, per_colour)

    def new(self, layout="default", policies=("human", "greedy"),
            ruleset="V1", seconds=120.0, seed=1, per_colour=6):
        """Start a match, paused. Raises ValueError for a bad setup."""
        policies = [str(p) for p in policies]
        if not 1 <= len(policies) <= MAX_ROBOTS:
            raise ValueError(f"1 to {MAX_ROBOTS} robots")
        for name in policies:
            if name not in match_sim.POLICIES:
                raise ValueError(f"unknown policy {name!r}")
        if ruleset not in ("V1", "V2"):
            raise ValueError("ruleset is V1 or V2")
        seconds = float(seconds)
        if not 5 <= seconds <= 600:
            raise ValueError("seconds is 5 to 600")
        per_colour = int(per_colour)
        if not 1 <= per_colour <= 30:
            raise ValueError("tokens is 1 to 30 of each colour")
        try:
            layout_json = arena_layout.load(arena_layout.layout_name(layout))
        except FileNotFoundError:
            raise ValueError(f"no layout {layout!r}") from None
        with self.lock:
            key = (layout, json.dumps(layout_json, sort_keys=True))
            arena = self.arenas.get(key)
            if arena is None:
                arena = self.arenas[key] = match_sim.Arena(layout_json)
            self.layout, self.layout_json = layout, layout_json
            self.names = policies
            self.rows = []
            self.match = match_sim.Match(
                arena, [match_sim.POLICIES[n]() for n in policies],
                int(seed), ruleset, seconds, per_colour, log=self.rows)
            self.per_colour = per_colour
            self.speed, self.owed, self.written = "pause", 0.0, None
            self.heard = {}

    # Running

    def advance(self, n):
        """Step n times (stops at the end); returns how many ran."""
        with self.lock:
            ran = 0
            while ran < n and self.match.step():
                ran += 1
            self._finish()
            return ran

    def _finish(self):
        """Write the log once when the match ends, if asked to."""
        m = self.match
        if m.done and self.log_dir and not self.written:
            os.makedirs(self.log_dir, exist_ok=True)
            self.written = os.path.join(self.log_dir,
                                        f"match-{m.seed}.jsonl")
            with open(self.written, "w") as file:
                file.write(self.log_text())

    def set_speed(self, speed):
        speed = str(speed)
        if speed not in SPEEDS:
            raise ValueError("speed is pause, 1, 4 or fast")
        with self.lock:
            self.speed = speed
            self.owed = 0.0

    def tick(self, wall):
        """Run for wall seconds of real time at the current speed."""
        with self.lock:
            factor = SPEEDS[self.speed]
            if self.match.done or factor == 0:
                return
            self._expire_input()
            if factor is None:  # FAST: as many steps as fit in a slice
                end = time.time() + FAST_SLICE
                while time.time() < end and self.match.step():
                    pass
            else:
                self.owed += wall * factor
                n = int(self.owed / DT)
                self.owed -= n * DT
                for _ in range(n):
                    if not self.match.step():
                        break
            self._finish()

    def _expire_input(self):
        for i, when in list(self.heard.items()):
            if time.time() - when > INPUT_HOLD:
                self.set_input(i, 0, 0)  # also forgets it

    # Input

    def set_input(self, robot, forward=0.0, turn=0.0, action=None):
        with self.lock:
            robot = int(robot)
            if not 0 <= robot < len(self.names):
                raise ValueError("no such robot")
            policy = self.match.policies[robot]
            if not isinstance(policy, match_sim.Human):
                raise ValueError("that robot is a CPU robot")
            policy.set(forward, turn, action)
            if forward or turn:
                self.heard[robot] = time.time()
            else:
                self.heard.pop(robot, None)

    # What the page reads

    def arena_info(self):
        """What the page draws once: size, wall cells, zones, colours."""
        with self.lock:
            arena = self.match.arena
            cells = []
            for module in self.layout_json["modules"]:
                if module["type"] == "floor":
                    continue
                kind = module["type"]
                colour = [round(255 * c) for c in arena_layout.PARTS[
                    kind].colour]
                solid = kind not in ("ramp",)
                for cx, cy in arena_layout.cells(module):
                    cells.append([cx, cy, kind, colour, solid])
            return {"side": arena.side, "cell": arena_layout.CELL,
                    "cells": cells, "zones": arena.zones,
                    "robot_radius": match_sim.ROBOT_RADIUS,
                    "puck_radius": match_sim.PUCK_RADIUS,
                    "carry": match_sim.CARRY, "layout": self.layout}

    def state(self):
        with self.lock:
            m = self.match
            scores = m.score_now()
            counts = match_sim.counts_in_zones(m.arena, m.tokens)
            return {
                "time": round(m.time, 3), "seconds": m.seconds,
                "done": m.done, "speed": self.speed,
                "ruleset": m.ruleset, "seed": m.seed,
                "tokens_each": self.per_colour,
                "colours": (["red", "blue", "yellow"] if m.ruleset == "V1"
                            else list(match_sim.V2_COLOURS)),
                "policies": self.names, "scores": scores,
                "start_scores": m.start_scores,
                "winner": (None if not m.done or len(set(scores)) == 1
                           else scores.index(max(scores))),
                "zone_tokens": counts,
                "zone_gain": m.gains, "worth": m.worths,
                "teams": [r.team for r in m.robots],
                "robots": [dict(r.pose(), index=r.index,
                                zone=m.arena.zone(r.x, r.y))
                           for r in m.robots],
                "tokens": m.tokens, "logged": self.written is not None,
                "layout": self.layout}

    def log_text(self):
        with self.lock:
            return "".join(json.dumps(row) + "\n" for row in self.rows)


def layouts():
    return [name for name in arena_layout.list_layouts()]


class Handler(BaseHTTPRequestHandler):
    session = None

    def log_message(self, *args):
        pass

    def send(self, body, kind="application/json", code=200):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        s = self.session
        if path in ("/", "/sim", "/sim.html"):
            with open(PAGE, "rb") as file:
                return self.send(file.read(), "text/html; charset=utf-8")
        if path == "/api/arena":
            return self.send(json.dumps(s.arena_info()))
        if path == "/api/state":
            return self.send(json.dumps(s.state()))
        if path == "/api/log":
            return self.send(s.log_text(), "application/x-ndjson")
        if path == "/api/layouts":
            return self.send(json.dumps(layouts()))
        self.send(json.dumps({"error": "not found"}), code=404)

    def do_POST(self):
        s = self.session
        path = self.path.split("?")[0]
        try:
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(size, 65536)) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("send a JSON object")
            if path == "/api/input":
                s.set_input(body.get("robot", 0), body.get("forward", 0),
                            body.get("turn", 0), body.get("action"))
            elif path == "/api/speed":
                s.set_speed(body.get("speed"))
            elif path == "/api/step":
                n = max(0, min(int(body.get("n", 1)), 100000))
                body = {"ran": s.advance(n)}
            elif path == "/api/new":
                keep = {"layout": s.layout, "policies": s.names,
                        "ruleset": s.match.ruleset,
                        "seconds": s.match.seconds, "seed": s.match.seed + 1,
                        "per_colour": s.per_colour}
                if "tokens" in body:
                    body["per_colour"] = body.pop("tokens")
                keep.update({k: v for k, v in body.items() if k in keep})
                s.new(**keep)
            else:
                return self.send(json.dumps({"error": "not found"}),
                                 code=404)
        except (ValueError, TypeError, OSError, KeyError) as error:
            return self.send(json.dumps({"error": str(error)}), code=400)
        self.send(json.dumps(body if path == "/api/step" else {"ok": True}))


def ticker(session, stop):
    last = time.time()
    while not stop.is_set():
        time.sleep(0.01)
        now = time.time()
        session.tick(now - last)
        last = now


def make_server(session, port=8768, host="127.0.0.1"):
    handler = type("SimHandler", (Handler,), {"session": session})
    return ThreadingHTTPServer((host, port), handler)


def serve(layout="default", policies=("human", "greedy"), ruleset="V1",
          seconds=120.0, seed=1, per_colour=6, port=8768, log_dir=None,
          open_page=True):
    session = Session(layout, policies, ruleset, seconds, seed, per_colour,
                      log_dir)
    server = make_server(session, port)
    stop = threading.Event()
    threading.Thread(target=ticker, args=(session, stop),
                     daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"2D match sim at {url} (Ctrl+C to stop)")
    if open_page:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("layout", nargs="?", default="default")
    parser.add_argument("--policy", default="human,greedy",
                        help="one per robot, comma separated: "
                        + ", ".join(sorted(match_sim.POLICIES)))
    parser.add_argument("--ruleset", choices=("V1", "V2"), default="V1")
    parser.add_argument("--seconds", type=float, default=120.0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--tokens", type=int, default=6)
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--log", metavar="DIR",
                        help="write match-SEED.jsonl here when a match ends")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    names = [n.strip() for n in args.policy.split(",") if n.strip()]
    try:
        Session(args.layout, names, args.ruleset, args.seconds, args.seed,
                args.tokens)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    serve(args.layout, names, args.ruleset, args.seconds, args.seed,
          args.tokens, args.port, args.log, not args.no_browser)


if __name__ == "__main__":
    main()
