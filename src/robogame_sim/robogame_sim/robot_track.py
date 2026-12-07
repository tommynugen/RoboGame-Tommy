"""Tracks the robots from the overhead camera with no tags or colours.

No training is needed. The steps:

1. Learn the empty floor: with the arena clear, the Vision tab's "Learn
   empty floor" averages a few frames into a background picture.
2. A robot is a robot-sized blob that differs from that picture (find_blobs).
   Only the floor outline is looked at, and the picture is shrunk first,
   because the host PC is slow.
3. Each robot the gamemaster clicked with the Robot outline tool starts a
   track, named as the outline is. A track keeps its name from frame to
   frame (Tracker): each frame its blob is the nearest to where the robot
   should be by its speed, so two robots crossing do not swap names. A
   robot hidden for a moment (touching another, or under a hand) carries
   on at its last speed and is found again.
4. Heading: the blob's long axis says which line the robot lies along, and
   the way it is travelling says which end is the front. Standing still,
   it keeps the last heading.

Places are in arena cm and headings in degrees (0 along +x, counted towards
+y), as the AprilTag yaw is. Driving backwards reads as the robot turned
round: the camera cannot tell the front from the back by shape.
"""

import math
import threading

try:
    import cv2
    import numpy as np
except ImportError:  # the Vision tab says so
    cv2 = np = None

WORK_WIDTH = 320       # px, the picture is shrunk to this to find blobs
LEARN_FRAMES = 12      # frames averaged into the empty floor
DIFF_MIN = 28          # how far a pixel must be from the floor, 0 to 255
LONG_MIN_CM = 6.0      # a robot's longest side, least and most
LONG_MAX_CM = 40.0
SHORT_MIN_CM = 4.0
GATE_CM = 14.0         # how far a robot may be from where it should be
MOVING_CM_S = 6.0      # slower than this the heading is not taken from travel
SMOOTH = 0.5           # how much of a new speed counts, 0 to 1
COAST_FRAMES = 15      # frames a hidden robot carries on at its speed
SQUARE = 1.15          # long over short side under this: shape gives no axis
# What moves with a robot's name when two are swapped back.
KINEMATICS = ("x", "y", "vx", "vy", "speed", "heading", "at", "seen",
              "missed")


def turn(a, b):
    """The angle from a to b in degrees, -180 to 180."""
    return (b - a + 180.0) % 360.0 - 180.0


def polygon_centre(points):
    xs, ys = zip(*points)
    return sum(xs) / len(xs), sum(ys) / len(ys)


class Track:
    """One robot: place, velocity, heading, and whether it is seen now."""

    def __init__(self, name, x, y, now):
        self.name = name
        self.x, self.y = x, y
        self.vx = self.vy = 0.0
        self.speed = 0.0
        self.heading = None
        self.at = now
        self.seen = False
        self.missed = 0

    def predicted(self, now):
        dt = min(max(now - self.at, 0.0), 1.0)
        return self.x + self.vx * dt, self.y + self.vy * dt

    def row(self):
        return {"name": self.name, "x_cm": round(self.x, 1),
                "y_cm": round(self.y, 1),
                "heading_deg": None if self.heading is None
                else round(self.heading, 1),
                "speed_cm_s": round(self.speed, 1), "seen": self.seen}


