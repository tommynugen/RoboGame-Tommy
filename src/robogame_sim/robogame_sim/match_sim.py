"""A light 2D match simulator, with a headless FAST mode. No ROS, no Gazebo,
no drawing: plain Python, so thousands of matches run in minutes.

    python3 -m robogame_sim.match_sim [LAYOUT] --matches 1000 --ruleset V1
        --policy greedy,random [--seconds 120] [--seed 1] [--jobs 4]
        [--log DIR]

It plays the game as the Teams tab scores it: coloured pucks carried to
three zones, a score of token worth x zone multiplier. The score comes from
teams.Teams.score itself, so ruleset V1 and V2 here are the Teams tab's,
and a rule change there shows up here. The arena is the editor's layout
(walls, thwomps and platforms block a robot; ramps and floor do not, as this
is flat 2D). The zones are three boxes along the far edge (Arena.zones, cm
rectangles as token_count takes them); change them there to match the
real zones. Pucks start outside the zones.

A robot is a round unicycle with an acceleration limit. A POLICY drives it:
any object with act(obs) returning (speed m/s, turn rad/s, action), where
action is "grab", "drop" or None. obs has the match time, this robot's
x, y, heading, speed and carried tokens, the loose tokens, the other robots,
the zones and the scoring in force, and a route(x, y) helper that gives the
way round walls to a point. Built in: idle, random, greedy. Add your own to
POLICIES, or pass objects to run_match.

Per match it can log (--log DIR, one JSON line per robot per sample) the
robot's x, y, velocity, heading, what it carries, and tokens in each zone.
Units: metres, seconds, radians; heading 0 is +x, counter-clockwise.
"""

import argparse
import json
import math
import os
import random
import time
from collections import deque

from robogame_sim import arena_layout
from robogame_sim.teams import Teams, V2_COLOURS
from robogame_sim.token_count import zone_of

DT = 0.05  # seconds per step
ROBOT_RADIUS = 0.09
MAX_SPEED = 0.5  # m/s
MAX_TURN = 3.0  # rad/s
ACCEL = 1.5  # m/s^2
GRAB_REACH = 0.07  # a puck this far past the robot's front can be grabbed
CARRY = 3  # pucks a robot holds at most
PUCK_RADIUS = 0.0125
SIDES = ((1, 0), (0, 1), (-1, 0), (0, -1))
# A robot's starting spot, as a fraction of the arena, for robots 0, 1, ...
CORNERS = ((0.08, 0.08), (0.92, 0.08), (0.08, 0.5), (0.92, 0.5))
V1_POINTS = ({"red": 5, "blue": 3, "yellow": 1, "green": 0},
             {"red": 1, "blue": 3, "yellow": 5, "green": 0})
V2_PICKS = ({"zones": [2, 0, -1], "decoy": "yellow", "double": "red"},
            {"zones": [-1, 2, 0], "decoy": "blue", "double": "green"})


def default_zones(side):
    """The zones, the one place to change them: three boxes side by side
    along the far edge, a fifth of the arena deep, as cm rectangles
    (x0, y0, x1, y1) as token_count takes them. side is in metres."""
    return {name: (i * side / 3 * 100, side * 80, (i + 1) * side / 3 * 100,
                   side * 100)
            for i, name in enumerate(("1", "2", "3"))}


