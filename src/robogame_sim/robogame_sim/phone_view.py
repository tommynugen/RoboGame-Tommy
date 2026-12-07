"""The phones' live view of the arena, after the QR sign-up (teams.py).

A team's phone, once signed up, and a spectator's phone (the Teams tab's
second QR code, no team) open /live on the sign-up server. It shows the
arena as a drawn map or as the overhead camera's picture, whichever the
Gamemaster picks, with labels for:

- tokens: each token the camera counts, in its colour;
- own: the team's own robot (a Robot outline whose team is this team);
- others: every other robot, CPU or another team's;
- scores: every team's score, own team marked.

Each label has an on/off switch for everyone, and any team (or the
spectators, as one group) can be given its own on or off for each,
which wins over the switch for everyone. What a switch hides is left
out of what the phone is sent, not just hidden on the page.

The host PC may be slow, so nothing here is per phone that need not be:
the map is built at most MAP_HZ times a second and the video is one
small JPEG (VIDEO_WIDTH px wide, VIDEO_FPS a second at most) shared by
every phone. A switch change wakes every phone's stream at once.
"""

import copy
import json
import threading
import time

try:
    import cv2
    import numpy as np
except ImportError:  # no video and no camera places; the map still works
    cv2 = np = None

MODES = ("map", "video")
LABELS = ("tokens", "own", "others", "scores")
SPECTATOR = "spectator"  # the override key for every spectator phone
MAP_HZ = 4  # map rebuilds a second, at most
VIDEO_WIDTH = 480  # px, the phones' picture
VIDEO_FPS = 6  # pictures a second, at most
VIDEO_QUALITY = 55  # JPEG quality, 10 to 95
MAX_ITEMS = 200  # tokens or robots sent, at most


def clean_show(given, partial=False):
    """{label: True or False} from given, for the known labels. partial
    keeps only those given; else the missing ones are on."""
    if not isinstance(given, dict):
        raise ValueError("show is {label: true or false}")
    clean = {}
    for key, value in given.items():
        if key not in LABELS:
            raise ValueError(f"{key!r} is not one of {', '.join(LABELS)}")
        if not isinstance(value, bool):
            raise ValueError(f"{key} is true or false")
        clean[key] = value
    if not partial:
        clean = {key: clean.get(key, True) for key in LABELS}
    return clean


class PhoneView:
    """The Gamemaster's switches for the phones' live view: the mode, a
    switch for everyone per label, and overrides per team id (or
    SPECTATOR). version counts up at each change; changed wakes those
    waiting on it."""

    def __init__(self):
        self.mode = "map"
        self.show = {key: True for key in LABELS}
        self.overrides = {}  # team id or SPECTATOR: {label: bool}
        self.version = 0
        self.changed = threading.Condition()

    def load(self, saved):
        """From teams.json's "phone" entry; bad parts are left out."""
        if not isinstance(saved, dict):
            return
        if saved.get("mode") in MODES:
            self.mode = saved["mode"]
        try:
            self.show = clean_show(saved.get("show", {}))
        except ValueError:
            pass
        overrides = saved.get("overrides", {})
        if isinstance(overrides, dict):
            for key, given in overrides.items():
                try:
                    clean = clean_show(given, partial=True)
                except ValueError:
                    continue
                if clean:
                    self.overrides[str(key)] = clean

    def saved(self):
        return {"mode": self.mode, "show": dict(self.show),
                "overrides": copy.deepcopy(self.overrides)}

    def settings_for(self, team):
        """The labels shown to team (an id, or None for a spectator):
        {label: bool}, an override winning over the switch for everyone.
        A spectator has no robot of its own."""
        key = team if team is not None else SPECTATOR
        shown = dict(self.show, **self.overrides.get(key, {}))
        if team is None:
            shown["own"] = False
        return shown

    def change(self, body, teams=()):
        """Sets {"mode"}, {"show": {label: bool}} for everyone, or with
        "team" (a team id in teams, or SPECTATOR) that one's overrides:
        a label true or false overrides, null goes back to everyone's.
        Returns a line saying what changed."""
        if not isinstance(body, dict):
            raise ValueError("send a JSON object")
        said = []
        mode = body.get("mode")
        if mode is not None and mode not in MODES:
            raise ValueError("mode is map or video")
        team = body.get("team")
        show = body.get("show")
        if team is not None:
            if team != SPECTATOR and team not in teams:
                raise ValueError("no such team")
            if not isinstance(show, dict):
                raise ValueError("show is {label: true, false or null}")
            unset = [key for key, value in show.items() if value is None]
            for key in unset:
                if key not in LABELS:
                    raise ValueError(f"{key!r} is not one of "
                                     f"{', '.join(LABELS)}")
            given = clean_show({k: v for k, v in show.items()
                                if v is not None}, partial=True)
        elif show is not None:
            given = clean_show(show, partial=True)
        with self.changed:
            if mode is not None and mode != self.mode:
                self.mode = mode
                said.append(f"phones show the {mode}")
            if team is not None:
                mine = dict(self.overrides.get(team, {}))
                for key in unset:
                    mine.pop(key, None)
                mine.update(given)
                if mine:
                    self.overrides[team] = mine
                else:
                    self.overrides.pop(team, None)
                said.append("own switches " + (", ".join(
                    f"{k} {'on' if v else 'off'}" for k, v in mine.items())
                    or "back to everyone's"))
            elif show is not None:
                self.show.update(given)
                said.append(", ".join(f"{k} {'on' if v else 'off'}"
                                      for k, v in given.items())
                            + " for everyone")
            self.version += 1
            self.changed.notify_all()
        return "; ".join(said)

    def forget(self, team):
        """Drops a removed team's overrides."""
        with self.changed:
            if self.overrides.pop(team, None) is not None:
                self.version += 1
                self.changed.notify_all()

    def poke(self):
        """Wakes the phones' streams, for a change that is not a switch
        (scores, the timer, a team's name)."""
        with self.changed:
            self.version += 1
            self.changed.notify_all()

    def wait(self, version, timeout):
        """Waits up to timeout s for a version after version; gives the
        version now."""
        with self.changed:
            self.changed.wait_for(lambda: self.version != version, timeout)
            return self.version


