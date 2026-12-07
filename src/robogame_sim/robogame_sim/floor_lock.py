"""Keeps the floor outline and zones in place when the arena camera is
nudged, with no AprilTags needed.

When the floor (or any outline) is set on the Vision tab, a small grey
copy of the picture is kept as the reference. About once a second (not
every frame: the host PC is slow) the live picture is matched to it and
the outlines are moved by what was found:

1. Features: ORB corners matched between the two pictures and a
   homography fitted to them with RANSAC (needs OpenCV).
2. Edges, the backup: the pictures' edges lined up by phase correlation,
   trying small turns of the camera. Plain numpy, so it works without
   OpenCV, and on bare walls where ORB finds too little.
3. Corner tags, the optional last resort: if the four corner tags were in
   view when the reference was taken and are in view now.

If none of these work, the last good move is kept and the lock says
"lost". Points are shares of the picture's width and height, as the
outlines are, so a new camera resolution does not break the lock.

The shift is always worked out from the reference, never chained from
the last one, so small errors do not add up.
"""

import json
import math
import os
import time

try:
    import numpy as np
except ImportError:
    np = None

try:
    import cv2
except ImportError:
    cv2 = None

try:
    from PIL import Image
except ImportError:
    Image = None

# The reference and live pictures are shrunk to this many px across their
# longer side before features are found, and to EDGE_DIM for the edges.
REF_DIM = 480
EDGE_DIM = 256
# Features: how many to look for, Lowe's ratio test, the RANSAC distance
# in REF_DIM px, and how many must agree.
ORB_FEATURES = 1000
RATIO = 0.75
RANSAC_PX = 3.0
MIN_INLIERS = 15
# Edges: the camera turns tried, in degrees, and how sharp the phase
# correlation peak must be (1 is a perfect match, noise is under 0.05).
EDGE_TURN = 8.0
EDGE_PEAK = 0.08
# A move bigger than this share of the picture, or a squash of the
# floor's area beyond these, is taken as a bad match, not a nudge.
MAX_MOVE = 0.25
AREA_RANGE = (0.6, 1.6)
# Under this many px of move the lock says "locked", over it "following".
STILL_PX = 1.5


def outline_key(outlines, hand_corners):
    """A string that changes whenever the saved outlines or corners do."""
    return json.dumps([outlines or [], hand_corners or None],
                      sort_keys=True)


def grey_small(frame, dim):
    """frame (BGR or grey) as grey uint8, shrunk so its longer side is at
    most dim px."""
    if frame.ndim == 3:
        if cv2 is not None:
            grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        else:
            grey = (frame[:, :, 0] * 0.114 + frame[:, :, 1] * 0.587
                    + frame[:, :, 2] * 0.299).astype(np.uint8)
    else:
        grey = frame.astype(np.uint8)
    height, width = grey.shape
    scale = dim / max(width, height)
    if scale >= 1:
        return grey
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    if cv2 is not None:
        return cv2.resize(grey, size, interpolation=cv2.INTER_AREA)
    if Image is not None:
        return np.asarray(Image.fromarray(grey).resize(size, Image.BILINEAR))
    rows = (np.arange(size[1]) / scale).astype(int)
    cols = (np.arange(size[0]) / scale).astype(int)
    return grey[rows][:, cols]


def to_shares(matrix, size_from, size_to):
    """A homography in px (size_from picture to size_to picture) as one in
    shares of each picture's width and height."""
    (wf, hf), (wt, ht) = size_from, size_to
    into = np.diag([wf, hf, 1.0])
    out = np.diag([1.0 / wt, 1.0 / ht, 1.0])
    return out @ matrix @ into


def move(matrix, points):
    """points ([[u, v], ...]) through the 3x3 matrix."""
    out = []
    for u, v in points:
        x, y, w = matrix @ np.array([float(u), float(v), 1.0])
        out.append([x / w, y / w])
    return out


def homography_4(src, dst):
    """The homography taking four points src to dst, no OpenCV needed."""
    rows, rhs = [], []
    for (x, y), (u, v) in zip(src, dst):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        rhs += [u, v]
    h = np.linalg.solve(np.array(rows, float), np.array(rhs, float))
    return np.append(h, 1.0).reshape(3, 3)


