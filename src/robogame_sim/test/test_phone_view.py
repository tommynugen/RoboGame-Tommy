"""The phones' live view after sign-up: the Gamemaster's switches for
everyone, per team and for spectators, what each phone is sent, and the
pages, event stream and video on the sign-up server."""
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from robogame_sim import (app_log, gamemaster, phone_view, scoring, teams,
                          token_count, vision)

ARENA = {"arena_cm": 112, "floor": None, "zones": [], "frame": None,
         "camera": True,
         "tokens": [{"colour": "red", "x_cm": 10.0, "y_cm": 20.0}],
         "robots": [{"name": "R1", "label": "Bolt", "team": "Bolt",
                     "cpu": False, "x_cm": 30.0, "y_cm": 30.0,
                     "heading_deg": 90.0},
                    {"name": "R2", "label": "Spark", "team": "Spark",
                     "cpu": False, "x_cm": 60.0, "y_cm": 60.0,
                     "heading_deg": None},
                    {"name": "R3", "label": "CPU", "team": "", "cpu": True,
                     "x_cm": 90.0, "y_cm": 90.0, "heading_deg": 0.0}]}


def call(url, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json",
                                 **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=5) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def two_teams(tmp_path=None):
    store = teams.Teams(path=str(tmp_path / "teams.json") if tmp_path
                        else None, book=app_log.LogBook())
    store.arena = lambda: ARENA
    bolt = store.sign_up({"name": "Bolt", "points": {"red": 1}})["id"]
    spark = store.sign_up({"name": "Spark", "points": {"red": 2}})["id"]
    return store, bolt, spark


def robots(view):
    return sorted(r["name"] for r in view["robots"])


def test_everyone_starts_with_every_label():
    store, bolt, spark = two_teams()
    view = store.live(bolt)
    assert view["mode"] == "map"
    assert view["show"] == {k: True for k in phone_view.LABELS}
    assert view["who"] == {"team": bolt, "name": "Bolt", "spectator": False}
    assert robots(view) == ["R1", "R2", "R3"]
    assert [r["own"] for r in view["robots"]] == [True, False, False]
    assert view["tokens"] == ARENA["tokens"]
    assert [(s["name"], s["own"]) for s in view["scores"]] == [
        ("Bolt", True), ("Spark", False)]
    # A spectator has no team and so no robot of its own.
    watch = store.live(None)
    assert watch["who"]["spectator"] and watch["show"]["own"] is False
    assert robots(watch) == ["R1", "R2", "R3"]
    assert not any(r["own"] for r in watch["robots"])
    assert not any(s["own"] for s in watch["scores"])
    # An id that is not a team (removed, or made up) is a spectator.
    assert store.live("nope")["who"]["spectator"]


def test_switch_state_per_team_and_spectator(tmp_path):
    store, bolt, spark = two_teams(tmp_path)
    # For everyone: tokens and other robots off.
    store.set_phone({"show": {"tokens": False, "others": False}})
    for key in (bolt, spark, None):
        view = store.live(key)
        assert view["show"]["tokens"] is False and view["tokens"] == []
        assert view["show"]["others"] is False
    assert robots(store.live(bolt)) == ["R1"]
    assert robots(store.live(spark)) == ["R2"]
    assert robots(store.live(None)) == []

    # Bolt alone gets tokens back and its own robot hidden; Spark keeps
    # everyone's switches.
    store.set_phone({"team": bolt, "show": {"tokens": True, "own": False}})
    view = store.live(bolt)
    assert view["show"] == {"tokens": True, "own": False, "others": False,
                            "scores": True}
    assert view["tokens"] and view["robots"] == []
    assert store.live(spark)["show"] == {"tokens": False, "own": True,
                                         "others": False, "scores": True}

    # Spectators as one group: scores off, other robots on.
    store.set_phone({"team": phone_view.SPECTATOR,
                     "show": {"scores": False, "others": True}})
    watch = store.live(None)
    assert watch["scores"] == [] and robots(watch) == ["R1", "R2", "R3"]
    assert store.live(spark)["scores"]  # teams are not spectators

    # A switch for everyone does not undo an override...
    store.set_phone({"show": {"tokens": False}})
    assert store.live(bolt)["show"]["tokens"] is True
    # ...and null puts a team back on everyone's.
    store.set_phone({"team": bolt, "show": {"tokens": None}})
    assert store.live(bolt)["show"]["tokens"] is False
    assert store.phone.overrides[bolt] == {"own": False}

    # Kept in teams.json over a restart.
    again = teams.Teams(path=str(tmp_path / "teams.json"))
    again.arena = lambda: ARENA
    assert again.phone.saved() == store.phone.saved()
    assert again.live(None)["scores"] == []

    # Removing a team drops its overrides; Remove all keeps spectators'.
    store.remove(bolt)
    assert bolt not in store.phone.overrides
    store.clear()
    assert list(store.phone.overrides) == [phone_view.SPECTATOR]


def test_bad_switches_are_refused():
    store, bolt, _ = two_teams()
    for body in ({"mode": "tv"}, {"show": {"tokens": "yes"}},
                 {"show": {"walls": True}}, {"team": "nope",
                                             "show": {"tokens": True}},
                 {"team": bolt, "show": {"walls": None}},
                 {"team": bolt}, "text"):
        with pytest.raises(ValueError):
            store.set_phone(body)
    assert store.phone.saved() == phone_view.PhoneView().saved()


def test_mode_and_a_switch_wake_the_phones():
    store, bolt, _ = two_teams()
    version = store.phone.version
    woke = []
    thread = threading.Thread(target=lambda: woke.append(
        store.phone.wait(version, 5)))
    thread.start()
    start = time.monotonic()
    store.set_phone({"mode": "video"})
    thread.join(5)
    assert woke and woke[0] != version
    assert time.monotonic() - start < 1
    assert store.live(bolt)["mode"] == "video"


