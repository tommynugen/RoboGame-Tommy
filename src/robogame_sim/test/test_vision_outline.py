"""Tests for the Vision tab's hover-and-click outline tool:
fast colour/edge outline on a sample image, MobileSAM CPU fallback paths
(missing weights, timeout, error, and working refiner), snapping to oval
and rectangle, and full HTTP + match.json reload persistence."""

import json
import math
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from robogame_sim import gamemaster, scoring, teams, vision, vision_outline


def make_sample_image(width=320, height=240):
    """Creates a synthetic arena camera frame (BGR uint8):
    - light grey room background (210, 210, 210)
    - dark oval floor table in the middle (65, 65, 65)
    - blue rectangular scoring zone on the left of the floor
    - bright red circular token puck inside the floor
    """
    frame = np.full((height, width, 3), 210, dtype=np.uint8)
    yy, xx = np.ogrid[:height, :width]
    # Oval floor centred at (0.5, 0.5), semi-axes (0.35w, 0.36h).
    cx, cy = width * 0.5, height * 0.5
    rx, ry = width * 0.35, height * 0.36
    oval = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1.0
    frame[oval] = (65, 65, 65)
    # Rectangular blue zone inside the floor: x in [0.28..0.44], y in [0.35..0.65].
    x0, x1 = int(0.28 * width), int(0.44 * width)
    y0, y1 = int(0.35 * height), int(0.65 * height)
    frame[y0:y1, x0:x1] = (200, 90, 40)
    # Small red token at (0.65, 0.50), radius 12 px.
    tx, ty = int(0.65 * width), int(0.50 * height)
    tok = (xx - tx) ** 2 + (yy - ty) ** 2 <= 12 ** 2
    frame[tok] = (20, 20, 225)
    return frame


def bbox_of(points):
    us = [p[0] for p in points]
    vs = [p[1] for p in points]
    return min(us), min(vs), max(us), max(vs)


def test_fast_outline_on_sample_image():
    frame = make_sample_image()
    # Hover over the dark oval floor (avoiding the zone and token).
    floor = vision_outline.fast_outline(frame, 0.52, 0.25)
    assert floor["method"] == "fast"
    assert floor["shape"] == "polygon"
    assert 4 <= len(floor["points"]) <= vision_outline.DEFAULT_MAX_POINTS
    u0, v0, u1, v1 = bbox_of(floor["points"])
    assert 0.12 <= u0 <= 0.20 and 0.80 <= u1 <= 0.88
    assert 0.10 <= v0 <= 0.18 and 0.82 <= v1 <= 0.90

    # Hover over the blue rectangular zone.
    zone = vision_outline.fast_outline(frame, 0.36, 0.50)
    assert len(zone["points"]) >= 4
    zu0, zv0, zu1, zv1 = bbox_of(zone["points"])
    assert 0.25 <= zu0 <= 0.31 and 0.41 <= zu1 <= 0.47
    assert 0.32 <= zv0 <= 0.38 and 0.62 <= zv1 <= 0.68

    # Hover over the small red token.
    tok = vision_outline.fast_outline(frame, 0.65, 0.50)
    assert len(tok["points"]) >= 4
    tu0, tv0, tu1, tv1 = bbox_of(tok["points"])
    assert tu1 - tu0 < 0.15 and tv1 - tv0 < 0.18

    # Invalid coordinates rejected.
    with pytest.raises(ValueError):
        vision_outline.fast_outline(frame, 2.0, 0.5)
    with pytest.raises(ValueError):
        vision_outline.fast_outline(frame, float("nan"), 0.5)


def test_refine_outline_fallback_when_model_missing(tmp_path):
    frame = make_sample_image()
    refiner = vision_outline.SamRefiner(model_dir=str(tmp_path))
    assert not refiner.available()
    assert refiner.status()["reason"] in ("model_missing",
                                          "onnxruntime_missing")

    res = vision_outline.refine_outline(frame, 0.36, 0.50, refiner=refiner)
    assert res["method"] == "fast_fallback"
    assert res["fallback_reason"] in ("model_missing", "onnxruntime_missing")
    assert len(res["points"]) >= 4
    u0, v0, u1, v1 = bbox_of(res["points"])
    assert 0.25 <= u0 <= 0.31 and 0.41 <= u1 <= 0.47


