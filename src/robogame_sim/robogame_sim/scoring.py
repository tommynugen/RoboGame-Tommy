"""The Gamemaster's Scoring tab: one screen to run a match on game day.

It puts together what the other tabs already have: the Vision tab's
camera and token counter (vision.py, token_count.py) and the Teams tab's
match timer and scores (teams.py). What it adds:

- Match settings, kept in one file (match.json, next to teams.json) so the
  game's rules can change with no code edits: the match length, each token
  colour's value (and its colour ranges, set by clicking a token on the
  camera picture), each zone's multiplier, the AprilTag it follows and the
  team it belongs to. Teams' ruleset "Zones" scores by these:

      score = sum over zones and colours of count x value x multiplier

  counting only the zones and colours that belong to the team or to no
  team. Points added or taken by hand go on top.
- The arena set up on the camera picture itself, with or without tags:
  its corners 1 to 4 clicked in order and dragged, and zones 1 to 3,
  bases and other areas (2x, decoy, no-score) as boxes that are dragged,
  stretched by their corners and turned. The corner tags are used while
  seen, unless the corners were placed by hand: what is placed by hand
  wins until Reset to tags. A zone with a tag moves with it while the
  camera sees it, unless it was dragged by hand.
- Undo and redo of the settings, and named presets of a whole arena set
  up, saved beside match.json, to load again.
- Counts by hand: a switch that stops the camera's count, so each zone's
  tokens are tapped up and down on the picture (the fallback if the
  camera cannot see well enough).
- A CSV for each match, written as it runs: the time left, each team's
  score and points by hand, the tokens of each colour in each zone, and
  any robot tags' places, heading and speed. A row each log_seconds, and
  one at start, pause, the buzzer and reset.
- The final results once time is up: teams by score, frozen.
- A self-test of the camera, tags, colours, timer and log folder that says
  plainly what is wrong and what to do.
- A printable sheet of the arena's AprilTags: corners, zones and bases.

Nothing here needs the internet.
"""

import copy
import csv
import datetime
import json
import math
import os
import re
import threading
import time
from html import escape

from robogame_sim import phone_view, teams as teams_tab, token_count
from robogame_sim import vision as vision_tab, vision_outline

try:
    import cv2
    import numpy as np
except ImportError:  # the self-test says so
    cv2 = np = None

HERE = os.path.dirname(os.path.realpath(__file__))
PAGE = os.path.join(HERE, "scoring.html")
FILE_NAME = "match.json"
PRESETS_NAME = "match-presets.json"
# The floor lock's reference picture, kept beside match.json so the lock
# holds over a restart.
REFERENCE_NAME = "floor-reference.npz"
MAX_PRESETS = 40
MAX_UNDO = 60
# Changes to the same thing this close together are one step to undo
# (a slider dragged, a box nudged).
MERGE_SECONDS = 1.5
LOG_DIR = "matches"
LOG_NAME = re.compile(r"^match-[0-9-]+\.csv$")
MAX_ZONES = 16
MAX_NAME = 24
MAX_VALUE = 1000  # a token's value, either way
MAX_MULTIPLIER = 100  # a zone's, either way
# What a box on the arena is. Areas are checked before zones and bases,
# so a no-score patch inside a zone takes its tokens out of it.
KINDS = ("zone", "base", "double", "decoy", "noscore")
KIND_NAMES = {"zone": "Zone", "base": "Base", "double": "2x area",
              "decoy": "Decoy", "noscore": "No-score"}
AREAS = ("double", "decoy", "noscore")
KIND_MULTIPLIER = {"zone": 1, "base": 1, "double": 2, "decoy": 0,
                   "noscore": 0}
RANGE_KEYS = ("hue_min", "hue_max", "sat_min", "val_min")
# Camera names that are a laptop's own camera, not the arena's USB one.
BUILT_IN = re.compile(r"integrated|built-?in|internal|facetime", re.I)


def colour(ranges, value, team=""):
    return dict(ranges, value=value, team=team)


# Placeholders until the game's rules say otherwise; all set on the tab.
DEFAULTS = {
    "match_seconds": teams_tab.DEFAULT_MATCH_SECONDS,
    # A device number, "auto" (the USB camera if there is one), "test" or
    # "test-notags".
    "camera": "auto",
    "colours": {
        name: colour(token_count.DEFAULT_COLOURS[name], value)
        for name, value in (("red", 3), ("blue", 2), ("yellow", 1),
                            ("green", 1))},
    # In list order: a token in two zones at once counts in the first.
    "zones": [
        {"id": "1", "name": "Zone 1", "kind": "zone", "multiplier": 1,
         "team": "", "tag": 10, "box": [8, 41, 38, 71], "offset": [0, 0]},
        {"id": "2", "name": "Zone 2", "kind": "zone", "multiplier": 2,
         "team": "", "tag": 11, "box": [41, 41, 71, 71], "offset": [0, 0]},
        {"id": "3", "name": "Zone 3", "kind": "zone", "multiplier": 3,
         "team": "", "tag": 12, "box": [74, 41, 104, 71], "offset": [0, 0]},
        {"id": "B1", "name": "Base 1", "kind": "base", "multiplier": 1,
         "team": "", "tag": 20, "box": [4, 83, 29, 108], "offset": [0, 0]},
        {"id": "B2", "name": "Base 2", "kind": "base", "multiplier": 1,
         "team": "", "tag": 21, "box": [83, 4, 108, 29], "offset": [0, 0]},
    ],
    # The arena's corners 1 to 4 placed by hand on the picture, as shares
    # of its width and height, or None for the corner tags (or the whole
    # picture when they are not seen).
    "corners": None,
    # Outlines placed with the Vision tab's hover-and-click tool (floor of
    # any shape, zones, bases, tokens, robots), in [u, v] picture shares.
    "outlines": [],
    "min_area": token_count.DEFAULTS["min_area"],
    "max_area": token_count.DEFAULTS["max_area"],
    # Counts are each zone and colour's median over this many frames.
    "smooth_frames": 9,
    # A CSV row this often while a match runs, s.
    "log_seconds": 1.0,
    # The printed tags' black square, cm.
    "tag_cm": 8.0,
}


def config_file():
    return os.path.join(os.path.dirname(teams_tab.teams_file()), FILE_NAME)


def presets_file(path):
    """Where the presets go: beside the settings file, or None."""
    return os.path.join(os.path.dirname(path), PRESETS_NAME) if path \
        else None


def log_folder():
    return os.path.join(os.path.dirname(teams_tab.teams_file()), LOG_DIR)


def number(value, what, low, high, kind=float):
    if isinstance(value, bool):
        raise ValueError(f"{what} is a number")
    try:
        value = kind(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} is a number") from None
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{what} is a number")
    if not low <= value <= high:
        raise ValueError(f"{what} is {low} to {high}")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value


def name_text(value, what, empty=False):
    text = " ".join(str(value if value is not None else "").split())
    if not text and not empty:
        raise ValueError(f"give the {what} a name")
    if len(text) > MAX_NAME:
        raise ValueError(f"keep the {what} to {MAX_NAME} letters")
    return text


