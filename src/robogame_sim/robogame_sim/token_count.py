"""Counts the tokens in each zone from the arena camera, by colour.

The Vision tab hands this the camera picture and the arena's four corner
points. The picture is flattened to a top-down view of the arena (PX_PER_CM
pixels to the cm), so a token's size is the same everywhere and zones are
plain rectangles in arena cm. Each token colour is a range of hue,
saturation and value (HSV); the pixels in range are cleaned up and each blob
of the right size is one token. A token is in the zone its centre is in.

Colours and zones are settings, so they can be tuned on the Vision tab when
the light changes. The counts come out as {zone: {colour: count}}, the same
shape the Teams score calculator takes.

A zone's box may have a fifth number, its turn in degrees about its
middle (x towards y), for zones set at an angle on the arena.

A zone may follow an AprilTag ("tags": {zone: {"tag": id, "offset": [dx,
dy]}}): while the tag is seen, the zone's box keeps its size and moves so
its middle sits offset cm from the tag. Unseen, the zone stays where it
was drawn. A colour can be set by clicking a token on the camera picture
(hsv_at, ranges_from_hsv), and the counts told on are steadied over the
last few frames (Smoother), so a robot driving over a token for a moment
does not take its points away.
"""

import copy
import math
import re

try:
    import cv2
    import numpy as np
except ImportError:  # the Vision tab says so
    cv2 = np = None

PX_PER_CM = 4
ZONES = ("1", "2", "3")
# A colour is hue (0 to 179, OpenCV's; hue_min over hue_max wraps round
# through 0, as red does), then the least saturation and value (0 to 255).
DEFAULT_COLOURS = {
    "red": {"hue_min": 170, "hue_max": 8, "sat_min": 120, "val_min": 70},
    "yellow": {"hue_min": 20, "hue_max": 35, "sat_min": 100, "val_min": 100},
    "green": {"hue_min": 40, "hue_max": 80, "sat_min": 80, "val_min": 60},
    "blue": {"hue_min": 95, "hue_max": 130, "sat_min": 110, "val_min": 50},
}
DEFAULTS = {
    "colours": DEFAULT_COLOURS,
    # Each zone a rectangle [x0, y0, x1, y1] in arena cm; the default is
    # three strips across a 112 cm arena. Edited to match the real zones.
    "zones": {"1": [0, 0, 37, 112], "2": [37, 0, 75, 112],
              "3": [75, 0, 112, 112]},
    # Zones that follow an AprilTag, {zone: {"tag", "offset"}}.
    "tags": {},
    # A token's smallest and largest size, cm squared (a puck is about
    # 2.5 cm across, so about 5).
    "min_area": 2.0,
    "max_area": 25.0,
}
HUE_MAX, BYTE_MAX = 179, 255
# A zone's name in the counts: letters, digits, spaces, _ and -.
ZONE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,23}$")
MAX_TAG = 586  # the biggest AprilTag id OpenCV knows, any family
# Clicking a token sets its colour to its hue +-HUE_PAD and at least
# SHARE of its saturation and value (never under FLOOR).
HUE_PAD, SHARE, FLOOR = 10, 0.55, 40


def clean_config(asked, config):
    """config with the keys asked changed, checked. Raises ValueError
    naming the first bad one."""
    out = copy.deepcopy(config)
    for key, value in asked.items():
        if key == "colours":
            if not isinstance(value, dict) or not value:
                raise ValueError("colours should be {name: ranges}")
            colours = {}
            for name, ranges in value.items():
                colours[str(name).strip().lower()] = check_colour(name,
                                                                  ranges)
            out["colours"] = colours
        elif key == "zones":
            if not isinstance(value, dict):
                raise ValueError("zones should be {zone: [x0, y0, x1, y1]}")
            zones = {}
            for zone, box in value.items():
                zone = str(zone).strip()
                if not ZONE_ID.match(zone):
                    raise ValueError(f"zone {zone!r}: use letters, digits, "
                                     "spaces, _ and -, up to 24")
                zones[zone] = check_zone(zone, box)
            out["zones"] = zones
        elif key == "tags":
            if not isinstance(value, dict):
                raise ValueError("tags should be {zone: {tag, offset}}")
            out["tags"] = {str(z): check_link(z, link)
                           for z, link in value.items()
                           if link is not None}
        elif key in ("min_area", "max_area"):
            try:
                out[key] = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"{key} is a number") from None
            if not 0 < out[key] <= 1000:
                raise ValueError(f"{key} is over 0 and at most 1000")
        else:
            raise ValueError(f"no token setting {key}")
    if out["max_area"] < out["min_area"]:
        raise ValueError("max_area is under min_area")
    return out


