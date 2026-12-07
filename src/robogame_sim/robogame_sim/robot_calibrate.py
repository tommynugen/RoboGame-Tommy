"""Auto-calibrates each robot with a short test drive watched by the overhead
camera, kept free of ROS so it can be tested in 2D sim and unit tests.

A short test drive (about 5 s, ending near its starting spot; it needs
about 40 cm of clear floor round the robot) runs:
1. Settle (stand still to record a clean baseline).
2. Straight run forward, pause, straight run back (measures top speed,
   straight-line drift, and command delay).
3. Spin left, pause, spin right (measures turn rate and spin delay).
4. Curved turn forward-left, pause, reverse-right back (measures combined
   turning speed under load).

From those measurements (top speed, turn rate, drift, command delay), this
module derives the driving values that Autopilot and Chaser already take
(max_linear, max_angular, linear_gain, angular_gain, turn_in_place,
lead_time, approach_speed, ramp_speed, narrow_speed, stuck_time) plus a
small straight-line drift trim applied by Autopilot. Chaser's steering
algorithm itself is not modified or forked.
"""

import math
import statistics
import time

from robogame_sim.chase import clamp, normalize_angle

# Chaser.__init__ keyword arguments that calibration may set.
CHASER_KEYS = (
    "max_linear",
    "max_angular",
    "linear_gain",
    "angular_gain",
    "turn_in_place",
    "lead_time",
    "approach_speed",
    "ramp_speed",
    "narrow_speed",
    "stuck_time",
)

# Default test-drive command levels and step durations.
# Chosen to stay inside a small (~1.2 m x 1.2 m) arena and return near start.
TEST_LINEAR = 0.50   # m/s commanded on straight runs
TEST_ANGULAR = 3.00  # rad/s commanded on spins
TEST_CURVE_LINEAR = 0.25   # m/s commanded on curved turns
TEST_CURVE_ANGULAR = 1.50  # rad/s commanded on curved turns

TEST_DRIVE_STEPS = (
    # (phase_name, duration_s, linear_m_s, angular_rad_s)
    ("settle", 0.15, 0.0, 0.0),
    ("forward", 0.80, TEST_LINEAR, 0.0),
    ("pause1", 0.20, 0.0, 0.0),
    ("reverse", 0.80, -TEST_LINEAR, 0.0),
    ("pause2", 0.20, 0.0, 0.0),
    ("spin_left", 0.60, 0.0, TEST_ANGULAR),
    ("pause3", 0.20, 0.0, 0.0),
    ("spin_right", 0.60, 0.0, -TEST_ANGULAR),
    ("pause4", 0.20, 0.0, 0.0),
    ("turn_left", 0.50, TEST_CURVE_LINEAR, TEST_CURVE_ANGULAR),
    ("pause5", 0.15, 0.0, 0.0),
    ("turn_right", 0.50, -TEST_CURVE_LINEAR, -TEST_CURVE_ANGULAR),
)

SAMPLE_DT = 0.05  # 20 Hz polling during live test drive


def _phase_samples(samples, phase):
    return [s for s in samples if s.get("phase") == phase]


def _step_velocities(phase_rows):
    """Returns list of (t0, t1, signed_linear_m_s, angular_rad_s) for
    consecutive samples within a phase."""
    out = []
    for a, b in zip(phase_rows, phase_rows[1:]):
        dt = float(b["t"]) - float(a["t"])
        if dt <= 1e-6:
            continue
        dyaw = normalize_angle(float(b["yaw"]) - float(a["yaw"]))
        mid_yaw = float(a["yaw"]) + dyaw * 0.5
        dx = float(b["x"]) - float(a["x"])
        dy = float(b["y"]) - float(a["y"])
        v = (dx * math.cos(mid_yaw) + dy * math.sin(mid_yaw)) / dt
        w = dyaw / dt
        out.append((float(a["t"]), float(b["t"]), v, w))
    return out


