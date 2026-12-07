"""Which robot is which: CPU or team from the base a robot is clicked on,
names put back by base or by a wiggle after a mix-up, on made-up blobs
and made-up pictures."""

import pytest

from robogame_sim import robot_ids, robot_track, scoring, teams, vision

cv2, np = robot_track.cv2, robot_track.np
need_cv2 = pytest.mark.skipif(cv2 is None, reason="OpenCV not installed")

SIDE = 480  # px; the arena is 112 cm across it
CM = 112.0 / SIDE


def square(u, v, half=0.08):
    return [[u - half, v - half], [u + half, v - half],
            [u + half, v + half], [u - half, v + half]]


def outline(oid, kind, u, v, half=0.04, **meta):
    return {"id": oid, "kind": kind, "name": oid, "shape": "polygon",
            "points": square(u, v, half), "color": "", "meta": meta}


def blob(x, y, axis=0.0, long=15.0, short=9.0):
    return {"x": x, "y": y, "axis": axis, "long": long, "short": short}


def uv_cm(points):
    return [(u * 112.0, v * 112.0) for u, v in points]


# Registering a robot

def test_a_robot_clicked_on_a_base_takes_the_base_and_its_owner():
    out = robot_ids.register([
        outline("base-1", "base", 0.2, 0.2, 0.08, owner="cpu"),
        outline("base-2", "base", 0.8, 0.8, 0.08, owner="Red"),
        outline("robot-1", "robot", 0.2, 0.2),
        outline("robot-2", "robot", 0.8, 0.8),
    ])
    roles = robot_ids.robots(out)
    assert roles["robot-1"]["base"] == "base-1"
    assert roles["robot-1"]["label"] == "CPU"
    assert roles["robot-2"]["base"] == "base-2"
    assert (roles["robot-2"]["role"], roles["robot-2"]["team"]) == \
        ("team", "Red")
    assert roles["robot-2"]["label"] == "Red"


def test_a_side_set_by_hand_wins_and_finds_its_own_base():
    out = robot_ids.register([
        outline("base-1", "base", 0.2, 0.2, 0.08, owner="cpu"),
        outline("base-2", "base", 0.8, 0.8, 0.08, owner="Blue"),
        # Clicked off the bases: the base is the one its side owns.
        outline("robot-1", "robot", 0.5, 0.5, role="cpu"),
        outline("robot-2", "robot", 0.5, 0.2, role="team", team="Blue"),
        # Clicked on the CPU base but set to Green by hand: keeps Green.
        outline("robot-3", "robot", 0.2, 0.2, role="team", team="Green"),
    ])
    roles = robot_ids.robots(out)
    assert roles["robot-1"]["base"] == "base-1"
    assert roles["robot-2"]["base"] == "base-2"
    assert roles["robot-3"]["base"] == "base-1"
    assert roles["robot-3"]["label"] == "Green"


def test_a_base_with_no_owner_uses_the_scoring_tabs_base_zone():
    zones = [{"kind": "base", "team": "Red", "box": [80, 80, 100, 100]},
             {"kind": "base", "team": "cpu", "box": [10, 10, 35, 35]}]
    out = robot_ids.register([
        outline("base-1", "base", 0.2, 0.2, 0.08),
        outline("base-2", "base", 0.8, 0.8, 0.08),
        outline("robot-1", "robot", 0.2, 0.2),
        outline("robot-2", "robot", 0.8, 0.8),
        outline("robot-3", "robot", 0.5, 0.5),  # on no base: Team
    ], uv_cm, zones)
    labels = {k: r["label"] for k, r in robot_ids.robots(out).items()}
    assert labels == {"robot-1": "CPU", "robot-2": "Red", "robot-3": "Team"}


def test_vision_registers_robots_when_the_outlines_are_saved():
    seen = vision.Vision()
    tab = scoring.Scoring(seen, teams.Teams())
    assert seen.base_zones() == [z for z in tab.config["zones"]
                                 if z["kind"] == "base"]
    seen.set_outlines({"outlines": [
        outline("base-1", "base", 0.2, 0.2, 0.08, owner="cpu"),
        outline("robot-1", "robot", 0.2, 0.2, robot=3)]})
    robot = next(o for o in seen.outlines if o["kind"] == "robot")
    assert robot["meta"] == {"role": "cpu", "base": "base-1", "robot": 3}
    assert tab.config["outlines"][1]["meta"]["role"] == "cpu"


# Noticing a mix-up, and putting names back

