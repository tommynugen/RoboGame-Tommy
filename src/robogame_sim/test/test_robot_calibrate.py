"""Auto-calibration: a short test drive watched by the overhead camera,
recorded in match_sim's 2D arena, gives top speed, turn rate, drift and
command delay, and from them the driving values Autopilot and Chaser use."""

import math

import pytest

from robogame_sim import (app_log, autopilot, ble_bridge, match_sim,
                          robot_calibrate)
from robogame_sim import robot_connect
from robogame_sim.autopilot import Autopilot
from robogame_sim.chase import Chaser
from robogame_sim.robot_calibrate import (analyze_test_drive,
                                          derive_chaser_options,
                                          extract_autopilot_options,
                                          run_live_test_drive,
                                          run_sim_test_drive)


# -- measuring a recorded test drive -----------------------------------------


def test_sim_test_drive_measures_the_robot():
    calibration, samples = run_sim_test_drive()
    measured = calibration["measured"]
    assert measured["top_speed"] == pytest.approx(match_sim.MAX_SPEED, abs=0.02)
    assert measured["turn_rate"] == pytest.approx(match_sim.MAX_TURN, abs=0.05)
    assert measured["command_delay"] == pytest.approx(0.0, abs=0.03)
    assert measured["drift"] == pytest.approx(0.0, abs=0.01)
    assert calibration["drift_trim"] == 0.0
    # Every phase of the drive was seen, and it ends near where it started.
    phases = {s["phase"] for s in samples}
    assert {name for name, *_ in robot_calibrate.TEST_DRIVE_STEPS} == phases
    start, end = samples[0], samples[-1]
    assert math.dist((start["x"], start["y"]), (end["x"], end["y"])) < 0.15


@pytest.mark.parametrize("delay", [0.1, 0.2])
def test_sim_test_drive_measures_command_delay(delay):
    measured = run_sim_test_drive(command_delay=delay)[0]["measured"]
    assert measured["command_delay"] == pytest.approx(delay, abs=0.06)
    assert measured["top_speed"] == pytest.approx(match_sim.MAX_SPEED, abs=0.03)


@pytest.mark.parametrize("drift", [0.3, -0.2])
def test_sim_test_drive_measures_drift_and_trims_it(drift):
    calibration = run_sim_test_drive(drift=drift)[0]
    assert calibration["measured"]["drift"] == pytest.approx(drift, abs=0.03)
    # The trim turns the other way.
    assert calibration["drift_trim"] * drift < 0


def test_camera_noise_gives_steady_values_and_no_false_trim():
    for seed in range(6):
        calibration = run_sim_test_drive(noise_xy=0.003, noise_yaw=0.01,
                                         seed=seed)[0]
        measured = calibration["measured"]
        assert measured["top_speed"] == pytest.approx(0.5, rel=0.1)
        assert measured["turn_rate"] == pytest.approx(3.0, rel=0.1)
        assert calibration["drift_trim"] == 0.0


def test_noisy_drifting_slow_robot_still_measured():
    calibration = run_sim_test_drive(drift=0.3, command_delay=0.1,
                                     noise_xy=0.003, noise_yaw=0.01, seed=1)[0]
    measured = calibration["measured"]
    assert measured["drift"] == pytest.approx(0.3, abs=0.05)
    assert measured["command_delay"] == pytest.approx(0.1, abs=0.06)
    assert calibration["drift_trim"] < 0


def test_a_robot_that_does_not_move_is_an_error():
    samples = [{"t": i * 0.05, "phase": name, "cmd_linear": lin,
                "cmd_angular": ang, "x": 0.5, "y": 0.5, "yaw": 0.0}
               for name, _, lin, ang in robot_calibrate.TEST_DRIVE_STEPS
               for i in range(10)]
    with pytest.raises(ValueError, match="did not see the robot move"):
        analyze_test_drive(samples)
    with pytest.raises(ValueError, match="not enough camera samples"):
        analyze_test_drive(samples[:3])


# -- driving values from the measurements ------------------------------------


def test_derived_values_near_chaser_defaults_for_a_typical_robot():
    """A robot with the sim's default limits (0.35 m/s, 1.8 rad/s) and a
    camera delay of 0.05 s gets about the values Chaser was tuned with."""
    derived = derive_chaser_options({"top_speed": 0.35, "turn_rate": 1.8,
                                     "command_delay": 0.05, "drift": 0.0})
    defaults = Chaser()
    chaser = derived["chaser"]
    assert chaser["max_linear"] == pytest.approx(defaults.max_linear, abs=0.02)
    assert chaser["max_angular"] == pytest.approx(defaults.max_angular, abs=0.1)
    assert chaser["angular_gain"] == pytest.approx(defaults.angular_gain,
                                                   rel=0.1)
    assert chaser["linear_gain"] == pytest.approx(defaults.linear_gain, rel=0.15)
    assert derived["drift_trim"] == 0.0
    # Every value is one Chaser takes.
    Chaser(**chaser)


