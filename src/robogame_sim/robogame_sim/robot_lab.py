"""The Gamemaster's Robot lab tab (#robots, page at /robots): drop in a
robot's CAD file, set its drivetrain, wheels, mass and size, see its
footprint over the arena, drive it in the 2D match sim, and run many
matches fast with a CPU script. No ROS. The sim is match_sim; the CAD
reading and footprint are robot_cad.

Routes (all under /api/robots):
  GET  /api/robots                  saved robots, layouts, policies, formats
  GET  /api/robots/arena?layout=N   the arena as the sim sees it
  GET  /api/robots/live             the live match, stepped to now
  GET  /api/robots/fast             the fast run's progress and result
  POST /api/robots/preview          the footprint of a file, nothing saved
  POST /api/robots/import           make a robot from a file (or a box) and
                                    save it
  POST /api/robots/delete           {"name"}
  POST /api/robots/live/start       {"robot", "layout", "opponent", ...}
  POST /api/robots/live/input       {"speed", "turn", "strafe", "action"}
  POST /api/robots/live/stop
  POST /api/robots/fast             {"robot", "policy", "opponent", ...}
"""

import math
import threading
import time
from urllib.parse import parse_qs, urlparse

from robogame_sim import arena_layout, match_sim, robot_cad

PAGE_NAME = "robot_lab.html"
# A live match gets no further than this many steps behind real time.
MAX_CATCH_UP = 10
MAX_FAST_MATCHES = 2000
MAX_SECONDS = 600