def test_refine_outline_fallback_on_timeout_and_error():
    frame = make_sample_image()

    def slow_refiner(_frame, _u, _v, timeout_s):
        raise TimeoutError("too slow")

    timed_out = vision_outline.refine_outline(
        frame, 0.36, 0.50, refiner=slow_refiner, timeout_s=0.05)
    assert timed_out["method"] == "fast_fallback"
    assert timed_out["fallback_reason"] == "timeout"
    assert len(timed_out["points"]) >= 4

    def broken_refiner(_frame, _u, _v, _timeout_s):
        raise RuntimeError("bad onnx")

    errored = vision_outline.refine_outline(
        frame, 0.36, 0.50, refiner=broken_refiner)
    assert errored["method"] == "fast_fallback"
    assert errored["fallback_reason"] == "error"
    assert len(errored["points"]) >= 4


def test_refine_outline_uses_sam_when_available():
    frame = make_sample_image()
    expected = [[0.28, 0.35], [0.44, 0.35], [0.44, 0.65], [0.28, 0.65]]

    def fake_sam(_frame, _u, _v, _timeout_s):
        return expected

    res = vision_outline.refine_outline(frame, 0.36, 0.50, refiner=fake_sam)
    assert res["method"] == "sam"
    assert res["points"] == expected


def test_snap_oval_and_rectangle():
    raw = [[0.2, 0.2], [0.8, 0.22], [0.78, 0.75], [0.22, 0.72]]
    oval = vision_outline.snap_outline(raw, "oval", count=16)
    assert len(oval) == 16
    # All points should sit roughly around the centre (0.5, 0.47).
    cx = sum(p[0] for p in oval) / len(oval)
    cy = sum(p[1] for p in oval) / len(oval)
    assert cx == pytest.approx(0.5, abs=0.05)
    assert cy == pytest.approx(0.47, abs=0.05)

    rect = vision_outline.snap_outline(oval, "rectangle")
    assert len(rect) == 4
    # Floor corners from an oval must pass scoring.check_corners (#66).
    corners = vision_outline.floor_to_corners(oval)
    assert corners is not None
    assert len(scoring.check_corners(corners)) == 4


def test_corners_migrate_to_floor_outline(tmp_path):
    path = tmp_path / "match.json"
    corners = [[0.84, 0.92], [0.76, 0.1], [0.22, 0.08], [0.12, 0.9]]
    seen, store = vision.Vision(), teams.Teams()
    tab = scoring.Scoring(seen, store, path=str(path))
    tab.change({"corners": corners})
    # Existing #66 hand corners appear as a Floor outline on Vision.
    assert any(o["kind"] == "floor" for o in seen.outlines)
    assert seen.hand_corners == corners



def test_dragging_corners_on_scoring_moves_the_floor_outline(tmp_path):
    seen, store = vision.Vision(), teams.Teams()
    tab = scoring.Scoring(seen, store, path=str(tmp_path / "match.json"))
    zone = {"id": "zone-1", "kind": "zone", "name": "Zone 1",
            "points": [[0.3, 0.3], [0.4, 0.3], [0.4, 0.4]]}
    oval = vision_outline.snap_oval([[0.2, 0.2], [0.8, 0.2], [0.8, 0.8],
                                     [0.2, 0.8]])
    seen.set_outlines({"outlines": [
        {"kind": "floor", "shape": "oval", "points": oval}, zone]})
    seen.frame_size = (100, 100)
    tab.set_corners({"points": [[90, 90], [90, 10], [10, 10], [10, 90]]})
    floor = [o for o in tab.config["outlines"] if o["kind"] == "floor"]
    assert len(floor) == 1 and floor[0]["shape"] == "rectangle"
    assert floor[0]["points"] == [[0.9, 0.9], [0.9, 0.1], [0.1, 0.1],
                                  [0.1, 0.9]]
    assert any(o["id"] == "zone-1" for o in seen.outlines)
    tab.set_corners({"points": None})
    assert [o["kind"] for o in tab.config["outlines"]] == ["zone"]
    assert seen.hand_corners is None

