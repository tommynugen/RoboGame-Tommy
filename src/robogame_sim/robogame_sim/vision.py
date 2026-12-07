"""The Gamemaster's Vision tab: the arena camera and the AprilTags it sees.

The arena camera looks down on the table. Tags 1 to 4 sit at the arena's
corners and every other tag is on a robot. This finds the tags in each
frame the way arena_perception's apriltag_node does (DICT_APRILTAG_25h9,
same detector settings), maps them to arena centimetres from the corner
tags, and draws what it found over the picture. The page shows the picture
live (an MJPEG stream), a table of tags, where each robot is on a plan of
the arena, and the settings, which can be changed while it runs.

Where the tags come from:

- The Gamemaster opens the camera itself (Start on the tab). It then
  publishes /arena/tags as apriltag_node does, a JSON list of
  {"id", "x", "y", "x_cm", "y_cm"} with "yaw" (degrees) added, so
  anything reading that topic gets the same.
- Or apriltag_node runs and holds the camera. The tab then shows what it
  publishes on /arena/tags, with no picture, since that node only shows
  its frames in its own window.
- "test" as the source draws a made-up arena with a robot tag going round,
  to try the tab with no camera; "test-notags" draws it with no tags at
  all, a little skewed, to try setting the arena up by hand.

Needs OpenCV with its aruco module (python3-opencv on Ubuntu). Without it
the tab says so, and still shows /arena/tags.
"""

import copy
import io
import json
import math
import os
import re
import threading
import time

try:
    import numpy as np
except ImportError:
    np = None

try:
    import cv2
except ImportError:  # the tab says so
    cv2 = None

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = ImageDraw = None

from robogame_sim import (floor_lock, robot_connect, robot_ids, robot_track,
                          token_count, vision_outline)

PAGE_NAME = "vision.html"
TOPIC = "/arena/tags"
CORNER_TAGS = (1, 2, 3, 4)
# A tag not seen for this long drops off the table and the plan.
STALE = 1.0
BOUNDARY = "frame"

DEFAULTS = {
    # A device number, a /dev/video path, an http:// or rtsp:// URL, or
    # "test" for a made-up arena.
    "source": "0",
    "width": 1280,
    "height": 720,
    "fps": 60,
    # The arena's side in cm, between the corner points.
    "arena_cm": 112.0,
    # How far in px the arena's corners are pushed out from the corner
    # tags' centres, as apriltag_node's resize_parameter.
    "corner_push": 40.0,
    "thresh_min": 3,
    "thresh_max": 53,
    "thresh_step": 4,
    "min_perimeter": 0.02,
    # What is drawn over the picture.
    "draw_tags": True,
    "draw_arena": True,
    "draw_grid": False,
    "jpeg_quality": 75,
    # Keep the floor outline and zones in place when the camera is nudged,
    # by matching the picture to the one taken when they were set, every
    # lock_every s (not every frame: the host PC is slow). lock_tags: use
    # the corner tags when the picture cannot be matched.
    "floor_lock": True,
    "lock_every": 1.0,
    "lock_tags": True,
    # How many times a second the robots are followed without tags (once
    # the empty floor is learned). Low: the host PC is slow.
    "track_fps": 10.0,
}
LIMITS = {
    "width": (160, 3840), "height": (120, 2160), "fps": (1, 60),
    "arena_cm": (10.0, 1000.0), "corner_push": (-400.0, 400.0),
    "thresh_min": (3, 99), "thresh_max": (3, 199), "thresh_step": (1, 50),
    "min_perimeter": (0.001, 1.0), "jpeg_quality": (10, 95),
    "lock_every": (0.2, 30.0), "track_fps": (1.0, 30.0),
}


def clean_settings(asked, settings):
    """settings with the keys asked changed, checked. Raises ValueError
    naming the first bad one."""
    out = dict(settings)
    for key, value in asked.items():
        if key not in DEFAULTS:
            raise ValueError(f"no setting {key}")
        kind = type(DEFAULTS[key])
        if kind is bool:
            if not isinstance(value, bool):
                raise ValueError(f"{key} is true or false")
        elif kind is str:
            value = str(value).strip()
            if not value:
                raise ValueError(f"{key} is empty")
        else:
            try:
                value = kind(value)
            except (TypeError, ValueError):
                raise ValueError(f"{key} is a number") from None
            low, high = LIMITS[key]
            if not low <= value <= high:
                raise ValueError(f"{key} is from {low} to {high}")
        out[key] = value
    if out["thresh_max"] < out["thresh_min"]:
        raise ValueError("thresh_max is under thresh_min")
    return out


def corner_points(centres, push):
    """The arena's corners in px, from the corner tags' centres pushed out
    by push, as apriltag_node does (1 bottom right, 2 top right, 3 top
    left, 4 bottom left on its plan). None unless all four are seen."""
    if not all(tag in centres for tag in CORNER_TAGS):
        return None
    signs = {1: (1, 1), 2: (1, -1), 3: (-1, -1), 4: (-1, 1)}
    return [(centres[tag][0] + signs[tag][0] * push,
             centres[tag][1] + signs[tag][1] * push) for tag in CORNER_TAGS]


def hand_points(shares, width, height):
    """Corners placed by hand, kept as shares of the picture's width and
    height (so a new resolution keeps them), in px."""
    return [(u * width, v * height) for u, v in shares]


def arena_matrix(corners, side):
    """The px to cm perspective matrix from the four corner points."""
    src = np.float32(corners)
    dst = np.float32([[side, side], [side, 0], [0, 0], [0, side]])
    return cv2.getPerspectiveTransform(src, dst)


def to_cm(matrix, points):
    """px points to cm, through matrix."""
    array = np.array([points], dtype=np.float32)
    return [tuple(map(float, p))
            for p in cv2.perspectiveTransform(array, matrix)[0]]


