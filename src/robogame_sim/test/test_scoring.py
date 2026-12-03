"""The Scoring tab: match settings, the score from a camera picture,
points by hand, the buzzer, the match CSV, the self-test and the tag
sheet."""

import csv
import json
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from robogame_sim import (app_log, gamemaster, scoring, teams, token_count,
                          vision)

SIDE = 112


class Clock:
    """A clock the test moves by hand."""

    def __init__(self, at=1000.0):
        self.at = at

    def __call__(self):
        return self.at


def rules(zones=None, **extra):
    """Settings with only the zones given (no bases), for the sums."""
    config = scoring.clean_config(
        {"zones": zones or [
            {"id": "1", "name": "Left", "multiplier": 1, "team": "Alpha",
             "box": [10, 40, 40, 70]},
            {"id": "2", "name": "Right", "multiplier": 2, "team": "Bravo",
             "tag": 11, "offset": [-25, -35], "box": [0, 0, 30, 30]}],
         **extra}, scoring.DEFAULTS)
    return config


def game(tmp_path=None, clock=None, **extra):
    """Vision, Teams and Scoring wired as the app wires them, with two
    teams and the zones of rules()."""
    seen = vision.Vision()
    clock = clock or Clock()
    store = teams.Teams(clock=clock)
    tab = scoring.Scoring(
        seen, store, path=str(tmp_path / "match.json") if tmp_path else None,
        folder=str(tmp_path / "matches") if tmp_path else None, clock=clock)
    seen.on_counts = store.camera_counts
    tab.change({"zones": rules(**extra)["zones"]})
    store.set_rules({"ruleset": "Zones"})
    store.set_counts_from("camera")
    alpha = tab.add_team("Alpha")["id"]
    bravo = tab.add_team("Bravo")["id"]
    return seen, store, tab, alpha, bravo


def scores(store):
    return {t["name"]: t["score"] for t in store.state()["teams"]}


# Settings

def test_settings_checked_saved_and_loaded(tmp_path):
    config = scoring.clean_config({"match_seconds": "3:00"}, scoring.DEFAULTS)
    assert config["match_seconds"] == 180
    assert scoring.DEFAULTS["match_seconds"] == 120  # not changed
    for bad in ({"nope": 1}, {"match_seconds": "9"},
                {"colours": {}}, {"colours": {"red": {"value": 1}}},
                {"colours": {"r d": dict(token_count.DEFAULT_COLOURS["red"])}},
                {"zones": [{"id": "1", "box": [5, 5, 1, 1]}]},
                {"zones": [{"id": "1", "box": [0, 0, 9, 9], "tag": 2}]},
                {"zones": [{"id": "1", "box": [0, 0, 9, 9]},
                           {"id": "1", "box": [0, 0, 9, 9]}]},
                {"zones": [{"id": "1", "box": [0, 0, 9, 9], "tag": 9},
                           {"id": "2", "box": [0, 0, 9, 9], "tag": 9}]},
                {"zones": [{"id": "1", "box": [0, 0, 9, 9],
                            "multiplier": "lots"}]},
                {"camera": "C:\\\\cam"}, {"min_area": 50, "max_area": 5}):
        with pytest.raises(ValueError):
            scoring.clean_config(bad, scoring.DEFAULTS)
    path = tmp_path / "match.json"
    seen, store = vision.Vision(), teams.Teams()
    tab = scoring.Scoring(seen, store, path=str(path))
    tab.change({"match_seconds": 90})
    tab.change_colour({"name": "purple", "value": 7, "hue_min": 140,
                       "hue_max": 160, "sat_min": 80, "val_min": 60})
    zone = tab.change_zone({"name": "Gold", "multiplier": 5, "tag": 15})
    assert store.match_duration == 90  # the timer takes the length
    assert seen.tokens["colours"]["purple"]["hue_min"] == 140
    assert seen.tokens["tags"][zone] == {"tag": 15, "offset": [0, 0]}
    saved = json.loads(path.read_text())
    assert saved["colours"]["purple"]["value"] == 7
    # A new start reads them back and hands them on.
    again = scoring.Scoring(vision.Vision(), teams.Teams(), path=str(path))
    assert again.config == tab.config
    assert again.teams.match_duration == 90
    # A broken file: the defaults, and a warning in the log.
    path.write_text("{nope")
    book = app_log.LogBook()
    broken = scoring.Scoring(vision.Vision(), teams.Teams(), book=book,
                             path=str(path))
    assert broken.config == scoring.DEFAULTS
    assert any("could not read" in line["text"] for line in book.lines)