def check_colour(name, given):
    if not teams_tab.COLOUR.match(name):
        raise ValueError(f"{name!r}: a colour is one word, 3 to 20 letters")
    if not isinstance(given, dict):
        raise ValueError(f"{name}: give its value and colour ranges")
    out = token_count.check_colour(name, given)
    out["value"] = number(given.get("value", 1), f"{name}'s value",
                          -MAX_VALUE, MAX_VALUE)
    out["team"] = name_text(given.get("team", ""), "team", empty=True)
    return out


def check_zone(given, index):
    if not isinstance(given, dict):
        raise ValueError("a zone is {id, name, multiplier, box, ...}")
    zone_id = str(given.get("id", "")).strip()
    if not token_count.ZONE_ID.match(zone_id):
        raise ValueError(f"zone {index + 1}: its id is letters, digits, "
                         "spaces, _ and -")
    name = name_text(given.get("name") or f"Zone {zone_id}", "zone")
    kind = given.get("kind", "zone")
    if kind not in KINDS:
        raise ValueError(f"{name}: kind is one of {', '.join(KINDS)}")
    tag = given.get("tag")
    if tag in ("", None):
        tag = None
    else:
        tag = number(tag, f"{name}'s tag", 0, token_count.MAX_TAG, int)
        if tag in vision_tab.CORNER_TAGS:
            raise ValueError(f"{name}: tags 1 to 4 are the arena's corners")
    offset = given.get("offset", [0, 0])
    link = token_count.check_link(name, {"tag": tag or 0, "offset": offset})
    angle = number(given.get("angle", 0) or 0, f"{name}'s turn", -360, 360)
    angle = round((angle + 180) % 360 - 180, 1)
    hand = given.get("hand", False)
    if not isinstance(hand, bool):
        raise ValueError(f"{name}: hand is true or false")
    box = given.get("box")
    if isinstance(box, list) and len(box) == 5:  # the turn given in it
        box, angle = box[:4], round(float(box[4]), 1)
    return {"id": zone_id, "name": name, "kind": kind,
            "multiplier": number(given.get("multiplier",
                                           KIND_MULTIPLIER[kind]),
                                 f"{name}'s multiplier", -MAX_MULTIPLIER,
                                 MAX_MULTIPLIER),
            "team": name_text(given.get("team", ""), "team", empty=True),
            "tag": tag,
            "box": token_count.check_zone(name, box)[:4],
            "angle": int(angle) if float(angle).is_integer() else angle,
            "hand": hand,
            "offset": link["offset"]}


def check_corners(value):
    """The arena's corners placed by hand: four [x, y] shares of the
    picture (a little off it is fine) going round the arena, or None."""
    if value is None:
        return None
    try:
        points = [[float(u), float(v)] for u, v in value]
    except (TypeError, ValueError):
        raise ValueError("corners are four [x, y] points") from None
    if len(points) != 4:
        raise ValueError("corners are four [x, y] points")
    for u, v in points:
        if not (math.isfinite(u) and math.isfinite(v)
                and -0.5 <= u <= 1.5 and -0.5 <= v <= 1.5):
            raise ValueError("a corner is too far off the picture")
    turns = []
    for i in range(4):
        (ax, ay), (bx, by), (cx, cy) = (points[i], points[(i + 1) % 4],
                                        points[(i + 2) % 4])
        turns.append((bx - ax) * (cy - by) - (by - ay) * (cx - bx))
    if not (all(t > 0 for t in turns) or all(t < 0 for t in turns)):
        raise ValueError("the corners cross over: place them 1 to 4 going "
                         "round the arena")
    area = abs(sum(points[i][0] * points[(i + 1) % 4][1]
                   - points[(i + 1) % 4][0] * points[i][1]
                   for i in range(4))) / 2
    if area < 0.01:
        raise ValueError("the corners are too close together")
    return [[round(u, 4), round(v, 4)] for u, v in points]


def clean_config(asked, config):
    """config with the keys asked changed, checked. Raises ValueError
    naming the first bad one."""
    out = copy.deepcopy(config)
    for key, value in asked.items():
        if key == "match_seconds":
            out[key] = teams_tab.parse_duration(value, strict=True)
        elif key == "camera":
            value = str(value).strip()
            if not (value in ("auto", "test", "test-notags")
                    or value.isdigit()
                    or value.startswith(("/dev/", "http://", "https://",
                                         "rtsp://"))):
                raise ValueError("camera is auto, test, test-notags, a "
                                 "number, a /dev/video path or a URL")
            out[key] = value
        elif key == "colours":
            if not isinstance(value, dict) or not value:
                raise ValueError("give at least one token colour")
            out[key] = {str(name).strip().lower(): check_colour(
                str(name).strip().lower(), given)
                for name, given in value.items()}
        elif key == "zones":
            if not isinstance(value, list):
                raise ValueError("zones should be a list")
            if len(value) > MAX_ZONES:
                raise ValueError(f"keep to {MAX_ZONES} zones")
            zones = [check_zone(zone, i) for i, zone in enumerate(value)]
            ids, tags = set(), set()
            for zone in zones:
                if zone["id"] in ids:
                    raise ValueError(f"two zones are called {zone['id']}")
                ids.add(zone["id"])
                if zone["tag"] is not None:
                    if zone["tag"] in tags:
                        raise ValueError(f"tag {zone['tag']} is on two "
                                         "zones")
                    tags.add(zone["tag"])
            out[key] = zones
        elif key == "corners":
            out[key] = check_corners(value)
        elif key == "outlines":
            out[key] = vision_outline.clean_outlines(value)
        elif key in ("min_area", "max_area"):
            out[key] = number(value, key, 0.1, 1000)
        elif key == "smooth_frames":
            out[key] = number(value, key, 1, 60, int)
        elif key == "log_seconds":
            out[key] = number(value, key, 0.2, 60)
        elif key == "tag_cm":
            out[key] = number(value, key, 2, 30)
        else:
            raise ValueError(f"no match setting {key}")
    if out["max_area"] < out["min_area"]:
        raise ValueError("max_area is under min_area")
    return out


def load_config(path):
    """The settings saved in path over the defaults, and a note when the
    file could not be read (the defaults are used then)."""
    config = copy.deepcopy(DEFAULTS)
    if not path or not os.path.exists(path):
        return config, None
    try:
        with open(path) as file:
            saved = json.load(file)
        if not isinstance(saved, dict):
            raise ValueError("it is not a JSON object")
        known = {k: v for k, v in saved.items() if k in DEFAULTS}
        return clean_config(known, config), None
    except (OSError, ValueError) as error:
        return config, f"could not read {path}, so the defaults are used: " \
                       f"{error}"


def zone_box(zone):
    """A zone's box in token_count's form: with its turn when it has one."""
    return list(zone["box"]) + ([zone["angle"]] if zone.get("angle") else [])


def checked_order(zones):
    """The zones in the order a token is looked for in them: areas (2x,
    decoy, no-score) first, then the rest, each in list order."""
    return [z for z in zones if z["kind"] in AREAS] + \
        [z for z in zones if z["kind"] not in AREAS]