def tags_from_corners(corners_px, ids, settings):
    """The detections in apriltag_node's form, from the detector's corners
    and ids. A tag's yaw is the way its top edge points, in degrees on the
    arena plan (0 along +x, counted towards +y), once the corner tags are
    seen. Also gives the arena's corner points, or None."""
    tags, centres = [], {}
    for points, tag in zip(corners_px, ids):
        points = [(float(x), float(y)) for x, y in points]
        cx = int(sum(p[0] for p in points) / 4)
        cy = int(sum(p[1] for p in points) / 4)
        tags.append({"id": int(tag), "x": cx, "y": cy, "_corners": points})
        if int(tag) in CORNER_TAGS:
            centres[int(tag)] = (cx, cy)
    corners = corner_points(centres, settings["corner_push"])
    matrix = arena_matrix(corners, settings["arena_cm"]) if corners else None
    for tag in tags:
        points = tag.pop("_corners")
        if matrix is None:
            continue
        (x, y), = to_cm(matrix, [(tag["x"], tag["y"])])
        tag["x_cm"], tag["y_cm"] = round(x, 2), round(y, 2)
        (ax, ay), (bx, by) = to_cm(matrix, points[:2])
        tag["yaw"] = round(math.degrees(math.atan2(by - ay, bx - ax)), 1)
    return tags, corners


class Detector:
    """OpenCV's AprilTag finder with the settings, for any OpenCV 4."""

    def __init__(self, settings):
        aruco = cv2.aruco
        self.dictionary = aruco.getPredefinedDictionary(
            aruco.DICT_APRILTAG_25h9)
        # OpenCV 4.6 (Ubuntu 24.04) has a DetectorParameters class that
        # crashes Python when set; it wants the _create() call instead.
        params = (aruco.DetectorParameters() if hasattr(aruco, "ArucoDetector")
                  else aruco.DetectorParameters_create())
        params.cornerRefinementMethod = aruco.CORNER_REFINE_APRILTAG
        params.adaptiveThreshWinSizeMin = settings["thresh_min"]
        params.adaptiveThreshWinSizeMax = settings["thresh_max"]
        params.adaptiveThreshWinSizeStep = settings["thresh_step"]
        params.minMarkerPerimeterRate = settings["min_perimeter"]
        self.params = params
        self.detector = (aruco.ArucoDetector(self.dictionary, params)
                         if hasattr(aruco, "ArucoDetector") else None)

    def find(self, grey):
        """(corners, ids): each tag's four px corners and its id."""
        if self.detector is not None:
            corners, ids, _ = self.detector.detectMarkers(grey)
        else:
            corners, ids, _ = cv2.aruco.detectMarkers(
                grey, self.dictionary, parameters=self.params)
        if ids is None:
            return [], []
        return [c[0] for c in corners], [int(i) for i in ids.flatten()]


def draw(frame, tags, corners, settings):
    """Draws the tags, the arena and its grid over frame."""
    if settings["draw_arena"] and corners:
        poly = np.array(corners, dtype=np.int32)
        cv2.polylines(frame, [poly], True, (255, 0, 0), 3)
        if settings["draw_grid"]:
            back = np.linalg.inv(arena_matrix(corners, settings["arena_cm"]))
            side = settings["arena_cm"]
            for step in range(1, 4):
                v = side * step / 4
                for a, b in (((v, 0), (v, side)), ((0, v), (side, v))):
                    ends = cv2.perspectiveTransform(
                        np.array([[a, b]], dtype=np.float32), back)[0]
                    cv2.line(frame, tuple(map(int, ends[0])),
                             tuple(map(int, ends[1])), (255, 160, 0), 1)
    if not settings["draw_tags"]:
        return
    for tag in tags:
        robot = tag["id"] not in CORNER_TAGS
        colour = (0, 200, 255) if robot else (0, 0, 255)
        centre = (tag["x"], tag["y"])
        cv2.circle(frame, centre, 6, colour, -1)
        label = f"ID {tag['id']}"
        if "x_cm" in tag:
            label += f" ({tag['x_cm']:.0f}, {tag['y_cm']:.0f}) cm"
        cv2.putText(frame, label, (centre[0] + 10, centre[1]),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 4)
        cv2.putText(frame, label, (centre[0] + 10, centre[1]),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, colour, 2)


# The test camera's tokens: (share across, share down), colour in BGR.
TEST_TOKENS = [((0.15, 0.2), (0, 0, 220)), ((0.2, 0.7), (0, 0, 220)),
               ((0.5, 0.5), (220, 60, 0)), ((0.55, 0.15), (0, 220, 220)),
               ((0.85, 0.3), (220, 60, 0)), ((0.8, 0.8), (0, 220, 220)),
               ((0.9, 0.6), (0, 0, 220))]


