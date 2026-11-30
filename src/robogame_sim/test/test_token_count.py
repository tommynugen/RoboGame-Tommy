"""Token counting from the camera picture, and the score it feeds."""

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from robogame_sim import teams, token_count, vision

SIDE = 112
BGR = {"red": (0, 0, 220), "blue": (220, 60, 0), "yellow": (0, 220, 220),
       "green": (0, 200, 0)}


def arena(tokens, side=SIDE):
    """A flat grey arena picture with a puck of 2.5 cm across for each
    (colour, x_cm, y_cm)."""
    size = side * token_count.PX_PER_CM
    flat = np.full((size, size, 3), 180, np.uint8)
    for colour, x, y in tokens:
        centre = (int(x * token_count.PX_PER_CM),
                  int(y * token_count.PX_PER_CM))
        cv2.circle(flat, centre, int(1.25 * token_count.PX_PER_CM),
                   BGR[colour], -1)
    return flat


def test_counts_by_colour_and_zone():
    flat = arena([("red", 10, 10), ("red", 20, 90), ("blue", 50, 50),
                  ("yellow", 90, 20), ("red", 100, 100)])
    counts, found = token_count.count_tokens(flat, token_count.DEFAULTS)
    assert counts == {"1": {"red": 2}, "2": {"blue": 1},
                      "3": {"yellow": 1, "red": 1}}
    assert len(found) == 5


def test_red_wraps_round_hue_zero_and_floor_is_not_a_token():
    flat = arena([("red", 10, 10)])
    flat[:] = np.where(flat == 180, 175, flat)  # keep it grey
    counts, _ = token_count.count_tokens(flat, token_count.DEFAULTS)
    assert counts == {"1": {"red": 1}}
    assert token_count.count_tokens(arena([]),
                                    token_count.DEFAULTS)[0] == {}


def test_size_limits_and_outside_zones():
    big = arena([("blue", 50, 50)])
    cv2.circle(big, (300, 300), 60, BGR["red"], -1)  # far too big
    counts, _ = token_count.count_tokens(big, token_count.DEFAULTS)
    assert counts == {"2": {"blue": 1}}
    config = token_count.clean_config(
        {"zones": {"1": [0, 0, 20, 20]}}, token_count.DEFAULTS)
    counts, found = token_count.count_tokens(
        arena([("red", 10, 10), ("red", 60, 60)]), config)
    assert counts == {"1": {"red": 1}}
    assert [f["zone"] for f in found] == ["1", None] or \
        {f["zone"] for f in found} == {"1", None}


def test_wanted_colours_only():
    flat = arena([("red", 10, 10), ("blue", 50, 50)])
    counts, _ = token_count.count_tokens(flat, token_count.DEFAULTS,
                                         wanted={"blue"})
    assert counts == {"2": {"blue": 1}}


def test_config_checked():
    config = token_count.clean_config(
        {"min_area": 3, "colours": {"Pink": {"hue_min": 150, "hue_max": 165,
                                             "sat_min": 50, "val_min": 50}}},
        token_count.DEFAULTS)
    assert config["min_area"] == 3 and "pink" in config["colours"]
    assert token_count.DEFAULTS["min_area"] == 2.0  # not changed
    for bad in ({"nope": 1}, {"min_area": 0}, {"min_area": 99, "max_area": 5},
                {"zones": {"1": [10, 10, 5, 20]}},
                {"colours": {"red": {"hue_min": 300, "hue_max": 1,
                                     "sat_min": 1, "val_min": 1}}},
                {"colours": {"red": {"hue_min": 1}}}):
        with pytest.raises(ValueError):
            token_count.clean_config(bad, token_count.DEFAULTS)


def test_camera_counts_feed_the_score():
    store = teams.Teams()
    store.set_rules({"ruleset": "V1"})
    store.camera_counts({"1": {"red": 3}})
    assert store.counts == {}  # manual until switched
    store.set_counts_from("camera")
    store.camera_counts({"1": {"red": 3}, "2": {"blue": 1}, "9": {"red": 5},
                         "3": {"purple": 2}})
    assert store.counts == {"1": {"red": 3}, "2": {"blue": 1}}
    store.teams["a"] = {"name": "A", "points": {"red": 2, "blue": 5},
                        "updated": 1}
    assert store.score(store.teams["a"]) == 3 * 2 + 5
    assert store.state()["counts_from"] == "camera"


def test_v2_score_is_value_times_zone_multiplier_from_camera():
    store = teams.Teams()
    store.set_rules({"ruleset": "V2"})
    store.set_counts_from("camera")
    store.camera_counts({"1": {"red": 2}, "2": {"blue": 1},
                         "3": {"yellow": 4}})
    team = {"name": "A", "updated": 1,
            "picks": {"zones": [2, 0, -1], "decoy": "yellow",
                      "double": "red"}}
    # red 2 x worth 2 x 2, blue 1 x 1 x 0, yellow 4 x -1 x -1
    assert store.score(team) == 8 + 0 + 4


def test_typing_a_count_overrides_the_camera():
    store = teams.Teams()
    store.set_counts_from("camera")
    store.camera_counts({"1": {"red": 3}})
    store.set_counts({"1": {"red": 1}})
    assert store.counts_from == "manual"
    store.camera_counts({"1": {"red": 9}})
    assert store.counts == {"1": {"red": 1}}
    with pytest.raises(ValueError):
        store.set_counts_from("magic")


def test_vision_counts_and_tells_teams():
    seen = vision.Vision()
    told = []
    seen.on_counts = told.append
    seen.change_tokens({"on": True})
    seen.settings = dict(seen.settings, arena_cm=SIDE)
    # The camera sees the arena as it is, 4 px to the cm.
    size = SIDE * token_count.PX_PER_CM
    corners = [(size, size), (size, 0), (0, 0), (0, size)]
    frame = arena([("red", 10, 10), ("blue", 60, 60)])
    counts, found = seen.count_tokens(frame, corners, seen.settings)
    assert counts == {"1": {"red": 1}, "2": {"blue": 1}} and len(found) == 2
    assert told == [counts]
    # Corner tags hidden for a frame: the last arena place is kept.
    assert seen.count_tokens(arena([("red", 10, 10), ("blue", 60, 60)]), None, seen.settings)[0] == counts
    seen.change_tokens({"on": False})
    assert seen.count_tokens(frame, corners, seen.settings) == ({}, [])
    with pytest.raises(ValueError):
        seen.change_tokens({"on": "yes"})


def test_test_camera_tokens_counted_end_to_end():
    seen = vision.Vision()
    seen.change_tokens({"on": True})
    camera = vision.TestCamera(1280, 720)
    detector = vision.Detector(seen.settings)
    _, frame = camera.read()
    seen.process(frame, detector, seen.settings)
    total = sum(sum(row.values()) for row in seen.token_counts.values())
    assert total >= 5, seen.token_counts