def test_points_are_value_times_multiplier_for_the_owner():
    config = rules()
    counts = {"1": {"red": 2, "yellow": 1}, "2": {"blue": 1, "red": 1}}
    # Left (x1) is Alpha's: red 3 x 2 + yellow 1. Right (x2) is Bravo's.
    assert scoring.team_points(config, counts, "Alpha") == 7
    assert scoring.team_points(config, counts, "bravo") == (2 + 3) * 2
    zones = {z["name"]: z["points"] for z in scoring.breakdown(config,
                                                               counts)}
    assert zones == {"Left": 7, "Right": 10}
    # A colour that is one team's counts only for it, wherever it is.
    config["colours"]["red"]["team"] = "Bravo"
    config["zones"][0]["team"] = ""
    assert scoring.team_points(config, counts, "Alpha") == 1
    assert scoring.team_points(config, counts, "Bravo") == 6 + 1 + 10
    ranked = scoring.ranked([{"name": "A", "score": 5},
                             {"name": "B", "score": 9},
                             {"name": "C", "score": 5}])
    assert [(t["name"], t["place"]) for t in ranked] == \
        [("B", 1), ("A", 2), ("C", 2)]


def test_teams_score_zones_with_points_by_hand_and_freeze():
    clock = Clock()
    _, store, tab, alpha, bravo = game(clock=clock)
    store.camera_counts({"1": {"red": 2}, "2": {"blue": 1}})
    assert scores(store) == {"Alpha": 6, "Bravo": 4}
    assert store.state()["zones"] == ["1", "2"]
    store.add_points(alpha, 3)
    store.add_points(bravo, -1)
    assert scores(store) == {"Alpha": 9, "Bravo": 3}
    with pytest.raises(ValueError):
        store.add_points("nobody", 1)
    with pytest.raises(ValueError):
        store.add_points(alpha, "lots")
    store.set_timer({"duration": 30, "action": "start"})
    clock.at += 31
    assert store.timer_state()["state"] == "finished"
    # Frozen: the camera and the buttons change nothing now.
    store.camera_counts({"1": {"red": 9}})
    with pytest.raises(ValueError, match="time is up"):
        store.add_points(alpha, 1)
    assert scores(store) == {"Alpha": 9, "Bravo": 3}
    # Fix scores: unlocked, a point by hand, locked again.
    store.set_timer({"action": "unlock_counts"})
    store.add_points(bravo, 2)
    store.set_timer({"action": "lock_counts"})
    assert scores(store) == {"Alpha": 9, "Bravo": 5}
    # Reset: a new match, with nothing by hand.
    before = store.timer_state()["match"]
    store.set_timer({"action": "reset"})
    assert store.timer_state()["match"] == before + 1
    assert store.adjust == {}


def test_phones_give_only_a_name_under_zones():
    store = teams.Teams()
    scoring.Scoring(vision.Vision(), store)
    store.set_rules({"ruleset": "Zones"})
    team = store.sign_up({"name": "Solo"})
    assert team["name"] == "Solo"
    assert store.state()["colours"] == list(scoring.DEFAULTS["colours"])