class TestCamera:
    """A made-up arena seen from above: the four corner tags and robot tag
    5 going round the middle, for trying the tab with no camera. With
    tags=False, no tags: a dark board seen a little from the side, its
    corners to be clicked by hand."""

    def __init__(self, width, height, tags=True, fps=30):
        self.width, self.height = width, height
        self.with_tags = tags
        self.fps = max(1, int(fps))
        self.start = time.monotonic()
        self.size = max(40, min(width, height) // 10)
        if tags:
            dictionary = cv2.aruco.getPredefinedDictionary(
                cv2.aruco.DICT_APRILTAG_25h9)
            make = getattr(cv2.aruco, "generateImageMarker", None) or \
                cv2.aruco.drawMarker
            self.tags = {tag: make(dictionary, tag, self.size)
                         for tag in (1, 2, 3, 4, 5)}
        else:
            self.tags = {}

    def isOpened(self):
        return True

    def read(self):
        if not self.with_tags:
            return self.read_plain()
        frame = np.full((self.height, self.width, 3), 200, np.uint8)
        margin = self.size
        right = self.width - margin - self.size
        bottom = self.height - margin - self.size
        spots = {1: (right, bottom), 2: (right, margin), 3: (margin, margin),
                 4: (margin, bottom)}
        t = time.monotonic() - self.start
        radius = min(self.width, self.height) / 4
        cx = self.width / 2 + radius * math.cos(t / 2) - self.size / 2
        cy = self.height / 2 + radius * math.sin(t / 2) - self.size / 2
        spots[5] = (int(cx), int(cy))
        # Tag 5 faces the way it goes, to the nearest quarter turn.
        turns = int(((t / 2 + math.pi / 2) % (2 * math.pi)) // (math.pi / 2))
        images = dict(self.tags)
        images[5] = np.rot90(self.tags[5], -turns)
        for tag, (x, y) in spots.items():
            pad = self.size // 5
            frame[y - pad:y + self.size + pad,
                  x - pad:x + self.size + pad] = 255
            frame[y:y + self.size, x:x + self.size] = \
                images[tag][:, :, None]
        # Tokens in the arena: red, blue and yellow pucks that stay put.
        across = right + self.size - margin
        down = bottom + self.size - margin
        for (u, v), colour in TEST_TOKENS:
            centre = (int(margin + u * across), int(margin + v * down))
            cv2.circle(frame, centre, max(4, self.size // 5), colour, -1)
        time.sleep(1 / self.fps)
        return True, frame

    def plain_corners(self):
        """The board's corners 1 to 4 in px (bottom right, top right, top
        left, bottom left), skewed as from a camera off to one side."""
        w, h = self.width, self.height
        return [(0.84 * w, 0.92 * h), (0.76 * w, 0.1 * h),
                (0.22 * w, 0.08 * h), (0.12 * w, 0.9 * h)]

    def read_plain(self):
        corners = self.plain_corners()
        if cv2 is not None:
            frame = np.full((self.height, self.width, 3), 200, np.uint8)
            cv2.fillPoly(frame, [np.array(corners, np.int32)], (70, 70, 70))
            side = 112.0
            back = cv2.getPerspectiveTransform(
                np.float32([[side, side], [side, 0], [0, 0], [0, side]]),
                np.float32(corners))
            for (u, v), colour in TEST_TOKENS:
                centre = cv2.perspectiveTransform(
                    np.float32([[[u * side, v * side]]]), back)[0][0]
                # About 2.5 cm across, as a puck.
                cv2.circle(frame, (int(centre[0]), int(centre[1])),
                           max(4, int(min(self.width, self.height) * 0.0095)),
                           colour, -1)
        else:
            # PIL fallback when OpenCV is not installed: draws the same
            # skewed dark board and coloured pucks so outline setup works.
            img = Image.new("RGB", (self.width, self.height), (200, 200, 200))
            painter = ImageDraw.Draw(img)
            painter.polygon([(int(x), int(y)) for x, y in corners],
                            fill=(70, 70, 70))
            br, tr, tl, bl = corners
            radius = max(4, int(min(self.width, self.height) * 0.0095))
            for (u, v), bgr in TEST_TOKENS:
                # Bilinear interpolation inside the skewed board.
                top_x = tl[0] + u * (tr[0] - tl[0])
                top_y = tl[1] + u * (tr[1] - tl[1])
                bot_x = bl[0] + u * (br[0] - bl[0])
                bot_y = bl[1] + u * (br[1] - bl[1])
                cx = top_x + v * (bot_x - top_x)
                cy = top_y + v * (bot_y - top_y)
                rgb = (bgr[2], bgr[1], bgr[0])
                painter.ellipse([cx - radius, cy - radius,
                                 cx + radius, cy + radius], fill=rgb)
            frame = np.array(img, dtype=np.uint8)[:, :, ::-1].copy()
        time.sleep(1 / self.fps)
        return True, frame

    def release(self):
        pass


def list_cameras(root="/sys/class/video4linux"):
    """The cameras connected, as [{"source", "name"}]: on Linux each
    /dev/video device that gives pictures (a camera's other nodes, for
    metadata, have an index over 0), named as the camera names itself.
    Elsewhere, the first few device numbers that open."""
    if os.path.isdir(root):
        found = []
        for entry in os.listdir(root):
            match = re.fullmatch(r"video(\d+)", entry)
            if not match:
                continue

            def read(name):
                try:
                    with open(os.path.join(root, entry, name)) as file:
                        return file.read().strip()
                except OSError:
                    return ""
            if read("index") not in ("", "0"):
                continue
            number = match.group(1)
            found.append({"source": number,
                          "name": f"{read('name') or 'Camera'} "
                                  f"(/dev/video{number})"})
        return sorted(found, key=lambda c: int(c["source"]))
    if cv2 is None:
        return []
    found = []
    for number in range(4):
        camera = cv2.VideoCapture(number)
        if camera.isOpened():
            found.append({"source": str(number), "name": f"Camera {number}"})
        camera.release()
    return found


def open_camera(settings):
    """A cv2.VideoCapture (or TestCamera) for the source, or raises
    RuntimeError saying why not."""
    source = settings["source"]
    if source in ("test", "test-notags"):
        return TestCamera(settings["width"], settings["height"],
                          tags=source == "test", fps=settings["fps"])
    if source.isdigit():
        camera = cv2.VideoCapture(int(source), getattr(cv2, "CAP_V4L2", 0))
    else:
        camera = cv2.VideoCapture(source)
    if not camera.isOpened():
        raise RuntimeError(
            f"could not open camera {source}. Is apriltag_node or another "
            "program using it?")
    # Ask for MJPG before size and rate: USB cameras otherwise default to
    # uncompressed YUYV, which caps 1280x720 at about 10 fps.
    camera.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    camera.set(cv2.CAP_PROP_FRAME_WIDTH, settings["width"])
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, settings["height"])
    camera.set(cv2.CAP_PROP_FPS, settings["fps"])
    if hasattr(cv2, "CAP_PROP_BUFFERSIZE"):
        camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return camera


class Vision:
    """The camera, the tags and the settings behind the Vision tab. Safe
    to use from the web server's threads and the ROS thread at once."""

    def __init__(self, book=None, opener=None):
        self.book = book
        self.opener = opener or open_camera
        self.settings = dict(DEFAULTS)
        self.lock = threading.Lock()
        self.new_frame = threading.Condition(self.lock)
        self.jpeg = None
        self.frame_number = 0
        self.tags = []
        self.tags_at = 0.0
        self.tags_from = None  # "camera" or "topic"
        self.corners = None
        self.fps = 0.0
        self.vision_fps = 0.0
        self.error = None
        self.thread = None
        self.worker = None
        self.running = threading.Event()
        self._jpeg_cache = None
        self._clean_cache = None
        self.publish = None
        self.topic_count = 0
        # Token counting: the colours and zones, whether it runs, what it
        # found, and who is told the counts (the Teams tab).
        self.tokens = copy.deepcopy(token_count.DEFAULTS)
        self.tokens_on = False
        self.token_counts = {}
        self.token_found = []
        self.matrix = None  # the last px to cm matrix, kept if a tag is hidden
        self.tag_corners = None  # the corner tags' arena corners now, px
        self.on_counts = None
        # The px to cm matrix in use and where it came from: "by hand"
        # (corners placed on the picture), "tags" (the corner tags now),
        # "last seen" (a corner tag hidden) or "whole picture" (none seen
        # yet: the picture's edges are the arena's).
        self.view_matrix = None
        self.arena_from = None
        self.frame_size = None  # [width, height] px
        self.raw = None  # the last frame as the camera gave it
        self.tag_cm = {}  # every tag seen in the last frame: (x_cm, y_cm)
        self.live_zones = {}  # the zones as counted, moved by their tags
        self.following = {}  # zone: the tag it follows, while seen
        self.smoother = token_count.Smoother()
        self.steady = {}  # the counts told on, steadied
        # The arena's corners 1 to 4 placed by hand on the picture, as
        # shares of its width and height, or None. They win over the
        # corner tags.
        self.hand_corners = None
        # The picture with nothing drawn on it, made only while a page
        # shows it (the Scoring tab draws its own marks).
        self.clean_jpeg = None
        self.clean_viewers = 0
        # Told the token settings when they change here (for saving).
        self.on_tokens = None
        # Hover-and-click outlines (floor, zones, bases, tokens, robots),
        # saved in match.json through on_outlines when Scoring is wired.
        self.outlines = []
        self.on_outlines = None
        self.refiner = vision_outline.SamRefiner()
        # The floor lock: the outlines and corners above stay as saved;
        # floor_shift moves them to where they are on the picture now.
        self.floor_lock = floor_lock.FloorLock()
        self.floor_shift = None
        self.lock_at = 0.0
        # Tag-free robot tracking from the robot outlines and the learned
        # empty floor (robot_track.py).
        self.robot_track = robot_track.RobotTracker()
        self.track_at = 0.0
        # Which robot is which (robot_ids.py): names in doubt, the Scoring
        # tab's zones (a Base zone's team owns the base under it), and
        # drive(robot number, m/s, rad/s) for the wiggle check, set by
        # the app to Connect robots' driving.
        self.ids = robot_ids.Identifier()
        self.base_zones = None
        self.drive = None
        self.wiggling = None
        self.wiggle_thread = None
        self.wiggled_at = {}
        self.wiggle_step = robot_connect.WIGGLE_STEP

    def say(self, text, level="info"):
        if self.book is not None:
            self.book.add("vision", text, level)

    # ROS side

    def attach(self, node):
        """Reads and, while the camera runs here, publishes /arena/tags on
        node."""
        from std_msgs.msg import String
        publisher = node.create_publisher(String, TOPIC, 10)

        def publish(tags):
            publisher.publish(String(data=json.dumps(tags)))
        self.publish = publish
        node.create_subscription(String, TOPIC, self.take_topic, 10)

    def take_topic(self, message):
        """A /arena/tags message, from apriltag_node or from this app."""
        if self.running.is_set():
            return  # ours
        try:
            tags = json.loads(message.data)
        except ValueError:
            return
        if not isinstance(tags, list):
            return
        with self.lock:
            self.tags = [t for t in tags if isinstance(t, dict) and "id" in t]
            self.tags_at = time.monotonic()
            self.tags_from = "topic"
            self.topic_count += 1

    # Camera side

    def start(self):
        can_plain = (self.settings["source"] == "test-notags"
                     and Image is not None and np is not None)
        if cv2 is None and not can_plain:
            raise RuntimeError("OpenCV is not installed: sudo apt install "
                               "python3-opencv")
        if self.running.is_set():
            return
        camera = self.opener(self.settings)
        self.running.set()
        self.error = None
        self.thread = threading.Thread(target=self.loop, args=(camera,),
                                       daemon=True)
        self.worker = threading.Thread(target=self.worker_loop, daemon=True)
        self.thread.start()
        self.worker.start()
        self.say(f"camera {self.settings['source']} started")

    def stop(self):
        if not self.running.is_set():
            return
        self.running.clear()
        with self.new_frame:
            self.new_frame.notify_all()
        if self.thread is not None:
            self.thread.join(timeout=2)
        if self.worker is not None:
            self.worker.join(timeout=2)
        self.say("camera stopped")

    def loop(self, camera):
        """Reads frames from the camera at full speed, keeping only the
        latest raw frame so slow vision work cannot stall the feed."""
        last, frames = time.monotonic(), 0
        try:
            while self.running.is_set():
                ok, frame = camera.read()
                if not ok:
                    raise RuntimeError("the camera stopped giving frames")
                height, width = frame.shape[:2]
                frames += 1
                now = time.monotonic()
                fps = None
                if now - last >= 0.5:
                    fps = round(frames / (now - last), 1)
                    last, frames = now, 0
                with self.new_frame:
                    self.raw = frame
                    self.frame_size = [width, height]
                    self.frame_number += 1
                    self._jpeg_cache = None
                    self._clean_cache = None
                    if fps is not None:
                        self.fps = fps
                    self.new_frame.notify_all()
        except Exception as error:  # shown on the tab
            self.error = str(error)
            self.say(f"camera: {error}", "error")
        finally:
            camera.release()
            self.running.clear()
            self.fps = 0.0
            with self.new_frame:
                self.new_frame.notify_all()

    def worker_loop(self):
        """Runs tag detection and token counting on the latest frame at
        its own pace, skipping intermediate frames while busy."""
        settings, detector = None, None
        last_seen = 0
        last, frames = time.monotonic(), 0
        try:
            while self.running.is_set():
                with self.new_frame:
                    self.new_frame.wait_for(
                        lambda: self.frame_number != last_seen
                        or not self.running.is_set(),
                        0.5)
                    if not self.running.is_set():
                        break
                    if self.frame_number == last_seen or self.raw is None:
                        continue
                    last_seen = self.frame_number
                    frame = self.raw
                    current = self.settings
                if settings is not current:
                    settings = current
                    detector = Detector(settings) if cv2 is not None else None
                if detector is None:
                    continue
                self.process(frame, detector, settings, encode=False)
                self.track_robots(frame, settings)
                if self.lock_due(settings):
                    self.check_lock(frame)
                frames += 1
                now = time.monotonic()
                if now - last >= 0.5:
                    self.vision_fps = round(frames / (now - last), 1)
                    last, frames = now, 0
        except Exception as error:
            self.say(f"vision worker: {error}", "error")
        finally:
            self.vision_fps = 0.0

    def process(self, frame, detector, settings, encode=True):
        """Finds the tags in frame, publishes them and keeps the latest
        detections. When encode is True (direct calls in tests), also
        stores the raw frame and drawn JPEG."""
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        corners_px, ids = detector.find(grey)
        tags, corners = tags_from_corners(corners_px, ids, settings)
        if encode:
            # Tokens are counted on the picture as it came, not on the tag
            # marks drawn over it (red dots and labels would count as red).
            self.raw = frame.copy()
            quality = [cv2.IMWRITE_JPEG_QUALITY, settings["jpeg_quality"]]
            clean = cv2.imencode(".jpg", self.raw, quality)[1].tobytes() \
                if self.clean_viewers > 0 else None
            hand = self.live_hand()
            height, width = frame.shape[:2]
            draw(frame, tags, hand_points(hand, width, height) if hand
                 else corners, settings)
            counts, found = self.count_tokens(frame, corners, settings, tags,
                                              clean=self.raw)
            ok, jpeg = cv2.imencode(".jpg", frame, quality)
        else:
            counts, found = self.count_tokens(frame, corners, settings, tags,
                                              clean=frame, draw=False)
            ok, jpeg, clean = False, None, None
        if self.publish is not None:
            self.publish(tags)
        with self.new_frame:
            self.tags, self.corners = tags, corners
            self.token_counts, self.token_found = counts, found
            self.tags_at = time.monotonic()
            self.tags_from = "camera"
            if encode:
                if ok:
                    self.jpeg = jpeg.tobytes()
                    self.clean_jpeg = clean
                    self._jpeg_cache = self.jpeg
                    self._clean_cache = clean
                    self.frame_number += 1
                self.new_frame.notify_all()
            else:
                self._jpeg_cache = None

    def count_tokens(self, frame, corners, settings, tags=(), clean=None,
                     draw=True):
        """Counts the tokens in frame when that is on, draws them on
        frame when draw is True, and tells on_counts the steadied counts.
        Gives this frame's (counts, found). The arena's last place is used
        when a corner tag is hidden for a moment (a robot or a hand over
        it), and the whole picture until the corner tags are first seen.
        Corners placed by hand win over all of these. Zones linked to a
        tag in tags move with it. clean is the picture to count on, when
        frame has marks drawn on it."""
        side = settings["arena_cm"]
        height, width = frame.shape[:2]
        self.frame_size = [width, height]
        if corners:
            self.matrix = arena_matrix(corners, side)
        self.tag_corners = corners
        matrix, self.arena_from = self.matrix, \
            "tags" if corners else "last seen"
        hand = self.live_hand()
        if hand:
            matrix = arena_matrix(hand_points(hand, width, height), side)
            self.arena_from = "by hand"
        elif matrix is None:
            matrix = arena_matrix(
                [(width, height), (width, 0), (0, 0), (0, height)], side)
            self.arena_from = "whole picture"
        self.view_matrix = matrix
        self.tag_cm = {}
        for tag in tags or ():
            (x, y), = to_cm(matrix, [(tag["x"], tag["y"])])
            self.tag_cm[int(tag["id"])] = (round(x, 2), round(y, 2))
        tokens = self.tokens
        self.live_zones, self.following = token_count.follow_tags(
            tokens["zones"], tokens.get("tags", {}), self.tag_cm)
        if not self.tokens_on:
            return {}, []
        tokens = dict(tokens, zones=self.live_zones)
        flat = token_count.top_down(frame if clean is None else clean,
                                    matrix, side)
        counts, found = token_count.count_tokens(flat, tokens)
        if draw:
            token_count.draw_overlay(frame, matrix, tokens, found, counts)
        self.steady = self.smoother.add(counts)
        if self.on_counts is not None:
            self.on_counts(self.steady)
        return counts, found

    def robot_seeds(self):
        """[(name, (x_cm, y_cm))] for the robot outlines, where they are
        on the picture now."""
        if self.view_matrix is None or self.frame_size is None:
            return []
        width, height = self.frame_size
        seeds = []
        for item in self.live_outlines():
            if item["kind"] != "robot" or len(item["points"]) < 3:
                continue
            u, v = robot_track.polygon_centre(item["points"])
            (x, y), = to_cm(self.view_matrix, [(u * width, v * height)])
            seeds.append((item["id"], (x, y)))
        return seeds

    def track_robots(self, frame, settings):
        """Follows the robots without tags, at most track_fps a second."""
        now = time.monotonic()
        if self.view_matrix is None or \
                now - self.track_at < 1.0 / settings["track_fps"]:
            return
        self.track_at = now
        floor = next((o["points"] for o in self.live_outlines()
                      if o["kind"] == "floor"), None)
        matrix = self.view_matrix
        try:
            self.robot_track.step(frame, floor,
                                  lambda pts: to_cm(matrix, pts),
                                  self.robot_seeds(), now)
            self.check_ids(now)
        except Exception as error:  # a bad frame must not stop the worker
            self.say(f"robot tracking: {error}", "error")

    def uv_to_cm(self):
        """A function from (u, v) shares of the picture to arena cm, or
        None while the arena is not known."""
        matrix, size = self.view_matrix, self.frame_size
        if matrix is None or size is None:
            return None
        width, height = size
        return lambda points: to_cm(matrix, [(u * width, v * height)
                                             for u, v in points])

    def zones(self):
        return self.base_zones() if self.base_zones is not None else ()

    def check_ids(self, now):
        """Puts back the names of robots tracking may have lost or mixed
        up: by their starting bases, else by wiggling a CPU robot."""
        doubt = self.ids.update(self.robot_track.state(), now)
        if not doubt:
            return
        outlines = self.live_outlines()
        roles = robot_ids.robots(outlines)
        uv_cm = self.uv_to_cm()
        bases = {o["id"]: uv_cm(o["points"]) for o in outlines
                 if o["kind"] == "base"} if uv_cm is not None else {}
        places = robot_ids.by_bases(doubt, roles,
                                    self.robot_track.blobs_now(), bases)
        if places:
            self.robot_track.rebind(places)
            for name in places:
                self.ids.settle(name, "base")
                self.say(f"{roles[name]['name']} ({roles[name]['label']}) "
                         "found on its base")
        for name in doubt:
            role = roles.get(name) or {}
            if name in places or role.get("role") != robot_ids.CPU or \
                    role.get("robot") is None or self.drive is None or \
                    self.wiggling is not None or now - self.wiggled_at.get(
                        name, -math.inf) < robot_ids.WIGGLE_GAP_S:
                continue
            self.wiggling = name
            self.wiggled_at[name] = now
            self.wiggle_thread = threading.Thread(
                target=self.wiggle, args=(name, role), daemon=True)
            self.wiggle_thread.start()
            break

    def wiggle(self, name, role):
        """Turns CPU robot name left and right for a moment and gives its
        name to the blob that turned (as Connect robots does)."""
        number, step = role["robot"], self.wiggle_step
        try:
            self.say(f"{role['name']} (CPU) lost: wiggling robot {number} "
                     "to find it")
            before = self.robot_track.blobs_now()
            try:
                self.drive(number, 0.0, robot_connect.WIGGLE_ANGULAR)
                time.sleep(step)
                during = self.robot_track.blobs_now()
                self.drive(number, 0.0, -robot_connect.WIGGLE_ANGULAR)
                time.sleep(step)
            finally:
                try:
                    self.drive(number, 0.0, 0.0)  # always stop it
                except Exception:
                    pass
            time.sleep(step)
            found = robot_ids.wiggle_match(
                before, during, self.robot_track.blobs_now())
            if found is None:
                self.say(f"wiggled robot {number}, but no one robot was seen "
                         "to turn", "warn")
                return
            self.robot_track.rebind({name: (found["x"], found["y"])})
            self.ids.settle(name, "wiggle")
            self.say(f"{role['name']} (CPU) found by its wiggle")
        except Exception as error:
            self.say(f"wiggle check for {role['name']}: {error}", "warn")
        finally:
            self.wiggling = None

    def robot_rows(self):
        """The tracked robots, each with its side (label CPU or the
        team's name), how sure its name is, and where it is on the
        picture (u, v)."""
        rows = self.robot_track.state()
        roles = robot_ids.robots(self.live_outlines())
        matrix, size = self.view_matrix, self.frame_size
        places = []
        if rows and matrix is not None and size is not None:
            back = np.linalg.inv(np.asarray(matrix, np.float64))
            places = [(x / size[0], y / size[1]) for x, y in to_cm(
                back, [(r["x_cm"], r["y_cm"]) for r in rows])]
        for index, row in enumerate(rows):
            role = roles.get(row["name"]) or robot_ids.side(row["name"])
            how, why = self.ids.state(row["name"])
            row.update(title=role["name"], role=role["role"],
                       team=role["team"], label=role["label"],
                       robot=role["robot"], id=how, id_why=why,
                       wiggling=self.wiggling == row["name"])
            if places:
                row["u"], row["v"] = (round(float(p), 4)
                                      for p in places[index])
        return rows

    def learn_floor(self):
        if self.raw is None or not self.running.is_set():
            raise ValueError("turn the camera on first")
        self.robot_track.learn()
        self.say("learning the empty floor: keep the arena clear")

    def sample(self, x, y):
        """The hue, saturation and value round px (x, y) of the last
        frame, or raises ValueError saying why not."""
        frame = self.raw
        if frame is None or not self.running.is_set():
            raise ValueError("turn the camera on first")
        found = token_count.hsv_at(frame, x, y)
        if found is None:
            raise ValueError("that is off the picture")
        return found

    def _encode(self, frame, settings, clean, overlay):
        """Encodes frame to JPEG, drawing the latest overlay when not clean."""
        if cv2 is None:
            if Image is None:
                return None
            buf = io.BytesIO()
            Image.fromarray(frame[:, :, ::-1]).save(
                buf, format="JPEG", quality=int(settings["jpeg_quality"]))
            return buf.getvalue()
        if clean:
            out = frame
        else:
            tags, corners, hand, tokens_on, matrix, tokens, found, counts = \
                overlay
            arena = hand_points(hand, frame.shape[1], frame.shape[0]) \
                if hand else corners
            draw_arena = settings["draw_arena"] and bool(arena)
            draw_tags = settings["draw_tags"] and bool(tags)
            draw_tok = tokens_on and matrix is not None
            if draw_arena or draw_tags or draw_tok:
                out = frame.copy()
                draw(out, tags, arena, settings)
                if draw_tok:
                    token_count.draw_overlay(out, matrix, tokens, found,
                                             counts)
            else:
                out = frame
        quality = [cv2.IMWRITE_JPEG_QUALITY, settings["jpeg_quality"]]
        ok, jpeg = cv2.imencode(".jpg", out, quality)
        return jpeg.tobytes() if ok else None

    def _snapshot(self, clean=False):
        """Returns (frame_number, cached_jpeg, raw, settings, overlay)."""
        cached = self._clean_cache if clean else self._jpeg_cache
        if cached is not None:
            return self.frame_number, cached, None, None, None
        frame = self.raw
        if frame is None:
            return self.frame_number, None, None, None, None
        settings = self.settings
        overlay = None
        if not clean:
            tokens_on = self.tokens_on
            tokens = dict(self.tokens, zones=self.live_zones) \
                if tokens_on else None
            overlay = (self.tags, self.corners, self.live_hand(), tokens_on,
                       self.view_matrix, tokens, self.token_found,
                       self.token_counts)
        return self.frame_number, None, frame, settings, overlay

    def wait_frame(self, after, timeout=2.0, clean=False):
        """The next JPEG after frame number after: (number, jpeg), or
        (after, None) when none came. clean: the picture with nothing
        drawn on it."""
        with self.new_frame:
            self.new_frame.wait_for(
                lambda: self.frame_number != after or not self.running.is_set(),
                timeout)
            if self.frame_number == after:
                return after, None
            number, cached, frame, settings, overlay = self._snapshot(clean)
        if cached is not None:
            return number, cached
        if frame is None:
            return number, None
        jpeg = self._encode(frame, settings, clean, overlay)
        if jpeg is not None:
            with self.lock:
                if self.frame_number == number:
                    if clean:
                        self._clean_cache = jpeg
                        self.clean_jpeg = jpeg
                    else:
                        self._jpeg_cache = jpeg
                        self.jpeg = jpeg
        return number, jpeg

    # The floor lock

    def _moved(self, points):
        """points (shares) where they are on the picture now."""
        shift = self.floor_shift
        if shift is None or not points:
            return copy.deepcopy(points)
        return [[round(float(u), 4), round(float(v), 4)]
                for u, v in floor_lock.move(shift, points)]

    def live_hand(self):
        """The corners placed by hand, moved with the camera."""
        return self._moved(self.hand_corners) if self.hand_corners else \
            self.hand_corners

    def live_outlines(self):
        """The outlines, moved with the camera."""
        return [dict(o, points=self._moved(o["points"]),
                     meta=copy.deepcopy(o.get("meta", {})))
                for o in self.outlines]

    def lock_due(self, settings):
        """Whether the lock should look at the picture now: every
        lock_every s, or at once when the outlines changed."""
        if time.monotonic() - self.lock_at >= settings["lock_every"]:
            return True
        return settings["floor_lock"] and self.floor_lock.key != \
            floor_lock.outline_key(self.outlines, self.hand_corners)

    def check_lock(self, frame):
        """Matches frame to the lock's reference picture and moves the
        outlines and corners to follow."""
        self.lock_at = time.monotonic()
        settings = self.settings
        if not settings["floor_lock"]:
            if self.floor_lock.state != "off":
                self.floor_lock.forget()
                self.floor_lock.state = "off"
            self.floor_shift = None
            return
        key = floor_lock.outline_key(self.outlines, self.hand_corners)
        before = self.floor_lock.state
        try:
            shift = self.floor_lock.check(frame, key, self.tag_corners,
                                          settings["lock_tags"])
        except Exception as error:  # a bad match must not stop the camera
            self.say(f"floor lock: {error}", "error")
            return
        with self.lock:
            self.floor_shift = shift
            self._jpeg_cache = None
        now = self.floor_lock.state
        if now != before and "lost" in (now, before):
            self.say(f"floor lock {now}: {self.floor_lock.detail}",
                     "warn" if now == "lost" else "info")

    def lock_status(self):
        status = self.floor_lock.status()
        status["on"] = bool(self.settings["floor_lock"])
        if not status["on"]:
            status["state"] = "off"
        return status

    # The page

    def state(self):
        robots = self.robot_rows()
        with self.lock:
            age = time.monotonic() - self.tags_at if self.tags_at else None
            tags = self.tags if age is not None and age < STALE else []
            return {
                "opencv": cv2.__version__ if cv2 is not None else None,
                "ros": self.publish is not None,
                "running": self.running.is_set(),
                "source": self.settings["source"],
                "fps": self.fps,
                "vision_fps": self.vision_fps,
                "error": self.error,
                "tags_from": self.tags_from if tags else None,
                "tags_age": None if age is None else round(age, 2),
                "topic_messages": self.topic_count,
                "arena_found": all(any(t.get("id") == c for t in tags)
                                   for c in CORNER_TAGS),
                "tags": tags,
                "settings": dict(self.settings),
                "tokens": {"on": self.tokens_on, "config": self.tokens,
                           "counts": self.token_counts,
                           "steady": self.steady,
                           "found": len(self.token_found),
                           "arena_known": self.matrix is not None,
                           "live_zones": self.live_zones,
                           "following": self.following},
                "frame": self.frame_size,
                "arena_from": self.arena_from,
                "matrix": None if self.view_matrix is None
                else [[float(v) for v in row] for row in self.view_matrix],
                "tag_cm": {str(k): v for k, v in self.tag_cm.items()},
                "outlines": self.live_outlines(),
                "hand_corners": self.live_hand(),
                "lock": self.lock_status(),
                "robots": robots,
                "track": self.robot_track.status(),
                "sam": self.refiner.status(),
                "can_test_plain": bool(Image is not None and np is not None),
            }

    def _latest_frame(self):
        with self.lock:
            frame = self.raw
        if frame is None:
            raise ValueError("turn the camera on first")
        return frame

    def preview_outline(self, body):
        """Fast colour/edge outline under the cursor (u, v) for hover."""
        if not isinstance(body, dict):
            raise ValueError("send a JSON object")
        frame = self._latest_frame()
        tol = body.get("tolerance", vision_outline.DEFAULT_TOLERANCE)
        return vision_outline.fast_outline(
            frame, body.get("u"), body.get("v"), tolerance=tol)

    def click_outline(self, body):
        """Refines the clicked surface at (u, v) with the CPU cut-out model,
        falling back to the fast outline if missing or slow."""
        if not isinstance(body, dict):
            raise ValueError("send a JSON object")
        frame = self._latest_frame()
        tol = body.get("tolerance", vision_outline.DEFAULT_TOLERANCE)
        timeout = float(body.get("timeout", vision_outline.DEFAULT_TIMEOUT_S))
        return vision_outline.refine_outline(
            frame, body.get("u"), body.get("v"),
            refiner=self.refiner, timeout_s=timeout, tolerance=tol)

    def snap_outline(self, body):
        """Snaps an outline's points to an oval or a rectangle."""
        if not isinstance(body, dict):
            raise ValueError("send a JSON object")
        shape = str(body.get("shape", "")).strip().lower()
        points = body.get("points")
        if not isinstance(points, list):
            raise ValueError("give a list of points")
        count = body.get("count", 16)
        snapped = vision_outline.snap_outline(points, shape, count=count)
        return {"points": snapped, "shape": shape}

    def set_outlines(self, body):
        """Saves the Vision tab's outlines (floor, zones, bases, tokens,
        robots). A floor outline also updates hand_corners for #66
        compatibility and persists to match.json via on_outlines."""
        if not isinstance(body, dict):
            raise ValueError("send a JSON object")
        cleaned = vision_outline.clean_outlines(body.get("outlines", []))
        # A robot clicked on a base starts there and takes its owner's side.
        cleaned = robot_ids.register(cleaned, self.uv_to_cm(), self.zones())
        floor = next((o for o in cleaned if o["kind"] == "floor"), None)
        floor_corners = (vision_outline.floor_to_corners(floor["points"])
                         if floor is not None else None)
        with self.lock:
            self.outlines = cleaned
            self.hand_corners = floor_corners
            # Saved where they are on the picture now: no shift until the
            # lock takes this picture as its new reference.
            self.floor_shift = None
            self._jpeg_cache = None
        if self.on_outlines is not None:
            self.on_outlines(copy.deepcopy(cleaned), floor_corners)
        self.say(f"outlines saved ({len(cleaned)})")

    def change(self, asked):
        """Changes the settings asked. A new source restarts the camera."""
        settings = clean_settings(asked, self.settings)
        restart = self.running.is_set() and any(
            settings[k] != self.settings[k]
            for k in ("source", "width", "height", "fps"))
        if restart:
            self.stop()
        self.settings = settings
        if restart:
            self.start()

    def change_tokens(self, asked):
        """Changes the token colours and zones, or turns counting on or
        off ({"on": true}); the rest is as token_count.clean_config."""
        asked = dict(asked)
        on = asked.pop("on", None)
        config = token_count.clean_config(asked, self.tokens)
        if on is not None and not isinstance(on, bool):
            raise ValueError("on is true or false")
        self.tokens = config
        self.smoother.clear()
        if on is not None and on != self.tokens_on:
            self.tokens_on = on
            if not on:
                self.token_counts, self.token_found = {}, []
                self.steady = {}
            self.say("token counting " + ("on" if on else "off"))
        if asked and self.on_tokens is not None:
            self.on_tokens(copy.deepcopy(config))

    def cameras(self):
        """The cameras to pick from: those connected, the one in use (it
        may be a URL, or held open so not listed), and the test one."""
        cameras = list_cameras() if not self.running.is_set() or \
            os.path.isdir("/sys/class/video4linux") else []
        source = self.settings["source"]
        if not source.startswith("test") and \
                all(c["source"] != source for c in cameras):
            name = f"Camera {source}, not found" if source.isdigit() \
                else source
            cameras.append({"source": source, "name": name})
        return cameras + [{"source": "test", "name": "Test camera "
                           "(made-up arena)"},
                          {"source": "test-notags", "name": "Test camera, "
                           "no tags (made-up arena)"}]

    def get(self, path):
        """GET routes: (status, body), or None for a path not the tab's."""
        if path == "/api/vision":
            return 200, self.state()
        if path == "/api/vision/cameras":
            return 200, {"cameras": self.cameras()}
        if path == "/vision/frame.jpg":
            with self.lock:
                number, cached, frame, settings, overlay = \
                    self._snapshot(clean=False)
                fallback = self.jpeg
            if cached is not None:
                return 200, cached, "image/jpeg"
            if frame is not None:
                jpeg = self._encode(frame, settings, False, overlay)
                if jpeg is not None:
                    with self.lock:
                        if self.frame_number == number:
                            self._jpeg_cache = jpeg
                            self.jpeg = jpeg
                    return 200, jpeg, "image/jpeg"
            if fallback is not None:
                return 200, fallback, "image/jpeg"
            return 404, {"error": "no picture yet"}
        return None

    def post(self, path, read_body):
        """POST routes: start, stop, outlines and the settings."""
        try:
            if path == "/api/vision/start":
                self.start()
            elif path == "/api/vision/stop":
                self.stop()
            elif path == "/api/vision":
                self.change(read_body())
            elif path == "/api/vision/tokens":
                self.change_tokens(read_body())
            elif path == "/api/vision/outline/preview":
                return 200, self.preview_outline(read_body())
            elif path == "/api/vision/outline/click":
                return 200, self.click_outline(read_body())
            elif path == "/api/vision/outline/snap":
                return 200, self.snap_outline(read_body())
            elif path == "/api/vision/outlines":
                self.set_outlines(read_body())
            elif path == "/api/vision/track":
                body = read_body()
                if not isinstance(body, dict):
                    raise ValueError("send a JSON object")
                if body.get("forget"):
                    self.robot_track.forget()
                else:
                    self.learn_floor()
            else:
                return None
        except (RuntimeError, ValueError) as error:
            return 400, {"error": str(error)}
        return 200, self.state()

    def stream(self, write, clean=False):
        """Writes the picture as an MJPEG stream through write(bytes) until
        the camera stops or write raises. clean: with nothing drawn on
        it."""
        number = 0
        if clean:
            with self.lock:
                self.clean_viewers += 1
        try:
            while self.running.is_set():
                number, jpeg = self.wait_frame(number, clean=clean)
                if jpeg is None:
                    continue
                write(b"--" + BOUNDARY.encode() + b"\r\n"
                      b"Content-Type: image/jpeg\r\n"
                      + f"Content-Length: {len(jpeg)}\r\n\r\n".encode()
                      + jpeg + b"\r\n")
        finally:
            if clean:
                with self.lock:
                    self.clean_viewers -= 1
