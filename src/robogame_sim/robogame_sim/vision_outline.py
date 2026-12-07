"""Hover-and-click outline tool for the Vision tab.

Everything on the arena picture — the floor (any shape, such as an oval
table or a polygon), zones, bases, tokens and robots — is set up the same
way:

1. Hover: fast_outline() runs a quick colour + edge flood fill on a
   downscaled frame so the region under the cursor is outlined live
   without loading a low-powered host PC.
2. Click: refine_outline() refines the clicked region with a small
   pre-trained cut-out model (MobileSAM-class ONNX, CPU only, loaded
   lazily on the first click). If the model is missing, errors out or
   takes longer than its time budget, it falls back to fast_outline().
3. Edit: the user can drag any point of the outline, or snap it in one
   tap to an oval (snap_oval) or a rectangle (snap_rectangle).

All outline coordinates are stored as [u, v] shares of the camera
picture's width and height (0 to 1), so changing camera resolution keeps
them in place.
"""

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import math
import os
import threading
import time

import numpy as np

try:
    import cv2
except ImportError:
    cv2 = None

try:
    from scipy import ndimage
except ImportError:
    ndimage = None

try:
    import onnxruntime as ort
except ImportError:
    ort = None


KINDS = ("floor", "zone", "base", "token", "robot")
KIND_LABELS = {
    "floor": "Floor",
    "zone": "Zone",
    "base": "Base",
    "token": "Token",
    "robot": "Robot",
}
KIND_COLOURS = {
    "floor": "#4aa3ff",
    "zone": "#36c5f0",
    "base": "#f0a536",
    "token": "#e05a7a",
    "robot": "#5cc28a",
}
SHAPES = ("polygon", "oval", "rectangle")

DEFAULT_TOLERANCE = 28.0
DEFAULT_EDGE_THRESHOLD = 42.0
DEFAULT_MAX_DIM = 240
DEFAULT_MAX_POINTS = 20
DEFAULT_TIMEOUT_S = 1.5
MAX_OUTLINES = 48
MAX_POINTS = 64
MAX_NAME = 32


# ---------------------------------------------------------------------------
# Polygon geometry and simplification
# ---------------------------------------------------------------------------

def _polygon_area(points):
    """Signed area of a closed polygon (positive for counter-clockwise in
    standard math coordinates)."""
    if len(points) < 3:
        return 0.0
    total = 0.0
    n = len(points)
    for i in range(n):
        x0, y0 = points[i]
        x1, y1 = points[(i + 1) % n]
        total += x0 * y1 - x1 * y0
    return total / 2.0


def _point_line_distance(point, start, end):
    px, py = point
    ax, ay = start
    bx, by = end
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _rdp_open(points, epsilon):
    """Ramer-Douglas-Peucker simplification for an open polyline."""
    if len(points) <= 2:
        return list(points)
    start, end = points[0], points[-1]
    best_idx = 0
    best_dist = -1.0
    for i in range(1, len(points) - 1):
        d = _point_line_distance(points[i], start, end)
        if d > best_dist:
            best_dist = d
            best_idx = i
    if best_dist > epsilon:
        left = _rdp_open(points[:best_idx + 1], epsilon)
        right = _rdp_open(points[best_idx:], epsilon)
        return left[:-1] + right
    return [start, end]


