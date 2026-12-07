"""Which robot is which, and whose: CPU or a team's.

Builds on the Vision tab's Robot outlines (vision_outline.py) and the
tag-free tracking (robot_track.py). Each Robot outline the gamemaster
clicks is one robot. Its meta says:

- "role": "cpu" (it drives itself) or "team" (a player drives it);
- "team": the team's name, for a team robot;
- "base": the id of the Base outline it starts on;
- "robot": its Bluetooth number, so a CPU robot can be wiggled.

register() fills these in when a robot is clicked: the base is the Base
outline under it, and a base with an owner ("cpu" or a team's name in
its meta, else the Scoring tab's Base zone under it) gives the robot its
side. The gamemaster can still change them by hand.

robot_track keeps each name from frame to frame. It can still lose a
robot (hidden too long) or mix two up (they touched). Identifier notices
that and the names are put back:

1. By base: a robot in doubt whose starting base holds just one blob is
   that blob (before a match, or a robot put back on its base).
2. By wiggle: a CPU robot in doubt is turned left and right for a moment
   (as Connect robots does, robot_connect.py) and the blob that turned is
   it. Manual robots are never wiggled: a player is driving them.

Places are arena cm; outline points are shares of the picture (u, v).
"""

import math

from robogame_sim import robot_connect, robot_track, token_count

CPU = "cpu"
TEAM = "team"
LOST_S = 1.5        # s; hidden longer than this, a robot is lost
WIGGLE_GAP_S = 5.0  # s between two wiggles of one robot
MIX_CM = 12.0       # two robots closer than this may come apart swapped
WIGGLE_MIN_DEG = robot_connect.WIGGLE_MIN_DEG  # turned this much: wiggled
WIGGLE_MAX_CM = 6.0    # moved further than this, it was driven, not wiggled
MATCH_CM = 8.0      # a blob this near where it was is the same blob
CLEAR = 0.7         # the next best wiggle must turn less than this share


def centre(points):
    xs, ys = zip(*points)
    return sum(xs) / len(xs), sum(ys) / len(ys)


def inside(points, x, y):
    """Whether (x, y) is inside the polygon points (ray casting)."""
    found = False
    for i, (ax, ay) in enumerate(points):
        bx, by = points[i - 1]
        if (ay > y) != (by > y) and \
                x < (bx - ax) * (y - ay) / (by - ay) + ax:
            found = not found
    return found


def side_of(owner):
    """(role, team) from a base's owner: "cpu", a team's name or none."""
    owner = str(owner or "").strip()
    if not owner:
        return None, ""
    if owner.casefold() == CPU:
        return CPU, ""
    return TEAM, owner


def label(meta):
    """What a robot is shown as: CPU, its team's name, or Team."""
    meta = meta or {}
    if meta.get("role") == CPU:
        return "CPU"
    return str(meta.get("team") or "").strip() or "Team"


def base_owner(base, to_cm=None, zones=()):
    """A Base outline's owner: its own, else the Scoring tab's Base zone
    (kind "base", "team" owner) its middle is in. to_cm maps (u, v)
    points to cm."""
    owner = str((base.get("meta") or {}).get("owner") or "").strip()
    if owner or to_cm is None:
        return owner
    (x, y), = to_cm([centre(base["points"])])
    for zone in zones:
        if zone.get("kind") == "base" and zone.get("team") and \
                token_count.inside(list(zone["box"]) + (
                    [zone["angle"]] if zone.get("angle") else []), x, y):
            return zone["team"]
    return ""


def register(outlines, to_cm=None, zones=()):
    """The outlines with each Robot outline's base and side filled in
    where they are not set yet. A robot on a base takes that base; else
    the one base its side owns. A robot with no side set takes its
    base's owner, else Team."""
    bases = [o for o in outlines if o["kind"] == "base"]
    owners = {b["id"]: base_owner(b, to_cm, zones) for b in bases}
    out = []
    for item in outlines:
        if item["kind"] != "robot":
            out.append(item)
            continue
        meta = dict(item.get("meta") or {})
        if meta.get("base") not in owners:
            meta.pop("base", None)
            u, v = centre(item["points"])
            under = next((b["id"] for b in bases
                          if inside(b["points"], u, v)), None)
            if under is not None:
                meta["base"] = under
        if meta.get("role") not in (CPU, TEAM):
            role, team = side_of(owners.get(meta.get("base")))
            meta["role"] = role or TEAM
            if team and not meta.get("team"):
                meta["team"] = team
        if "base" not in meta:
            side = (CPU, "") if meta["role"] == CPU \
                else (TEAM, meta.get("team", ""))
            mine = [b for b, owner in owners.items()
                    if owner and side_of(owner) == side]
            if len(mine) == 1:
                meta["base"] = mine[0]
        if meta["role"] == CPU:
            meta.pop("team", None)
        out.append(dict(item, meta=meta))
    return out


def side(name, meta=None):
    """One robot's {"name", "role", "team", "label", "base", "robot"}
    from its outline's name and meta."""
    meta = meta or {}
    number = meta.get("robot")
    try:
        number = int(number) if number not in (None, "") else None
    except (TypeError, ValueError):
        number = None
    cpu = meta.get("role") == CPU
    return {"name": name, "role": CPU if cpu else TEAM,
            "team": "" if cpu else str(meta.get("team") or ""),
            "label": label(meta), "base": meta.get("base"),
            "robot": number}