def _steady_slice(velocities, t_start, delay=0.0):
    """Returns the steady-state portion of a phase's velocity intervals,
    skipping the initial command delay and acceleration ramp."""
    if not velocities:
        return []
    t_end = velocities[-1][1]
    duration = max(t_end - t_start, 1e-6)
    # Past the delay and the speeding up: at least the first half of the
    # run, at most the first 70 %.
    skip = clamp(delay + 0.35, 0.5 * duration, 0.7 * duration)
    cutoff = t_start + skip
    steady = [row for row in velocities if row[0] >= cutoff]
    if len(steady) < 2:
        half = len(velocities) // 2
        steady = velocities[half:]
    return steady


def _yaw_slope(rows, t_from):
    """Turn rate (rad/s) from a straight line fitted through the heading of
    rows at or after t_from; steadier than step-by-step changes when the
    camera's heading is noisy. None with fewer than 3 rows."""
    rows = [r for r in rows if float(r["t"]) >= t_from]
    if len(rows) < 3:
        return None
    ts, yaws = [], []
    for row in rows:
        yaw = float(row["yaw"])
        if yaws:
            yaw = yaws[-1] + normalize_angle(yaw - yaws[-1])
        ts.append(float(row["t"]))
        yaws.append(yaw)
    mt, my = statistics.fmean(ts), statistics.fmean(yaws)
    spread = sum((t - mt) ** 2 for t in ts)
    if spread <= 1e-9:
        return None
    return sum((t - mt) * (w - my) for t, w in zip(ts, yaws)) / spread


def _estimate_delay(velocities, t_start, steady_mag, min_thresh, use_angular):
    """Time from t_start until motion exceeds the onset threshold."""
    if not velocities or steady_mag <= 1e-4:
        return None
    thresh = max(min_thresh, 0.12 * steady_mag)
    idx_val = 3 if use_angular else 2
    for i, row in enumerate(velocities):
        mag = abs(row[idx_val])
        if mag >= thresh:
            # Guard against a single noisy camera frame by checking the next
            # interval when available.
            if i + 1 < len(velocities):
                next_mag = abs(velocities[i + 1][idx_val])
                if next_mag < thresh * 0.7:
                    continue
            return max(0.0, row[0] - t_start)
    return None