def test_live_hover_click_drag_snap_and_reload(tmp_path):
    """End-to-end HTTP test matching the live workflow:
    start test-notags -> hover preview -> click refine -> drag a point ->
    snap to oval -> reload server from match.json -> verify saved."""
    match_path = tmp_path / "match.json"
    seen = vision.Vision()
    store = teams.Teams()
    tab = scoring.Scoring(seen, store, path=str(match_path))
    server = ThreadingHTTPServer(("127.0.0.1", 0), None)
    server.RequestHandlerClass = gamemaster.handler(
        vision=seen, teams=store, scoring=tab)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(path, body=None):
        req = urllib.request.Request(
            base + path, json.dumps(body or {}).encode(), method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.load(resp)
        except urllib.error.HTTPError as err:
            return err.code, json.load(err)

    try:
        # 1. Switch to test-notags and start the camera.
        assert post("/api/vision", {"source": "test-notags",
                                    "width": 320, "height": 240})[0] == 200
        assert post("/api/vision/start")[1]["running"]
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and seen.raw is None:
            time.sleep(0.03)
        assert seen.raw is not None

        # 2. Hover over the dark arena floor board.
        status, preview = post("/api/vision/outline/preview",
                               {"u": 0.45, "v": 0.45})
        assert status == 200
        assert preview["method"] == "fast"
        assert len(preview["points"]) >= 4

        # 3. Click to refine (uses MobileSAM if installed, else fast_fallback).
        status, clicked = post("/api/vision/outline/click",
                               {"u": 0.45, "v": 0.45})
        assert status == 200
        assert clicked["method"] in ("sam", "fast_fallback")
        assert len(clicked["points"]) >= 4

        # 4. Drag a point and save the floor + a robot outline.
        dragged_pts = [list(p) for p in clicked["points"]]
        dragged_pts[0] = [round(min(0.98, dragged_pts[0][0] + 0.03), 4),
                          dragged_pts[0][1]]
        outlines = [
            {"id": "floor", "kind": "floor", "name": "Floor",
             "shape": "polygon", "points": dragged_pts},
            {"id": "robot-1", "kind": "robot", "name": "Robot 1",
             "shape": "polygon",
             "points": [[0.4, 0.4], [0.5, 0.4], [0.5, 0.5], [0.4, 0.5]],
             "meta": {"role": "cpu"}},
        ]
        status, state = post("/api/vision/outlines", {"outlines": outlines})
        assert status == 200
        assert len(state["outlines"]) == 2
        assert state["hand_corners"] is not None

        # 5. One-tap snap the floor outline to an oval and save.
        status, snapped = post("/api/vision/outline/snap",
                               {"points": dragged_pts, "shape": "oval"})
        assert status == 200
        assert snapped["shape"] == "oval"
        assert len(snapped["points"]) == 16
        outlines[0]["points"] = snapped["points"]
        outlines[0]["shape"] = "oval"
        status, state = post("/api/vision/outlines", {"outlines": outlines})
        assert status == 200
        assert state["outlines"][0]["shape"] == "oval"
        assert len(state["outlines"][0]["points"]) == 16
    finally:
        seen.stop()
        server.shutdown()
        server.server_close()

    # 6. Reload fresh Vision + Scoring from match.json and verify it persisted.
    saved = json.loads(match_path.read_text())
    assert len(saved["outlines"]) == 2
    assert saved["outlines"][0]["shape"] == "oval"
    assert saved["corners"] is not None

    reloaded_vision = vision.Vision()
    reloaded_scoring = scoring.Scoring(
        reloaded_vision, teams.Teams(), path=str(match_path))
    assert reloaded_scoring.config["outlines"][0]["shape"] == "oval"
    assert len(reloaded_vision.outlines) == 2
    assert reloaded_vision.outlines[0]["points"] == snapped["points"]
    assert reloaded_vision.outlines[1]["meta"]["role"] == "cpu"
    assert reloaded_vision.hand_corners == saved["corners"]
