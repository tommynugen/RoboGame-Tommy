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
"""

import copy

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
    # A token's smallest and largest size, cm squared (a puck is about
    # 2.5 cm across, so about 5).
    "min_area": 2.0,
    "max_area": 25.0,
}
HUE_MAX, BYTE_MAX = 179, 255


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
            out["zones"] = {str(z): check_zone(z, box)
                            for z, box in value.items() if str(z) in ZONES}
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
    try:
        x0, y0, x1, y1 = (float(v) for v in box)
    except (TypeError, ValueError):
        raise ValueError(f"zone {zone}: give [x0, y0, x1, y1] in cm") \
            from None
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"zone {zone}: x1 and y1 must be over x0 and y0")
    return [x0, y0, x1, y1]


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
    """The zone whose rectangle holds the point, or None."""
    for zone, (x0, y0, x1, y1) in zones.items():
        if x0 <= x_cm < x1 and y0 <= y_cm < y1:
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


def draw_overlay(frame, matrix, config, found, counts):
    """Draws the zones, a ring on each token found and each zone's count
    over the camera frame."""
    back = np.linalg.inv(matrix)

    def to_px(points):
        out = cv2.perspectiveTransform(
            np.array([points], dtype=np.float32), back)[0]
        return [(int(x), int(y)) for x, y in out]

    for zone, (x0, y0, x1, y1) in config["zones"].items():
        poly = np.array(to_px([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]),
                        dtype=np.int32)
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
        ring = (255, 255, 255) if token["zone"] else (0, 0, 255)
        cv2.circle(frame, (x, y), 14, (0, 0, 0), 4)
        cv2.circle(frame, (x, y), 14, ring, 2)
        cv2.putText(frame, token["colour"][:1].upper(), (x - 5, y + 5),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, ring, 2)