def simplify_closed(points, max_points=DEFAULT_MAX_POINTS):
    """Simplifies a closed polygon to at most max_points vertices while
    keeping at least 3."""
    if len(points) <= 3:
        return list(points)
    pts = list(points)
    # Remove consecutive duplicates.
    dedup = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - dedup[-1][0]) > 1e-6 or abs(p[1] - dedup[-1][1]) > 1e-6:
            dedup.append(p)
    if len(dedup) > 1 and abs(dedup[0][0] - dedup[-1][0]) <= 1e-6 and \
            abs(dedup[0][1] - dedup[-1][1]) <= 1e-6:
        dedup.pop()
    if len(dedup) <= 3:
        return dedup

    # Estimate perimeter to pick an adaptive epsilon.
    perim = sum(
        math.hypot(dedup[(i + 1) % len(dedup)][0] - dedup[i][0],
                   dedup[(i + 1) % len(dedup)][1] - dedup[i][1])
        for i in range(len(dedup))
    )
    if perim <= 1e-9:
        return dedup[:3]

    # Split the loop at its two farthest points so RDP treats it symmetrically.
    p0 = dedup[0]
    far_a = max(range(len(dedup)),
                key=lambda i: (dedup[i][0] - p0[0]) ** 2
                + (dedup[i][1] - p0[1]) ** 2)
    pa = dedup[far_a]
    far_b = max(range(len(dedup)),
                key=lambda i: (dedup[i][0] - pa[0]) ** 2
                + (dedup[i][1] - pa[1]) ** 2)
    if far_a == far_b:
        return dedup[:max(3, min(len(dedup), max_points))]
    if far_a > far_b:
        far_a, far_b = far_b, far_a
    half1 = dedup[far_a:far_b + 1]
    half2 = dedup[far_b:] + dedup[:far_a + 1]

    eps = perim * 0.008
    result = dedup
    for _ in range(12):
        s1 = _rdp_open(half1, eps)
        s2 = _rdp_open(half2, eps)
        cand = s1[:-1] + s2[:-1]
        if len(cand) >= 3:
            result = cand
        if len(cand) <= max_points:
            break
        eps *= 1.45
    if len(result) > max_points:
        step = len(result) / max_points
        result = [result[int(i * step)] for i in range(max_points)]
    return result


def _trace_boundary(mask):
    """Moore-neighbor boundary trace on a 2D boolean mask (returns (x, y)
    pixels along the outer contour of the True region)."""
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return []
    h, w = mask.shape
    # Start at the top-most, then left-most True pixel.
    order = np.lexsort((xs, ys))
    sy, sx = int(ys[order[0]]), int(xs[order[0]])
    if len(ys) == 1:
        return [(sx, sy)]

    # 8-connected clockwise offsets: E, SE, S, SW, W, NW, N, NE.
    dirs = [(1, 0), (1, 1), (0, 1), (-1, 1),
            (-1, 0), (-1, -1), (0, -1), (1, -1)]
    contour = [(sx, sy)]
    cy, cx = sy, sx
    # Came from West (index 4), so begin scanning at index 5 (NW).
    back = 4
    limit = h * w * 4 + 16
    for _ in range(limit):
        start_dir = (back + 1) % 8
        found = False
        for k in range(8):
            d = (start_dir + k) % 8
            dx, dy = dirs[d]
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < w and 0 <= ny < h and mask[ny, nx]:
                cx, cy = nx, ny
                back = (d + 4) % 8
                found = True
                break
        if not found:
            break
        if cx == sx and cy == sy:
            break
        contour.append((cx, cy))
    return contour


def mask_to_polygon(mask, max_points=DEFAULT_MAX_POINTS):
    """Converts a 2D boolean mask into normalized [[u, v], ...] points
    in [0, 1]. Returns [] if the mask is empty or degenerate."""
    if mask is None or mask.ndim != 2:
        return []
    h, w = mask.shape
    if h == 0 or w == 0 or not np.any(mask):
        return []

    if cv2 is not None:
        u8 = (mask.astype(np.uint8) * 255)
        contours, _ = cv2.findContours(
            u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not contours:
            return []
        largest = max(contours, key=cv2.contourArea)
        raw = [(float(p[0][0]), float(p[0][1])) for p in largest]
    else:
        raw = [(float(x), float(y)) for x, y in _trace_boundary(mask)]

    if len(raw) < 3:
        ys, xs = np.nonzero(mask)
        if len(xs) == 0:
            return []
        x0, x1 = float(xs.min()), float(xs.max()) + 1.0
        y0, y1 = float(ys.min()), float(ys.max()) + 1.0
        raw = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

    norm = [((x + 0.5) / w, (y + 0.5) / h) for x, y in raw]
    simple = simplify_closed(norm, max_points=max_points)
    return [[round(max(0.0, min(1.0, u)), 4),
             round(max(0.0, min(1.0, v)), 4)] for u, v in simple]


def _fallback_box(u, v, radius=0.05):
    u0, u1 = max(0.0, u - radius), min(1.0, u + radius)
    v0, v1 = max(0.0, v - radius), min(1.0, v + radius)
    return [[round(u1, 4), round(v1, 4)],
            [round(u1, 4), round(v0, 4)],
            [round(u0, 4), round(v0, 4)],
            [round(u0, 4), round(v1, 4)]]


# ---------------------------------------------------------------------------
# Fast colour + edge outline (runs on hover)
# ---------------------------------------------------------------------------

def _downscale(frame, max_dim):
    h, w = frame.shape[:2]
    longest = max(h, w)
    if longest <= max_dim:
        return frame
    scale = max_dim / float(longest)
    nw = max(16, int(round(w * scale)))
    nh = max(16, int(round(h * scale)))
    if cv2 is not None:
        return cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA)
    yi = np.linspace(0, h - 1, nh).astype(np.int32)
    xi = np.linspace(0, w - 1, nw).astype(np.int32)
    return frame[np.ix_(yi, xi)]