def test_map_is_built_at_most_a_few_times_a_second():
    now = [0.0]
    built = []
    cache = phone_view.MapCache(lambda: built.append(1) or len(built),
                                hz=4, clock=lambda: now[0])
    assert [cache.get() for _ in range(10)] == [1] * 10
    now[0] = 0.3
    assert cache.get() == 2 and len(built) == 2


def test_arena_map_from_the_vision_tab():
    seen = vision.Vision()
    seen.token_found = [{"colour": "blue", "zone": "1", "x_cm": 12.0,
                         "y_cm": 13.0}]
    config = scoring.load_config(None)[0]
    arena = phone_view.arena_map(seen, config, scoring.zone_box,
                                 token_count.corners_of)
    assert arena["arena_cm"] == seen.settings["arena_cm"]
    assert arena["tokens"] == [{"colour": "blue", "x_cm": 12.0,
                                "y_cm": 13.0}]
    assert [z["name"] for z in arena["zones"]][:3] == [
        "Zone 1", "Zone 2", "Zone 3"]
    assert arena["zones"][0]["corners"] == [[8, 41], [38, 41], [38, 71],
                                            [8, 71]]
    assert arena["robots"] == [] and arena["camera"] is False
    # The Scoring tab hands the map and the small video to the teams.
    store = teams.Teams()
    scoring.Scoring(seen, store)
    assert store.arena()["tokens"][0]["colour"] == "blue"
    assert store.video is not None


def test_live_pages_stream_and_switches_over_http():
    store, bolt, spark = two_teams()
    store.port, store.host = 0, "127.0.0.1"
    store.serve()
    phone = f"http://127.0.0.1:{store.server.server_port}"
    app = ThreadingHTTPServer(("127.0.0.1", 0), gamemaster.handler(
        book=app_log.LogBook(), teams=store))
    threading.Thread(target=app.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{app.server_port}"
    try:
        for page in ("/live", "/watch"):
            status, body = call(phone + page)
            assert status == 200 and b"RoboGame live" in body
        status, body = call(phone + f"/api/live?id={bolt}")
        assert json.loads(body)["who"]["name"] == "Bolt"
        status, body = call(phone + "/api/live")
        assert json.loads(body)["who"]["spectator"]
        # The phones still cannot change the switches.
        assert call(phone + "/api/teams/phone", {"mode": "video"})[0] == 404
        # Video only while the Gamemaster picks it.
        assert call(phone + "/live/video.mjpg")[0] == 409

        state = json.loads(call(base + "/api/teams")[1])
        assert state["watch_url"].endswith("/watch")
        assert state["phone"]["labels"] == list(phone_view.LABELS)
        status, svg = call(base + "/api/teams/watch-qr.svg")
        assert status == 200 and svg.startswith(b"<svg")

        # Spark's phone listens; a switch reaches it at once.
        stream = urllib.request.urlopen(
            phone + f"/api/live/events?id={spark}", timeout=5)
        assert stream.headers["Content-Type"] == "text/event-stream"

        def next_event():
            while True:
                line = stream.readline().decode()
                if line.startswith("data: "):
                    return json.loads(line[6:])

        first = next_event()
        assert first["show"]["scores"] and first["scores"]
        start = time.monotonic()
        status, body = call(base + "/api/teams/phone", {
            "team": spark, "show": {"scores": False}})
        assert status == 200
        assert json.loads(body)["phone"]["overrides"] == {
            spark: {"scores": False}}
        changed = next_event()
        assert time.monotonic() - start < 2
        assert changed["show"]["scores"] is False and changed["scores"] == []
        stream.close()
        # Bolt's phone is not touched by Spark's override.
        assert json.loads(call(phone + f"/api/live?id={bolt}")[1])["scores"]
        assert call(base + "/api/teams/phone", {"mode": "tv"})[0] == 400
    finally:
        app.shutdown()
        store.stop()


def test_live_view_needs_the_join_code_through_the_tunnel():
    store, bolt, _ = two_teams()
    store.port, store.host = 0, "127.0.0.1"
    store.serve()
    phone = f"http://127.0.0.1:{store.server.server_port}"
    tunnel = {"Cf-Connecting-Ip": "203.0.113.9"}
    try:
        assert call(phone + "/watch", headers=tunnel)[0] == 403
        status, body = call(phone + "/api/live", headers=tunnel)
        assert status == 403 and b"run out" in body
        store.tunnel, store.code = object(), "abc123"
        assert call(phone + "/watch?code=abc123", headers=tunnel)[0] == 200
        assert call(phone + "/api/live?code=abc123", headers=tunnel)[0] == 200
        store.public = "https://x.trycloudflare.com"
        assert store.watch_url() == \
            "https://x.trycloudflare.com/watch?code=abc123"
    finally:
        store.tunnel = None
        store.stop()


def test_small_video_shrinks_and_shares_the_picture():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    seen = vision.Vision()
    seen.raw = np.zeros((720, 1280, 3), np.uint8)
    seen.frame_number = 1
    seen.running.set()
    small = phone_view.SmallVideo(seen, width=320, fps=1000)
    number, jpeg = small.next(0, timeout=0.1)
    assert number == 1 and jpeg.startswith(b"\xff\xd8")
    import cv2
    picture = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    assert picture.shape[:2] == (180, 320)
    # No new camera frame: no new picture, however many phones ask.
    assert small.next(number, timeout=0.05) == (number, None)
    seen.running.clear()