def analyze_test_drive(samples):
    """Measures top_speed (m/s), turn_rate (rad/s), curve_turn_rate (rad/s),
    drift (rad/s, + left / - right) and command_delay (s) from recorded
    test-drive samples.

    Each sample is a dict with keys: t, phase, cmd_linear, cmd_angular,
    x, y, yaw (seconds, metres, radians).
    """
    if not samples or len(samples) < 6:
        raise ValueError("not enough camera samples recorded during calibration")

    fwd_rows = _phase_samples(samples, "forward")
    rev_rows = _phase_samples(samples, "reverse")
    sl_rows = _phase_samples(samples, "spin_left")
    sr_rows = _phase_samples(samples, "spin_right")
    tl_rows = _phase_samples(samples, "turn_left")
    tr_rows = _phase_samples(samples, "turn_right")

    fwd_vel = _step_velocities(fwd_rows)
    rev_vel = _step_velocities(rev_rows)
    sl_vel = _step_velocities(sl_rows)
    sr_vel = _step_velocities(sr_rows)
    tl_vel = _step_velocities(tl_rows)
    tr_vel = _step_velocities(tr_rows)

    # First pass steady-state magnitudes (assuming small delay) to set
    # onset thresholds for delay estimation.
    def _peak_steady(vels, rows, use_angular):
        if not vels or not rows:
            return 0.0
        sl = _steady_slice(vels, float(rows[0]["t"]), delay=0.0)
        idx = 3 if use_angular else 2
        mags = [abs(r[idx]) for r in sl]
        return statistics.median(mags) if mags else 0.0

    fwd_rough = _peak_steady(fwd_vel, fwd_rows, use_angular=False)
    rev_rough = _peak_steady(rev_vel, rev_rows, use_angular=False)
    sl_rough = _peak_steady(sl_vel, sl_rows, use_angular=True)
    sr_rough = _peak_steady(sr_vel, sr_rows, use_angular=True)

    delays = []
    for vels, rows, rough, min_th, is_ang in (
        (fwd_vel, fwd_rows, fwd_rough, 0.025, False),
        (rev_vel, rev_rows, rev_rough, 0.025, False),
        (sl_vel, sl_rows, sl_rough, 0.15, True),
        (sr_vel, sr_rows, sr_rough, 0.15, True),
    ):
        if rows and rough > min_th:
            d = _estimate_delay(vels, float(rows[0]["t"]), rough, min_th, is_ang)
            if d is not None:
                delays.append(d)

    command_delay = statistics.median(delays) if delays else 0.0

    # Second pass steady-state measurements using the measured command delay.
    lin_speeds = []
    drift_samples = []
    for vels, rows, sign in ((fwd_vel, fwd_rows, 1.0), (rev_vel, rev_rows, -1.0)):
        if not vels or not rows:
            continue
        sl = _steady_slice(vels, float(rows[0]["t"]), delay=command_delay)
        for row in sl:
            lin_speeds.append(abs(row[2]))
        # Right/left wheel imbalance pulls +drift forward and -drift in reverse.
        slope = _yaw_slope(rows, sl[0][0]) if sl else None
        if slope is not None:
            drift_samples.append(sign * slope)

    spin_rates = []
    for vels, rows in ((sl_vel, sl_rows), (sr_vel, sr_rows)):
        if not vels or not rows:
            continue
        sl = _steady_slice(vels, float(rows[0]["t"]), delay=command_delay)
        for row in sl:
            spin_rates.append(abs(row[3]))

    curve_rates = []
    for vels, rows in ((tl_vel, tl_rows), (tr_vel, tr_rows)):
        if not vels or not rows:
            continue
        sl = _steady_slice(vels, float(rows[0]["t"]), delay=command_delay)
        for row in sl:
            curve_rates.append(abs(row[3]))

    top_speed = statistics.median(lin_speeds) if lin_speeds else 0.0
    turn_rate = statistics.median(spin_rates) if spin_rates else 0.0
    curve_turn_rate = (
        statistics.median(curve_rates) if curve_rates else turn_rate
    )
    drift = statistics.fmean(drift_samples) if drift_samples else 0.0

    if top_speed < 0.02 and turn_rate < 0.10:
        raise ValueError(
            "camera did not see the robot move during the test drive"
        )
    if top_speed < 0.02:
        raise ValueError(
            "camera did not see the robot drive straight during the test drive"
        )
    if turn_rate < 0.10:
        raise ValueError(
            "camera did not see the robot spin during the test drive"
        )

    return {
        "top_speed": round(float(top_speed), 4),
        "turn_rate": round(float(turn_rate), 4),
        "curve_turn_rate": round(float(curve_turn_rate), 4),
        "drift": round(float(drift), 4),
        "command_delay": round(float(clamp(command_delay, 0.0, 0.6)), 4),
    }