def test_follow_tags_and_steady_counts():
    zones = {"a": [0, 0, 10, 20], "b": [50, 50, 60, 60]}
    links = {"a": {"tag": 7, "offset": [5, 0]}, "b": {"tag": 8,
                                                     "offset": [0, 0]}}
    live, moved = token_count.follow_tags(zones, links, {7: (30, 30)})
    assert live["a"] == [30, 20, 40, 40] and live["b"] == zones["b"]
    assert moved == {"a": 7}
    steady = token_count.Smoother(3)
    assert steady.add({"1": {"red": 2}}) == {"1": {"red": 2}}
    steady.add({"1": {"red": 2}})
    # One frame with a token hidden changes nothing.
    assert steady.add({"1": {"red": 1}}) == {"1": {"red": 2}}
    assert steady.add({}) == {"1": {"red": 1}}
    # Red either side of hue 0 wraps round.
    assert token_count.ranges_from_hsv(2, 200, 200) == {
        "hue_min": 172, "hue_max": 12, "sat_min": 110, "val_min": 110}
    assert scoring.pick_camera([
        {"source": "0", "name": "Integrated Camera (/dev/video0)"},
        {"source": "2", "name": "HD Pro Webcam C920 (/dev/video2)"},
        {"source": "test", "name": "Test camera"}]) == "2"
    assert scoring.pick_camera([{"source": "0", "name": "Integrated"}]) == "0"
    assert scoring.pick_camera([]) is None


# The camera picture

TAG_PX = 60
CORNERS_AT = {3: (100, 100), 2: (900, 100), 1: (900, 900), 4: (100, 900)}
LEFT, ACROSS = 60, 880  # the arena's corners, pushed 40 px out of the tags
BGR = {"red": (0, 0, 220), "blue": (220, 60, 0), "yellow": (0, 220, 220),
       "purple": (200, 40, 160)}


def px(x_cm, y_cm):
    return (LEFT + x_cm * ACROSS / SIDE, LEFT + y_cm * ACROSS / SIDE)


def picture(tokens, tags):
    """A made-up overhead camera picture, 1000 px square: the corner tags
    1 to 4, other tags at (x_cm, y_cm), and a 2.5 cm puck for each
    (colour, x_cm, y_cm)."""
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    frame = np.full((1000, 1000, 3), 170, np.uint8)
    dictionary = cv2.aruco.getPredefinedDictionary(
        cv2.aruco.DICT_APRILTAG_25h9)
    make = getattr(cv2.aruco, "generateImageMarker", None) or \
        cv2.aruco.drawMarker
    places = dict(CORNERS_AT)
    places.update({tag: px(*at) for tag, at in tags.items()})
    for tag, (cx, cy) in places.items():
        x, y = int(cx - TAG_PX / 2), int(cy - TAG_PX / 2)
        pad = TAG_PX // 5
        frame[y - pad:y + TAG_PX + pad, x - pad:x + TAG_PX + pad] = 255
        frame[y:y + TAG_PX, x:x + TAG_PX] = \
            make(dictionary, tag, TAG_PX)[:, :, None]
    for colour, x, y in tokens:
        cx, cy = px(x, y)
        cv2.circle(frame, (int(cx), int(cy)), int(1.25 * ACROSS / SIDE),
                   BGR[colour], -1)
    return frame


def see(seen, frame):
    seen.settings = dict(seen.settings, arena_cm=SIDE)
    # A fresh copy each time, as from a camera: process draws on it.
    seen.process(frame.copy(), vision.Detector(seen.settings), seen.settings)


def test_a_synthetic_frame_gives_the_expected_score():
    seen, store, tab, alpha, bravo = game()
    seen.change_tokens({"on": True})
    # Right was drawn at the top left, but its tag 11 is at (90, 90): it
    # follows it, 25 cm left and 35 up, to (50, 40)-(80, 70).
    frame = picture(
        [("red", 20, 50), ("red", 30, 60),       # Left (Alpha, x1)
         ("blue", 60, 50), ("red", 70, 60),      # Right (Bravo, x2)
         ("yellow", 15, 15), ("blue", 95, 20)],  # in no zone
        {11: (90, 90)})
    see(seen, frame)
    assert seen.arena_from == "tags"
    assert seen.following == {"2": 11}
    assert seen.live_zones["2"] == pytest.approx([50, 40, 80, 70], abs=1)
    assert store.counts == {"1": {"red": 2}, "2": {"blue": 1, "red": 1}}
    # Alpha: 2 red x 3 x 1. Bravo: (blue 2 + red 3) x 2.
    assert scores(store) == {"Alpha": 6, "Bravo": 10}
    # The red tag marks drawn on the picture are not red tokens.
    tab.change_zone({"id": "1", "box": [0, 0, 30, 30]})
    for _ in range(9):
        see(seen, picture([], {}))
    assert store.counts == {}
    tab.change_zone({"id": "1", "box": [10, 40, 40, 70]})
    for _ in range(9):
        see(seen, frame)
    store.add_points(alpha, 2)
    assert scores(store) == {"Alpha": 8, "Bravo": 10}
    state = tab.state()
    assert [z["points"] for z in state["zones"]] == [6, 10]
    assert state["to_px"] is not None and state["frame"] == [1000, 1000]


