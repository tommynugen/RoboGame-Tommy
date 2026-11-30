import base64
import math
import os
import time

import pytest

from robogame_sim import match_sim, robot_cad
from robogame_sim.robot_lab import RobotLab

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "samples",
                      "sample_robot.stl")


@pytest.fixture
def sample():
    with open(SAMPLE, "rb") as file:
        return file.read()


@pytest.fixture(autouse=True)
def robots_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOGAME_ROBOTS", str(tmp_path / "robots"))


def test_footprint_from_stl_in_mm(sample):
    spec, notes = robot_cad.from_cad("bot.stl", sample)
    assert spec.units == "mm"
    assert spec.length == pytest.approx(0.2, abs=0.002)
    assert spec.width == pytest.approx(0.17, abs=0.002)
    assert len(spec.outline) == 6  # the hull of the wedge
    xs = [p[0] for p in spec.outline]
    assert max(xs) == pytest.approx(0.1, abs=0.002)  # faces +x, centred
    assert min(xs) == pytest.approx(-0.1, abs=0.002)


def test_forward_axis_and_axle_offset_turn_the_outline(sample):
    spec, _ = robot_cad.from_cad("bot.stl", sample, forward="+y")
    assert spec.length == pytest.approx(0.17, abs=0.002)  # now across
    shifted, _ = robot_cad.from_cad("bot.stl", sample, axle_offset=0.02)
    assert max(p[0] for p in shifted.outline) == pytest.approx(0.08, abs=0.003)


def test_size_mismatch_is_noted(sample):
    _, notes = robot_cad.from_cad("bot.stl", sample, length=0.4)
    assert notes and "file wins" in notes[0]


def test_other_formats_are_refused_with_a_hint(sample):
    with pytest.raises(ValueError, match="STL"):
        robot_cad.read_triangles("robot.step", sample)
    assert ".step" in robot_cad.README_FORMATS
    with pytest.raises(ValueError, match="no triangles"):
        robot_cad.read_triangles("a.stl", b"not a stl")


def test_hull_and_simplify():
    pts = [(0, 0), (1, 0), (1, 1), (0, 1), (0.5, 0.5), (0.5, 0)]
    assert len(robot_cad.convex_hull(pts)) == 4
    circle = [(math.cos(i / 50 * 6.2832), math.sin(i / 50 * 6.2832))
              for i in range(50)]
    assert len(robot_cad.simplify(robot_cad.convex_hull(circle))) == \
        robot_cad.MAX_CORNERS


def test_spec_checks_and_drive_numbers():
    spec = robot_cad.RobotSpec(wheel_diameter=0.065, max_rpm=150)
    assert spec.top_speed == pytest.approx(0.51, abs=0.01)
    assert spec.top_turn == pytest.approx(2 * spec.top_speed / 0.14)
    with pytest.raises(ValueError):
        robot_cad.RobotSpec(drivetrain="hover")
    with pytest.raises(ValueError):
        robot_cad.RobotSpec(mass=-1)
    with pytest.raises(ValueError):
        robot_cad.RobotSpec(name="../x")
    assert robot_cad.RobotSpec(length=0.2, width=0.1).corners()[2] == (
        0.1, 0.05)


def test_save_load_delete(sample):
    spec, _ = robot_cad.from_cad("bot.stl", sample, name="wedge")
    robot_cad.save(spec, sample)
    assert robot_cad.names() == ["wedge"]
    assert robot_cad.load("wedge").outline == spec.outline
    with pytest.raises(ValueError):
        robot_cad.load("../wedge")
    robot_cad.delete("wedge")
    assert robot_cad.names() == []


# In the sim

@pytest.fixture(scope="module")
def arena():
    return match_sim.Arena("default")


def body(**kw):
    return match_sim.Body(robot_cad.RobotSpec(**kw))


def test_polygons_overlap():
    a = [(0, 0), (1, 0), (1, 1), (0, 1)]
    assert match_sim.polys_overlap(a, [(0.5, 0.5), (2, 0.5), (2, 2)])
    assert not match_sim.polys_overlap(a, [(1, 0), (2, 0), (2, 1)])  # touch


def test_long_robot_stops_at_wall_by_its_nose(arena):
    long = body(length=0.4, width=0.1)
    robot = match_sim.Robot(0, 0.2, 0.2, 0.0, {}, long)
    for _ in range(300):
        match_sim.move_body(arena, robot, [robot], 1.0, 0.0)
    assert robot.x == pytest.approx(arena.side - 0.2, abs=0.03)
    round_robot = match_sim.Robot(0, 0.2, 0.2, 0.0, {})
    for _ in range(300):
        match_sim.move(arena, round_robot, [round_robot], 1.0, 0.0)
    assert round_robot.x > robot.x  # the round one is smaller


def test_robot_does_not_turn_into_a_wall(arena):
    long = body(length=0.4, width=0.1)
    robot = match_sim.Robot(0, 0.3, 0.12, 0.0, {}, long)  # by the wall
    for _ in range(100):
        match_sim.move_body(arena, robot, [robot], 0.0, 3.0)
        assert not arena.hits_poly(long.poly(robot.x, robot.y,
                                             robot.heading))


def test_wheel_limits_cap_the_turn(arena):
    narrow = body(track_width=0.1, max_rpm=100)
    robot = match_sim.Robot(0, 0.2, 0.2, 0.0, {}, narrow)
    turn = narrow.max_turn
    for _ in range(20):
        before = robot.heading
        match_sim.move_body(arena, robot, [robot], narrow.max_speed, 100.0)
    # asked for 100 rad/s while at full speed: the wheels cannot do it
    assert abs(robot.heading - before) / match_sim.DT <= turn + 1e-6
    assert robot.speed < narrow.max_speed