def derive_chaser_options(measured):
    """Derives Autopilot/Chaser driving values from test-drive measurements.

    Chaser uses proportional (P-only) steering:
        angular = clamp(angular_gain * heading_error, -max_angular, max_angular)
        speed   = clamp(linear_gain * remaining + keep_up, 0, limit)

    We size max_linear and max_angular with ~15% headroom below measured limits,
    and tune angular_gain and linear_gain inversely with command_delay so the
    closed-loop response stays crisp when delay is small and does not weave or
    overshoot when delay is larger.

    Returns {"chaser": {...}, "drift_trim": float}.
    """
    top_speed = float(measured["top_speed"])
    turn_rate = float(measured["turn_rate"])
    curve_rate = float(measured.get("curve_turn_rate", turn_rate))
    drift = float(measured.get("drift", 0.0))
    delay = clamp(float(measured.get("command_delay", 0.0)), 0.0, 0.6)

    # Operating limits: 85% of measured capability so turning and straight-line
    # trim always have headroom, bounded for the 4'x4' arena.
    max_linear = clamp(0.85 * top_speed, 0.12, 0.60)
    max_angular = clamp(0.85 * turn_rate, 0.60, 3.50)
    # A robot that cannot turn as asked while also driving (wheels already
    # near full speed) gets a lower turn limit, so steering stays in range.
    if 0.1 < curve_rate < 0.8 * TEST_CURVE_ANGULAR:
        max_angular = clamp(max_angular * curve_rate / TEST_CURVE_ANGULAR,
                            0.60, max_angular)

    # Proportional gains: for a P-controller with pure time delay tau, phase
    # margin ~60 deg sits near K_p * tau ~ 0.45..0.55. At tau=0.05 s this lands
    # right near Chaser's hand-tuned defaults (angular_gain ~ 3.0, linear_gain ~ 1.2),
    # and backs off smoothly as delay increases.
    angular_gain = 0.50 / (delay + 0.12)
    # Slightly firmer heading correction if the robot drifts, still delay-safe.
    angular_gain *= 1.0 + clamp(abs(drift) * 0.25, 0.0, 0.15)
    angular_gain = clamp(angular_gain, 1.20, 4.50)

    linear_gain = (0.35 / (delay + 0.22)) * clamp(max_linear / 0.30, 0.75, 1.35)
    linear_gain = clamp(linear_gain, 0.60, 2.20)

    # Secondary speeds scale proportionally with max_linear.
    approach_speed = clamp(0.85 * max_linear, 0.10, max_linear)
    narrow_speed = clamp(0.50 * max_linear, 0.08, 0.25)
    ramp_speed = clamp(0.50 * max_linear, 0.10, 0.25)

    # Turn-in-place threshold: turn on the spot sooner when delay is higher or
    # turning radius (max_linear / max_angular) is wide.
    turn_radius = max_linear / max(max_angular, 0.1)
    turn_in_place = clamp(
        1.10 - 0.80 * delay - 0.15 * max(0.0, turn_radius - 0.20),
        0.65,
        1.15,
    )

    # Lead time and stuck detection both account for command delay.
    lead_time = clamp(0.50 + delay, 0.40, 1.00)
    stuck_time = clamp(0.90 + 2.0 * delay, 0.90, 2.00)

    # Straight-line drift trim applied by Autopilot: turn added per m/s of
    # forward speed (rad/s per m/s), so drift seen at top speed is undone.
    if abs(drift) >= 0.05:
        limit = 0.40 * max_angular / max_linear
        drift_trim = clamp(-drift / max(top_speed, 0.05), -limit, limit)
    else:
        drift_trim = 0.0

    chaser = {
        "max_linear": round(max_linear, 3),
        "max_angular": round(max_angular, 3),
        "linear_gain": round(linear_gain, 3),
        "angular_gain": round(angular_gain, 3),
        "turn_in_place": round(turn_in_place, 3),
        "lead_time": round(lead_time, 3),
        "approach_speed": round(approach_speed, 3),
        "ramp_speed": round(ramp_speed, 3),
        "narrow_speed": round(narrow_speed, 3),
        "stuck_time": round(stuck_time, 3),
    }
    return {"chaser": chaser, "drift_trim": round(drift_trim, 4)}


def calibrate_from_samples(samples, now=None):
    """Full offline/recorded calibration: samples -> saved calibration dict."""
    measured = analyze_test_drive(samples)
    derived = derive_chaser_options(measured)
    return {
        "measured": measured,
        "chaser": derived["chaser"],
        "drift_trim": derived["drift_trim"],
        "calibrated_at": float(time.time() if now is None else now),
    }