def check_colour(name, ranges):
    if not isinstance(ranges, dict):
        raise ValueError(f"{name}: give hue_min, hue_max, sat_min, val_min")
    clean = {}
    for key, top in (("hue_min", HUE_MAX), ("hue_max", HUE_MAX),
                     ("sat_min", BYTE_MAX), ("val_min", BYTE_MAX)):
        try:
            number = int(ranges[key])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{name}: {key} is a number") from None
        if not 0 <= number <= top:
            raise ValueError(f"{name}: {key} is 0 to {top}")
        clean[key] = number
    return clean


def check_zone(zone, box):
    """[x0, y0, x1, y1] cm, and a turn in degrees after them when the
    zone is set at an angle (none or 0: square to the arena)."""
    try:
        values = [float(v) for v in box]
        if len(values) not in (4, 5):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError(f"zone {zone}: give [x0, y0, x1, y1] in cm, and "
                         "its turn in degrees if any") from None
    if not all(math.isfinite(v) for v in values):
        raise ValueError(f"zone {zone}: give [x0, y0, x1, y1] in cm")
    x0, y0, x1, y1 = values[:4]
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"zone {zone}: x1 and y1 must be over x0 and y0")
    angle = values[4] if len(values) == 5 else 0.0
    angle = (angle + 180) % 360 - 180  # -180 to 180
    return [x0, y0, x1, y1] + ([round(angle, 2)] if angle else [])


def corners_of(box):
    """A zone box's four corners in cm, turned by its angle about its
    middle: top left, top right, bottom right, bottom left before the
    turn."""
    x0, y0, x1, y1 = box[:4]
    angle = math.radians(box[4]) if len(box) > 4 else 0.0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    c, s = math.cos(angle), math.sin(angle)
    out = []
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        dx, dy = x - cx, y - cy
        out.append((cx + dx * c - dy * s, cy + dx * s + dy * c))
    return out


def inside(box, x, y):
    """Whether point (x, y) cm is in the box, turned by its angle."""
    x0, y0, x1, y1 = box[:4]
    if len(box) > 4 and box[4]:
        angle = math.radians(box[4])
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        dx, dy = x - cx, y - cy
        c, s = math.cos(angle), math.sin(angle)
        # Turned back by the angle, into the box's own square frame.
        x, y = cx + dx * c + dy * s, cy - dx * s + dy * c
    return x0 <= x < x1 and y0 <= y < y1


def check_link(zone, link):
    """A zone's tag: {"tag": id, "offset": [dx, dy] cm from the tag to the
    zone's middle}."""
    if not isinstance(link, dict):
        raise ValueError(f"zone {zone}: give its tag as {{tag, offset}}")
    try:
        tag = int(link["tag"])
        dx, dy = (float(v) for v in link.get("offset", (0, 0)))
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"zone {zone}: the tag is a whole number and the "
                         "offset two numbers") from None
    if not 0 <= tag <= MAX_TAG:
        raise ValueError(f"zone {zone}: tag is 0 to {MAX_TAG}")
    if not (math.isfinite(dx) and math.isfinite(dy)):
        raise ValueError(f"zone {zone}: the offset is two numbers")
    return {"tag": tag, "offset": [dx, dy]}