def sane(matrix):
    """Whether a homography in shares looks like a nudge: the picture's
    corners move under MAX_MOVE, stay in order, and the area keeps
    within AREA_RANGE."""
    if matrix is None or not np.all(np.isfinite(matrix)):
        return False
    square = [[0, 0], [1, 0], [1, 1], [0, 1]]
    try:
        moved = np.array(move(matrix, square))
    except (FloatingPointError, ZeroDivisionError):
        return False
    if not np.all(np.isfinite(moved)):
        return False
    if np.max(np.abs(moved - np.array(square))) > MAX_MOVE:
        return False
    turns = []
    for i in range(4):
        a, b, c = moved[i], moved[(i + 1) % 4], moved[(i + 2) % 4]
        turns.append((b[0] - a[0]) * (c[1] - b[1])
                     - (b[1] - a[1]) * (c[0] - b[0]))
    if not (all(t > 0 for t in turns) or all(t < 0 for t in turns)):
        return False
    x, y = moved[:, 0], moved[:, 1]
    area = 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
    return AREA_RANGE[0] <= area <= AREA_RANGE[1]


# Features (ORB)

def orb_features(grey):
    """ORB keypoints' points and descriptors of grey, or (None, None)."""
    if cv2 is None:
        return None, None
    orb = cv2.ORB_create(nfeatures=ORB_FEATURES)
    points, descriptors = orb.detectAndCompute(grey, None)
    if descriptors is None or len(points) < MIN_INLIERS:
        return None, None
    return np.float32([p.pt for p in points]), descriptors


def match_features(ref, live_grey):
    """The homography (REF_DIM px, reference to live) from ORB features,
    and how many matches agreed; (None, inliers) when too few did. ref is
    (points, descriptors) of the reference."""
    ref_points, ref_desc = ref
    if cv2 is None or ref_desc is None:
        return None, 0
    live_points, live_desc = orb_features(live_grey)
    if live_desc is None:
        return None, 0
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    pairs = matcher.knnMatch(ref_desc, live_desc, k=2)
    good = [p[0] for p in pairs
            if len(p) == 2 and p[0].distance < RATIO * p[1].distance]
    if len(good) < MIN_INLIERS:
        return None, len(good)
    src = ref_points[[m.queryIdx for m in good]].reshape(-1, 1, 2)
    dst = live_points[[m.trainIdx for m in good]].reshape(-1, 1, 2)
    matrix, mask = cv2.findHomography(src, dst, cv2.RANSAC, RANSAC_PX)
    inliers = int(mask.sum()) if mask is not None else 0
    if matrix is None or inliers < MIN_INLIERS:
        return None, inliers
    return matrix, inliers


# Edges (phase correlation, numpy only)

def edges(grey):
    """The edge strength of a grey picture, float32."""
    g = grey.astype(np.float32)
    # A light 3x3 blur first, so noise does not count as edges.
    g = (g + np.roll(g, 1, 0) + np.roll(g, -1, 0)) / 3
    g = (g + np.roll(g, 1, 1) + np.roll(g, -1, 1)) / 3
    gx = np.zeros_like(g)
    gy = np.zeros_like(g)
    gx[:, 1:-1] = g[:, 2:] - g[:, :-2]
    gy[1:-1, :] = g[2:, :] - g[:-2, :]
    out = np.hypot(gx, gy)
    out[:2, :] = out[-2:, :] = 0
    out[:, :2] = out[:, -2:] = 0
    return out