def test_calibrate_draw_and_move_on_the_picture():
    seen, store, tab, alpha, _ = game()
    seen.change_tokens({"on": True})
    frame = picture([("purple", 25, 55)], {})
    see(seen, frame)
    assert store.counts == {}  # purple is not a colour yet
    seen.running.set()  # as if the camera ran
    try:
        x, y = px(25, 55)
        found = tab.calibrate({"colour": "purple", "x": x, "y": y})
        assert found["sat"] > 100
        with pytest.raises(ValueError, match="grey"):
            tab.calibrate({"colour": "purple", "x": 500, "y": 300})
        with pytest.raises(ValueError, match="off the picture"):
            tab.calibrate({"colour": "purple", "x": 5000, "y": 3})
    finally:
        seen.running.clear()
    tab.change_colour({"name": "purple", "value": 4})
    see(seen, frame)
    assert store.counts == {"1": {"purple": 1}}
    assert scores(store)["Alpha"] == 4
    # Draw Left again round where the purple is not, then move it back.
    tab.draw_zone({"id": "1", "from": px(60, 80), "to": px(90, 100)})
    left = tab.config["zones"][0]["box"]
    assert left == pytest.approx([60, 80, 90, 100], abs=0.3)
    see(seen, frame)
    see(seen, frame)  # the steadied count catches up
    see(seen, frame)
    assert scores(store)["Alpha"] == 0
    tab.move_zone({"id": "1", "from": px(70, 90), "to": px(20, 50)})
    assert tab.config["zones"][0]["box"] == pytest.approx([10, 40, 40, 60],
                                                          abs=0.3)
    # A zone following its seen tag, dragged by hand, stays where it is
    # put (placed by hand wins) until Reset to tags.
    see(seen, picture([], {11: (90, 90)}))
    assert seen.following == {"2": 11}
    tab.move_zone({"id": "2", "from": px(60, 50), "to": px(10, 10)})
    right = tab.config["zones"][1]
    assert right["hand"] and right["box"] == pytest.approx([0, 0, 30, 30],
                                                           abs=0.3)
    see(seen, picture([], {11: (90, 90)}))
    assert seen.following == {}
    tab.reset_to_tags()
    see(seen, picture([], {11: (90, 90)}))
    assert seen.following == {"2": 11}
    # Drawn while its tag is seen: it keeps following, from there.
    tab.draw_zone({"id": "2", "from": px(80, 80), "to": px(100, 100)})
    assert tab.config["zones"][1]["offset"] == pytest.approx([0, 0], abs=0.3)
    with pytest.raises(ValueError, match="bigger"):
        tab.draw_zone({"id": "2", "from": px(1, 1), "to": px(1.5, 1.5)})


def test_the_whole_picture_is_the_arena_until_corner_tags_are_seen():
    np = pytest.importorskip("numpy")
    seen = vision.Vision()
    seen.change_tokens({"on": True})
    frame = np.full((448, 448, 3), 170, np.uint8)
    cv2 = pytest.importorskip("cv2")
    cv2.circle(frame, (40, 40), 5, BGR["red"], -1)  # 10 cm in, 4 px a cm
    counts, _ = seen.count_tokens(frame, None, dict(seen.settings,
                                                    arena_cm=SIDE))
    assert seen.arena_from == "whole picture"
    assert counts == {"1": {"red": 1}}


# The match log and the results