def _connected_component(passable, sx, sy):
    """Returns a boolean mask of the 4-connected True component containing
    (sx, sy)."""
    h, w = passable.shape
    if cv2 is not None:
        u8 = passable.astype(np.uint8)
        _, labels = cv2.connectedComponents(u8, connectivity=4)
        target = labels[sy, sx]
        if target == 0:
            return np.zeros((h, w), dtype=bool)
        mask = labels == target
        kernel = np.ones((3, 3), np.uint8)
        closed = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE,
                                  kernel)
        return closed > 0
    if ndimage is not None:
        labels, _ = ndimage.label(passable)
        target = labels[sy, sx]
        if target == 0:
            return np.zeros((h, w), dtype=bool)
        mask = labels == target
        return ndimage.binary_fill_holes(mask)
    # Pure-Python BFS fallback (only used if neither cv2 nor scipy exists).
    visited = np.zeros((h, w), dtype=bool)
    if not passable[sy, sx]:
        return visited
    stack = [(sx, sy)]
    visited[sy, sx] = True
    while stack:
        x, y = stack.pop()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and passable[ny, nx] \
                    and not visited[ny, nx]:
                visited[ny, nx] = True
                stack.append((nx, ny))
    return visited


def fast_outline(frame, u, v, *, tolerance=DEFAULT_TOLERANCE,
                 edge_threshold=DEFAULT_EDGE_THRESHOLD,
                 max_dim=DEFAULT_MAX_DIM, max_points=DEFAULT_MAX_POINTS):
    """Outlines the region under normalized cursor (u, v) using a fast
    colour + edge flood fill. Runs in a few milliseconds on CPU."""
    t0 = time.monotonic()
    if frame is None or not isinstance(frame, np.ndarray) or frame.ndim < 2:
        raise ValueError("need an image frame")
    u, v = float(u), float(v)
    if not (math.isfinite(u) and math.isfinite(v)):
        raise ValueError("cursor coordinates must be numbers")
    if not (-0.05 <= u <= 1.05 and -0.05 <= v <= 1.05):
        raise ValueError("cursor is outside the picture")
    u = max(0.0, min(1.0, u))
    v = max(0.0, min(1.0, v))
    tolerance = max(2.0, min(160.0, float(tolerance)))

    small = _downscale(frame, max_dim)
    if small.ndim == 2:
        small = np.repeat(small[:, :, None], 3, axis=2)
    elif small.shape[2] > 3:
        small = small[:, :, :3]
    sh, sw = small.shape[:2]
    sx = min(sw - 1, max(0, int(u * sw)))
    sy = min(sh - 1, max(0, int(v * sh)))

    arr = small.astype(np.float32)
    # Median of a 3x3 patch around the cursor resists single-pixel noise.
    y0, y1 = max(0, sy - 1), min(sh, sy + 2)
    x0, x1 = max(0, sx - 1), min(sw, sx + 2)
    seed = np.median(arr[y0:y1, x0:x1].reshape(-1, 3), axis=0)

    diff = arr - seed[None, None, :]
    color_dist = np.sqrt(np.mean(diff * diff, axis=2))

    # Luminance gradient acts as an edge barrier so flood fill stops at
    # sharp boundaries even between nearby colours.
    grey = 0.299 * arr[:, :, 2] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 0]
    gx = np.zeros_like(grey)
    gy = np.zeros_like(grey)
    gx[:, 1:-1] = 0.5 * (grey[:, 2:] - grey[:, :-2])
    gy[1:-1, :] = 0.5 * (grey[2:, :] - grey[:-2, :])
    grad = np.abs(gx) + np.abs(gy)

    passable = (color_dist <= tolerance) & (grad <= edge_threshold)
    # Keep the seed patch passable even if the cursor landed on an edge.
    passable[y0:y1, x0:x1] |= (color_dist[y0:y1, x0:x1] <= tolerance * 1.25)
    passable[sy, sx] = True

    mask = _connected_component(passable, sx, sy)
    area_share = float(mask.sum()) / float(sh * sw)
    points = mask_to_polygon(mask, max_points=max_points)
    if len(points) < 3 or abs(_polygon_area(points)) < 1e-5:
        points = _fallback_box(u, v)

    elapsed_ms = (time.monotonic() - t0) * 1000.0
    return {
        "points": points,
        "method": "fast",
        "shape": "polygon",
        "elapsed_ms": round(elapsed_ms, 1),
        "area_share": round(area_share, 4),
    }