def extract_autopilot_options(calibration):
    """Extracts (chaser_options_dict, drift_trim) from a saved calibration
    record (supports both the full structured format and flat legacy dicts)."""
    if not isinstance(calibration, dict):
        return {}, 0.0
    source = calibration.get("chaser")
    if not isinstance(source, dict):
        source = calibration
    opts = {}
    for key in CHASER_KEYS:
        if key in source and source[key] is not None:
            opts[key] = float(source[key])
    drift_trim = float(calibration.get("drift_trim", 0.0) or 0.0)
    return opts, drift_trim


# -- live test drive runner --------------------------------------------------


def run_live_test_drive(
    send_twist,
    read_pose,
    steps=TEST_DRIVE_STEPS,
    dt=SAMPLE_DT,
    stop_event=None,
    clock=time.monotonic,
    sleep=time.sleep,
):
    """Drives a robot through the test-drive sequence while sampling its pose
    from the overhead camera. Always sends (0, 0) in finally."""
    samples = []
    t_origin = clock()

    try:
        for phase, duration, lin, ang in steps:
            if stop_event is not None and stop_event.is_set():
                raise ValueError("calibration cancelled")
            phase_start = clock()
            send_twist(lin, ang)
            while True:
                if stop_event is not None and stop_event.is_set():
                    raise ValueError("calibration cancelled")
                now = clock()
                pose = read_pose()
                if pose is not None:
                    samples.append({
                        "t": now - t_origin,
                        "phase": phase,
                        "cmd_linear": float(lin),
                        "cmd_angular": float(ang),
                        "x": float(pose[0]),
                        "y": float(pose[1]),
                        "yaw": float(pose[2]),
                    })
                elapsed = now - phase_start
                if elapsed >= duration:
                    break
                sleep(min(dt, duration - elapsed))
                # Re-send command periodically so watchdog-style bridges stay live.
                send_twist(lin, ang)
    finally:
        try:
            send_twist(0.0, 0.0)
        except Exception:
            pass

    return calibrate_from_samples(samples)


def read_camera_pose(robot_id, record=None, console=None, vision=None, tags=None):
    """Reads (x_m, y_m, yaw_rad) for robot_id from console odometry or Vision
    (tagless tracking or AprilTag), returning None if not currently seen."""
    rid = int(robot_id)

    # 1. Prefer fresh console odometry (/model/robot_N/odometry), which already
    #    covers both Gazebo and perception.TagRobots in metres & radians.
    if console is not None:
        try:
            snap = console.state() or {}
            for r in snap.get("robots", []):
                if r.get("id") == rid and r.get("fresh") and r.get("pose"):
                    pose = r["pose"]
                    return float(pose[0]), float(pose[1]), float(pose[2])
        except Exception:
            pass

    if vision is None:
        return None
    try:
        vstate = vision.state() or {}
    except Exception:
        return None

    record = record or {}
    cam_link = record.get("camera_link") or {}
    name = record.get("name") or f"Robot {rid}"

    # 2. Tagless tracked robots from Vision (x_cm, y_cm, heading_deg).
    candidates = vstate.get("robots") or []
    link_key = cam_link.get("key") if cam_link.get("kind") == "camera" else None
    for row in candidates:
        if not row.get("seen"):
            continue
        rname = row.get("name")
        if rname in (name, f"Robot {rid}", link_key):
            heading = row.get("heading_deg")
            if heading is None:
                continue
            return (
                float(row["x_cm"]) / 100.0,
                float(row["y_cm"]) / 100.0,
                math.radians(float(heading)),
            )

    # 3. AprilTag pose from Vision (x_cm, y_cm, yaw deg).
    tag_id = cam_link.get("tag") if cam_link.get("kind") == "tag" else None
    if tag_id is None and tags is not None:
        try:
            tag_id = tags.tag_of(rid)
        except Exception:
            tag_id = None
    if tag_id is not None:
        for tag in vstate.get("tags") or []:
            if tag.get("id") == tag_id and "x_cm" in tag and "y_cm" in tag:
                return (
                    float(tag["x_cm"]) / 100.0,
                    float(tag["y_cm"]) / 100.0,
                    math.radians(float(tag.get("yaw", 0.0))),
                )

    return None