class Tracker:
    """Keeps each robot's name from frame to frame, from the blobs found
    each frame ({"x", "y", "axis", "long", "short"}, cm and degrees)."""

    def __init__(self, gate=GATE_CM):
        self.gate = gate
        self.tracks = {}

    def update(self, blobs, now, seeds=()):
        """Moves the tracks to the blobs. seeds: [(name, (x_cm, y_cm))],
        the robots the gamemaster clicked; a new one starts a track, a
        gone one ends it. Gives the tracks' rows."""
        names = {name for name, _ in seeds}
        self.tracks = {k: t for k, t in self.tracks.items() if k in names}
        for name, (x, y) in seeds:
            if name not in self.tracks:
                self.tracks[name] = Track(name, x, y, now)
        pairs = []
        for track in self.tracks.values():
            px, py = track.predicted(now)
            reach = self.gate + track.speed * min(max(now - track.at, 0), 1)
            for i, blob in enumerate(blobs):
                gap = math.hypot(blob["x"] - px, blob["y"] - py)
                if gap <= reach:
                    pairs.append((gap, track.name, i))
        pairs.sort(key=lambda p: p[0])
        given, taken = {}, set()
        for gap, name, i in pairs:
            if name not in given and i not in taken:
                given[name] = i
                taken.add(i)
        for track in self.tracks.values():
            if track.name in given:
                self.follow(track, blobs[given[track.name]], now)
            else:
                self.coast(track, now)
        return [t.row() for t in self.tracks.values()]

    def follow(self, track, blob, now):
        dt = now - track.at
        first = track.heading is None and track.speed == 0.0 \
            and track.missed == 0 and not track.seen
        if dt > 1e-3 and not first:
            vx = (blob["x"] - track.x) / dt
            vy = (blob["y"] - track.y) / dt
            track.vx += SMOOTH * (vx - track.vx)
            track.vy += SMOOTH * (vy - track.vy)
        track.speed = math.hypot(track.vx, track.vy)
        track.x, track.y, track.at = blob["x"], blob["y"], now
        track.seen, track.missed = True, 0
        track.heading = heading_from(track, blob)

    def coast(self, track, now):
        track.x, track.y = track.predicted(now)
        track.at = now
        track.seen = False
        track.missed += 1
        if track.missed > COAST_FRAMES:
            track.vx = track.vy = track.speed = 0.0

    def rebind(self, places):
        """The ID hook (robot_ids.py): puts the named tracks at the places
        given, {name: (x_cm, y_cm)}. A track not named that sits on such
        a place swaps with the named one, so two robots mixed up get
        their own names back. Gives the tracks' rows."""
        for name, (x, y) in places.items():
            track = self.tracks.get(name)
            if track is None:
                continue
            other = min((t for t in self.tracks.values()
                         if t is not track and t.name not in places),
                        key=lambda t: math.hypot(t.x - x, t.y - y),
                        default=None)
            if other is not None and \
                    math.hypot(other.x - x, other.y - y) <= self.gate:
                mine = [getattr(track, k) for k in KINEMATICS]
                for key in KINEMATICS:
                    setattr(track, key, getattr(other, key))
                for key, value in zip(KINEMATICS, mine):
                    setattr(other, key, value)
            else:
                track.vx = track.vy = track.speed = 0.0
                track.heading = None
            track.x, track.y = float(x), float(y)
            track.missed = 0
        return [t.row() for t in self.tracks.values()]


def heading_from(track, blob):
    """The robot's heading in degrees: the blob's axis pointed the way
    the robot travels, or the travel itself when the shape is round, or
    the last heading when standing still."""
    axis = blob.get("axis")
    elongated = axis is not None and \
        blob["long"] >= SQUARE * max(blob["short"], 1e-6)
    moving = track.speed >= MOVING_CM_S
    travel = math.degrees(math.atan2(track.vy, track.vx)) if moving else None
    last = track.heading
    if elongated:
        ends = (axis % 360.0, (axis + 180.0) % 360.0)
        if travel is not None:
            return min(ends, key=lambda a: abs(turn(travel, a)))
        if last is not None:
            return min(ends, key=lambda a: abs(turn(last, a)))
        return ends[0]
    return travel if travel is not None else last


# The picture

def floor_mask(shape, floor):
    """255 inside the floor outline (shares of the picture), else 0. All
    of it when there is no floor."""
    height, width = shape[:2]
    if not floor or len(floor) < 3:
        return np.full((height, width), 255, np.uint8)
    mask = np.zeros((height, width), np.uint8)
    points = np.array([[u * width, v * height] for u, v in floor], np.int32)
    cv2.fillPoly(mask, [points], 255)
    return mask


def shrink(frame):
    height, width = frame.shape[:2]
    if width <= WORK_WIDTH:
        return frame
    size = (WORK_WIDTH, max(1, round(height * WORK_WIDTH / width)))
    return cv2.resize(frame, size, interpolation=cv2.INTER_AREA)