# ---------------------------------------------------------------------------
# MobileSAM-class CPU refiner (runs ONLY on click) + fallback
# ---------------------------------------------------------------------------

def default_model_dir():
    env = os.environ.get("ROBOGAME_SAM_DIR")
    if env:
        return env
    return os.path.join(os.path.expanduser("~"), ".local", "share",
                        "robogame", "models")


class SamRefiner:
    """Runs a MobileSAM-class ONNX encoder + decoder on CPU only when
    clicked. Lazily loads sessions on first click and caches the image
    embedding for the current frame so repeated clicks stay quick."""

    ENCODER_NAME = "mobilesam_encoder.onnx"
    DECODER_NAME = "mobilesam_decoder.onnx"
    INPUT_SIZE = 1024

    def __init__(self, model_dir=None):
        self.model_dir = model_dir or default_model_dir()
        self._lock = threading.Lock()
        self._encoder = None
        self._decoder = None
        self._cache_key = None
        self._cache_embedding = None
        self._pool = ThreadPoolExecutor(max_workers=1)

    def model_paths(self):
        return (os.path.join(self.model_dir, self.ENCODER_NAME),
                os.path.join(self.model_dir, self.DECODER_NAME))

    def status(self):
        if ort is None:
            return {"available": False, "reason": "onnxruntime_missing",
                    "model_dir": self.model_dir}
        enc, dec = self.model_paths()
        if not (os.path.isfile(enc) and os.path.isfile(dec)):
            return {"available": False, "reason": "model_missing",
                    "model_dir": self.model_dir}
        return {"available": True, "reason": "ready",
                "model_dir": self.model_dir}

    def available(self):
        return self.status()["available"]

    def _load(self):
        if self._encoder is not None and self._decoder is not None:
            return
        enc, dec = self.model_paths()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
        opts.graph_optimization_level = (
            ort.GraphOptimizationLevel.ORT_ENABLE_ALL)
        providers = ["CPUExecutionProvider"]
        self._encoder = ort.InferenceSession(enc, sess_options=opts,
                                             providers=providers)
        self._decoder = ort.InferenceSession(dec, sess_options=opts,
                                             providers=providers)

    def _frame_key(self, frame):
        h, w = frame.shape[:2]
        sample = frame[::max(1, h // 8), ::max(1, w // 8)].tobytes()
        return (frame.shape, hash(sample))

    def _preprocess(self, frame):
        """Resizes frame so longest side is 1024, normalizes RGB with
        ImageNet stats, and pads bottom/right to 1024x1024."""
        h, w = frame.shape[:2]
        scale = self.INPUT_SIZE / float(max(h, w))
        nh = int(round(h * scale))
        nw = int(round(w * scale))
        if cv2 is not None:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            resized = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_LINEAR)
        else:
            rgb = frame[:, :, ::-1]
            yi = np.linspace(0, h - 1, nh).astype(np.int32)
            xi = np.linspace(0, w - 1, nw).astype(np.int32)
            resized = rgb[np.ix_(yi, xi)]
        mean = np.array([123.675, 116.28, 103.53], dtype=np.float32)
        std = np.array([58.395, 57.12, 57.375], dtype=np.float32)
        norm = (resized.astype(np.float32) - mean) / std
        padded = np.zeros((self.INPUT_SIZE, self.INPUT_SIZE, 3),
                          dtype=np.float32)
        padded[:nh, :nw, :] = norm
        tensor = np.transpose(padded, (2, 0, 1))[None, ...]
        return tensor, scale

    def _run_sync(self, frame, u, v, max_points):
        with self._lock:
            self._load()
            h, w = frame.shape[:2]
            key = self._frame_key(frame)
            if key == self._cache_key and self._cache_embedding is not None:
                embedding, scale = self._cache_embedding
            else:
                tensor, scale = self._preprocess(frame)
                enc_in = self._encoder.get_inputs()[0].name
                embedding = self._encoder.run(None, {enc_in: tensor})[0]
                self._cache_key = key
                self._cache_embedding = (embedding, scale)

            px = float(u) * w * scale
            py = float(v) * h * scale
            point_coords = np.array([[[px, py], [0.0, 0.0]]], dtype=np.float32)
            point_labels = np.array([[1.0, -1.0]], dtype=np.float32)
            mask_input = np.zeros((1, 1, 256, 256), dtype=np.float32)
            has_mask = np.zeros((1,), dtype=np.float32)
            orig_size = np.array([h, w], dtype=np.float32)

            inputs = {
                "image_embeddings": embedding,
                "point_coords": point_coords,
                "point_labels": point_labels,
                "mask_input": mask_input,
                "has_mask_input": has_mask,
                "orig_im_size": orig_size,
            }
            dec_names = {i.name for i in self._decoder.get_inputs()}
            feed = {k: val for k, val in inputs.items() if k in dec_names}
            outputs = self._decoder.run(None, feed)
            masks = outputs[0]
            scores = outputs[1] if len(outputs) > 1 else None
            if masks.ndim == 4:
                idx = int(np.argmax(scores[0])) if scores is not None else 0
                best = masks[0, idx] > 0.0
            else:
                best = masks[0] > 0.0
            return mask_to_polygon(best, max_points=max_points)

    def segment(self, frame, u, v, *, timeout_s=DEFAULT_TIMEOUT_S,
                max_points=DEFAULT_MAX_POINTS):
        """Returns refined [[u, v], ...] points or raises TimeoutError /
        RuntimeError."""
        future = self._pool.submit(self._run_sync, frame, u, v, max_points)
        try:
            return future.result(timeout=timeout_s)
        except FutureTimeout as exc:
            raise TimeoutError("cut-out model timed out") from exc


def refine_outline(frame, u, v, *, refiner=None, timeout_s=DEFAULT_TIMEOUT_S,
                   tolerance=DEFAULT_TOLERANCE,
                   edge_threshold=DEFAULT_EDGE_THRESHOLD,
                   max_dim=DEFAULT_MAX_DIM, max_points=DEFAULT_MAX_POINTS):
    """Refines the clicked region at (u, v) with a MobileSAM-class CPU
    model when available and within timeout_s; otherwise falls back to
    fast_outline()."""
    t0 = time.monotonic()
    reason = None
    if refiner is None:
        refiner = SamRefiner()
    if callable(refiner):
        # Pluggable callable hook (used in tests or custom refiners).
        try:
            points = refiner(frame, float(u), float(v), timeout_s)
            if points and len(points) >= 3:
                return {
                    "points": [[round(float(x), 4), round(float(y), 4)]
                               for x, y in points],
                    "method": "sam",
                    "shape": "polygon",
                    "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 1),
                }
            reason = "empty_mask"
        except TimeoutError:
            reason = "timeout"
        except Exception:
            reason = "error"
    else:
        info = refiner.status()
        if not info["available"]:
            reason = info["reason"]
        else:
            try:
                points = refiner.segment(frame, float(u), float(v),
                                         timeout_s=timeout_s,
                                         max_points=max_points)
                if points and len(points) >= 3:
                    return {
                        "points": points,
                        "method": "sam",
                        "shape": "polygon",
                        "elapsed_ms": round(
                            (time.monotonic() - t0) * 1000.0, 1),
                    }
                reason = "empty_mask"
            except TimeoutError:
                reason = "timeout"
            except Exception:
                reason = "error"

    fallback = fast_outline(
        frame, u, v, tolerance=tolerance, edge_threshold=edge_threshold,
        max_dim=max_dim, max_points=max_points)
    fallback["method"] = "fast_fallback"
    fallback["fallback_reason"] = reason or "model_missing"
    return fallback


# ---------------------------------------------------------------------------
# One-tap snap to oval or rectangle
# ---------------------------------------------------------------------------

def _convex_hull(points):
    """Monotone chain 2D convex hull of (x, y) points."""
    pts = sorted(set((float(p[0]), float(p[1])) for p in points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _order_corners(corners):
    """Orders 4 corners as [bottom-right, top-right, top-left, bottom-left]
    in image coordinates (u right, v down), matching vision.CORNER_TAGS."""
    pts = [(float(u), float(v)) for u, v in corners]
    cx = sum(p[0] for p in pts) / 4.0
    cy = sum(p[1] for p in pts) / 4.0
    # Sort counter-clockwise in screen space starting from bottom-right (+u, +v).
    # Angles in screen space: BR ~ +pi/4, TR ~ -pi/4, TL ~ -3pi/4, BL ~ +3pi/4.
    # Sort by angle descending from +pi/2 gives: BR, TR, TL, BL.
    by_angle = sorted(pts, key=lambda p: math.atan2(p[1] - cy, p[0] - cx),
                      reverse=True)
    # Rotate so the corner closest to bottom-right (+u, +v) comes first.
    br_idx = max(range(4), key=lambda i: by_angle[i][0] + by_angle[i][1])
    ordered = by_angle[br_idx:] + by_angle[:br_idx]
    return [[round(u, 4), round(v, 4)] for u, v in ordered]


def snap_rectangle(points):
    """Fits a minimum-area bounding rectangle to points and returns its
    4 corners ordered [BR, TR, TL, BL]."""
    if len(points) < 3:
        raise ValueError("need at least 3 points to snap to a rectangle")
    hull = _convex_hull(points)
    if len(hull) < 3:
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        return _order_corners([(x1, y1), (x1, y0), (x0, y0), (x0, y1)])

    arr = np.array(hull, dtype=np.float64)
    best_area = float("inf")
    best_corners = None
    n = len(hull)
    for i in range(n):
        edge = arr[(i + 1) % n] - arr[i]
        length = math.hypot(edge[0], edge[1])
        if length <= 1e-12:
            continue
        ux, uy = edge[0] / length, edge[1] / length
        vx, vy = -uy, ux
        pu = arr[:, 0] * ux + arr[:, 1] * uy
        pv = arr[:, 0] * vx + arr[:, 1] * vy
        umin, umax = float(pu.min()), float(pu.max())
        vmin, vmax = float(pv.min()), float(pv.max())
        area = (umax - umin) * (vmax - vmin)
        if area < best_area:
            best_area = area
            best_corners = [
                (umax * ux + vmax * vx, umax * uy + vmax * vy),
                (umax * ux + vmin * vx, umax * uy + vmin * vy),
                (umin * ux + vmin * vx, umin * uy + vmin * vy),
                (umin * ux + vmax * vx, umin * uy + vmax * vy),
            ]
    if best_corners is None:
        raise ValueError("points are all in one place")
    return _order_corners(best_corners)


def snap_oval(points, count=16):
    """Fits an oval (ellipse) to points and returns `count` evenly-spaced
    draggable vertices around its perimeter."""
    if len(points) < 3:
        raise ValueError("need at least 3 points to snap to an oval")
    count = max(8, min(MAX_POINTS, int(count)))
    arr = np.array([[float(u), float(v)] for u, v in points], dtype=np.float64)
    center = arr.mean(axis=0)
    centered = arr - center

    # Principal axes via 2x2 covariance eigen-decomposition.
    cov = np.cov(centered.T) if len(arr) > 2 else np.eye(2)
    if not np.all(np.isfinite(cov)):
        cov = np.eye(2)
    eigvals, eigvecs = np.linalg.eigh(cov)
    # Major axis first.
    axis0 = eigvecs[:, 1]
    axis1 = eigvecs[:, 0]
    p0 = centered @ axis0
    p1 = centered @ axis1
    # Re-center on the bounding-box midpoint along the principal axes so
    # uneven vertex density does not skew the oval.
    mid0 = 0.5 * (float(p0.min()) + float(p0.max()))
    mid1 = 0.5 * (float(p1.min()) + float(p1.max()))
    center = center + mid0 * axis0 + mid1 * axis1
    rx = max(0.005, 0.5 * (float(p0.max()) - float(p0.min())))
    ry = max(0.005, 0.5 * (float(p1.max()) - float(p1.min())))

    out = []
    for k in range(count):
        angle = 2.0 * math.pi * k / count
        pt = center + (rx * math.cos(angle)) * axis0 + \
            (ry * math.sin(angle)) * axis1
        out.append([round(float(pt[0]), 4), round(float(pt[1]), 4)])
    return out


def snap_outline(points, shape, count=16):
    """Snaps polygon points to 'oval' or 'rectangle'."""
    if shape == "oval":
        return snap_oval(points, count=count)
    if shape == "rectangle":
        return snap_rectangle(points)
    raise ValueError("shape must be oval or rectangle")


# ---------------------------------------------------------------------------
# Data validation & hand_corners bridge (builds on #66)
# ---------------------------------------------------------------------------

def clean_outline(item, index=0):
    """Validates one outline dict for storage in match.json."""
    if not isinstance(item, dict):
        raise ValueError("each outline must be a JSON object")
    kind = str(item.get("kind", "zone")).strip().lower()
    if kind not in KINDS:
        raise ValueError(f"outline kind must be one of {', '.join(KINDS)}")
    raw_id = str(item.get("id") or "").strip()
    if kind == "floor":
        oid = "floor"
    else:
        oid = raw_id or f"{kind}-{index + 1}"
    if len(oid) > MAX_NAME:
        raise ValueError("outline id is too long")
    name = str(item.get("name") or KIND_LABELS[kind]).strip()
    if not name:
        name = KIND_LABELS[kind]
    if len(name) > MAX_NAME:
        raise ValueError(f"{name}: keep names under {MAX_NAME} letters")
    shape = str(item.get("shape", "polygon")).strip().lower()
    if shape not in SHAPES:
        raise ValueError(f"shape must be one of {', '.join(SHAPES)}")
    raw_points = item.get("points")
    if not isinstance(raw_points, list) or len(raw_points) < 3:
        raise ValueError(f"{name}: an outline needs at least 3 points")
    if len(raw_points) > MAX_POINTS:
        raise ValueError(f"{name}: keep to {MAX_POINTS} points")
    points = []
    for pt in raw_points:
        try:
            u, v = float(pt[0]), float(pt[1])
        except (TypeError, ValueError, IndexError):
            raise ValueError(f"{name}: points are [u, v] numbers") from None
        if not (math.isfinite(u) and math.isfinite(v)
                and -0.5 <= u <= 1.5 and -0.5 <= v <= 1.5):
            raise ValueError(f"{name}: a point is too far off the picture")
        points.append([round(u, 4), round(v, 4)])
    color = str(item.get("color") or KIND_COLOURS[kind]).strip()
    if not color or len(color) > 24:
        color = KIND_COLOURS[kind]
    meta = item.get("meta")
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise ValueError(f"{name}: meta must be an object")
    return {
        "id": oid,
        "kind": kind,
        "name": name,
        "shape": shape,
        "points": points,
        "color": color,
        "meta": dict(meta),
    }


def clean_outlines(items):
    """Validates a list of outlines."""
    if items is None:
        return []
    if not isinstance(items, list):
        raise ValueError("outlines must be a list")
    if len(items) > MAX_OUTLINES:
        raise ValueError(f"keep to {MAX_OUTLINES} outlines")
    out = [clean_outline(item, i) for i, item in enumerate(items)]
    seen = set()
    for item in out:
        if item["id"] in seen:
            raise ValueError(f"two outlines share id {item['id']}")
        seen.add(item["id"])
    return out


def floor_to_corners(points):
    """Computes four [u, v] arena corners (ordered BR, TR, TL, BL) from a
    floor outline of any shape, for Vision.hand_corners compatibility."""
    if not points or len(points) < 3:
        return None
    if len(points) == 4:
        ordered = _order_corners(points)
        turns = []
        for i in range(4):
            (ax, ay), (bx, by), (cx, cy) = (
                ordered[i], ordered[(i + 1) % 4], ordered[(i + 2) % 4])
            turns.append((bx - ax) * (cy - by) - (by - ay) * (cx - bx))
        area = abs(_polygon_area(ordered))
        if (all(t > 0 for t in turns) or all(t < 0 for t in turns)) \
                and area >= 0.01:
            return ordered
    rect = snap_rectangle(points)
    if abs(_polygon_area(rect)) < 0.01:
        return None
    return rect


def corners_to_floor_outline(corners):
    """Converts a 4-point hand_corners list into a Floor outline dict."""
    return {
        "id": "floor",
        "kind": "floor",
        "name": "Floor",
        "shape": "rectangle",
        "points": [[round(float(u), 4), round(float(v), 4)]
                   for u, v in corners],
        "color": KIND_COLOURS["floor"],
        "meta": {},
    }