def make_live_calibrator(connector, console=None, vision=None, tags=None,
                         steps=TEST_DRIVE_STEPS, dt=SAMPLE_DT):
    """Builds the calibrator callback for RobotConnector.register_calibrator."""
    def calibrate(robot_id, record):
        rid = int(robot_id)
        was_auto = False
        # Pause autopilot if active so it does not fight the test drive.
        if console is not None:
            try:
                snap = console.state() or {}
                for r in snap.get("robots", []):
                    if r.get("id") == rid and r.get("autonomous"):
                        was_auto = True
                        console.call(console.change_robot, rid,
                                     {"autonomous": False})
                        break
            except Exception:
                pass

        try:
            return run_live_test_drive(
                send_twist=lambda lin, ang: connector.drive(rid, lin, ang),
                read_pose=lambda: read_camera_pose(
                    rid, record=record, console=console,
                    vision=vision, tags=tags,
                ),
                steps=steps,
                dt=dt,
                stop_event=getattr(connector, "_stop_event", None),
            )
        finally:
            if was_auto and console is not None:
                try:
                    console.call(console.change_robot, rid,
                                 {"autonomous": True})
                except Exception:
                    pass

    return calibrate


# -- 2D sim (match_sim.py) test-drive helper ---------------------------------


def run_sim_test_drive(
    body=None,
    drift=0.0,
    command_delay=0.0,
    noise_xy=0.0,
    noise_yaw=0.0,
    seed=0,
    steps=TEST_DRIVE_STEPS,
    layout=None,
):
    """Runs the calibration test drive in the 2D simulator (match_sim.py) with
    optional drift (rad/s at top speed), command_delay (s), and camera pose
    noise, returning (calibration_dict, samples). With no layout given it
    drives in an empty arena the size of the default one, from the middle.
    """
    import random
    from collections import deque
    from robogame_sim import arena_layout, match_sim

    rng = random.Random(seed)
    if layout is None:
        layout = {"size": arena_layout.load("default")["size"], "modules": []}
    arena = match_sim.Arena(layout)
    cx, cy = arena.free_spot_near(arena.side / 2, arena.side / 2, body)
    robot = match_sim.Robot(0, cx, cy, 0.0, team="red", body=body)
    robots = [robot]

    dt = match_sim.DT
    delay_steps = max(0, int(round(command_delay / dt)))
    cmd_queue = deque([(0.0, 0.0)] * delay_steps)

    max_v = body.max_speed if body is not None else match_sim.MAX_SPEED
    samples = []
    t = 0.0

    for phase, duration, cmd_lin, cmd_ang in steps:
        n_steps = max(1, int(round(duration / dt)))
        for _ in range(n_steps):
            # Record pose at start of step (before stepping).
            obs_x = robot.x + (rng.gauss(0.0, noise_xy) if noise_xy else 0.0)
            obs_y = robot.y + (rng.gauss(0.0, noise_xy) if noise_xy else 0.0)
            obs_yaw = normalize_angle(
                robot.heading + (rng.gauss(0.0, noise_yaw) if noise_yaw else 0.0)
            )
            samples.append({
                "t": round(t, 4),
                "phase": phase,
                "cmd_linear": float(cmd_lin),
                "cmd_angular": float(cmd_ang),
                "x": obs_x,
                "y": obs_y,
                "yaw": obs_yaw,
            })

            cmd_queue.append((cmd_lin, cmd_ang))
            eff_lin, eff_ang = cmd_queue.popleft()

            # Apply proportional straight-line drift when moving linearly.
            if drift and abs(eff_lin) > 1e-4:
                eff_ang = eff_ang + drift * (eff_lin / max(max_v, 1e-3))

            if robot.body is not None:
                match_sim.move_body(arena, robot, robots, eff_lin, eff_ang, 0.0)
            else:
                match_sim.move(arena, robot, robots, eff_lin, eff_ang)
            t += dt

    return calibrate_from_samples(samples), samples