def rows_at(**places):
    return [{"name": k, "x_cm": x, "y_cm": y, "seen": True}
            for k, (x, y) in places.items()]


def test_two_robots_that_touch_are_in_doubt_once_apart():
    ids = robot_ids.Identifier()
    assert ids.update(rows_at(a=(20, 20), b=(80, 80)), 0.0) == []
    assert ids.update(rows_at(a=(50, 50), b=(55, 50)), 0.1) == []  # touching
    assert ids.state("a")[0] == "tracked"
    assert sorted(ids.update(rows_at(a=(30, 50), b=(75, 50)), 0.2)) == \
        ["a", "b"]
    assert ids.state("b") == ("unsure", "touched another robot")
    # Put one right: the other, the only one it touched, is right too.
    ids.settle("a", "wiggle")
    assert ids.state("b") == ("wiggle", "")


def test_a_robot_hidden_too_long_is_lost():
    ids = robot_ids.Identifier(lost_s=1.0)
    rows = [{"name": "a", "x_cm": 20, "y_cm": 20, "seen": False}]
    assert ids.update(rows, 0.0) == []
    assert ids.update(rows, 1.5) == ["a"]
    assert ids.state("a") == ("unsure", "lost")


def test_bases_give_back_the_names_of_robots_on_them():
    roles = {"a": {"base": "base-1"}, "b": {"base": "base-2"},
             "c": {"base": "base-3"}}
    bases = {"base-1": uv_cm(square(0.2, 0.2)),
             "base-2": uv_cm(square(0.8, 0.8)),
             "base-3": uv_cm(square(0.2, 0.8))}
    blobs = [blob(22.4, 22.4), blob(89.6, 89.6),
             blob(20, 88), blob(25, 92)]  # two on base 3: not sure
    assert robot_ids.by_bases(["a", "b", "c"], roles, blobs, bases) == {
        "a": (22.4, 22.4), "b": (89.6, 89.6)}


def test_rebind_swaps_two_mixed_up_tracks_back():
    tracker = robot_track.Tracker()
    seeds = [("a", (20.0, 20.0)), ("b", (80.0, 80.0))]
    tracker.update([blob(20, 20), blob(80, 80)], 0.0, seeds)
    tracker.update([blob(22, 20), blob(78, 80)], 0.1, seeds)
    # a's name is really on the robot at (78, 80): swap them back.
    rows = {r["name"]: r for r in tracker.rebind({"a": (78.0, 80.0)})}
    assert (rows["a"]["x_cm"], rows["b"]["x_cm"]) == (78.0, 22.0)
    assert tracker.tracks["a"].vx < 0 < tracker.tracks["b"].vx


def test_wiggle_match_picks_the_robot_that_turned_in_place():
    before = [blob(20, 20, 0), blob(60, 60, 90), blob(90, 30, 45)]
    during = [blob(20.5, 20, 22), blob(60, 60, 90), blob(102, 30, 45)]
    found = robot_ids.wiggle_match(before, during, before)
    assert found == {"x": 20, "y": 20}
    # Two turning as much: no telling which.
    during = [blob(20, 20, 22), blob(60, 60, 110), blob(90, 30, 45)]
    assert robot_ids.wiggle_match(before, during, before) is None
    # Nothing turned.
    assert robot_ids.wiggle_match(before, before, before) is None


# On pictures

def frame_with(*robots):
    """A grey floor with a dark box at each (cx, cy, angle) px."""
    frame = np.full((SIDE, SIDE, 3), 150, np.uint8)
    for cx, cy, angle in robots:
        box = cv2.boxPoints(((cx, cy), (64, 36), angle))
        cv2.fillPoly(frame, [box.astype(np.int32)], (40, 40, 40))
    return frame


def to_cm(points):
    return [(x * CM, y * CM) for x, y in points]


@need_cv2
def test_wiggle_match_on_pictures():
    background = cv2.GaussianBlur(robot_track.shrink(frame_with()), (5, 5),
                                  0).astype(np.float32)

    def blobs(*robots):
        return robot_track.find_blobs(frame_with(*robots), background,
                                      None, to_cm)
    # The CPU robot at (100, 100) turns 25 degrees and back; the other
    # drives off 60 px (14 cm) meanwhile.
    before = blobs((100, 100, 0), (350, 300, 60))
    during = blobs((100, 100, 25), (350, 360, 60))
    after = blobs((100, 100, 0), (350, 420, 60))
    assert len(before) == len(during) == 2
    found = robot_ids.wiggle_match(before, during, after)
    assert found["x"] == pytest.approx(100 * CM, abs=1)
    assert found["y"] == pytest.approx(100 * CM, abs=1)