def for_phone(view, arena, scores, team, team_name):
    """What one phone is sent: the mode, its switches, and the parts of
    arena (from arena_map) and scores (teams' [{"id", "name", "score"}])
    its switches allow. team is its team id, None for a spectator."""
    shown = view.settings_for(team)
    out = {"mode": view.mode, "show": shown,
           "who": {"team": team, "name": team_name,
                   "spectator": team is None}}
    arena = arena or {}
    out["arena"] = {key: arena.get(key) for key in
                    ("arena_cm", "floor", "zones", "frame", "camera")}
    out["tokens"] = list(arena.get("tokens", ())) if shown["tokens"] else []
    robots = []
    mine = (team_name or "").casefold()
    for robot in arena.get("robots", ()):
        own = bool(mine) and robot.get("team", "").casefold() == mine
        if (own and shown["own"]) or (not own and shown["others"]):
            robots.append(dict(robot, own=own))
    out["robots"] = robots
    out["scores"] = [{"name": s["name"], "score": s["score"],
                      "own": s["id"] == team} for s in scores] \
        if shown["scores"] else []
    return out


def _round(value, places=1):
    return None if value is None else round(float(value), places)


def arena_map(vision, config, zone_box, corners_of):
    """The arena now, in cm, for the phones: its side, the floor outline,
    the zones, the tokens and the robots, each with u, v (shares of the
    picture) as well when the camera knows where the arena is.
    vision is vision.Vision, config scoring.py's match settings,
    zone_box and corners_of scoring.zone_box and token_count.corners_of."""
    side = vision.settings["arena_cm"]
    matrix, size = vision.view_matrix, vision.frame_size
    live = dict(vision.live_zones or {})
    zones = []
    for zone in config.get("zones", ()):
        box = live.get(zone["id"]) or zone_box(zone)
        zones.append({"name": zone["name"], "kind": zone["kind"],
                      "team": zone.get("team", ""),
                      "multiplier": zone["multiplier"],
                      "corners": [[_round(x), _round(y)]
                                  for x, y in corners_of(box)]})
    tokens = [{"colour": t["colour"], "x_cm": t["x_cm"], "y_cm": t["y_cm"]}
              for t in list(vision.token_found)[:MAX_ITEMS]]
    robots = []
    for row in vision.robot_rows()[:MAX_ITEMS]:
        robots.append({"name": row.get("title") or row["name"],
                       "label": row.get("label", ""),
                       "team": row.get("team", ""),
                       "cpu": row.get("role") == "cpu",
                       "x_cm": _round(row["x_cm"]), "y_cm": _round(row["y_cm"]),
                       "heading_deg": _round(row.get("heading_deg"), 0)})
    floor = None
    if matrix is not None and size is not None and np is not None:
        outline = next((o["points"] for o in vision.live_outlines()
                        if o.get("kind") == "floor"), None)
        if outline:
            floor = [[_round(x), _round(y)] for x, y in _transform(
                matrix, [(u * size[0], v * size[1]) for u, v in outline])]
        back = np.linalg.inv(np.asarray(matrix, np.float64))
        points = [(t["x_cm"], t["y_cm"]) for t in tokens] + \
            [(r["x_cm"], r["y_cm"]) for r in robots]
        if points:
            for item, (x, y) in zip(tokens + robots,
                                    _transform(back, points)):
                item["u"] = round(x / size[0], 4)
                item["v"] = round(y / size[1], 4)
        for zone in zones:
            zone["uv"] = [[round(x / size[0], 4), round(y / size[1], 4)]
                          for x, y in _transform(back, zone["corners"])]
    return {"arena_cm": side, "floor": floor, "zones": zones,
            "tokens": tokens, "robots": robots,
            "frame": list(size) if size else None,
            "camera": bool(vision.running.is_set())}