def test_each_match_writes_a_csv_and_keeps_its_results(tmp_path):
    clock = Clock()
    seen, store, tab, alpha, bravo = game(tmp_path, clock)
    store.camera_counts({"1": {"red": 1}, "2": {"blue": 2}})
    tab.tick()
    assert tab.log is None  # no match yet
    store.set_timer({"duration": 60, "action": "start"})
    tab.tick()
    assert tab.log is not None
    name = tab.log.name
    clock.at += 1
    tab.tick()
    store.add_points(alpha, 5)
    store.camera_counts({"1": {"red": 3}, "2": {"blue": 2}})
    clock.at += 1
    tab.tick()
    store.set_timer({"action": "pause"})
    tab.tick()
    tab.tick()  # paused: no row
    store.set_timer({"action": "start"})
    clock.at += 1
    tab.tick()
    store.sign_up({"name": "Late"})  # a team signs up mid-match
    clock.at += 60
    tab.tick()
    assert tab.log is None and tab.results is not None
    with open(tmp_path / "matches" / name) as file:
        rows = list(csv.DictReader(file))
    assert [r["event"] for r in rows] == ["start", "", "", "pause",
                                          "resume", "end"]
    assert rows[0]["Alpha score"] == "3" and rows[0]["Bravo score"] == "8"
    assert rows[2]["Alpha score"] == "14" and rows[2]["Alpha by hand"] == "5"
    assert rows[2]["Left red"] == "3" and rows[2]["Right blue"] == "2"
    assert rows[2]["Right points"] == "8"
    assert rows[-1]["left_s"] == "0.0" and rows[-1]["Late score"] == "0"
    assert rows[0]["Late score"] == ""  # not signed up yet then
    results = tab.state()["results"]
    assert [(t["name"], t["score"], t["place"]) for t in results["teams"]] \
        == [("Alpha", 14, 1), ("Bravo", 8, 2), ("Late", 0, 3)]
    assert results["csv"] == name
    assert tab.logs()[0]["name"] == name
    # Reset and start again between two ticks: a new CSV all the same.
    store.set_timer({"action": "reset"})
    store.set_timer({"action": "start"})
    clock.at += 5
    tab.tick()
    assert tab.log is not None and tab.log.name != name
    assert tab.results is None
    # Reset mid-match closes its CSV with a reset row.
    second = tab.log.name
    store.set_timer({"action": "reset"})
    tab.tick()
    assert tab.log is None
    with open(tmp_path / "matches" / second) as file:
        assert [r["event"] for r in csv.DictReader(file)] == ["start",
                                                             "reset"]


# The self-test and the tag sheet

def test_self_test_says_what_is_wrong(tmp_path):
    seen, store = vision.Vision(), teams.Teams()
    tab = scoring.Scoring(seen, store, folder=str(tmp_path / "matches"))
    tab.change({"camera": "test"})
    try:
        checks = tab.self_test(wait=4)
    finally:
        seen.stop()
    by = {}
    for check in checks:
        by.setdefault(check["part"], []).append(check)
    assert {"Camera", "Scoring", "Timer", "Log"} <= set(by)
    if vision.cv2 is None:
        assert by["Camera"][0]["level"] == "bad"
        assert "OpenCV" in by["Camera"][0]["text"]
        return
    assert by["Camera"][0]["level"] == "warn"  # the test camera, not USB
    assert "test camera" in by["Camera"][0]["text"]
    assert store.ruleset == "Zones" and store.counts_from == "camera"
    assert any("No teams" in c["text"] for c in by["Scoring"])
    assert by["Timer"][0]["level"] == "ok"
    assert by["Log"][0]["level"] == "ok"
    assert tab.state()["checks"]["results"] == checks


def test_tag_sheet_has_corner_and_zone_tags():
    pytest.importorskip("cv2")
    page = scoring.tag_sheet(scoring.DEFAULTS, 6)
    for tag in (1, 2, 3, 4, 10, 11, 12, 20, 21):
        assert f"<b>Tag {tag}</b>" in page
    assert page.count("<svg") == 9
    assert "6 cm" in page and 'src="http' not in page


# Over HTTP, as the page uses it