class Arena:
    """A layout as a grid of 2 inch cells that a robot can or cannot be in."""

    def __init__(self, layout="default"):
        if isinstance(layout, str):
            layout = arena_layout.load(layout)
        else:
            layout = arena_layout.normalise(layout)
        self.cells = 2 * layout["size"]
        self.side = self.cells * arena_layout.CELL  # metres
        self.blocked = set()
        for module in layout["modules"]:
            if module["type"] in ("ramp", "floor"):
                continue
            self.blocked.update(arena_layout.cells(module))
        self.zones = default_zones(self.side)
        self._fields = {}

    def cell(self, x, y):
        size = arena_layout.CELL
        return int(math.floor(x / size)), int(math.floor(y / size))

    def free_cell(self, cell):
        return (0 <= cell[0] < self.cells and 0 <= cell[1] < self.cells
                and cell not in self.blocked)

    def hits(self, x, y, radius=ROBOT_RADIUS):
        """Whether a disc at x, y is out of the arena or in a blocked cell."""
        if (x < radius or y < radius or x > self.side - radius
                or y > self.side - radius):
            return True
        size = arena_layout.CELL
        for cx in range(int((x - radius) // size), int((x + radius) // size) + 1):
            for cy in range(int((y - radius) // size),
                            int((y + radius) // size) + 1):
                if (cx, cy) in self.blocked:
                    nx = min(max(x, cx * size), (cx + 1) * size)
                    ny = min(max(y, cy * size), (cy + 1) * size)
                    if (x - nx) ** 2 + (y - ny) ** 2 < radius * radius:
                        return True
        return False

    def hits_poly(self, poly):
        """Whether a convex outline is out of the arena or over a blocked
        cell."""
        side, size = self.side, arena_layout.CELL
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        if min(xs) < 0 or min(ys) < 0 or max(xs) > side or max(ys) > side:
            return True
        for cx in range(int(min(xs) // size), int(max(xs) // size) + 1):
            for cy in range(int(min(ys) // size), int(max(ys) // size) + 1):
                if (cx, cy) in self.blocked and polys_overlap(poly, (
                        (cx * size, cy * size), ((cx + 1) * size, cy * size),
                        ((cx + 1) * size, (cy + 1) * size),
                        (cx * size, (cy + 1) * size))):
                    return True
        return False

    def zone(self, x, y):
        return zone_of(self.zones, x * 100, y * 100)

    def field(self, x, y):
        """Steps to the cell at x, y from every cell, round walls."""
        goal = self.cell(x, y)
        found = self._fields.get(goal)
        if found is None:
            found = {goal: 0}
            queue = deque([goal])
            while queue:
                here = queue.popleft()
                for dx, dy in SIDES:
                    there = (here[0] + dx, here[1] + dy)
                    if there not in found and self.free_cell(there):
                        found[there] = found[here] + 1
                        queue.append(there)
            self._fields[goal] = found
        return found

    def route(self, frm, to):
        """The point to steer at, from frm (x, y) on the way to to (x, y):
        the next free cell down the way, or to itself when in the same cell
        or nothing leads there."""
        field = self.field(*to)
        here = self.cell(*frm)
        if here == self.cell(*to) or here not in field:
            return to
        best = min(((field.get((here[0] + dx, here[1] + dy), 1e9), (dx, dy))
                    for dx, dy in SIDES + ((1, 1), (-1, 1), (1, -1), (-1, -1))
                    if self._corner_free(here, dx, dy)),
                   key=lambda v: v[0])
        size = arena_layout.CELL
        dx, dy = best[1]
        return ((here[0] + dx + 0.5) * size, (here[1] + dy + 0.5) * size)

    def _corner_free(self, here, dx, dy):
        return (self.free_cell((here[0] + dx, here[1] + dy))
                and self.free_cell((here[0] + dx, here[1]))
                and self.free_cell((here[0], here[1] + dy)))

    def free_spot_near(self, x, y, body=None):
        """The free cell centre nearest x, y, with room for a robot (a
        Body's whole outline, turned any way, when given one)."""
        size = arena_layout.CELL
        best = None
        for cx in range(self.cells):
            for cy in range(self.cells):
                px, py = (cx + 0.5) * size, (cy + 0.5) * size
                if self.hits(px, py, body.reach if body else ROBOT_RADIUS):
                    continue
                d = (px - x) ** 2 + (py - y) ** 2
                if best is None or d < best[0]:
                    best = (d, px, py)
        if best is None:
            raise ValueError("the robot does not fit in this arena")
        return best[1], best[2]


class Body:
    """A robot from CAD: a convex outline (corners in metres, origin on the
    axle, facing +x) and a drive. spec is a robot_cad.RobotSpec. A robot
    with no Body is the plain round one."""

    def __init__(self, spec):
        self.spec = spec
        self.corners = [tuple(p) for p in spec.corners()]
        self.reach = max(math.hypot(x, y) for x, y in self.corners)
        self.front = max(x for x, _ in self.corners)
        self.drivetrain = spec.drivetrain
        self.max_speed = spec.top_speed
        self.max_turn = spec.top_turn
        self.accel = spec.accel
        self.track = spec.track_width
        self.spin_reach = (spec.track_width if spec.drivetrain
                           == "differential" else
                           (spec.length + spec.width) / 2)

    def poly(self, x, y, heading):
        c, s = math.cos(heading), math.sin(heading)
        return [(x + c * px - s * py, y + s * px + c * py)
                for px, py in self.corners]


class Robot:
    def __init__(self, index, x, y, heading, team, body=None):
        self.index = index
        self.x, self.y, self.heading = x, y, heading
        self.speed = 0.0
        self.side = 0.0  # sideways speed, mecanum only
        self.vx = self.vy = 0.0
        self.carrying = []
        self.team = team
        self.body = body
        self.front = body.front if body else ROBOT_RADIUS

    def pose(self):
        return {"x": self.x, "y": self.y, "heading": self.heading,
                "speed": self.speed, "vx": self.vx, "vy": self.vy,
                "carrying": list(self.carrying), "front": self.front,
                **({"max_speed": self.body.max_speed,
                    "max_turn": self.body.max_turn} if self.body else {})}


# Policies

class Idle:
    """Sits still. A floor to beat."""

    def reset(self, seed, index):
        pass

    def act(self, obs):
        return 0.0, 0.0, None


class RandomDriver:
    """Wanders, grabbing and dropping now and then."""

    def reset(self, seed, index):
        self.rng = random.Random(seed * 7919 + index)
        self.turn, self.until = 0.0, 0.0

    def act(self, obs):
        if obs["time"] >= self.until:
            self.turn = self.rng.uniform(-MAX_TURN, MAX_TURN)
            self.until = obs["time"] + self.rng.uniform(0.3, 1.5)
        action = self.rng.choice(("grab", "drop", None, None, None))
        return MAX_SPEED * 0.8, self.turn, action


def angle_to(obs, x, y):
    me = obs["me"]
    d = math.atan2(y - me["y"], x - me["x"]) - me["heading"]
    return math.atan2(math.sin(d), math.cos(d))


def steer(obs, target, slow_inside=0.0):
    """(speed, turn) toward the way to target, round walls."""
    me = obs["me"]
    tx, ty = obs["route"]((me["x"], me["y"]), target)
    err = angle_to(obs, tx, ty)
    distance = math.hypot(target[0] - me["x"], target[1] - me["y"])
    speed = MAX_SPEED * max(0.0, math.cos(err)) ** 2
    speed = min(speed, max(0.05, distance * 2.0)) if slow_inside else speed
    return speed, max(-MAX_TURN, min(MAX_TURN, 4.0 * err))


class Greedy:
    """Takes the colour worth most to its team to the zone worth most:
    nearest such puck first, then to the best zone, drops, repeats. When
    no puck is worth taking, it takes the nearest one anyway."""

    def reset(self, seed, index):
        self.stuck_for, self.last = 0.0, None

    def act(self, obs):
        me = obs["me"]
        worth = obs["worth"]
        zone = obs["best_zone"]
        zx, zy = obs["zone_centres"][zone]
        # Back off when pressed against something.
        here = (round(me["x"], 3), round(me["y"], 3))
        self.stuck_for = self.stuck_for + DT if here == self.last else 0.0
        self.last = here
        if self.stuck_for > 1.0:
            return -MAX_SPEED * 0.5, MAX_TURN, None

        if me["carrying"] and (len(me["carrying"]) >= CARRY
                               or not self.wanted(obs)):
            if obs["zone"] == zone or (obs["zone"] and obs["zone_gain"][
                    obs["zone"]] >= obs["zone_gain"][zone]):
                return 0.0, 0.0, "drop"
            speed, turn = steer(obs, (zx, zy), slow_inside=1)
            return speed, turn, None

        pucks = [p for p in obs["tokens"] if worth.get(p["colour"], 0) > 0]
        if not pucks:
            if me["carrying"]:
                return 0.0, 0.0, "drop"
            return 0.0, MAX_TURN * 0.3, None
        pucks.sort(key=lambda p: math.hypot(p["x"] - me["x"], p["y"] - me["y"])
                   - 0.1 * worth[p["colour"]])
        target = pucks[0]
        reach = me["front"] + GRAB_REACH
        d = math.hypot(target["x"] - me["x"], target["y"] - me["y"])
        if d <= reach and abs(angle_to(obs, target["x"], target["y"])) < 0.6:
            return 0.0, 0.0, "grab"
        speed, turn = steer(obs, (target["x"], target["y"]), slow_inside=1)
        return speed, turn, None

    @staticmethod
    def wanted(obs):
        return any(p for p in obs["tokens"]
                   if obs["worth"].get(p["colour"], 0) > 0)


class Human:
    """Driven from outside: set(forward, turn, action) with forward and
    turn from -1 to 1 (a key or a thumb), action "grab" or "drop" once.
    The match asks it through act(obs) like any other policy, so a person
    and a CPU robot share one code path."""

    def reset(self, seed, index):
        self.forward = self.turn = self.strafe = 0.0
        self.action = None

    def set(self, forward=0.0, turn=0.0, action=None, strafe=0.0):
        self.strafe = max(-1.0, min(1.0, float(strafe)))
        self.forward = max(-1.0, min(1.0, float(forward)))
        self.turn = max(-1.0, min(1.0, float(turn)))
        if action in ("grab", "drop"):
            self.action = action

    def act(self, obs):
        action, self.action = self.action, None
        me = obs["me"]  # a CAD robot has its own top speeds
        top = me.get("max_speed", MAX_SPEED)
        spin = me.get("max_turn", MAX_TURN)
        return (self.forward * top, self.turn * spin, action,
                self.strafe * top)


POLICIES = {"idle": Idle, "random": RandomDriver, "greedy": Greedy,
            "human": Human}


# The match

def team_for(ruleset, index):
    if ruleset == "V1":
        return {"name": f"Team {index + 1}",
                "points": dict(V1_POINTS[index % len(V1_POINTS)])}
    return {"name": f"Team {index + 1}",
            "picks": dict(V2_PICKS[index % len(V2_PICKS)])}


def scorer(ruleset):
    """The Teams tab's own scoring, with no files or servers."""
    teams = Teams()
    teams.ruleset = ruleset
    return teams


def team_worth(ruleset, team):
    """What one puck of each colour is worth to the team, zone aside."""
    if ruleset == "V1":
        return dict(team["points"])
    picks = team["picks"]
    return {c: (-1 if c == picks["decoy"] else 2 if c == picks["double"]
                else 1) for c in V2_COLOURS}


def zone_gains(ruleset, team):
    """What a unit of worth is multiplied by in each zone."""
    if ruleset == "V1":
        return {z: 1 for z in ("1", "2", "3")}
    return dict(zip(("1", "2", "3"), team["picks"]["zones"]))


def spawn_tokens(arena, rng, colours, per_colour, keep_clear):
    tokens, size = [], arena.side
    for colour in colours:
        for _ in range(per_colour):
            for _try in range(200):
                x = rng.uniform(0.05, size - 0.05)
                y = rng.uniform(0.05, size - 0.05)
                # Far enough from walls for a robot to get its front to it.
                if arena.hits(x, y, ROBOT_RADIUS + 0.01) or arena.zone(x, y):
                    continue
                if any(math.hypot(x - kx, y - ky) < 0.2
                       for kx, ky in keep_clear):
                    continue
                tokens.append({"colour": colour, "x": x, "y": y})
                break
    return tokens


def counts_in_zones(arena, tokens):
    counts = {}
    for puck in tokens:
        zone = arena.zone(puck["x"], puck["y"])
        if zone:
            row = counts.setdefault(zone, {})
            row[puck["colour"]] = row.get(puck["colour"], 0) + 1
    return counts


class Match:
    """One match you advance a step (DT seconds) at a time. FAST mode, the
    browser view and a person playing all use this one class; run_match
    just steps it to the end. policies: one per robot (objects with
    reset(seed, index) and act(obs)). log: a list that gets one dict per
    robot per log_every seconds (None: nothing is recorded)."""

    def __init__(self, arena, policies, seed=0, ruleset="V1", seconds=120.0,
                 per_colour=6, log=None, log_every=0.5, scores=None,
                 bodies=None):
        self.arena, self.policies = arena, policies
        self.seed, self.ruleset, self.seconds = seed, ruleset, seconds
        self.log = log
        rng = random.Random(seed)
        self.scores = scores or scorer(ruleset)
        bodies = list(bodies or []) + [None] * len(policies)  # robot_cad
        self.robots = []
        for i in range(len(policies)):
            fx, fy = CORNERS[i % len(CORNERS)]
            x, y = arena.free_spot_near(fx * arena.side, fy * arena.side,
                                        bodies[i])
            heading = math.atan2(arena.side / 2 - y,
                                 arena.side / 2 - x)  # to the middle
            self.robots.append(Robot(i, x, y, heading, team_for(ruleset, i),
                                     bodies[i]))
        colours = (["red", "blue", "yellow"] if ruleset == "V1"
                   else V2_COLOURS)
        self.tokens = spawn_tokens(arena, rng, colours, per_colour,
                                   [(r.x, r.y) for r in self.robots])
        for i, policy in enumerate(policies):
            policy.reset(seed, i)

        self.gains = [zone_gains(ruleset, r.team) for r in self.robots]
        self.worths = [team_worth(ruleset, r.team) for r in self.robots]
        self.centres = {z: ((b[0] + b[2]) / 200, (b[1] + b[3]) / 200)
                        for z, b in arena.zones.items()}
        self.start_scores = self.score_now()
        self.steps = int(seconds / DT)
        self.every = max(1, int(round(log_every / DT)))
        self.step_no = 0
        self.done = False

    @property
    def time(self):
        return self.step_no * DT

    def score_now(self):
        """Every robot's score from the tokens in the zones right now, by
        the Teams tab's rules."""
        self.scores.counts = counts_in_zones(self.arena, self.tokens)
        return [self.scores.score(r.team) or 0 for r in self.robots]

    def _sample(self):
        counts = counts_in_zones(self.arena, self.tokens)
        for r in self.robots:
            self.log.append({
                "t": round(self.time, 3), "robot": r.index,
                "x": round(r.x, 4), "y": round(r.y, 4),
                "vx": round(r.vx, 4), "vy": round(r.vy, 4),
                "heading": round(r.heading, 4),
                "carrying": list(r.carrying),
                "zone": self.arena.zone(r.x, r.y), "zone_tokens": counts})

    def step(self):
        """Advance one step; False once the match is over (the scores then
        stay as they are)."""
        if self.done:
            return False
        arena, tokens, robots = self.arena, self.tokens, self.robots
        now = self.time
        if self.log is not None and self.step_no % self.every == 0:
            self._sample()
        if self.step_no == self.steps:
            self.done = True
            return False

        for r, policy in zip(robots, self.policies):
            gain = self.gains[r.index]
            best = max(gain, key=lambda z: (gain[z], -int(z)))
            obs = {"time": now, "me": r.pose(), "zone": arena.zone(r.x, r.y),
                   "tokens": tokens, "zones": arena.zones,
                   "zone_centres": self.centres, "zone_gain": gain,
                   "best_zone": best, "worth": self.worths[r.index],
                   "ruleset": self.ruleset, "route": arena.route,
                   "others": [o.pose() for o in robots if o is not r],
                   "arena": arena}
            command = policy.act(obs)
            speed, turn, action = command[:3]
            if r.body:  # a CAD robot; a 4th value is the sideways speed
                move_body(arena, r, robots, speed, turn,
                          command[3] if len(command) > 3 else 0.0)
                push_tokens(arena, r, tokens)
            else:
                move(arena, r, robots, speed, turn)
            if action == "grab":
                grab(r, tokens)
            elif action == "drop":
                drop(r, tokens)
        self.step_no += 1
        return True

    def result(self):
        counts = counts_in_zones(self.arena, self.tokens)
        scores = self.score_now()
        return {"seed": self.seed, "ruleset": self.ruleset, "scores": scores,
                "start_scores": self.start_scores, "zone_tokens": counts,
                "steps": self.steps,
                "winner": (None if len(set(scores)) == 1
                           else scores.index(max(scores)))}


def run_match(arena, policies, seed=0, ruleset="V1", seconds=120.0,
              per_colour=6, log=None, log_every=0.5, scores=None,
              bodies=None):
    """Play one match flat out; returns a dict with each robot's score, the
    tokens per zone and how many steps it took."""
    match = Match(arena, policies, seed, ruleset, seconds, per_colour, log,
                  log_every, scores, bodies)
    while match.step():
        pass
    return match.result()


def move(arena, r, robots, speed, turn):
    speed = max(-MAX_SPEED, min(MAX_SPEED, speed))
    turn = max(-MAX_TURN, min(MAX_TURN, turn))
    r.speed += max(-ACCEL * DT, min(ACCEL * DT, speed - r.speed))
    r.heading = (r.heading + turn * DT + math.pi) % (2 * math.pi) - math.pi
    dx, dy = r.speed * math.cos(r.heading) * DT, r.speed * math.sin(
        r.heading) * DT
    x, y = r.x, r.y
    for nx, ny in ((x + dx, y + dy), (x + dx, y), (x, y + dy)):
        if arena.hits(nx, ny) or any(
                o is not r and math.hypot(nx - o.x, ny - o.y)
                < 2 * ROBOT_RADIUS for o in robots):
            continue
        x, y = nx, ny
        break
    r.vx, r.vy = (x - r.x) / DT, (y - r.y) / DT
    if (x, y) == (r.x, r.y):
        r.speed = 0.0
    r.x, r.y = x, y


def clash(arena, r, robots, x, y, heading):
    """Whether robot r, if at x, y facing heading, is in a wall, out of the
    arena or in another robot."""
    body = r.body
    poly = body.poly(x, y, heading)
    if arena.hits_poly(poly):
        return True
    for o in robots:
        if o is r:
            continue
        far = (body.reach + (o.body.reach if o.body else ROBOT_RADIUS))
        if math.hypot(x - o.x, y - o.y) >= far:
            continue
        other = (o.body.poly(o.x, o.y, o.heading) if o.body
                 else circle_poly(o.x, o.y, ROBOT_RADIUS))
        if polys_overlap(poly, other):
            return True
    return False


def move_body(arena, r, robots, speed, turn, strafe=0.0):
    """move() for a robot with a Body: its own top speed, turn, push and
    drive, and its outline against walls and robots."""
    body = r.body
    top = body.max_speed
    if body.drivetrain == "differential":
        # Each side's wheels turn at most at top: turning takes from going.
        left = speed - turn * body.track / 2
        right = speed + turn * body.track / 2
        scale = max(1.0, abs(left) / top, abs(right) / top)
        speed, turn = speed / scale, turn / scale
        strafe = 0.0
    else:
        # Mecanum: forward, sideways and spin share the wheels' speed.
        demand = abs(speed) + abs(strafe) + abs(turn) * body.spin_reach / 2
        scale = max(1.0, demand / top)
        speed, strafe, turn = speed / scale, strafe / scale, turn / scale
    step = body.accel * DT
    r.speed += max(-step, min(step, speed - r.speed))
    r.side += max(-step, min(step, strafe - r.side))
    heading = (r.heading + turn * DT + math.pi) % (2 * math.pi) - math.pi
    if clash(arena, r, robots, r.x, r.y, heading) and not clash(
            arena, r, robots, r.x, r.y, r.heading):
        heading = r.heading  # no turning into a wall
    r.heading = heading
    c, s = math.cos(heading), math.sin(heading)
    dx = (r.speed * c - r.side * s) * DT
    dy = (r.speed * s + r.side * c) * DT
    x, y = r.x, r.y
    # Slide along a wall: try the whole move, then each axis.
    for nx, ny in ((x + dx, y + dy), (x + dx, y), (x, y + dy)):
        if not clash(arena, r, robots, nx, ny, heading):
            x, y = nx, ny
            break
    r.vx, r.vy = (x - r.x) / DT, (y - r.y) / DT
    if (x, y) == (r.x, r.y):
        r.speed = r.side = 0.0
    r.x, r.y = x, y


def circle_poly(x, y, radius, sides=12):
    return [(x + radius * math.cos(2 * math.pi * i / sides),
             y + radius * math.sin(2 * math.pi * i / sides))
            for i in range(sides)]


def polys_overlap(a, b):
    """Whether two convex outlines overlap (separating axis test)."""
    for poly in (a, b):
        for i in range(len(poly)):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % len(poly)]
            nx, ny = y2 - y1, x1 - x2
            lo_a = min(nx * px + ny * py for px, py in a)
            hi_a = max(nx * px + ny * py for px, py in a)
            lo_b = min(nx * px + ny * py for px, py in b)
            hi_b = max(nx * px + ny * py for px, py in b)
            if hi_a <= lo_b or hi_b <= lo_a:
                return False
    return True


def push_tokens(arena, r, tokens):
    """Pucks the robot's outline runs into are shoved clear of it (a puck
    that would go into a wall stays: the robot is held by it)."""
    poly = r.body.poly(r.x, r.y, r.heading)
    count = len(poly)
    for puck in tokens:
        if math.hypot(puck["x"] - r.x, puck["y"] - r.y) > (
                r.body.reach + PUCK_RADIUS):
            continue
        # The edge the puck is nearest to, as a distance outside it
        # (negative inside); the outline is counter-clockwise.
        best, normal = None, None
        for i in range(count):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % count]
            length = math.hypot(x2 - x1, y2 - y1) or 1e-9
            nx, ny = (y2 - y1) / length, (x1 - x2) / length
            d = (puck["x"] - x1) * nx + (puck["y"] - y1) * ny
            if best is None or d > best:
                best, normal = d, (nx, ny)
        if best < PUCK_RADIUS:
            gap = PUCK_RADIUS - best
            nx, ny = puck["x"] + normal[0] * gap, puck["y"] + normal[1] * gap
            if not arena.hits(nx, ny, PUCK_RADIUS):
                puck["x"], puck["y"] = nx, ny


def grab(r, tokens):
    if len(r.carrying) >= CARRY:
        return
    fx = r.x + math.cos(r.heading) * (r.front + GRAB_REACH / 2)
    fy = r.y + math.sin(r.heading) * (r.front + GRAB_REACH / 2)
    near = [p for p in tokens
            if math.hypot(p["x"] - fx, p["y"] - fy) <= GRAB_REACH]
    if near:
        puck = min(near, key=lambda p: math.hypot(p["x"] - fx, p["y"] - fy))
        tokens.remove(puck)
        r.carrying.append(puck["colour"])


def drop(r, tokens):
    spread = 0.0
    for colour in r.carrying:
        tokens.append({"colour": colour,
                       "x": r.x + math.cos(r.heading + spread) * 0.03,
                       "y": r.y + math.sin(r.heading + spread) * 0.03})
        spread += 2.0
    r.carrying = []


# Many matches

def play(args):
    """One match from a plain tuple, so a process pool can run it."""
    layout, names, seed, ruleset, seconds, per_colour, swap, specs = args
    arena = ARENAS.get(layout) or ARENAS.setdefault(layout, Arena(layout))
    order = list(range(len(names)))
    if swap and seed % 2:
        order.reverse()
    policies = [POLICIES[names[i]]() for i in order]
    bodies = [make_body(specs[i]) for i in order]
    result = run_match(arena, policies, seed, ruleset, seconds, per_colour,
                       bodies=bodies)
    # Report by policy, not by start spot.
    by_policy, started = [None] * len(names), [None] * len(names)
    for spot, i in enumerate(order):
        by_policy[i] = result["scores"][spot]
        started[i] = result["start_scores"][spot]
    result["scores"], result["start_scores"] = by_policy, started
    result["winner"] = (None if len(set(by_policy)) == 1
                        else by_policy.index(max(by_policy)))
    return result


ARENAS = {}


def make_body(spec):
    """A Body from a RobotSpec or its dict, or None."""
    if spec is None:
        return None
    from robogame_sim.robot_cad import RobotSpec
    return Body(spec if isinstance(spec, RobotSpec) else RobotSpec(**spec))


def run_many(layout, names, matches, ruleset="V1", seconds=120.0, seed=1,
             per_colour=6, jobs=1, swap=True, specs=None):
    """Play matches; returns {"matches", "wins", "draws", "mean", "gain", "wall",
    "speedup", "results"}. Seeds run seed, seed + 1, ... and the robots swap
    start spots on odd seeds so a spot's edge cancels out. specs: one
    robot_cad RobotSpec dict (or None for the round robot) per policy."""
    specs = list(specs or []) + [None] * len(names)
    for name in names:
        if name not in POLICIES:
            raise ValueError(f"unknown policy {name!r}; have "
                             f"{', '.join(sorted(POLICIES))}")
    work = [(layout, names, seed + i, ruleset, seconds, per_colour, swap, specs)
            for i in range(matches)]
    start = time.time()
    if jobs > 1:
        from multiprocessing import Pool
        with Pool(jobs) as pool:
            results = pool.map(play, work, chunksize=max(1, matches // (
                jobs * 4)))
    else:
        results = [play(w) for w in work]
    wall = time.time() - start
    wins = [sum(1 for r in results if r["winner"] == i)
            for i in range(len(names))]
    mean = [sum(r["scores"][i] for r in results) / max(1, matches)
            for i in range(len(names))]
    gain = [sum(r["scores"][i] - r["start_scores"][i] for r in results)
            / max(1, matches) for i in range(len(names))]
    return {"matches": matches, "ruleset": ruleset, "policies": list(names),
            "gain": gain, "wins": wins, "draws": matches - sum(wins), "mean": mean,
            "wall": wall,
            "speedup": matches * seconds / wall if wall else float("inf"),
            "results": results}


def summary_text(s):
    lines = [f"{s['matches']} matches, ruleset {s['ruleset']}, in "
             f"{s['wall']:.1f} s ({s['speedup']:.0f}x real time)"]
    for i, name in enumerate(s["policies"]):
        lines.append(f"  robot {i + 1} {name:<8} wins {s['wins'][i]:>5} "
                     f"({100 * s['wins'][i] / s['matches']:.0f}%)  "
                     f"mean score {s['mean'][i]:.1f}  "
                     f"mean gain {s['gain'][i]:+.1f}")
    lines.append(f"  draws {s['draws']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("layout", nargs="?", default="default")
    parser.add_argument("--matches", type=int, default=100)
    parser.add_argument("--ruleset", choices=("V1", "V2"), default="V1")
    parser.add_argument("--policy", default="greedy,random",
                        help="one name per robot, comma separated: "
                        + ", ".join(sorted(POLICIES)))
    parser.add_argument("--seconds", type=float, default=120.0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--tokens", type=int, default=6,
                        help="pucks of each colour")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--robot", default="",
                        help="a saved CAD robot per policy, comma separated "
                        "(- for the round one); see the Robots tab")
    parser.add_argument("--no-swap", action="store_true")
    parser.add_argument("--log", metavar="DIR",
                        help="write match-SEED.jsonl for the first "
                        "--log-matches matches (position, velocity, "
                        "heading, tokens per zone)")
    parser.add_argument("--log-matches", type=int, default=3)
    parser.add_argument("--play", action="store_true",
                        help="open the browser page to watch or play one "
                        "match (the first --policy entry may be human)")
    parser.add_argument("--port", type=int, default=8768,
                        help="with --play, the page's port")
    parser.add_argument("--json", action="store_true",
                        help="print the summary as JSON")
    args = parser.parse_args(argv)
    names = [n.strip() for n in args.policy.split(",") if n.strip()]
    specs = []
    if args.robot:
        from robogame_sim import robot_cad
        try:
            specs = [None if n.strip() in ("", "-")
                     else robot_cad.load(n.strip()).as_dict()
                     for n in args.robot.split(",")]
        except ValueError as error:
            parser.error(str(error))

    if args.play:
        from robogame_sim import sim_server
        if args.policy == "greedy,random":
            names = ["human", "greedy"]
        return sim_server.serve(args.layout, names, args.ruleset,
                                args.seconds, args.seed, args.tokens,
                                args.port, args.log)

    try:
        summary = run_many(args.layout, names, args.matches, args.ruleset,
                           args.seconds, args.seed, args.tokens, args.jobs,
                           not args.no_swap, specs)
    except (ValueError, OSError) as error:
        parser.error(str(error))

    if args.log:
        os.makedirs(args.log, exist_ok=True)
        arena = Arena(args.layout)
        for i in range(min(args.log_matches, args.matches)):
            seed = args.seed + i
            rows = []
            run_match(arena, [POLICIES[n]() for n in names], seed,
                      args.ruleset, args.seconds, args.tokens, log=rows,
                      bodies=[make_body(x) for x in specs])
            with open(os.path.join(args.log, f"match-{seed}.jsonl"),
                      "w") as file:
                file.writelines(json.dumps(row) + "\n" for row in rows)

    summary.pop("results") if args.json else None
    print(json.dumps(summary) if args.json else summary_text(summary))


if __name__ == "__main__":
    main()