def _transform(matrix, points):
    array = np.array([points], dtype=np.float64)
    return [tuple(map(float, p)) for p in
            cv2.perspectiveTransform(array, np.asarray(matrix, np.float64))[0]]


class MapCache:
    """build() at most hz times a second, however many phones ask."""

    def __init__(self, build, hz=MAP_HZ, clock=time.monotonic):
        self.build = build
        self.every = 1.0 / hz
        self.clock = clock
        self.lock = threading.Lock()
        self.at = None
        self.value = None

    def get(self):
        with self.lock:
            now = self.clock()
            if self.at is None or now - self.at >= self.every:
                try:
                    self.value = self.build()
                except Exception:  # a camera hiccup: keep the last map
                    pass
                self.at = now
            return self.value


class SmallVideo:
    """The overhead camera's clean picture, VIDEO_WIDTH px wide, at most
    VIDEO_FPS a second, made once for every phone. vision is
    vision.Vision."""

    def __init__(self, vision, width=VIDEO_WIDTH, fps=VIDEO_FPS,
                 quality=VIDEO_QUALITY):
        self.vision = vision
        self.width = width
        self.every = 1.0 / fps
        self.quality = quality
        self.lock = threading.Lock()
        self.number = 0  # counts the small pictures made
        self.made_at = 0.0
        self.jpeg = None
        self.source = None  # the camera frame number it was made from

    def next(self, after, timeout=2.0):
        """The next small picture after number after: (number, jpeg), or
        (after, None) when the camera is off or gave none in time."""
        if cv2 is None:
            return after, None
        wait = self.every - (time.monotonic() - self.made_at)
        if self.number != after and self.jpeg is not None and wait > 0:
            return self.number, self.jpeg
        if wait > 0:
            time.sleep(wait)
        vision = self.vision
        with self.lock:
            if self.number != after and \
                    time.monotonic() - self.made_at < self.every:
                return self.number, self.jpeg  # another phone made it
            with vision.new_frame:
                vision.new_frame.wait_for(
                    lambda: vision.frame_number != self.source
                    or not vision.running.is_set(), timeout)
                frame, number = vision.raw, vision.frame_number
            if frame is None or number == self.source or \
                    not vision.running.is_set():
                return after, None
            height, width = frame.shape[:2]
            if width > self.width:
                frame = cv2.resize(frame, (self.width,
                                           round(height * self.width / width)),
                                   interpolation=cv2.INTER_AREA)
            ok, jpeg = cv2.imencode(".jpg", frame,
                                    [cv2.IMWRITE_JPEG_QUALITY, self.quality])
            if not ok:
                return after, None
            self.jpeg, self.source = jpeg.tobytes(), number
            self.number += 1
            self.made_at = time.monotonic()
            return self.number, self.jpeg


def event(data):
    """One server-sent event carrying data as JSON."""
    return f"data: {json.dumps(data, separators=(',', ':'))}\n\n".encode()