class RobotLab:
    def __init__(self, book=None):
        self.book = book
        self.lock = threading.Lock()
        self.live = None
        self.last = 0.0
        self.input = (0.0, 0.0, None, 0.0)
        self.fast = {"running": False}
        self.arenas = {}

    # Helpers

    def say(self, text, level="info"):
        if self.book:
            self.book.add("sim", text, level)

    def arena(self, layout):
        layout = layout or "default"
        if layout not in self.arenas:
            self.arenas[layout] = match_sim.Arena(layout)
        return self.arenas[layout]

    def arena_info(self, layout):
        arena = self.arena(layout)
        cell = arena_layout.CELL
        return {"layout": layout or "default", "side": arena.side,
                "blocked": [[cx * cell, cy * cell, cell]
                            for cx, cy in sorted(arena.blocked)],
                "zones": arena.zones}

    def listing(self):
        robots = []
        for name in robot_cad.names():
            try:
                robots.append(robot_cad.load(name).summary())
            except ValueError:
                continue
        return {"robots": robots, "layouts": arena_layout.list_layouts(),
                "policies": sorted(match_sim.POLICIES),
                "formats": robot_cad.formats(),
                "later_formats": robot_cad.README_FORMATS,
                "drivetrains": list(robot_cad.DRIVETRAINS),
                "units": ["auto"] + list(robot_cad.UNITS)}

    @staticmethod
    def config(body):
        keys = ("name", "drivetrain", "wheel_diameter", "track_width", "mass",
                "length", "width", "max_rpm", "drive_force", "axle_offset",
                "units", "up", "forward")
        return {k: body[k] for k in keys if k in body}

    def make(self, body):
        """(RobotSpec, notes, original bytes or None) from a request."""
        config = self.config(body)
        data = robot_cad.decode(body.get("data")) if body.get("data") else None
        if data:
            spec, notes = robot_cad.from_cad(body.get("filename") or "x.stl",
                                             data, **config)
            return spec, notes, data
        # No file: a box of length x width.
        return robot_cad.RobotSpec(**config), [], None

    def spec_named(self, name):
        if not name:
            return None
        return robot_cad.load(name)

    # Live

    def start_live(self, body):
        spec = self.spec_named(body.get("robot"))
        if spec is None:
            raise ValueError("pick a robot to drive")
        opponent = body.get("opponent") or "none"
        if opponent != "none" and opponent not in match_sim.POLICIES:
            raise ValueError(f"unknown opponent {opponent!r}")
        arena = self.arena(body.get("layout"))
        policies = [match_sim.Human()]
        bodies = [match_sim.make_body(spec)]
        if opponent != "none":
            policies.append(match_sim.POLICIES[opponent]())
            bodies.append(match_sim.make_body(
                self.spec_named(body.get("opponent_robot"))))
        ruleset = body.get("ruleset") or "V1"
        if ruleset not in ("V1", "V2"):
            raise ValueError("ruleset is V1 or V2")
        seconds = min(MAX_SECONDS, float(body.get("seconds") or 120))
        with self.lock:
            self.live = match_sim.Match(
                arena, policies, int(body.get("seed") or 1), ruleset,
                seconds, bodies=bodies, log=[], log_every=0.5)
            self.live.layout = body.get("layout") or "default"
            self.live.spec = spec
            self.last = time.time()
            self.input = (0.0, 0.0, None, 0.0)
            self.live.paused = False
        self.say(f"Live match: robot {spec.name} on {self.live.layout}.")
        return self.live_state()

    def set_input(self, body):
        def number(key):
            return max(-1.0, min(1.0, float(body.get(key) or 0)))
        action = body.get("action")
        if action not in (None, "grab", "drop"):
            raise ValueError("action is grab or drop")
        with self.lock:
            self.input = (number("speed"), number("turn"), action,
                          number("strafe"))
            if body.get("paused") is not None and self.live:
                self.live.paused = bool(body["paused"])
        return {"ok": True}

    def live_state(self):
        with self.lock:
            match = self.live
            if match is None:
                return {"live": False}
            now = time.time()
            behind = int((now - self.last) / match_sim.DT)
            if match.paused:
                self.last = now
                behind = 0
            spec, (speed, turn, action, strafe) = match.spec, self.input
            human = match.policies[0]
            for _ in range(min(behind, MAX_CATCH_UP)):
                # Keys give -1..1; Human scales them to the robot's speeds.
                human.set(speed, turn, action, strafe)
                match.step()
                action = None  # a press acts once
            if behind:
                self.last += behind * match_sim.DT
                if behind > MAX_CATCH_UP:
                    self.last = now
                self.input = (self.input[0], self.input[1], None,
                              self.input[3])
            return self.describe(match, spec)

    @staticmethod
    def describe(match, spec):
        robots = []
        for r in match.robots:
            poly = (r.body.poly(r.x, r.y, r.heading) if r.body else
                    match_sim.circle_poly(r.x, r.y, match_sim.ROBOT_RADIUS))
            robots.append({"x": r.x, "y": r.y, "heading": r.heading,
                           "vx": r.vx, "vy": r.vy,
                           "speed": math.hypot(r.vx, r.vy),
                           "carrying": list(r.carrying),
                           "zone": match.arena.zone(r.x, r.y),
                           "outline": [[round(a, 4), round(b, 4)]
                                       for a, b in poly]})
        scores = match.result()
        return {"live": True, "time": match.time, "seconds": match.seconds,
                "done": match.done, "paused": match.paused,
                "robot": spec.name, "layout": match.layout,
                "robots": robots, "scores": scores["scores"],
                "zone_tokens": scores["zone_tokens"],
                "tokens": [[round(p["x"], 4), round(p["y"], 4), p["colour"]]
                           for p in match.tokens]}

    def stop_live(self):
        with self.lock:
            rows = self.live.log if self.live else []
            self.live = None
        path = None
        if rows:
            import json
            import os
            folder = os.path.join(robot_cad.robot_dir(), "logs")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"live-{int(time.time())}.jsonl")
            with open(path, "w") as file:
                file.writelines(json.dumps(row) + "\n" for row in rows)
        return {"live": False, "logged": len(rows), "log": path}

    # Fast

    def start_fast(self, body):
        if self.fast.get("running"):
            raise ValueError("a fast run is going: wait for it")
        spec = self.spec_named(body.get("robot"))
        if spec is None:
            raise ValueError("pick a robot to test")
        policy = body.get("policy") or "greedy"
        opponent = body.get("opponent") or "random"
        for name in (policy, opponent):
            if name not in match_sim.POLICIES:
                raise ValueError(f"unknown script {name!r}")
        matches = int(body.get("matches") or 20)
        if not 1 <= matches <= MAX_FAST_MATCHES:
            raise ValueError(f"matches is 1 to {MAX_FAST_MATCHES}")
        seconds = float(body.get("seconds") or 120)
        if not 5 <= seconds <= MAX_SECONDS:
            raise ValueError(f"seconds is 5 to {MAX_SECONDS}")
        ruleset = body.get("ruleset") or "V1"
        if ruleset not in ("V1", "V2"):
            raise ValueError("ruleset is V1 or V2")
        layout = body.get("layout") or "default"
        arena_layout.load(layout)  # fails early when there is none
        other = self.spec_named(body.get("opponent_robot"))
        specs = [spec.as_dict(), other.as_dict() if other else None]
        names = [policy, opponent]
        seed = int(body.get("seed") or 1)
        self.fast = {"running": True, "matches": matches, "done": 0,
                     "robot": spec.name, "result": None, "error": None,
                     "started": time.time()}
        threading.Thread(
            target=self.run_fast, daemon=True, args=(
                layout, names, matches, ruleset, seconds, seed, specs,
                body.get("log"))).start()
        self.say(f"Fast run: {matches} matches of {spec.name} ({policy}) "
                 f"vs {opponent} on {layout}.")
        return self.fast_state()

    def run_fast(self, layout, names, matches, ruleset, seconds, seed, specs,
                 log):
        state = self.fast
        try:
            # In small batches, so the page sees progress.
            batch, chunks = max(1, matches // 20), []
            for first in range(0, matches, batch):
                count = min(batch, matches - first)
                chunks.append(match_sim.run_many(
                    layout, names, count, ruleset, seconds, seed + first,
                    specs=specs))
                state["done"] = first + count
            results = [r for c in chunks for r in c["results"]]
            wins = [sum(1 for r in results if r["winner"] == i)
                    for i in (0, 1)]
            total = len(results)
            state["result"] = {
                "matches": total, "ruleset": ruleset, "policies": names,
                "wins": wins, "draws": total - sum(wins),
                "mean": [sum(r["scores"][i] for r in results) / total
                         for i in (0, 1)],
                "gain": [sum(r["scores"][i] - r["start_scores"][i]
                             for r in results) / total for i in (0, 1)],
                "wall": time.time() - state["started"]}
            state["result"]["speedup"] = (
                total * seconds / max(state["result"]["wall"], 1e-6))
            if log:
                state["result"]["log"] = self.write_log(
                    layout, names, ruleset, seconds, seed, specs)
        except Exception as error:  # shown on the page, not lost
            state["error"] = str(error)
        state["running"] = False

    @staticmethod
    def write_log(layout, names, ruleset, seconds, seed, specs):
        """The first match again, logged: position, velocity, heading and
        tokens per zone, as match_sim --log writes it."""
        import json
        import os
        folder = os.path.join(robot_cad.robot_dir(), "logs")
        os.makedirs(folder, exist_ok=True)
        rows = []
        match_sim.run_match(
            match_sim.Arena(layout),
            [match_sim.POLICIES[n]() for n in names], seed, ruleset,
            seconds, log=rows, bodies=[match_sim.make_body(s)
                                       for s in specs])
        path = os.path.join(folder, f"match-{seed}.jsonl")
        with open(path, "w") as file:
            file.writelines(json.dumps(row) + "\n" for row in rows)
        return path

    def fast_state(self):
        return dict(self.fast)

    # Routes

    def get(self, path):
        url = urlparse(path)
        try:
            if url.path == "/api/robots":
                return 200, self.listing()
            if url.path == "/api/robots/arena":
                layout = parse_qs(url.query).get("layout", [""])[0]
                return 200, self.arena_info(layout)
            if url.path == "/api/robots/live":
                return 200, self.live_state()
            if url.path == "/api/robots/fast":
                return 200, self.fast_state()
        except (ValueError, OSError) as error:
            return 400, {"error": str(error)}
        return None

    def post(self, path, read_body):
        if not path.startswith("/api/robots/"):
            return None
        try:
            if path == "/api/robots/preview":
                spec, notes, _ = self.make(read_body())
                return 200, {"robot": spec.summary(), "notes": notes}
            if path == "/api/robots/import":
                spec, notes, data = self.make(read_body())
                robot_cad.save(spec, data)
                self.say(f"Robot {spec.name} saved"
                         + (f" from {spec.source}" if spec.source else "")
                         + ".")
                return 200, {"robot": spec.summary(), "notes": notes}
            if path == "/api/robots/delete":
                robot_cad.delete(robot_cad.file_stem(
                    read_body().get("name") or ""))
                return 200, self.listing()
            if path == "/api/robots/live/start":
                return 200, self.start_live(read_body())
            if path == "/api/robots/live/input":
                return 200, self.set_input(read_body())
            if path == "/api/robots/live/stop":
                return 200, self.stop_live()
            if path == "/api/robots/fast":
                return 200, self.start_fast(read_body())
        except (ValueError, KeyError, TypeError, OSError) as error:
            return 400, {"error": str(error)}
        return None