def follow_tags(zones, links, seen):
    """The zones as they are now: each linked zone whose tag is in seen
    ({tag: (x_cm, y_cm)}) moved so its middle is at the tag plus its
    offset. Gives (zones, {zone: tag} for those moved)."""
    live, moved = {}, {}
    for zone, box in zones.items():
        x0, y0, x1, y1 = box[:4]
        link = links.get(zone)
        if link is not None and link["tag"] in seen:
            tx, ty = seen[link["tag"]]
            cx, cy = tx + link["offset"][0], ty + link["offset"][1]
            half_w, half_h = (x1 - x0) / 2, (y1 - y0) / 2
            live[zone] = [round(cx - half_w, 2), round(cy - half_h, 2),
                          round(cx + half_w, 2), round(cy + half_h, 2)] \
                + list(box[4:])
            moved[zone] = link["tag"]
        else:
            live[zone] = list(box)
    return live, moved


def hsv_at(frame, x, y, radius=4):
    """The hue, saturation and value (OpenCV's ranges) of the pixels round
    (x, y) of a BGR frame: the hue's circular mean, so red either side of
    0 averages to red, and the others' medians. None off the picture."""
    height, width = frame.shape[:2]
    x, y = int(round(x)), int(round(y))
    if not (0 <= x < width and 0 <= y < height):
        return None
    patch = frame[max(0, y - radius):y + radius + 1,
                  max(0, x - radius):x + radius + 1]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    angles = hsv[:, 0].astype(float) * math.pi / 90  # 180 hues a turn
    hue = math.atan2(float(np.sin(angles).mean()),
                     float(np.cos(angles).mean())) * 90 / math.pi
    return (int(round(hue)) % 180, int(np.median(hsv[:, 1])),
            int(np.median(hsv[:, 2])))


def ranges_from_hsv(hue, sat, val, pad=HUE_PAD):
    """A colour's ranges round one token's hue, saturation and value."""
    return {"hue_min": (hue - pad) % (HUE_MAX + 1),
            "hue_max": (hue + pad) % (HUE_MAX + 1),
            "sat_min": max(FLOOR, int(sat * SHARE)),
            "val_min": max(FLOOR, int(val * SHARE))}


def hues(ranges):
    """The set of hues a colour's ranges take in."""
    low, high = ranges["hue_min"], ranges["hue_max"]
    if low <= high:
        return set(range(low, high + 1))
    return set(range(low, HUE_MAX + 1)) | set(range(0, high + 1))