def test_mecanum_slides_and_differential_cannot(arena):
    for kind, slides in (("mecanum", True), ("differential", False)):
        robot = match_sim.Robot(0, 0.2, 0.2, 0.0, {},
                                body(drivetrain=kind))
        for _ in range(20):
            match_sim.move_body(arena, robot, [robot], 0.0, 0.0, 0.3)
        assert (abs(robot.y - 0.2) > 0.01) == slides


def test_robot_pushes_a_puck_and_grabs_with_its_nose(arena):
    robot = match_sim.Robot(0, 0.2, 0.2, 0.0, {}, body(length=0.3))
    tokens = [{"colour": "red", "x": 0.2 + 0.14, "y": 0.2}]  # inside nose
    match_sim.push_tokens(arena, robot, tokens)
    assert tokens[0]["x"] >= 0.2 + 0.15  # shoved clear of the outline
    assert robot.front == pytest.approx(0.15)
    match_sim.grab(robot, tokens)
    assert robot.carrying == ["red"]


def test_cad_robot_plays_a_match_and_logs(arena, sample):
    spec, _ = robot_cad.from_cad("bot.stl", sample)
    bodies = [match_sim.Body(spec), None]
    rows = []
    result = match_sim.run_match(
        arena, [match_sim.Greedy(), match_sim.Idle()], seed=3, seconds=30,
        log=rows, bodies=bodies)
    assert len(result["scores"]) == 2
    assert {"t", "x", "y", "vx", "vy", "heading", "zone_tokens"} <= set(
        rows[0])
    again = match_sim.run_match(
        arena, [match_sim.Greedy(), match_sim.Idle()], seed=3, seconds=30,
        bodies=bodies)
    assert again["scores"] == result["scores"]
    assert result["zone_tokens"] is not None


def test_round_robot_results_do_not_change(arena):
    # run_match without bodies is the old path: same as a Match stepped
    one = match_sim.run_match(arena, [match_sim.Greedy(), match_sim.Idle()],
                              seed=5, seconds=20)
    match = match_sim.Match(arena, [match_sim.Greedy(), match_sim.Idle()],
                            seed=5, seconds=20)
    while not match.done:
        match.step()
    assert match.result() == one


def test_run_many_with_a_cad_robot(sample):
    spec, _ = robot_cad.from_cad("bot.stl", sample)
    summary = match_sim.run_many(
        "default", ["greedy", "idle"], 4, seconds=20, specs=[
            spec.as_dict(), None])
    assert summary["matches"] == 4 and len(summary["mean"]) == 2


# The tab's backend

def post(lab, path, body):
    return lab.post(path, lambda: body)


def test_lab_import_drive_and_fast(sample):
    lab = RobotLab()
    data = base64.b64encode(sample).decode()
    status, reply = post(lab, "/api/robots/preview", {
        "name": "wedge", "filename": "w.stl", "data": data})
    assert status == 200 and reply["robot"]["units"] == "mm"
    assert robot_cad.names() == []  # preview saves nothing
    status, reply = post(lab, "/api/robots/import", {
        "name": "wedge", "filename": "w.stl", "data": data,
        "drivetrain": "mecanum", "mass": 2})
    assert status == 200 and robot_cad.names() == ["wedge"]
    status, listing = lab.get("/api/robots")
    assert listing["robots"][0]["drivetrain"] == "mecanum"
    assert ".stl" in listing["formats"]
    status, info = lab.get("/api/robots/arena?layout=default")
    assert status == 200 and info["blocked"] and info["zones"]

    status, frame = post(lab, "/api/robots/live/start", {
        "robot": "wedge", "layout": "default", "opponent": "idle"})
    assert status == 200 and frame["live"] and len(frame["robots"]) == 2
    x0 = frame["robots"][0]["x"]
    post(lab, "/api/robots/live/input", {"speed": 1, "turn": 0})
    time.sleep(0.4)
    _, frame = lab.get("/api/robots/live")
    assert frame["time"] > 0.1
    assert frame["robots"][0]["speed"] > 0 or frame["robots"][0]["x"] != x0
    assert len(frame["robots"][0]["outline"]) == 6
    status, stop = post(lab, "/api/robots/live/stop", {})
    assert stop["logged"] > 0 and os.path.exists(stop["log"])

    status, _ = post(lab, "/api/robots/fast", {
        "robot": "wedge", "matches": 3, "seconds": 10, "opponent": "idle"})
    assert status == 200
    for _ in range(200):
        _, state = lab.get("/api/robots/fast")
        if not state["running"]:
            break
        time.sleep(0.1)
    assert state["error"] is None
    assert state["result"]["matches"] == 3


def test_lab_rejects_bad_requests(sample):
    lab = RobotLab()
    assert post(lab, "/api/robots/import", {"drivetrain": "x"})[0] == 400
    assert post(lab, "/api/robots/import", {
        "filename": "a.step", "data": "AAAA"})[0] == 400
    assert post(lab, "/api/robots/live/start", {})[0] == 400
    assert post(lab, "/api/robots/fast", {"robot": "nope"})[0] == 400
    assert post(lab, "/other", {}) is None


def test_lab_is_a_gamemaster_tab():
    # The tab is #lab: "robots" is already the id of the shell's Robots chip.
    from robogame_sim import gamemaster, shared_gamemaster
    assert "lab" in gamemaster.TABS
    assert shared_gamemaster.PAGES["lab"][0] == "robot_lab.html"
    with open(os.path.join(os.path.dirname(gamemaster.__file__),
                           "gamemaster.html")) as f:
        shell = f.read()
    assert 'data-tab="lab"' in shell and 'id="robots"' in shell