def test_more_delay_gives_gentler_steering():
    base = {"top_speed": 0.4, "turn_rate": 2.5, "drift": 0.0}
    quick = derive_chaser_options({**base, "command_delay": 0.02})["chaser"]
    slow = derive_chaser_options({**base, "command_delay": 0.3})["chaser"]
    assert slow["angular_gain"] < quick["angular_gain"]
    assert slow["linear_gain"] < quick["linear_gain"]
    assert slow["turn_in_place"] < quick["turn_in_place"]
    assert slow["lead_time"] > quick["lead_time"]
    assert slow["stuck_time"] > quick["stuck_time"]


def test_limits_follow_the_robot():
    slow = derive_chaser_options({"top_speed": 0.2, "turn_rate": 1.2,
                                  "command_delay": 0.05})["chaser"]
    fast = derive_chaser_options({"top_speed": 0.5, "turn_rate": 3.0,
                                  "command_delay": 0.05})["chaser"]
    assert slow["max_linear"] < 0.2 < fast["max_linear"] < 0.5
    assert slow["max_angular"] < 1.2 < fast["max_angular"] < 3.0
    assert slow["approach_speed"] <= slow["max_linear"]


def test_drift_trim_drives_a_drifting_robot_straight():
    """Driving straight at 0.3 m/s for 1 s in match_sim with a robot that
    pulls left: the calibrated trim keeps its heading nearly still."""
    drift = 0.3
    calibration = run_sim_test_drive(drift=drift)[0]
    trim = calibration["drift_trim"]

    def heading_change(trim):
        arena = match_sim.Arena({"size": 12, "modules": []})
        robot = match_sim.Robot(0, 0.3, 0.6, 0.0, "red")
        for _ in range(20):
            linear = 0.3
            angular = trim * linear + drift * linear / match_sim.MAX_SPEED
            match_sim.move(arena, robot, [robot], linear, angular)
        return abs(robot.heading)

    assert heading_change(0.0) > 0.15
    assert heading_change(trim) < 0.01


# -- feeding Autopilot and Chaser ---------------------------------------------


def test_saved_calibration_feeds_autopilot_and_its_chaser():
    calibration = robot_calibrate.calibrate_from_samples(
        run_sim_test_drive(drift=0.3, command_delay=0.1)[1], now=1.0)
    options, trim = extract_autopilot_options(calibration)
    assert set(options) == set(robot_calibrate.CHASER_KEYS)
    assert trim == calibration["drift_trim"] < 0

    pilot = Autopilot(1, drift_trim=trim, **options)
    pilot.go(autopilot.point(1.0, 0.5))
    pilot.update(0.0, 0.3, 0.5, 0.0, {})
    linear, angular, _ = pilot.update(0.1, 0.31, 0.5, 0.0, {})
    assert pilot.chaser.angular_gain == options["angular_gain"]
    assert pilot.chaser.max_linear == options["max_linear"]
    # Facing the goal, so all the turn is the trim.
    assert linear > 0
    assert angular == pytest.approx(trim * linear, abs=1e-6)

    # A re-calibration while driving reaches the running Chaser.
    pilot.set_calibration({"max_linear": 0.2, "angular_gain": 2.0},
                          drift_trim=0.0)
    assert pilot.chaser.max_linear == 0.2
    assert pilot.chaser.angular_gain == 2.0
    assert pilot.drift_trim == 0.0


def test_flat_or_missing_calibration_is_read_safely():
    assert extract_autopilot_options(None) == ({}, 0.0)
    assert extract_autopilot_options({"max_linear": 0.35}) == (
        {"max_linear": 0.35}, 0.0)


# -- the live test drive -------------------------------------------------------


def test_live_test_drive_on_a_simulated_robot():
    """run_live_test_drive with match_sim standing in for the robot and the
    camera, on a fake clock: it measures the robot and stops it after."""
    arena = match_sim.Arena({"size": 12, "modules": []})
    robot = match_sim.Robot(0, 0.6, 0.6, 0.0, "red")
    clock = {"t": 0.0}
    command = {"v": (0.0, 0.0)}
    sent = []

    def send_twist(linear, angular):
        command["v"] = (linear, angular)
        sent.append((linear, angular))

    def sleep(seconds):
        steps = max(1, int(round(seconds / match_sim.DT)))
        for _ in range(steps):
            match_sim.move(arena, robot, [robot], *command["v"])
            clock["t"] += match_sim.DT

    calibration = run_live_test_drive(
        send_twist, lambda: (robot.x, robot.y, robot.heading),
        clock=lambda: clock["t"], sleep=sleep)
    assert sent[-1] == (0.0, 0.0)
    assert calibration["measured"]["top_speed"] == pytest.approx(0.5, abs=0.05)
    assert calibration["measured"]["turn_rate"] == pytest.approx(3.0, abs=0.1)


def test_live_test_drive_stops_the_robot_when_the_camera_loses_it():
    sent = []
    with pytest.raises(ValueError):
        run_live_test_drive(lambda lin, ang: sent.append((lin, ang)),
                            lambda: None, clock=iter_clock(), sleep=lambda s: None)
    assert sent[-1] == (0.0, 0.0)