class Smoother:
    """The counts of the last few frames, steadied: each zone and colour's
    median. A token hidden under a robot for a frame or two still counts,
    and a flicker of colour for a frame does not."""

    def __init__(self, frames=9):
        self.frames = max(1, int(frames))
        self.seen = []

    def add(self, counts):
        self.seen = (self.seen + [counts])[-self.frames:]
        keys = {(zone, colour) for c in self.seen
                for zone, row in c.items() for colour in row}
        out = {}
        for zone, colour in sorted(keys):
            values = sorted(c.get(zone, {}).get(colour, 0)
                            for c in self.seen)
            middle = values[len(values) // 2]
            if middle:
                out.setdefault(zone, {})[colour] = middle
        return out

    def clear(self):
        self.seen = []


def colour_mask(hsv, ranges):
    """The pixels of hsv inside one colour's ranges, 255 where it fits."""
    low, high = ranges["hue_min"], ranges["hue_max"]
    sat, val = ranges["sat_min"], ranges["val_min"]
    if low <= high:
        return cv2.inRange(hsv, (low, sat, val), (high, BYTE_MAX, BYTE_MAX))
    # Wraps through 0: the top of the range and the bottom of it.
    return cv2.inRange(hsv, (low, sat, val), (HUE_MAX, BYTE_MAX, BYTE_MAX)) \
        | cv2.inRange(hsv, (0, sat, val), (high, BYTE_MAX, BYTE_MAX))


def find_blobs(mask, min_area, max_area):
    """The centres (px) and areas (cm squared) of the blobs in mask that
    are token sized."""
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    count, _, stats, centres = cv2.connectedComponentsWithStats(mask)
    found = []
    for i in range(1, count):  # 0 is the background
        area = stats[i, cv2.CC_STAT_AREA] / PX_PER_CM ** 2
        if min_area <= area <= max_area:
            found.append(((float(centres[i][0]), float(centres[i][1])),
                          float(area)))
    return found


def zone_of(zones, x_cm, y_cm):
    """The first zone whose rectangle (turned, if it is) holds the point,
    or None."""
    for zone, box in zones.items():
        if inside(box, x_cm, y_cm):
            return zone
    return None


def top_down(frame, matrix, side):
    """The arena flattened to side cm square at PX_PER_CM, from the camera
    frame and its px to cm matrix."""
    scale = np.float32([[PX_PER_CM, 0, 0], [0, PX_PER_CM, 0], [0, 0, 1]])
    size = int(round(side * PX_PER_CM))
    return cv2.warpPerspective(frame, scale @ matrix, (size, size))


def count_tokens(flat, config, wanted=None):
    """The tokens in the top-down picture flat, by the config. wanted is
    the colour names to look for (all the config's when None). Gives
    (counts, found): counts is {zone: {colour: n}} with zeros left out,
    found a list of {"colour", "zone", "x_cm", "y_cm"} for the overlay."""
    hsv = cv2.cvtColor(cv2.GaussianBlur(flat, (5, 5), 0), cv2.COLOR_BGR2HSV)
    counts, found = {}, []
    for name, ranges in config["colours"].items():
        if wanted is not None and name not in wanted:
            continue
        blobs = find_blobs(colour_mask(hsv, ranges), config["min_area"],
                           config["max_area"])
        for (px, py), _ in blobs:
            x_cm, y_cm = px / PX_PER_CM, py / PX_PER_CM
            zone = zone_of(config["zones"], x_cm, y_cm)
            found.append({"colour": name, "zone": zone,
                          "x_cm": round(x_cm, 1), "y_cm": round(y_cm, 1)})
            if zone is not None:
                row = counts.setdefault(zone, {})
                row[name] = row.get(name, 0) + 1
    return counts, found


def bgr(ranges):
    """A colour's look on the picture, from the middle of its hue range."""
    low, high = ranges["hue_min"], ranges["hue_max"]
    mid = (low + high) / 2 if low <= high else ((low + high + 180) / 2) % 180
    pixel = np.uint8([[[int(mid), 230, 255]]])
    return tuple(int(v) for v in cv2.cvtColor(pixel, cv2.COLOR_HSV2BGR)[0, 0])


def draw_overlay(frame, matrix, config, found, counts):
    """Draws the zones, a ring in its colour on each token found (with a
    white cross on one in no zone) and each zone's count over the camera
    frame."""
    back = np.linalg.inv(matrix)

    def to_px(points):
        out = cv2.perspectiveTransform(
            np.array([points], dtype=np.float32), back)[0]
        return [(int(x), int(y)) for x, y in out]

    for zone, box in config["zones"].items():
        poly = np.array(to_px(corners_of(box)), dtype=np.int32)
        cv2.polylines(frame, [poly], True, (255, 255, 0), 2)
        total = sum(counts.get(zone, {}).values())
        label = f"Zone {zone}: {total}"
        at = (int(poly[:, 0].min()) + 6, int(poly[:, 1].min()) + 24)
        cv2.putText(frame, label, at, cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                    (0, 0, 0), 4)
        cv2.putText(frame, label, at, cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                    (255, 255, 0), 2)
    for token in found:
        (x, y), = to_px([(token["x_cm"], token["y_cm"])])
        ranges = config["colours"].get(token["colour"])
        ring = bgr(ranges) if ranges else (255, 255, 255)
        cv2.circle(frame, (x, y), 14, (0, 0, 0), 4)
        cv2.circle(frame, (x, y), 14, ring, 2)
        if not token["zone"]:
            cv2.line(frame, (x - 5, y - 5), (x + 5, y + 5), (255, 255, 255), 2)
            cv2.line(frame, (x - 5, y + 5), (x + 5, y - 5), (255, 255, 255), 2)