def robots(outlines):
    """{robot outline id: side(...)} for the Robot outlines."""
    return {item["id"]: side(item.get("name", item["id"]), item.get("meta"))
            for item in outlines if item["kind"] == "robot"}


def by_bases(doubt, roles, blobs, bases_cm):
    """Places for the robots in doubt from their starting bases:
    {name: (x_cm, y_cm)} for each whose base (bases_cm: {base id: cm
    points}) holds exactly one blob that no other base's robot claims."""
    places = {}
    for name in doubt:
        base = (roles.get(name) or {}).get("base")
        points = bases_cm.get(base)
        if not points:
            continue
        there = [b for b in blobs if inside(points, b["x"], b["y"])]
        if len(there) == 1:
            places[name] = (there[0]["x"], there[0]["y"])
    taken = {}
    for name, place in places.items():
        taken.setdefault(place, []).append(name)
    return {name: place for name, place in places.items()
            if len(taken[place]) == 1}


def axis_turn(a, b):
    """How far a blob's axis turned, 0 to 90 degrees (axes are 0 to 180)."""
    gap = abs(a - b) % 180.0
    return min(gap, 180.0 - gap)


def elongated(blob):
    return blob.get("axis") is not None and \
        blob["long"] >= robot_track.SQUARE * max(blob["short"], 1e-6)


def wiggle_match(before, during, after=()):
    """The blob that turned in place between before and during (or
    after), as {"x", "y"} where it is at the end, or None when none did
    or two did about as much (not sure which). Blobs are robot_track's
    {"x", "y", "axis", "long", "short"} in cm."""
    turned = []
    for old in before:
        best = 0.0
        for snapshot in (during, after):
            near = min(snapshot, default=None, key=lambda b: math.hypot(
                b["x"] - old["x"], b["y"] - old["y"]))
            if near is None:
                continue
            moved = math.hypot(near["x"] - old["x"], near["y"] - old["y"])
            if moved > MATCH_CM or not (elongated(old) and elongated(near)):
                continue
            if moved <= WIGGLE_MAX_CM:
                best = max(best, axis_turn(old["axis"], near["axis"]))
        if best >= WIGGLE_MIN_DEG:
            turned.append((best, old))
    if not turned:
        return None
    turned.sort(key=lambda t: -t[0])
    if len(turned) > 1 and turned[1][0] >= CLEAR * turned[0][0]:
        return None
    old = turned[0][1]
    last = after or during
    near = min(last, key=lambda b: math.hypot(b["x"] - old["x"],
                                              b["y"] - old["y"]))
    return {"x": near["x"], "y": near["y"]}


class Identifier:
    """Which robots' names are in doubt, and how each was last known:
    "tracked" (followed since it was clicked or put right), "base" or
    "wiggle" (put right that way), or "unsure" (lost or mixed up, not
    put right yet)."""

    def __init__(self, lost_s=LOST_S, mix_cm=MIX_CM):
        self.lost_s = lost_s
        self.mix_cm = mix_cm
        self.how = {}
        self.why = {}
        self.hidden_since = {}
        self.touching = set()
        self.partners = {}  # name: the robots it touched since it was sure

    def update(self, rows, now):
        """Takes the tracker's rows. Gives the names in doubt that can be
        put right now: those clear of the others."""
        names = {r["name"] for r in rows}
        for table in (self.how, self.why, self.hidden_since, self.partners):
            for name in list(table):
                if name not in names:
                    del table[name]
        for row in rows:
            name = row["name"]
            self.how.setdefault(name, "tracked")
            if row["seen"]:
                self.hidden_since.pop(name, None)
            else:
                since = self.hidden_since.setdefault(name, now)
                if now - since > self.lost_s:
                    self.doubt(name, "lost")
        close = set()
        for i, a in enumerate(rows):
            for b in rows[i + 1:]:
                if math.hypot(a["x_cm"] - b["x_cm"],
                              a["y_cm"] - b["y_cm"]) < self.mix_cm:
                    close.update((a["name"], b["name"]))
                    self.partners.setdefault(a["name"], set()).add(b["name"])
                    self.partners.setdefault(b["name"], set()).add(a["name"])
        # Two that touched are in doubt once they come apart.
        for name in self.touching - close:
            if name in names:
                self.doubt(name, "touched another robot")
        self.touching = close
        return [r["name"] for r in rows if self.how[r["name"]] == "unsure"
                and r["name"] not in close]

    def doubt(self, name, why):
        self.how[name] = "unsure"
        self.why[name] = why

    def settle(self, name, how):
        """name was put right by how. If it had touched just one robot,
        and that one just it, the two were swapped back together, so
        that one is right too."""
        partners = self.partners.pop(name, set())
        self.how[name] = how
        self.why.pop(name, None)
        self.hidden_since.pop(name, None)
        if len(partners) == 1:
            other, = partners
            if self.how.get(other) == "unsure" and \
                    self.partners.get(other) == {name}:
                self.settle(other, how)

    def state(self, name):
        return self.how.get(name, "tracked"), self.why.get(name, "")
