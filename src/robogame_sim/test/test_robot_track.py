"""Tag-free robot tracking: IDs kept through a crossing, heading from
shape and motion, on made-up blobs and made-up pictures."""

import math

import pytest

from robogame_sim import robot_track, scoring, teams, vision

cv2, np = robot_track.cv2, robot_track.np
need_cv2 = pytest.mark.skipif(cv2 is None, reason="OpenCV not installed")

SIDE = 480  # px; the arena is 112 cm across it, so 0.2333 cm to the px
CM = 112.0 / SIDE


def blob(x, y, axis=0.0, long=15.0, short=9.0):
    return {"x": x, "y": y, "axis": axis, "long": long, "short": short}


def to_cm(points):
    return [(x * CM, y * CM) for x, y in points]


def test_two_crossing_blobs_keep_their_names():
    tracker = robot_track.Tracker()
    seeds = [("a", (20.0, 50.0)), ("b", (60.0, 51.0))]
    tracker.update([blob(20, 50), blob(60, 51)], 0.0, seeds)
    # a goes right and b goes left, 4 cm a frame, through each other: the
    # nearest blob to a's old place is b's after the crossing.
    for step in range(1, 11):
        a, b = 20 + 4 * step, 60 - 4 * step
        rows = tracker.update([blob(b, 51), blob(a, 50)], step * 0.1, seeds)
    names = {r["name"]: r for r in rows}
    assert names["a"]["x_cm"] == pytest.approx(60, abs=0.1)
    assert names["b"]["x_cm"] == pytest.approx(20, abs=0.1)
    assert names["a"]["speed_cm_s"] == pytest.approx(40, abs=4)


def test_a_hidden_robot_is_found_again_and_a_gone_outline_ends_it():
    tracker = robot_track.Tracker()
    seeds = [("a", (10.0, 10.0))]
    for step in range(5):
        tracker.update([blob(10 + 3 * step, 10)], step * 0.1, seeds)
    row, = tracker.update([], 0.5, seeds)
    assert row["seen"] is False and row["x_cm"] > 22
    row, = tracker.update([blob(25, 10)], 0.6, seeds)
    assert row["seen"] is True and row["x_cm"] == 25
    assert tracker.update([blob(25, 10)], 0.7, []) == []


def test_heading_from_travel_picks_the_front_of_the_axis():
    tracker = robot_track.Tracker()
    seeds = [("a", (50.0, 50.0))]
    tracker.update([blob(50, 50, axis=0.0)], 0.0, seeds)
    for step in range(1, 6):  # driving towards -x, lying along x
        row, = tracker.update([blob(50 - 3 * step, 50, axis=0.0)],
                              step * 0.1, seeds)
    assert abs(robot_track.turn(row["heading_deg"], 180)) < 10
    for step in range(6, 11):  # turns to drive towards +y
        row, = tracker.update([blob(35, 50 + 3 * (step - 5), axis=90.0)],
                              step * 0.1, seeds)
    assert abs(robot_track.turn(row["heading_deg"], 90)) < 10
    for step in range(11, 14):  # stops: keeps the heading
        row, = tracker.update([blob(35, 65, axis=90.0)], step * 0.1, seeds)
    assert row["heading_deg"] == pytest.approx(90, abs=1)
    assert row["speed_cm_s"] < robot_track.MOVING_CM_S


def frame_with(*robots):
    """A grey floor with a dark box at each (cx, cy, angle) px."""
    frame = np.full((SIDE, SIDE, 3), 150, np.uint8)
    for cx, cy, angle in robots:
        box = cv2.boxPoints(((cx, cy), (64, 36), angle))
        cv2.fillPoly(frame, [box.astype(np.int32)], (40, 40, 40))
    return frame


@need_cv2
def test_finds_blobs_that_differ_from_the_empty_floor():
    floor = frame_with()
    tracker = robot_track.RobotTracker()
    tracker.learn(3)
    for _ in range(3):
        tracker.step(floor, None, to_cm, [], 0.0)
    assert tracker.status()["learned"]
    seeds = [("r1", (112 * 0.3, 112 * 0.5))]
    rows = []
    # Drives along +x lying at 30 degrees... then a speck that is too small.
    for step in range(10):
        x = 144 + 12 * step
        picture = frame_with((x, 240, 0))
        cv2.circle(picture, (400, 60), 3, (0, 0, 0), -1)
        rows = tracker.step(picture, None, to_cm, seeds, step * 0.1)
    row, = rows
    assert tracker.status()["blobs"] == 1
    assert row["x_cm"] == pytest.approx((144 + 108) * CM, abs=1.0)
    assert row["y_cm"] == pytest.approx(240 * CM, abs=1.0)
    assert abs(robot_track.turn(row["heading_deg"], 0)) < 8
    assert row["speed_cm_s"] == pytest.approx(12 * CM * 10, rel=0.15)


@need_cv2
def test_only_the_floor_outline_counts():
    floor = frame_with()
    tracker = robot_track.RobotTracker()
    tracker.learn(1)
    tracker.step(floor, None, to_cm, [], 0.0)
    left_half = [(0, 0), (0.5, 0), (0.5, 1), (0, 1)]
    seeds = [("r1", (10.0, 56.0))]
    tracker.step(frame_with((400, 240, 0)), left_half, to_cm, seeds, 0.1)
    assert tracker.status()["blobs"] == 0


def test_the_match_csv_gets_the_robots():
    seen = vision.Vision()
    seen.robot_track.robots = [
        {"name": "robot-1", "x_cm": 10.0, "y_cm": 20.0, "heading_deg": 90.0,
         "speed_cm_s": 5.5, "seen": True}]
    tab = scoring.Scoring(seen, teams.Teams())
    row = tab.sample("", {"duration": 120, "remaining": 100})
    assert row["robot robot-1 x_cm"] == 10.0
    assert row["robot robot-1 heading_deg"] == 90.0
    assert row["robot robot-1 speed_cm_s"] == 5.5


@need_cv2
def test_vision_follows_a_robot_outline_end_to_end():
    seen = vision.Vision()
    seen.running.set()
    floor = frame_with()
    seen.frame_size = [SIDE, SIDE]
    seen.view_matrix = vision.arena_matrix(
        [(SIDE, SIDE), (SIDE, 0), (0, 0), (0, SIDE)], 112.0)
    seen.raw = floor
    seen.outlines = [{"id": "robot-1", "kind": "robot", "name": "Robot 1",
                      "points": [[0.25, 0.4], [0.4, 0.4], [0.4, 0.6],
                                 [0.25, 0.6]], "meta": {}}]
    seen.learn_floor()
    for _ in range(robot_track.LEARN_FRAMES):
        seen.track_at = 0
        seen.track_robots(floor, seen.settings)
    assert seen.state()["track"]["learned"]
    for step in range(8):
        seen.track_at = 0
        seen.track_robots(frame_with((150 + 15 * step, 240, 0)),
                          seen.settings)
        import time
        time.sleep(0.02)
    robot, = seen.state()["robots"]
    assert robot["name"] == "robot-1" and robot["seen"]
    assert robot["x_cm"] > 40
    assert math.isfinite(robot["heading_deg"])