def call(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def test_routes_over_http(tmp_path):
    seen, store = vision.Vision(), teams.Teams()
    tab = scoring.Scoring(seen, store, path=str(tmp_path / "match.json"),
                          folder=str(tmp_path / "matches"))
    app = ThreadingHTTPServer(("127.0.0.1", 0), gamemaster.handler(
        book=app_log.LogBook(), vision=seen, teams=store, scoring=tab))
    threading.Thread(target=app.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{app.server_port}"
    try:
        status, page = call(base + "/scoring")
        assert status == 200 and b"Match settings" in page
        # Nothing from the internet: it works offline.
        assert not re.search(rb'(src|href)="https?:', page)
        with urllib.request.urlopen(base + "/") as reply:
            assert b'data-tab="scoring"' in reply.read()
        status, body = call(base + "/api/scoring")
        state = json.loads(body)
        assert status == 200 and state["config"]["match_seconds"] == 120
        status, body = call(base + "/api/scoring/settings",
                            {"match_seconds": "1:30"})
        assert status == 200 and json.loads(body)["timer"]["duration"] == 90
        status, body = call(base + "/api/scoring/settings", {"zones": 3})
        assert status == 400 and b"list" in body
        status, body = call(base + "/api/scoring/team", {"name": "Zed"})
        team = json.loads(body)["teams"][0]
        assert status == 200 and team["name"] == "Zed"
        status, body = call(base + "/api/teams/adjust",
                            {"id": team["id"], "delta": -2})
        assert json.loads(body)["teams"][0]["score"] == -2
        status, body = call(base + "/api/scoring/zone",
                            {"name": "Moat", "multiplier": -1})
        assert json.loads(body)["config"]["zones"][-1]["name"] == "Moat"
        status, body = call(base + "/api/scoring/zone/draw",
                            {"id": "1", "from": [0, 0], "to": [9, 9]})
        assert status == 400 and b"camera on" in body
        status, body = call(base + "/api/scoring/calibrate",
                            {"colour": "red", "x": 1, "y": 1})
        assert status == 400
        (tmp_path / "matches").mkdir()
        (tmp_path / "matches" / "match-20261203-140000.csv").write_text(
            "time,event\n")
        status, body = call(base + "/api/scoring/logs/"
                            "match-20261203-140000.csv")
        assert status == 200 and body.startswith(b"time,event")
        for bad in ("..%2Fmatch.json", "match.json", "nope.csv"):
            assert call(base + "/api/scoring/logs/" + bad)[0] == 404
        if vision.cv2 is not None:
            status, sheet = call(base + "/scoring/tags?cm=5")
            assert status == 200 and b"5 cm" in sheet
    finally:
        app.shutdown()
        app.server_close()


# The arena set up on the picture, with no tags

def test_turned_boxes_hold_the_tokens_inside_them():
    box = token_count.check_zone("1", [40, 50, 80, 54, 90])
    assert box == [40, 50, 80, 54, 90]
    # Turned a quarter: 4 cm across and 40 cm down, round (60, 52).
    assert token_count.inside(box, 60, 70)
    assert not token_count.inside(box, 75, 52)
    assert token_count.check_zone("1", [0, 0, 5, 5, 0]) == [0, 0, 5, 5]
    assert token_count.check_zone("1", [0, 0, 5, 5, 270]) == [0, 0, 5, 5, -90]
    with pytest.raises(ValueError):
        token_count.check_zone("1", [0, 0, 5])
    live, moved = token_count.follow_tags({"1": [0, 0, 10, 10, 30]},
                                          {"1": {"tag": 9, "offset": [0, 0]}},
                                          {9: (50, 50)})
    assert live["1"] == [45, 45, 55, 55, 30] and moved == {"1": 9}


def test_areas_count_before_zones_and_new_boxes_get_names():
    zones = [{"id": "1", "name": "Zone 1", "multiplier": 1,
              "box": [0, 0, 50, 50]},
             {"id": "A1", "name": "No-score", "kind": "noscore",
              "box": [10, 10, 20, 20]},
             {"id": "A2", "name": "2x area", "kind": "double",
              "box": [30, 30, 40, 40], "angle": 45}]
    config = rules(zones)
    assert [z["multiplier"] for z in config["zones"]] == [1, 0, 2]
    tokens = scoring.token_config(config)
    assert list(tokens["zones"]) == ["A1", "A2", "1"]
    assert tokens["zones"]["A2"] == [30, 30, 40, 40, 45]
    assert token_count.zone_of(tokens["zones"], 15, 15) == "A1"
    assert token_count.zone_of(tokens["zones"], 35, 35) == "A2"
    assert token_count.zone_of(tokens["zones"], 5, 5) == "1"
    # An area inside a zone is meant to be: no overlap warning.
    assert scoring.overlaps(config["zones"]) == []
    tab = scoring.Scoring(vision.Vision(), teams.Teams())
    tab.change({"zones": config["zones"]})
    assert tab.change_zone({"kind": "decoy"}) == "A3"
    assert tab.config["zones"][-1]["name"] == "Decoy"
    assert tab.config["zones"][-1]["multiplier"] == 0
    assert tab.change_zone({"kind": "base"}) == "B1"
    assert tab.config["zones"][-1]["name"] == "Base 1"
    with pytest.raises(ValueError, match="kind"):
        tab.change_zone({"kind": "moat"})


def test_corners_by_hand_win_over_the_whole_picture_and_tags():
    pytest.importorskip("cv2")
    seen, store, tab, alpha, _ = game(zones=[
        {"id": "1", "name": "Left", "multiplier": 1, "team": "Alpha",
         "box": [10, 15, 30, 30]}])
    seen.change_tokens({"on": True})
    camera = vision.TestCamera(800, 600, tags=False)
    _, frame = camera.read()
    see(seen, frame)
    assert seen.arena_from == "whole picture"
    with pytest.raises(ValueError, match="cross"):
        tab.set_corners({"points": [camera.plain_corners()[i]
                                    for i in (0, 2, 1, 3)]})
    tab.set_corners({"points": camera.plain_corners()})
    assert len(tab.config["corners"]) == 4
    for _ in range(5):
        see(seen, frame)
    assert seen.arena_from == "by hand"
    # The test camera's red token at (16.8, 22.4) cm is in Left.
    assert store.counts == {"1": {"red": 1}}
    assert scores(store)["Alpha"] == 3
    state = tab.state()
    assert state["corner_px"][2] == pytest.approx(
        camera.plain_corners()[2], abs=1)
    assert any(t["colour"] == "blue" for t in state["found"])
    # Hand corners win over corner tags; Reset to tags gives them back.
    see(seen, picture([], {}))
    assert seen.arena_from == "by hand" and seen.tag_corners is not None
    tab.reset_to_tags()
    see(seen, picture([], {}))
    assert seen.arena_from == "tags" and tab.config["corners"] is None
    with pytest.raises(ValueError, match="close"):
        scoring.check_corners([[0, 0], [0.01, 0], [0.01, 0.01], [0, 0.01]])


def test_undo_redo_and_slider_drags_are_one_step(tmp_path):
    tab = scoring.Scoring(vision.Vision(), teams.Teams(),
                          path=str(tmp_path / "match.json"))
    tab.change_zone({"id": "1", "multiplier": 4})
    for value in (5, 6, 7):  # one slider dragged: one step
        tab.change_zone({"id": "1", "multiplier": value})
    tab.change_colour({"name": "red", "value": 9})
    assert tab.state()["history"] == {"undo": 2, "redo": 0}
    tab.undo()
    assert tab.config["colours"]["red"]["value"] == 3
    tab.undo()
    assert tab.config["zones"][0]["multiplier"] == 1
    with pytest.raises(ValueError, match="nothing to undo"):
        tab.undo()
    tab.redo()
    assert tab.config["zones"][0]["multiplier"] == 7
    # Saved at once, undone or not.
    saved = json.loads((tmp_path / "match.json").read_text())
    assert saved["zones"][0]["multiplier"] == 7
    tab.change({"match_seconds": 90})
    assert tab.state()["history"]["redo"] == 0
    tab.undo()
    assert tab.teams.timer_state()["duration"] == 120


def test_presets_keep_the_whole_set_up(tmp_path):
    tab = scoring.Scoring(vision.Vision(), teams.Teams(),
                          path=str(tmp_path / "match.json"))
    tab.change({"corners": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
                "camera": "2"})
    tab.change_zone({"id": "1", "multiplier": 5, "angle": 30})
    tab.save_preset("Game day")
    tab.change({"corners": None, "camera": "auto"})
    tab.change_zone({"id": "1", "multiplier": 1, "angle": 0})
    again = scoring.Scoring(vision.Vision(), teams.Teams(),
                            path=str(tmp_path / "match.json"))
    assert again.state()["presets"] == ["Game day"]
    again.load_preset("Game day")
    assert again.config["zones"][0]["multiplier"] == 5
    assert again.config["zones"][0]["angle"] == 30
    assert again.config["corners"][1] == [0.9, 0.1]
    assert again.config["camera"] == "auto"  # the camera is not in it
    assert again.state()["preset"] == "Game day"
    again.undo()
    assert again.config["corners"] is None
    with pytest.raises(ValueError, match="no such"):
        again.load_preset("Nope")
    again.remove_preset("Game day")
    assert again.state()["presets"] == []


def test_counts_by_hand_on_the_feed():
    seen, store, tab, alpha, bravo = game()
    tab.set_manual(True)
    assert tab.state()["manual"]
    tab.count({"zone": "1", "colour": "red", "delta": 1})
    tab.count({"zone": "1", "colour": "red", "delta": 1})
    tab.count({"zone": "2", "colour": "blue", "value": 3})
    tab.count({"zone": "2", "colour": "blue", "delta": -5})
    assert store.counts == {"1": {"red": 2}}
    assert scores(store) == {"Alpha": 6, "Bravo": 0}
    # The camera's count does not touch counts by hand.
    store.camera_counts({"1": {"red": 9}})
    assert store.counts == {"1": {"red": 2}}
    with pytest.raises(ValueError, match="no such zone"):
        tab.count({"zone": "9", "colour": "red"})
    tab.set_manual(False)
    store.camera_counts({"1": {"red": 1}})
    assert scores(store)["Alpha"] == 3


def test_new_routes_over_http(tmp_path):
    seen, store = vision.Vision(), teams.Teams()
    tab = scoring.Scoring(seen, store, path=str(tmp_path / "match.json"))
    app = ThreadingHTTPServer(("127.0.0.1", 0), gamemaster.handler(
        book=app_log.LogBook(), vision=seen, teams=store, scoring=tab))
    threading.Thread(target=app.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{app.server_port}"
    try:
        status, page = call(base + "/scoring")
        assert b'<script src="controls.js">' in page
        status, js = call(base + "/controls.js")
        assert status == 200 and b"function slider" in js
        status, body = call(base + "/api/scoring/corners",
                            {"points": [[0, 0], [9, 0], [9, 9], [0, 9]]})
        assert status == 400 and b"camera on" in body
        status, body = call(base + "/api/scoring/zone",
                            {"kind": "noscore", "box": [1, 1, 9, 9]})
        state = json.loads(body)
        assert status == 200 and state["config"]["zones"][-1]["id"] == "A1"
        assert state["history"]["undo"] == 1 and state["kinds"]["double"]
        status, body = call(base + "/api/scoring/undo", {})
        assert len(json.loads(body)["config"]["zones"]) == 5
        assert call(base + "/api/scoring/undo", {})[0] == 400
        call(base + "/api/scoring/redo", {})
        status, body = call(base + "/api/scoring/preset/save",
                            {"name": "Mine"})
        assert json.loads(body)["presets"] == ["Mine"]
        status, body = call(base + "/api/scoring/preset/load",
                            {"name": "Mine"})
        assert status == 200
        status, body = call(base + "/api/scoring/manual", {"on": True})
        assert json.loads(body)["manual"] is True
        status, body = call(base + "/api/scoring/count",
                            {"zone": "1", "colour": "red", "delta": 2})
        assert json.loads(body)["counts"] == {"1": {"red": 2}}
        status, body = call(base + "/api/scoring/reset_tags", {})
        assert status == 200
    finally:
        app.shutdown()
        app.server_close()