def iter_clock():
    t = [0.0]

    def clock():
        t[0] += 0.05
        return t[0]
    return clock


def test_camera_pose_from_console_then_vision():
    class Console:
        def state(self):
            return {"robots": [{"id": 2, "fresh": True,
                                "pose": (0.4, 0.5, 0.1)}]}

    class Vision:
        def state(self):
            return {"robots": [{"name": "Robot 3", "seen": True,
                                "x_cm": 60.0, "y_cm": 30.0,
                                "heading_deg": 90.0}],
                    "tags": [{"id": 9, "x_cm": 10.0, "y_cm": 20.0,
                              "yaw": 180.0}]}

    read = robot_calibrate.read_camera_pose
    assert read(2, console=Console(), vision=Vision()) == (0.4, 0.5, 0.1)
    x, y, yaw = read(3, console=Console(), vision=Vision())
    assert (x, y, yaw) == pytest.approx((0.6, 0.3, math.pi / 2))
    x, y, yaw = read(4, record={"camera_link": {"kind": "tag", "tag": 9}},
                     vision=Vision())
    assert (x, y, yaw) == pytest.approx((0.1, 0.2, math.pi))
    assert read(5, console=Console(), vision=Vision()) is None


# -- Re-calibrate from the Robot console ---------------------------------------


class _Bridge(ble_bridge.BridgeRunner):
    def __init__(self, links):
        super().__init__(book=app_log.LogBook())
        self.links_now = links

    def robots(self):
        return dict(self.links_now)


def _wait(check, seconds=3.0):
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


def test_recalibrate_runs_the_test_drive_and_saves_per_robot(tmp_path):
    store = robot_connect.RobotStore(path=str(tmp_path / "robots.json"))
    calls = []

    def calibrator(robot_id, record):
        calls.append(robot_id)
        return robot_calibrate.calibrate_from_samples(
            run_sim_test_drive(command_delay=0.05 * robot_id)[1], now=5.0)

    conn = robot_connect.RobotConnector(
        bridge=_Bridge({1: "connected", 2: "connected"}), store=store,
        calibrator=calibrator, camera_places_robot=lambda rid: False)
    code, _ = conn.post("/api/connect/calibrate", lambda: {"robot": 1})
    assert code == 200
    _wait(lambda: conn.robot_info(1)["calibration"] == "done")
    conn.post("/api/connect/calibrate", lambda: {"robot": 2})
    _wait(lambda: conn.robot_info(2)["calibration"] == "done")
    assert calls == [1, 2]

    # Saved per robot, and read back by a new session.
    again = robot_connect.RobotStore(path=str(tmp_path / "robots.json"))
    one, two = again.get(1), again.get(2)
    assert one["calibrated"] and two["calibrated"]
    assert (one["calibration"]["measured"]["command_delay"]
            < two["calibration"]["measured"]["command_delay"])
    assert conn.calibration_of(1)["chaser"]["angular_gain"] > \
        conn.calibration_of(2)["chaser"]["angular_gain"]

    # Re-calibrate runs again even though robot 1 is already calibrated.
    conn.post("/api/connect/calibrate", lambda: {"robot": 1})
    _wait(lambda: calls == [1, 2, 1])
    _wait(lambda: conn.robot_info(1)["calibration"] == "done")


def test_recalibrate_failure_keeps_old_values_and_says_why(tmp_path):
    store = robot_connect.RobotStore(path=str(tmp_path / "robots.json"))
    store.set_calibration(1, {"chaser": {"max_linear": 0.3}}, calibrated=True)

    def calibrator(robot_id, record):
        raise ValueError("camera did not see the robot move")

    conn = robot_connect.RobotConnector(
        bridge=_Bridge({1: "connected"}), store=store, calibrator=calibrator,
        camera_places_robot=lambda rid: False)
    conn.request_calibrate(1)
    _wait(lambda: conn.robot_info(1)["calibration"] == "failed")
    info = conn.robot_info(1)
    assert "did not see" in info["calibration_error"]
    assert store.get(1)["calibration"] == {"chaser": {"max_linear": 0.3}}


def test_recalibrate_needs_a_robot_to_drive(tmp_path):
    store = robot_connect.RobotStore(path=str(tmp_path / "robots.json"))
    conn = robot_connect.RobotConnector(
        bridge=_Bridge({}), store=store, calibrator=lambda r, rec: {},
        camera_places_robot=lambda rid: False)
    code, body = conn.post("/api/connect/calibrate", lambda: {"robot": 3})
    assert code == 400 and "connected" in body["error"]
    code, body = conn.post("/api/connect/calibrate", lambda: {})
    assert code == 400
    bare = robot_connect.RobotConnector(bridge=_Bridge({1: "connected"}),
                                        store=store)
    code, body = bare.post("/api/connect/calibrate", lambda: {"robot": 1})
    assert code == 400