def arena_vision():
    seen = vision.Vision()
    seen.scoring = scoring.Scoring(seen, teams.Teams())
    seen.running.set()
    seen.frame_size = [SIDE, SIDE]
    seen.view_matrix = vision.arena_matrix(
        [(SIDE, SIDE), (SIDE, 0), (0, 0), (0, SIDE)], 112.0)
    seen.raw = frame_with()
    seen.wiggle_step = 0.0
    # The CPU robot (Bluetooth 3) starts on the CPU base, top left; Red's
    # on Red's base, bottom right.
    seen.set_outlines({"outlines": [
        outline("base-1", "base", 0.2, 0.2, 0.1, owner="cpu"),
        outline("base-2", "base", 0.8, 0.8, 0.1, owner="Red"),
        outline("robot-1", "robot", 0.2, 0.2, robot=3),
        outline("robot-2", "robot", 0.8, 0.8)]})
    seen.learn_floor()
    for _ in range(robot_track.LEARN_FRAMES):
        step(seen)
    return seen


def step(seen, *robots):
    seen.track_at = 0
    seen.track_robots(frame_with(*robots), seen.settings)


def walk(seen, a_from, a_to, b_from, b_to, steps=8):
    """Both robots drive in a line, a few cm a frame."""
    for i in range(1, steps + 1):
        share = i / steps
        step(seen, *[(f[0] + (t[0] - f[0]) * share,
                      f[1] + (t[1] - f[1]) * share, t[2])
                     for f, t in ((a_from, a_to), (b_from, b_to))])


CPU_BASE, RED_BASE = (96, 96, 0), (384, 384, 0)
MEET_CPU, MEET_RED = (215, 240, 90), (265, 240, 90)  # 11.7 cm apart
APART_CPU, APART_RED = (150, 240, 90), (330, 240, 90)


def mix_up(seen):
    """Both robots meet in the middle, side by side, and tracking swaps
    them there; then they part."""
    step(seen, CPU_BASE, RED_BASE)
    walk(seen, CPU_BASE, MEET_CPU, RED_BASE, MEET_RED)
    tracks = seen.robot_track.tracker.tracks
    a, b = tracks["robot-1"], tracks["robot-2"]
    for key in robot_track.KINEMATICS:
        mine = getattr(a, key)
        setattr(a, key, getattr(b, key))
        setattr(b, key, mine)
    step(seen, MEET_CPU, MEET_RED)
    assert labels(seen)["robot-1"][2] == round(265 * CM)  # mixed up
    walk(seen, MEET_CPU, APART_CPU, MEET_RED, APART_RED, 4)


def labels(seen):
    return {r["name"]: (r["label"], r["id"], round(r["x_cm"]))
            for r in seen.state()["robots"]}


@need_cv2
def test_after_a_swap_the_bases_put_the_labels_back():
    seen = arena_vision()
    mix_up(seen)
    assert labels(seen)["robot-1"][:2] == ("CPU", "unsure")
    walk(seen, APART_CPU, CPU_BASE, APART_RED, RED_BASE)
    assert labels(seen) == {"robot-1": ("CPU", "base", round(96 * CM)),
                            "robot-2": ("Red", "base", round(384 * CM))}


@need_cv2
def test_after_a_swap_a_wiggle_finds_the_cpu_robot():
    seen = arena_vision()
    sent = []
    turned = (APART_CPU[0], APART_CPU[1], APART_CPU[2] + 25)

    def drive(number, linear, angular):
        sent.append((number, angular))
        step(seen, turned if angular > 0 else APART_CPU, APART_RED)
    mix_up(seen)
    assert labels(seen)["robot-1"][:2] == ("CPU", "unsure")
    seen.drive = drive
    step(seen, APART_CPU, APART_RED)  # off the bases: only a wiggle tells
    seen.wiggle_thread.join(2)
    assert [n for n, _ in sent] == [3, 3, 3] and sent[-1][1] == 0.0
    assert labels(seen) == {
        "robot-1": ("CPU", "wiggle", round(150 * CM)),
        "robot-2": ("Red", "wiggle", round(330 * CM))}
    row = seen.scoring.sample("", {"duration": 120, "remaining": 100})
    assert row["robot robot-1 side"] == "CPU"
    assert row["robot robot-2 side"] == "Red"
    assert row["robot robot-2 id"] == "wiggle"