def turn_about_centre(picture, degrees):
    """picture sampled at its centre + R(degrees)(x - centre) for each x,
    bilinear, zero off the edges."""
    height, width = picture.shape
    cx, cy = (width - 1) / 2, (height - 1) / 2
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
    dx, dy = xs - cx, ys - cy
    sx = cx + c * dx - s * dy
    sy = cy + s * dx + c * dy
    x0 = np.floor(sx).astype(int)
    y0 = np.floor(sy).astype(int)
    fx, fy = sx - x0, sy - y0
    out = np.zeros_like(picture)
    for ox, oy, weight in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)),
                           (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
        px, py = x0 + ox, y0 + oy
        inside = (px >= 0) & (px < width) & (py >= 0) & (py < height)
        out[inside] += weight[inside] * picture[py[inside], px[inside]]
    return out


def phase_shift(ref_fft, live, window):
    """(dx, dy, peak): live is the reference moved by (dx, dy) px, and how
    sharp the match is."""
    spectrum = np.fft.fft2(live * window) * np.conj(ref_fft)
    spectrum /= np.abs(spectrum) + 1e-9
    corr = np.real(np.fft.ifft2(spectrum))
    height, width = corr.shape
    py, px = np.unravel_index(np.argmax(corr), corr.shape)
    peak = float(corr[py, px])

    def refine(left, centre, right):
        bend = left - 2 * centre + right
        return 0.0 if bend >= 0 else 0.5 * (left - right) / bend

    dx = px + refine(corr[py, (px - 1) % width], corr[py, px],
                     corr[py, (px + 1) % width])
    dy = py + refine(corr[(py - 1) % height, px], corr[py, px],
                     corr[(py + 1) % height, px])
    if dx > width / 2:
        dx -= width
    if dy > height / 2:
        dy -= height
    return dx, dy, peak


def match_edges(ref_edges, live_grey):
    """The homography (EDGE_DIM px, reference to live) from the pictures'
    edges, a turn and a slide, and the match's peak; (None, peak) when
    the peak is too weak. ref_edges is edges() of the reference at the
    same size as live_grey."""
    live = edges(live_grey)
    if live.shape != ref_edges.shape:
        return None, 0.0
    height, width = live.shape
    window = np.outer(np.hanning(height), np.hanning(width)).astype(np.float32)
    ref_fft = np.fft.fft2(ref_edges * window)

    def at(degrees):
        return phase_shift(ref_fft, turn_about_centre(live, degrees), window)

    tried = {}
    for degrees in np.arange(-EDGE_TURN, EDGE_TURN + 0.01, 1.0):
        tried[float(degrees)] = at(degrees)
    best = max(tried, key=lambda d: tried[d][2])
    for step in (0.5, 0.25):
        for degrees in (best - step, best + step):
            if degrees not in tried:
                tried[degrees] = at(degrees)
        best = max(tried, key=lambda d: tried[d][2])
    dx, dy, peak = tried[best]
    if peak < EDGE_PEAK:
        return None, peak
    # live(c + R(x - c)) = ref(x - d'), so live = T(ref) with
    # T(q) = c + R(q - c) + R d'.
    a = math.radians(best)
    turn = np.array([[math.cos(a), -math.sin(a)],
                     [math.sin(a), math.cos(a)]])
    centre = np.array([(width - 1) / 2, (height - 1) / 2])
    slide = turn @ np.array([dx, dy])
    matrix = np.eye(3)
    matrix[:2, :2] = turn
    matrix[:2, 2] = centre - turn @ centre + slide
    return matrix, peak


class FloorLock:
    """The reference picture and the move found from it. Used from the
    Vision tab's worker thread; status() is safe from any thread."""

    def __init__(self, path=None):
        self.path = path  # where the reference is kept, or None
        self.key = None  # outline_key() of what the reference was set for
        self.ref = None  # grey, REF_DIM
        self.ref_size = None  # (w, h) of ref
        self.ref_features = (None, None)
        self.ref_edges = None
        self.ref_tags = None  # the corner tags' places then, shares
        self.shift = None  # 3x3, shares, reference to live; None: none
        self.state = "no floor"
        self.method = None
        self.detail = ""
        self.checked = 0.0
        self.size = None  # (w, h) px of the last picture checked

    # The reference

    def take(self, frame, key, tag_corners=None):
        """Keeps frame as the reference for the outlines with key."""
        self._use(grey_small(frame, REF_DIM), key,
                  self._shares(tag_corners, frame))
        self._save()

    def _use(self, grey, key, tags):
        self.key = key
        self.ref = grey
        self.ref_size = (grey.shape[1], grey.shape[0])
        self.ref_features = orb_features(grey)
        self.ref_edges = edges(grey_small(grey, EDGE_DIM))
        self.ref_tags = tags
        self.shift = None
        self.state, self.method, self.detail = "locked", None, \
            "reference picture taken"

    def _save(self):
        if not self.path or self.ref is None:
            return
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            part = self.path + ".part.npz"
            np.savez_compressed(
                part, grey=self.ref, key=np.array(self.key),
                tags=np.array(self.ref_tags if self.ref_tags else [], float))
            os.replace(part, self.path)
        except OSError:
            pass  # the lock still works, it is just not kept

    def load(self, key):
        """Uses the reference kept at path, if it was taken for key."""
        if not self.path or not os.path.exists(self.path):
            return False
        try:
            with np.load(self.path) as kept:
                if str(kept["key"]) != key:
                    return False
                tags = kept["tags"].tolist() or None
                self._use(kept["grey"], key, tags)
        except (OSError, ValueError, KeyError):
            return False
        self.detail = "reference picture loaded"
        return True

    def forget(self):
        """Drops the reference: the next frame is taken as the new one."""
        self.key = None
        self.ref = None
        self.shift = None
        self.state, self.method, self.detail = "no floor", None, ""

    @staticmethod
    def _shares(points, frame):
        if not points:
            return None
        height, width = frame.shape[:2]
        return [[float(x) / width, float(y) / height] for x, y in points]

    # Matching

    def check(self, frame, key, tag_corners=None, use_tags=True, now=None):
        """Matches frame to the reference and updates the shift. A new key
        (the outlines changed) takes frame as the new reference. Gives the
        shift (3x3 in shares, or None for none)."""
        self.checked = time.monotonic() if now is None else now
        self.size = (frame.shape[1], frame.shape[0])
        if key == outline_key(None, None):
            self.forget()
            return None
        if key != self.key:
            if not self.load(key):
                self.take(frame, key, tag_corners)
            return self.shift
        live = grey_small(frame, REF_DIM)
        live_size = (live.shape[1], live.shape[0])
        found, method, detail = None, None, ""
        matrix, inliers = match_features(self.ref_features, live)
        if matrix is not None:
            found = to_shares(matrix, self.ref_size, live_size)
            method, detail = "features", f"{inliers} features agree"
        if not sane(found):
            found = None
            small = grey_small(live, EDGE_DIM)
            matrix, peak = match_edges(self.ref_edges, small)
            if matrix is not None:
                found = to_shares(matrix, (self.ref_edges.shape[1],
                                           self.ref_edges.shape[0]),
                                  (small.shape[1], small.shape[0]))
                method, detail = "edges", f"edges match {peak:.2f}"
        if not sane(found):
            found = None
            live_tags = self._shares(tag_corners, frame)
            if use_tags and self.ref_tags and live_tags:
                found = homography_4(self.ref_tags, live_tags)
                method, detail = "tags", "from the corner tags"
        if not sane(found):
            self.state, self.detail = "lost", \
                "no match: keeping the last place"
            return self.shift
        self.method, self.detail = method, detail
        self.shift = found
        self.state = "following" if self.moved_px(frame) > STILL_PX \
            else "locked"
        return self.shift

    def moved_px(self, frame=None, size=None):
        """How far the picture's corners have moved, most, in px."""
        if self.shift is None:
            return 0.0
        if size is None:
            size = (frame.shape[1], frame.shape[0])
        square = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float)
        moved = np.array(move(self.shift, square))
        return float(np.max(np.hypot((moved - square)[:, 0] * size[0],
                                     (moved - square)[:, 1] * size[1])))

    def status(self, size=None):
        """What the Vision tab's lock badge shows."""
        size = size or self.size
        moved = round(self.moved_px(size=size), 1) if size and \
            self.shift is not None else 0.0
        return {"state": self.state, "method": self.method,
                "detail": self.detail, "moved_px": moved,
                "reference": self.ref is not None,
                "age": round(time.monotonic() - self.checked, 1)
                if self.checked else None}