def find_blobs(frame, background, floor, to_cm, long_range=None):
    """The robot-sized blobs in frame that differ from background (both
    shrunk, floats or bytes), inside the floor outline. to_cm maps px
    points of the full picture to arena cm. Gives [{"x", "y", "axis", "long", "short"}]."""
    low, high = long_range or (LONG_MIN_CM, LONG_MAX_CM)
    small = shrink(frame)
    sh, sw = small.shape[:2]
    fh, fw = frame.shape[:2]
    scale_x, scale_y = fw / sw, fh / sh
    blurred = cv2.GaussianBlur(small, (5, 5), 0).astype(np.float32)
    diff = np.abs(blurred - background).max(axis=2) if blurred.ndim == 3 \
        else np.abs(blurred - background)
    mask = ((diff > DIFF_MIN) * floor_mask(small.shape, floor)
            ).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    found, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL,
                                cv2.CHAIN_APPROX_SIMPLE)
    blobs = []
    for contour in found:
        if cv2.contourArea(contour) < 4:
            continue
        box = cv2.boxPoints(cv2.minAreaRect(contour))
        corners = to_cm([(float(x * scale_x), float(y * scale_y))
                         for x, y in box])
        sides = [math.hypot(corners[i][0] - corners[(i + 1) % 4][0],
                            corners[i][1] - corners[(i + 1) % 4][1])
                 for i in range(4)]
        long_side, short_side = max(sides[0], sides[1]), min(sides[0], sides[1])
        if not (low <= long_side <= high and short_side >= SHORT_MIN_CM):
            continue
        # The long side's direction, on the arena plan.
        edge = 0 if sides[0] >= sides[1] else 1
        (ax, ay), (bx, by) = corners[edge], corners[(edge + 1) % 4]
        moments = cv2.moments(contour)
        if moments["m00"] <= 0:
            continue
        (x, y), = to_cm([(moments["m10"] / moments["m00"] * scale_x,
                          moments["m01"] / moments["m00"] * scale_y)])
        blobs.append({"x": x, "y": y, "long": long_side, "short": short_side,
                      "axis": math.degrees(math.atan2(by - ay, bx - ax))
                      % 180.0})
    return blobs


class RobotTracker:
    """The Vision tab's tag-free robot tracking: the empty floor learned,
    then step() on each frame. Safe to use from several threads."""

    def __init__(self):
        self.lock = threading.Lock()
        self.tracker = Tracker()
        self.background = None
        self.learning = 0       # frames still to take
        self.total = 0.0
        self.taken = 0
        self.robots = []
        self.blobs = 0
        self.last_blobs = []

    def learn(self, frames=LEARN_FRAMES):
        """Starts learning the empty floor from the next frames."""
        with self.lock:
            self.learning, self.taken = int(frames), 0
            self.total = 0.0

    def forget(self):
        with self.lock:
            self.background, self.learning, self.robots = None, 0, []
            self.blobs, self.last_blobs = 0, []
            self.tracker = Tracker()

    def status(self):
        with self.lock:
            return {"learned": self.background is not None,
                    "learning": self.learning > 0,
                    "progress": self.taken,
                    "blobs": self.blobs}

    def state(self):
        with self.lock:
            return [dict(r) for r in self.robots]

    def blobs_now(self):
        """The blobs found in the last frame looked at."""
        with self.lock:
            return [dict(b) for b in self.last_blobs]

    def rebind(self, places):
        """Puts robots' names back where robot_ids found them."""
        with self.lock:
            self.robots = self.tracker.rebind(places)
            return [dict(r) for r in self.robots]

    def step(self, frame, floor, to_cm, seeds, now):
        """Learns from frame while learning, else finds the blobs and
        moves the tracks. Gives the robots' rows (empty until learned)."""
        with self.lock:
            if self.learning > 0:
                small = cv2.GaussianBlur(shrink(frame), (5, 5), 0)
                self.total = self.total + small.astype(np.float32)
                self.taken += 1
                self.learning -= 1
                if self.learning == 0:
                    self.background = self.total / self.taken
                return self.robots
            background = self.background
        if background is None:
            return []
        if background.shape[:2] != shrink(frame).shape[:2]:
            return self.robots  # the camera changed size: learn again
        blobs = find_blobs(frame, background, floor, to_cm)
        with self.lock:
            self.blobs = len(blobs)
            self.last_blobs = list(blobs)
            self.robots = self.tracker.update(blobs, now, seeds)
            return self.robots