def token_config(config):
    """The settings in token_count's form, for the Vision tab's counter.
    A zone dragged by hand stops following its tag."""
    zones = checked_order(config["zones"])
    return {"colours": {name: {k: c[k] for k in RANGE_KEYS}
                        for name, c in config["colours"].items()},
            "zones": {z["id"]: zone_box(z) for z in zones},
            "tags": {z["id"]: {"tag": z["tag"], "offset": list(z["offset"])}
                     for z in zones
                     if z["tag"] is not None and not z.get("hand")},
            "min_area": config["min_area"], "max_area": config["max_area"]}


def owns(owner, team):
    return not owner or owner.casefold() == team.casefold()


def team_points(config, counts, team):
    """Team team's points from the tokens in the zones: count x value x
    multiplier over the zones and colours that are the team's or no
    team's."""
    total = 0
    for zone in config["zones"]:
        if not owns(zone["team"], team):
            continue
        for name, count in counts.get(zone["id"], {}).items():
            token = config["colours"].get(name)
            if token is None or not owns(token["team"], team):
                continue
            total += count * token["value"] * zone["multiplier"]
    return round(total, 4)


def breakdown(config, counts):
    """Each zone's tokens and points (count x value x multiplier, whoever
    they are for)."""
    rows = []
    for zone in config["zones"]:
        row = counts.get(zone["id"], {})
        points = sum(count * config["colours"][name]["value"]
                     for name, count in row.items()
                     if name in config["colours"]) * zone["multiplier"]
        rows.append({"id": zone["id"], "name": zone["name"],
                     "kind": zone["kind"], "team": zone["team"],
                     "multiplier": zone["multiplier"],
                     "counts": {name: row.get(name, 0)
                                for name in config["colours"]},
                     "points": round(points, 4)})
    return rows


def ranked(teams):
    """[{name, score, adjust}] best first, each with its place (ties
    share one)."""
    order = sorted(teams, key=lambda t: -(t["score"] or 0))
    out, place = [], 0
    for index, team in enumerate(order):
        if index == 0 or (team["score"] or 0) != (order[index - 1]["score"]
                                                   or 0):
            place = index + 1
        out.append(dict(team, place=place))
    return out


def bounds(zone):
    """The square round a zone's box, turned or not, in cm."""
    points = token_count.corners_of(zone_box(zone))
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def overlaps(zones):
    """Pairs of zone names whose boxes overlap (by the squares round
    them, for turned ones), the one that counts a token in both first.
    An area inside a zone or base is meant to be, so not given."""
    pairs = []
    order = checked_order(zones)
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            if (a["kind"] in AREAS) != (b["kind"] in AREAS):
                continue
            ax0, ay0, ax1, ay1 = bounds(a)
            bx0, by0, bx1, by1 = bounds(b)
            if ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1:
                pairs.append((a["name"], b["name"]))
    return pairs


def pick_camera(cameras):
    """The arena camera from the list: a USB one over the laptop's own,
    and the last one when it cannot tell. None with none."""
    real = [c for c in cameras if not c["source"].startswith("test")]
    if not real:
        return None
    usb = [c for c in real if not BUILT_IN.search(c["name"])]
    return (usb or real)[-1]["source"]


def new_id(zones, kind):
    """A free id for a new box: 1, 2, 3... for zones, B1, B2... for
    bases, and A1, A2... for other areas."""
    prefix = {"zone": "", "base": "B"}.get(kind, "A")
    taken = {z["id"] for z in zones}
    number = 1
    while f"{prefix}{number}" in taken:
        number += 1
    return f"{prefix}{number}"


def new_name(zones, kind):
    """A name for a new box of kind: Zone 4, Base 3, 2x area 2..."""
    base = KIND_NAMES[kind]
    taken = {z["name"] for z in zones}
    if kind in AREAS and base not in taken:
        return base
    number = sum(1 for z in zones if z["kind"] == kind) + 1
    while f"{base} {number}" in taken:
        number += 1
    return f"{base} {number}"


class MatchLog:
    """One match's CSV. Columns are added as they turn up (a team that
    signs up late, a robot tag first seen); the file is written again
    whole when they do, else a row is added at its end."""

    def __init__(self, folder, started):
        os.makedirs(folder, exist_ok=True)
        stamp = datetime.datetime.fromtimestamp(started).strftime(
            "%Y%m%d-%H%M%S")
        path = os.path.join(folder, f"match-{stamp}.csv")
        number = 2
        while os.path.exists(path):
            path = os.path.join(folder, f"match-{stamp}-{number}.csv")
            number += 1
        self.path = path
        self.name = os.path.basename(path)
        self.columns = []
        self.rows = []

    def add(self, row):
        new = [key for key in row if key not in self.columns]
        self.columns += new
        self.rows.append(row)
        if new or len(self.rows) == 1:
            with open(self.path, "w", newline="") as file:
                writer = csv.DictWriter(file, self.columns, restval="")
                writer.writeheader()
                writer.writerows(self.rows)
        else:
            with open(self.path, "a", newline="") as file:
                csv.DictWriter(file, self.columns, restval="").writerow(row)


def tag_svg(tag, size_px=7):
    """AprilTag tag (25h9, as the camera looks for) as an SVG of its
    squares, black on white, size_px squares across with the border."""
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_25h9)
    make = getattr(cv2.aruco, "generateImageMarker", None) or \
        cv2.aruco.drawMarker
    bits = make(dictionary, tag, size_px)
    cells = [f'<rect x="{x}" y="{y}" width="1.02" height="1.02"/>'
             for y in range(size_px) for x in range(size_px)
             if bits[y, x] < 128]
    return (f'<svg viewBox="-1 -1 {size_px + 2} {size_px + 2}" '
            'xmlns="http://www.w3.org/2000/svg" shape-rendering="crispEdges">'
            f'<rect x="-1" y="-1" width="{size_px + 2}" height="{size_px + 2}"'
            ' fill="#fff"/>' + "".join(cells) + "</svg>")


CORNER_NAMES = {1: "Arena corner, bottom right", 2: "Arena corner, top right",
                3: "Arena corner, top left", 4: "Arena corner, bottom left"}


def tag_sheet(config, size_cm=None):
    """A page of the arena's tags to print: the corners, then each zone's
    and base's, each size_cm across (the black square)."""
    size = size_cm or config["tag_cm"]
    if cv2 is None or not hasattr(cv2, "aruco"):
        body = ("<p>OpenCV with its aruco module is needed to draw the tags: "
                "<code>sudo apt install python3-opencv</code>.</p>")
    else:
        items = [(tag, CORNER_NAMES[tag]) for tag in vision_tab.CORNER_TAGS]
        items += [(z["tag"], f"{z['name']} ({z['kind']}, "
                   f"x{z['multiplier']})")
                  for z in config["zones"] if z["tag"] is not None]
        body = "".join(
            f'<figure>{tag_svg(tag)}<figcaption><b>Tag {tag}</b> '
            f'{escape(label)}</figcaption></figure>' for tag, label in items)
    # The svg's viewBox has a square of white round the tag's 7 squares.
    across = size * 9 / 7
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>RoboGame AprilTags</title>
<style>
  body {{ font: 12pt system-ui, sans-serif; margin: 1cm; color: #000;
         background: #fff; }}
  .note {{ max-width: 18cm; }}
  .sheet {{ display: flex; flex-wrap: wrap; gap: 0.6cm; }}
  figure {{ margin: 0; width: {across:.2f}cm; break-inside: avoid;
           border: 1px dashed #bbb; padding: 0.2cm; }}
  svg {{ width: {across:.2f}cm; height: {across:.2f}cm; display: block; }}
  figcaption {{ font-size: 10pt; margin-top: 0.15cm; }}
  @media print {{ .note button, form {{ display: none; }} }}
</style></head><body>
<div class="note">
<h1>RoboGame arena tags</h1>
<p>AprilTag family 25h9, as the Vision and Scoring tabs look for. Print at
100% (no "fit to page"); each black square should measure {size:g} cm.
Corner tags go at the arena's corners as named, seen from the camera.
Put each zone or base tag at or next to its zone, flat and in view; then
draw the zone once on the Scoring tab and it follows its tag.</p>
<form><label>Size, cm <input name="cm" type="number" min="2" max="30"
step="0.5" value="{size:g}"></label> <button>Redraw</button>
<button type="button" onclick="print()">Print</button></form>
</div>
<div class="sheet">{body}</div>
</body></html>"""


class Scoring:
    """The match settings, the CSV log and the self-test, over the Vision
    tab's camera (vision) and the Teams tab's timer and scores (teams).
    path is the settings file, or None to keep them in memory; folder is
    where match CSVs go, or None for none."""

    def __init__(self, vision, teams, book=None, path=None, folder=None,
                 clock=time.time):
        self.vision = vision
        self.teams = teams
        self.book = book
        self.path = path
        self.folder = folder
        self.clock = clock
        self.lock = threading.RLock()
        self.config, note = load_config(path)
        if note:
            self.say(note, "warn")
        self.undo_stack, self.redo_stack = [], []
        self.last_change = (None, 0.0)  # (what, time.monotonic())
        self.presets_path = presets_file(path)
        self.presets = self.load_presets()
        if path:
            vision.floor_lock.path = os.path.join(os.path.dirname(path),
                                                  REFERENCE_NAME)
        self.preset = None  # the preset last saved or loaded
        self.log = None
        self.log_match = None
        self.log_error = None
        self.last_state = None
        self.done_match = None  # the match whose results are kept
        self.last_robots = {}  # tag: (time, x, y) for speeds
        self.results = None
        self.checks = None
        self.thread = None
        self.running = threading.Event()
        teams.rules = lambda: self.config
        teams.points = team_points
        # The phones' live view: the arena's map and the camera's small
        # picture, each made once for every phone.
        teams.arena = phone_view.MapCache(
            lambda: phone_view.arena_map(vision, self.config, zone_box,
                                         token_count.corners_of)).get
        teams.video = phone_view.SmallVideo(vision).next
        vision.on_tokens = self.absorb
        vision.on_outlines = self.absorb_outlines
        # A Base zone's team owns the Vision tab's Base outline on it.
        vision.base_zones = lambda: [z for z in self.config["zones"]
                                     if z["kind"] == "base"]
        self.apply()
        if teams.match_duration != self.config["match_seconds"]:
            try:
                teams.set_timer({"duration": self.config["match_seconds"]})
            except ValueError:
                pass

    def say(self, text, level="info"):
        if self.book is not None:
            self.book.add("scoring", text, level)

    # Settings

    def apply(self):
        """Hands the settings to the camera's token counter."""
        self.vision.tokens = token_config(self.config)
        self.vision.hand_corners = self.config["corners"]
        outlines = self.config.get("outlines") or []
        if not outlines and self.config["corners"]:
            outlines = [vision_outline.corners_to_floor_outline(
                self.config["corners"])]
        self.vision.outlines = copy.deepcopy(outlines)
        self.vision.smoother = token_count.Smoother(
            self.config["smooth_frames"])

    def absorb_outlines(self, outlines, floor_corners):
        """Saves outlines from the Vision tab into match.json and syncs
        corners when a floor outline is present."""
        self.change({"outlines": outlines, "corners": floor_corners},
                    "outlines")

    def save(self):
        if not self.path:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        part = self.path + ".part"
        with open(part, "w") as file:
            json.dump(self.config, file, indent=1)
        os.replace(part, self.path)

    def change(self, asked, what=None):
        """Changes the settings asked ({key: value}), saves them and hands
        them on. The match length goes to the timer too. Each change is a
        step to undo; changes to the same what (such as "zone 1") within
        MERGE_SECONDS are one step."""
        if not isinstance(asked, dict):
            raise ValueError("send a JSON object")
        with self.lock:
            config = clean_config(asked, self.config)
            if config == self.config:
                return
            if "match_seconds" in asked:
                self.teams.set_timer({"duration": config["match_seconds"]})
            now = time.monotonic()
            last_what, last_at = self.last_change
            if what is None or what != last_what or \
                    now - last_at > MERGE_SECONDS or not self.undo_stack:
                self.undo_stack = (self.undo_stack
                                   + [self.config])[-MAX_UNDO:]
            self.redo_stack = []
            self.last_change = (what, now)
            self.config = config
            self.save()
            self.apply()
        self.say("Match settings changed: " + ", ".join(sorted(asked)))

    def restore(self, config):
        """Puts back settings from undo or redo."""
        old = self.config
        self.config = config
        self.last_change = (None, 0.0)
        if config["match_seconds"] != old["match_seconds"]:
            try:
                self.teams.set_timer({"duration": config["match_seconds"]})
            except ValueError:
                pass  # a match is on: the clock keeps its length
        self.save()
        self.apply()

    def undo(self):
        with self.lock:
            if not self.undo_stack:
                raise ValueError("nothing to undo")
            self.redo_stack.append(self.config)
            self.restore(self.undo_stack.pop())
        self.say("Undo")

    def redo(self):
        with self.lock:
            if not self.redo_stack:
                raise ValueError("nothing to redo")
            self.undo_stack.append(self.config)
            self.restore(self.redo_stack.pop())
        self.say("Redo")

    # The arena placed by hand

    def frame_shares(self, points):
        """px points on the camera picture as shares of its size."""
        size = self.vision.frame_size
        if not size:
            raise ValueError("turn the camera on first")
        return [[float(x) / size[0], float(y) / size[1]] for x, y in points]

    def set_corners(self, body):
        """The arena's corners 1 to 4 clicked or dragged on the picture,
        {"points": [[x, y] px] * 4}, or {"points": null} for the tags.
        They win over the corner tags until Reset to tags."""
        points = body.get("points")
        shares = None if points is None else self.frame_shares(points)
        # The Vision tab's floor outline follows the corners dragged here.
        with self.lock:
            outlines = [o for o in self.config.get("outlines", [])
                        if o.get("kind") != "floor"]
            if shares is not None:
                outlines.insert(
                    0, vision_outline.corners_to_floor_outline(shares))
            self.change({"corners": shares, "outlines": outlines},
                        "corners")

    def reset_to_tags(self):
        """Forgets what was placed by hand that tags can place: the
        arena's corners and the zones dragged off their tags."""
        with self.lock:
            zones = [dict(z, hand=False) for z in self.config["zones"]]
            outlines = [o for o in self.config.get("outlines", [])
                        if o.get("kind") != "floor"]
            self.change({"corners": None, "zones": zones,
                         "outlines": outlines})
        self.say("Reset to tags: corners and tagged zones follow their "
                 "tags again")

    # Presets

    def load_presets(self):
        path = self.presets_path
        if not path or not os.path.exists(path):
            return {}
        try:
            with open(path) as file:
                saved = json.load(file)
            if not isinstance(saved, dict):
                raise ValueError("it is not a JSON object")
            return {str(name): preset for name, preset in saved.items()
                    if isinstance(preset, dict)}
        except (OSError, ValueError) as error:
            self.say(f"could not read {path}: {error}", "warn")
            return {}

    def save_presets(self):
        path = self.presets_path
        if not path:
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "w") as file:
            json.dump(self.presets, file, indent=1)
        os.replace(path + ".part", path)

    def save_preset(self, name):
        """Keeps the whole arena set up (all but the camera) as name."""
        name = name_text(name, "preset")
        with self.lock:
            if name not in self.presets and \
                    len(self.presets) >= MAX_PRESETS:
                raise ValueError(f"keep to {MAX_PRESETS} presets: remove "
                                 "one first")
            self.presets[name] = {k: copy.deepcopy(v)
                                  for k, v in self.config.items()
                                  if k != "camera"}
            self.save_presets()
            self.preset = name
        self.say(f"Preset {name} saved")

    def load_preset(self, name):
        name = str(name or "")
        with self.lock:
            preset = self.presets.get(name)
            if preset is None:
                raise ValueError("no such preset")
            self.change({k: v for k, v in preset.items()
                         if k in DEFAULTS and k != "camera"})
            self.preset = name
        self.say(f"Preset {name} loaded")

    def remove_preset(self, name):
        with self.lock:
            if self.presets.pop(str(name or ""), None) is None:
                raise ValueError("no such preset")
            self.save_presets()
            if self.preset == name:
                self.preset = None

    # Counts by hand

    def set_manual(self, on):
        """Counts by hand (on) or from the camera."""
        if not isinstance(on, bool):
            raise ValueError("on is true or false")
        self.teams.set_counts_from("manual" if on else "camera")

    def count(self, body):
        """A zone's count of a colour tapped up or down by hand: {"zone",
        "colour", "delta"} or {"zone", "colour", "value"}. Turns the
        camera's count off."""
        zone, name = str(body.get("zone", "")), str(body.get("colour", ""))
        if zone not in {z["id"] for z in self.config["zones"]}:
            raise ValueError("no such zone")
        if name not in self.config["colours"]:
            raise ValueError("no such colour")
        counts = copy.deepcopy(self.teams.counts)
        now = counts.get(zone, {}).get(name, 0)
        if "value" in body:
            new = number(body["value"], "count", 0, 999, int)
        else:
            new = now + number(body.get("delta", 1), "delta", -999, 999,
                               int)
        counts.setdefault(zone, {})[name] = max(0, new)
        self.teams.set_counts(counts)

    def change_zone(self, body):
        """Changes one zone ({"id", and any of its fields}), or adds one
        when the id is new or not given."""
        with self.lock:
            zones = copy.deepcopy(self.config["zones"])
            zone_id = str(body.get("id") or "").strip()
            found = next((z for z in zones if z["id"] == zone_id), None)
            if found is None:
                kind = body.get("kind", "zone")
                if kind not in KINDS:
                    raise ValueError(f"kind is one of {', '.join(KINDS)}")
                if not zone_id:
                    zone_id = new_id(zones, kind)
                found = {"id": zone_id, "name": new_name(zones, kind),
                         "kind": kind, "multiplier": KIND_MULTIPLIER[kind],
                         "team": "", "tag": None, "box": [46, 46, 66, 66],
                         "angle": 0, "hand": False, "offset": [0, 0]}
                zones.append(found)
            for key in ("name", "kind", "multiplier", "team", "tag", "box",
                        "angle", "hand", "offset"):
                if key in body:
                    found[key] = body[key]
            if "tag" in body:
                found["offset"] = body.get("offset", [0, 0])
            self.change({"zones": zones}, f"zone {zone_id}")
            return zone_id

    def remove_zone(self, zone_id):
        with self.lock:
            zones = [z for z in self.config["zones"] if z["id"] != zone_id]
            if len(zones) == len(self.config["zones"]):
                raise ValueError("no such zone")
            self.change({"zones": zones})

    def change_colour(self, body):
        """Changes one token colour ({"name", "value", "team", ranges}),
        or adds it."""
        name = str(body.get("name", "")).strip().lower()
        with self.lock:
            colours = copy.deepcopy(self.config["colours"])
            old = colours.get(name) or colour(
                token_count.DEFAULT_COLOURS.get(name, {
                    "hue_min": 0, "hue_max": 10, "sat_min": 100,
                    "val_min": 80}), 1)
            new = dict(old)
            for key in ("value", "team") + RANGE_KEYS:
                if key in body:
                    new[key] = body[key]
            colours[name] = new
            self.change({"colours": colours}, f"colour {name}")

    def remove_colour(self, name):
        with self.lock:
            colours = dict(self.config["colours"])
            if colours.pop(name, None) is None:
                raise ValueError("no such colour")
            self.change({"colours": colours})

    def absorb(self, tokens):
        """The Vision tab's token settings changed: keeps them here too."""
        with self.lock:
            colours = {}
            for name, ranges in tokens["colours"].items():
                old = self.config["colours"].get(name, {"value": 1,
                                                        "team": ""})
                colours[name] = colour(ranges, old["value"], old["team"])
            zones = []
            known = {z["id"]: z for z in self.config["zones"]}
            for zone_id, box in tokens["zones"].items():
                zone = copy.deepcopy(known.get(zone_id) or {
                    "id": zone_id, "name": f"Zone {zone_id}", "kind": "zone",
                    "multiplier": 1, "team": "", "tag": None,
                    "offset": [0, 0]})
                zone["box"] = box[:4]
                if len(box) > 4:
                    zone["angle"] = box[4]
                zones.append(zone)
            self.config = clean_config(
                {"colours": colours, "zones": zones,
                 "min_area": tokens["min_area"],
                 "max_area": tokens["max_area"]}, self.config)
            self.save()

    def px_to_cm(self, points):
        matrix = self.vision.view_matrix
        if matrix is None:
            raise ValueError("turn the camera on first")
        return vision_tab.to_cm(matrix, [tuple(map(float, p))
                                         for p in points])

    def draw_zone(self, body):
        """A zone dragged out on the camera picture, {"id", "from": [x, y],
        "to": [x, y]} in px; with no id, a new box of {"kind"}. A zone
        whose tag is seen follows it from where it was drawn."""
        (ax, ay), (bx, by) = self.px_to_cm([body["from"], body["to"]])
        box = [round(min(ax, bx), 1), round(min(ay, by), 1),
               round(max(ax, bx), 1), round(max(ay, by), 1)]
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            raise ValueError("drag out a bigger box: at least 2 cm a side")
        zone_id = str(body.get("id") or "")
        zone = next((z for z in self.config["zones"] if z["id"] == zone_id),
                    None)
        change = {"id": zone_id, "box": box, "angle": 0}
        if zone is None and body.get("kind"):
            change["kind"] = body["kind"]
        if zone and zone["tag"] is not None and \
                zone["tag"] in self.vision.tag_cm:
            tx, ty = self.vision.tag_cm[zone["tag"]]
            change["offset"] = [round((box[0] + box[2]) / 2 - tx, 1),
                                round((box[1] + box[3]) / 2 - ty, 1)]
            change["tag"] = zone["tag"]
            change["hand"] = False  # tied to its tag again, from here
        return self.change_zone(change)

    def move_zone(self, body):
        """A zone dragged on the camera picture, {"id", "from", "to"} px.
        A zone following its tag is moved from where it is now and stops
        following it (placed by hand wins) until Reset to tags."""
        zone = next((z for z in self.config["zones"]
                     if z["id"] == str(body.get("id"))), None)
        if zone is None:
            raise ValueError("no such zone")
        (ax, ay), (bx, by) = self.px_to_cm([body["from"], body["to"]])
        x0, y0, x1, y1 = self.vision.live_zones.get(zone["id"],
                                                    zone["box"])[:4]
        dx, dy = bx - ax, by - ay
        self.change_zone({"id": zone["id"], "hand": True, "box": [
            round(x0 + dx, 1), round(y0 + dy, 1), round(x1 + dx, 1),
            round(y1 + dy, 1)]})

    def calibrate(self, body):
        """Sets a colour from a token clicked on the camera picture:
        {"colour", "x", "y"} px."""
        name = str(body.get("colour", "")).strip().lower()
        try:
            x, y = float(body["x"]), float(body["y"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("click a token on the picture") from None
        hue, sat, val = self.vision.sample(x, y)
        if sat < 50 or val < 40:
            raise ValueError(
                f"that spot is grey or dark (saturation {sat}, value {val} "
                "of 255), not a coloured token: click the middle of one")
        ranges = token_count.ranges_from_hsv(hue, sat, val)
        self.change_colour(dict(ranges, name=name))
        self.say(f"{name} set from a token: hue {hue}, saturation {sat}, "
                 f"value {val}")
        return {"hue": hue, "sat": sat, "val": val, **ranges}

    # Getting ready

    def camera_source(self):
        wanted = self.config["camera"]
        if wanted != "auto":
            return wanted
        return pick_camera(vision_tab.list_cameras()) or "0"

    def ready(self):
        """Gets the match ready to score itself: the camera on, tokens
        counted, the counts feeding the scores and the Zones ruleset in
        use."""
        if self.teams.ruleset != "Zones":
            self.teams.set_rules({"ruleset": "Zones"})
        self.teams.set_counts_from("camera")
        if not self.vision.running.is_set():
            source = self.camera_source()
            if self.vision.settings["source"] != source:
                self.vision.change({"source": source})
            self.vision.start()
        if not self.vision.tokens_on:
            self.vision.change_tokens({"on": True})

    def add_team(self, name):
        if self.teams.ruleset != "Zones":
            self.teams.set_rules({"ruleset": "Zones"})
        return self.teams.sign_up({"name": name})

    # The log

    def sample(self, event, timer):
        """A CSV row of the match now."""
        now = self.clock()
        teams = self.teams.state()
        row = {"time": datetime.datetime.fromtimestamp(now).isoformat(
                   timespec="seconds"),
               "elapsed_s": round(timer["duration"] - timer["remaining"], 2),
               "left_s": round(timer["remaining"], 2),
               "event": event,
               "arena_from": self.vision.arena_from or ""}
        for team in teams["teams"]:
            row[f"{team['name']} score"] = team["score"]
            row[f"{team['name']} by hand"] = team.get("adjust", 0)
        counts = teams["counts"]
        for zone in breakdown(self.config, counts):
            for name, count in zone["counts"].items():
                row[f"{zone['name']} {name}"] = count
            row[f"{zone['name']} points"] = zone["points"]
        zone_tags = {z["tag"] for z in self.config["zones"]}
        for tag in self.vision.state()["tags"]:
            number = tag.get("id")
            if number in vision_tab.CORNER_TAGS or number in zone_tags \
                    or "x_cm" not in tag:
                continue
            x, y = tag["x_cm"], tag["y_cm"]
            row[f"tag {number} x_cm"] = x
            row[f"tag {number} y_cm"] = y
            row[f"tag {number} heading_deg"] = tag.get("yaw", "")
            last = self.last_robots.get(number)
            if last and now > last[0]:
                row[f"tag {number} speed_cm_s"] = round(
                    math.hypot(x - last[1], y - last[2]) / (now - last[0]), 1)
            self.last_robots[number] = (now, x, y)
        # Robots followed without tags (Vision tab, robot outlines).
        for robot in self.vision.state().get("robots", ()):
            name = robot["name"]
            row[f"robot {name} x_cm"] = robot["x_cm"]
            row[f"robot {name} y_cm"] = robot["y_cm"]
            row[f"robot {name} heading_deg"] = \
                "" if robot["heading_deg"] is None else robot["heading_deg"]
            row[f"robot {name} speed_cm_s"] = robot["speed_cm_s"]
            # CPU or the team's name, and how sure its name is.
            row[f"robot {name} side"] = robot.get("label", "")
            row[f"robot {name} id"] = robot.get("id", "")
        return row

    def write(self, event, timer):
        if self.log is None:
            return
        try:
            self.log.add(self.sample(event, timer))
            self.log_error = None
        except OSError as error:
            self.log_error = f"could not write {self.log.path}: {error}"
            self.say(self.log_error, "error")

    def tick(self):
        """Follows the match timer: opens a CSV when a match starts, adds
        a row now and at each change, and keeps the results at the
        buzzer. Called every log_seconds."""
        timer = self.teams.timer_state()
        state, match = timer["state"], timer.get("match")
        with self.lock:
            last, self.last_state = self.last_state, state
            if self.log is not None and self.log_match != match:
                # Reset (and maybe started again) since the last tick.
                self.write("reset", timer)
                self.log = None
            if self.log is None and state in ("running", "paused") \
                    and match != self.done_match \
                    and match != self.log_match:
                self.results = None
                self.last_robots = {}
                self.log_match = match
                if self.folder:
                    try:
                        self.log = MatchLog(self.folder, self.clock())
                        self.say(f"Match started: logging to {self.log.name}")
                        self.write("start", timer)
                    except OSError as error:
                        self.log_error = f"could not start the log: {error}"
                        self.say(self.log_error, "error")
                return
            if state == "finished" and match != self.done_match:
                self.done_match = match
                self.write("end", timer)
                self.finish()
            elif state == "running":
                self.write("resume" if last == "paused" else "", timer)
            elif state == "paused" and last != "paused":
                self.write("pause", timer)
            elif state == "ready" and self.log is not None:
                self.write("reset", timer)
                self.log = None

    def finish(self):
        teams = self.teams.state()
        self.results = {
            "ended": datetime.datetime.fromtimestamp(self.clock()).isoformat(
                timespec="seconds"),
            "csv": self.log.name if self.log else None,
            "teams": ranked([{"name": t["name"], "score": t["score"],
                              "adjust": t.get("adjust", 0)}
                             for t in teams["teams"]]),
            "zones": breakdown(self.config, teams["counts"])}
        if self.log is not None:
            self.say(f"Time is up. Scores frozen and saved to {self.log.name}")
        self.log = None

    def run(self):
        """Ticks in the background until stop()."""
        self.running.set()

        def loop():
            while self.running.is_set():
                try:
                    self.tick()
                except Exception as error:  # keep logging next time
                    self.say(f"match log: {error}", "error")
                time.sleep(self.config["log_seconds"])
        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running.clear()

    def logs(self):
        if not self.folder or not os.path.isdir(self.folder):
            return []
        names = sorted((n for n in os.listdir(self.folder)
                        if LOG_NAME.match(n)), reverse=True)
        return [{"name": n, "bytes": os.path.getsize(
            os.path.join(self.folder, n))} for n in names[:30]]

    # The self-test

    def self_test(self, wait=4.0):
        """Checks the camera, tags, colours, scoring, timer and log
        folder. Gives [{"part", "level" (ok, warn or bad), "text"}],
        plain enough to act on."""
        out = []

        def say(part, level, text):
            out.append({"part": part, "level": level, "text": text})

        vision = self.vision
        if vision_tab.cv2 is None:
            say("Camera", "bad", "OpenCV is not installed, so there is no "
                "camera or token counting. Run: sudo apt install "
                "python3-opencv, then start the app again.")
        else:
            if not vision.running.is_set():
                try:
                    self.ready()
                except (RuntimeError, ValueError) as error:
                    say("Camera", "bad", f"The camera would not start: "
                        f"{error}. Check its USB cable, pick it under "
                        "Camera, and close other programs using it.")
            before = vision.frame_number
            end = time.monotonic() + wait
            while vision.running.is_set() and vision.frame_number == before \
                    and time.monotonic() < end:
                time.sleep(0.05)
            if vision.running.is_set() and vision.frame_number != before:
                source = vision.settings["source"]
                if source.startswith("test"):
                    say("Camera", "warn", "The test camera is on, not the "
                        "USB webcam. Pick the webcam under Camera.")
                elif vision.fps and vision.fps < 5:
                    say("Camera", "warn", f"The camera gives only "
                        f"{vision.fps} pictures a second. Try another USB "
                        "port, or a lower resolution on the Vision tab.")
                else:
                    say("Camera", "ok", f"Camera {source} is on"
                        + (f", {vision.fps} pictures a second."
                           if vision.fps else "."))
            elif not out:
                say("Camera", "bad", "The camera gives no pictures"
                    + (f": {vision.error}" if vision.error else "") +
                    ". Unplug it and plug it in again, then Self-test.")
        camera_ok = vision.running.is_set() and vision.raw is not None
        config = self.config

        # Tags and zones
        if camera_ok:
            arena = vision.arena_from
            if arena == "by hand":
                say("Tags", "ok", "The arena's corners are placed by hand "
                    "on the picture (Reset to tags uses the corner tags "
                    "instead).")
            elif arena == "tags":
                say("Tags", "ok", "All four corner tags (1 to 4) are seen.")
            elif arena == "last seen":
                say("Tags", "warn", "A corner tag is hidden; the arena's "
                    "last place is used. Clear tags 1 to 4 of hands and "
                    "robots.")
            else:
                seen = sorted(t for t in vision.tag_cm
                              if t in vision_tab.CORNER_TAGS)
                say("Tags", "warn", "The corner tags are not all seen "
                    f"(seen: {', '.join(map(str, seen)) or 'none'}), so the "
                    "whole picture is taken as the arena. Press Corners and "
                    "click the arena's corners 1 to 4 on the picture, or "
                    "check the tags are in view and lit.")
            for zone in config["zones"]:
                if zone["tag"] is None:
                    say("Zones", "ok", f"{zone['name']} is drawn by hand.")
                elif zone.get("hand"):
                    say("Zones", "ok", f"{zone['name']} is placed by hand "
                        f"(not following tag {zone['tag']}).")
                elif zone["id"] in vision.following:
                    say("Zones", "ok", f"{zone['name']} follows tag "
                        f"{zone['tag']}.")
                else:
                    say("Zones", "warn", f"{zone['name']}: tag {zone['tag']} "
                        "is not seen, so it stays where it was drawn. Check "
                        "it on the picture.")
        for a, b in overlaps(config["zones"]):
            say("Zones", "warn", f"{a} and {b} may overlap; a token in both "
                f"counts for {a} only.")

        # Colours
        if camera_ok and vision.tokens_on:
            found = {}
            for token in vision.token_found:
                found[token["colour"]] = found.get(token["colour"], 0) + 1
            for name in config["colours"]:
                count = found.get(name, 0)
                if count > 40:
                    say("Colours", "bad", f"{count} {name} spots seen: "
                        f"{name}'s range takes in the floor or walls. Click "
                        f"Calibrate {name} and click one {name} token.")
                elif count == 0:
                    say("Colours", "warn", f"No {name} tokens seen. If some "
                        f"are on the arena, click Calibrate {name} and "
                        "click one.")
                else:
                    say("Colours", "ok", f"{count} {name} seen.")
        elif camera_ok:
            say("Colours", "warn", "Token counting is off. Press Get ready.")
        names = list(config["colours"])
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if token_count.hues(config["colours"][a]) & \
                        token_count.hues(config["colours"][b]):
                    say("Colours", "warn", f"{a} and {b} share some hues, "
                        "so one may be counted as the other. Calibrate "
                        "both again.")
            if config["colours"][a]["value"] == 0:
                say("Colours", "warn", f"{a} tokens are worth 0.")

        # Scoring
        teams = self.teams.state()
        if teams["ruleset"] != "Zones":
            say("Scoring", "warn", f"The Teams tab scores by ruleset "
                f"{teams['ruleset']}, so these values and multipliers are "
                "not used. Press Get ready to use them.")
        if teams["counts_from"] != "camera":
            say("Scoring", "warn", "Token counts are typed by hand on the "
                "Teams tab, not read from the camera. Press Get ready.")
        names = [t["name"] for t in teams["teams"]]
        if not names:
            say("Scoring", "warn", "No teams yet. Add them here, or have "
                "them scan the QR code on the Teams tab.")
        known = {n.casefold() for n in names}
        owners = [z["team"] for z in config["zones"] if z["team"]] + \
            [c["team"] for c in config["colours"].values() if c["team"]]
        for owner in owners:
            if owner.casefold() not in known:
                say("Scoring", "warn", f"Something belongs to team {owner}, "
                    "which has not signed up, so its points go to nobody.")
        if len(names) > 1 and not owners:
            say("Scoring", "warn", "No zone or colour belongs to a team, so "
                "every team gets the same score from tokens. Give zones "
                "(or colours) a team, or score by hand with + and −.")
        elif names and not [o for o in out if o["part"] == "Scoring"]:
            say("Scoring", "ok", f"{len(names)} teams, scored from the "
                "camera.")

        # Timer
        timer = self.teams.timer_state()
        clock = teams_tab.format_clock(timer["remaining"])
        if timer["state"] == "finished":
            say("Timer", "warn", "Time is up from the last match. Press "
                "Reset for a new one.")
        elif timer["duration"] < 30:
            say("Timer", "warn", f"The match is only {clock} long.")
        else:
            say("Timer", "ok", f"Timer {timer['state']}, {clock} on the "
                "clock.")

        # The log folder
        if not self.folder:
            say("Log", "warn", "Match CSVs are off.")
        else:
            try:
                os.makedirs(self.folder, exist_ok=True)
                probe = os.path.join(self.folder, ".write-test")
                with open(probe, "w") as file:
                    file.write("ok")
                os.remove(probe)
                say("Log", "ok", "Match CSVs are saved in the matches "
                    "folder; download them below.")
            except OSError as error:
                say("Log", "bad", f"Match CSVs cannot be saved: {error}")
        self.checks = {"at": datetime.datetime.fromtimestamp(
            self.clock()).isoformat(timespec="seconds"), "results": out}
        bad = [o for o in out if o["level"] != "ok"]
        self.say("Self-test: " + ("all good" if not bad else
                                  f"{len(bad)} things to look at"),
                 "warn" if bad else "info")
        return out

    # The page

    def state(self):
        vision = self.vision.state()
        teams = self.teams.state()
        results = self.results
        if results is not None and teams["timer"]["state"] == "finished":
            # Scores fixed by hand after the buzzer show here too.
            results = dict(results, teams=ranked(
                [{"name": t["name"], "score": t["score"],
                  "adjust": t.get("adjust", 0)} for t in teams["teams"]]))
        matrix = self.vision.view_matrix
        to_px = corner_px = None
        side = self.vision.settings["arena_cm"]
        if matrix is not None and np is not None:
            back = np.linalg.inv(matrix)
            to_px = [[float(v) for v in row] for row in back]
            corner_px = [[round(float(v), 1) for v in point] for point in
                         vision_tab.to_cm(back, [(side, side), (side, 0),
                                                 (0, 0), (0, side)])]
        return {
            "config": self.config,
            "camera": {k: vision[k] for k in ("opencv", "running", "source",
                                              "fps", "error")},
            "cameras": self.vision.cameras(),
            "frame": vision["frame"], "arena_from": vision["arena_from"],
            "to_cm": vision["matrix"], "to_px": to_px,
            "tokens_on": vision["tokens"]["on"],
            "live_zones": vision["tokens"]["live_zones"],
            "following": vision["tokens"]["following"],
            "seen": vision["tokens"]["found"],
            "zones": breakdown(self.config, teams["counts"]),
            "counts": teams["counts"],
            "found": [{k: t[k] for k in ("colour", "zone", "x_cm", "y_cm")}
                      for t in list(self.vision.token_found)[:300]],
            "arena_cm": side, "corner_px": corner_px,
            "tag_corners": self.vision.tag_corners is not None,
            "kinds": KIND_NAMES,
            "manual": teams["counts_from"] == "manual",
            "history": {"undo": len(self.undo_stack),
                        "redo": len(self.redo_stack)},
            "presets": sorted(self.presets, key=str.casefold),
            "preset": self.preset,
            "ruleset": teams["ruleset"], "counts_from": teams["counts_from"],
            "timer": teams["timer"],
            "teams": [{"id": t["id"], "name": t["name"], "score": t["score"],
                       "adjust": t.get("adjust", 0)} for t in teams["teams"]],
            "signup": teams["url"],
            "results": results,
            "log": {"file": self.log.name if self.log else None,
                    "rows": len(self.log.rows) if self.log else 0,
                    "error": self.log_error},
            "logs": self.logs(),
            "checks": self.checks,
        }

    def get(self, path, query=""):
        if path == "/api/scoring":
            return 200, self.state()
        if path == "/scoring/tags":
            size = None
            match = re.search(r"(?:^|&)cm=([0-9.]+)", query or "")
            if match:
                try:
                    size = number(match.group(1), "cm", 2, 30)
                except ValueError:
                    size = None
            return 200, tag_sheet(self.config, size).encode(), \
                "text/html; charset=utf-8"
        if path.startswith("/api/scoring/logs/"):
            name = path.rsplit("/", 1)[1]
            if not self.folder or not LOG_NAME.match(name):
                return 404, {"error": "no such match log"}
            target = os.path.join(self.folder, name)
            if not os.path.isfile(target):
                return 404, {"error": "no such match log"}
            with open(target, "rb") as file:
                return 200, file.read(), "text/csv; charset=utf-8"
        return None

    def post(self, path, read_body):
        routes = {
            "/api/scoring/settings": lambda b: self.change(b),
            "/api/scoring/zone": lambda b: self.change_zone(b),
            "/api/scoring/zone/remove": lambda b: self.remove_zone(
                str(b.get("id"))),
            "/api/scoring/zone/draw": lambda b: self.draw_zone(b),
            "/api/scoring/zone/move": lambda b: self.move_zone(b),
            "/api/scoring/colour": lambda b: self.change_colour(b),
            "/api/scoring/colour/remove": lambda b: self.remove_colour(
                str(b.get("name"))),
            "/api/scoring/calibrate": lambda b: self.calibrate(b),
            "/api/scoring/ready": lambda b: self.ready(),
            "/api/scoring/team": lambda b: self.add_team(b.get("name")),
            "/api/scoring/test": lambda b: self.self_test(),
            "/api/scoring/corners": lambda b: self.set_corners(b),
            "/api/scoring/reset_tags": lambda b: self.reset_to_tags(),
            "/api/scoring/undo": lambda b: self.undo(),
            "/api/scoring/redo": lambda b: self.redo(),
            "/api/scoring/preset/save": lambda b: self.save_preset(
                b.get("name")),
            "/api/scoring/preset/load": lambda b: self.load_preset(
                b.get("name")),
            "/api/scoring/preset/remove": lambda b: self.remove_preset(
                b.get("name")),
            "/api/scoring/manual": lambda b: self.set_manual(b.get("on")),
            "/api/scoring/count": lambda b: self.count(b),
        }
        route = routes.get(path)
        if route is None:
            return None
        try:
            body = read_body()
            if not isinstance(body, dict):
                raise ValueError("send a JSON object")
            route(body)
        except (KeyError, TypeError):
            return 400, {"error": "that request is missing something"}
        except (RuntimeError, ValueError) as error:
            return 400, {"error": str(error)}
        return 200, self.state()
