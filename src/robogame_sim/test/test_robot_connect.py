"""Tests for the one-button 'Connect robots' flow: prerequisite checks,
auto-fixes, auto-reconnect, persistent robot identity, sequential wiggle
camera linking, auto-calibration hook, and live HTTP API."""

import json
import stat
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from robogame_sim import (
    app_log,
    ble_bridge,
    gamemaster,
    perception,
    robot_connect,
)

PREFIX = "[microcontroller_node-1] [INFO] [1762236000.1] [microcontroller_node]: "


def wait_for(check, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    raise AssertionError("timed out waiting for condition")


class FakeProbes:
    """Configurable system probe stub for prerequisite and auto-fix tests."""

    def __init__(self, **overrides):
        self.bins = {"ros2": "/opt/ros/lyrical/bin/ros2",
                     "bluetoothctl": "/usr/bin/bluetoothctl",
                     "rfkill": "/usr/bin/rfkill",
                     "colcon": "/usr/bin/colcon"}
        self.modules = {"rclpy", "bleak"}
        self.container = False
        self.paths = {ble_bridge.SYSTEM_BUS_SOCKET}
        self.files = {"/repo/src/arena_perception/package.xml",
                      "/repo/scripts/sync_arena_perception.sh",
                      "/repo/install/setup.bash"}
        self.dirs = {"/repo/install/arena_perception",
                     "/upstream/src/arena_perception"}
        self.env = {}
        self.mtimes = {
            "/upstream/src/arena_perception": 100.0,
            "/repo/src/arena_perception": 100.0,
            "/repo/install/arena_perception": 110.0,
        }
        self.hcis = ["hci0"]
        self.calls = []
        self.run_handler = self._default_run
        for k, v in overrides.items():
            setattr(self, k, v)

    def _default_run(self, cmd, cwd=None, env=None, timeout=20.0):
        if cmd[:2] == ["bluetoothctl", "show"]:
            return 0, "Controller AA:BB:CC:DD:EE:FF\n\tPowered: yes\n", ""
        if cmd[1:4] == ["pkg", "prefix", "arena_perception"]:
            return 0, "/repo/install/arena_perception\n", ""
        return 0, "ok\n", ""

    def which(self, name):
        return self.bins.get(name)

    def in_container(self):
        return self.container

    def path_exists(self, path):
        return path in self.paths or path in self.files or path in self.dirs

    def is_file(self, path):
        return path in self.files

    def is_dir(self, path):
        return path in self.dirs

    def environ(self):
        return dict(self.env)

    def can_import(self, module):
        return module in self.modules

    def run(self, command, cwd=None, env=None, timeout=20.0):
        self.calls.append((list(command), cwd, env))
        return self.run_handler(command, cwd=cwd, env=env, timeout=timeout)

    def newest_mtime(self, folder):
        return self.mtimes.get(folder)

    def hci_adapters(self):
        return list(self.hcis)


# -- prerequisite failure messages -------------------------------------------


def test_prereq_all_ok():
    probes = FakeProbes()
    ok, checks, env, rebuilt, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert ok is True
    assert err == "" and nxt == ""
    assert rebuilt is False
    assert all(c["status"] == "ok" for c in checks)


def test_prereq_missing_ros2_with_setup_bash():
    probes = FakeProbes(
        bins={"bluetoothctl": "/usr/bin/bluetoothctl"},
        files={"/opt/ros/lyrical/setup.bash"},
    )
    ok, checks, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert not ok
    assert "not on PATH" in err
    assert "source /opt/ros/lyrical/setup.bash" in nxt


def test_prereq_missing_ros2_without_install():
    probes = FakeProbes(bins={"bluetoothctl": "/usr/bin/bluetoothctl"}, files=set())
    ok, _, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert not ok
    assert "not on PATH" in err
    assert "install.sh" in nxt or "distrobox" in nxt


def test_prereq_missing_rclpy():
    probes = FakeProbes(modules={"bleak"})
    ok, _, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert not ok
    assert "rclpy" in err
    assert "source" in nxt


def test_prereq_missing_bleak():
    probes = FakeProbes(modules={"rclpy"})
    ok, _, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert not ok
    assert "bleak" in err
    assert "python3-bleak" in nxt


@pytest.mark.parametrize("container, expected_err, expected_next", [
    (False, "System D-Bus socket", "systemctl start dbus"),
    (True, "inside the container", "distrobox"),
])
def test_prereq_missing_dbus(container, expected_err, expected_next):
    probes = FakeProbes(container=container, paths=set())
    ok, _, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert not ok
    assert expected_err in err
    assert expected_next in nxt


def test_prereq_autofix_distrobox_host_dbus():
    probes = FakeProbes(
        container=True,
        paths={ble_bridge.HOST_BUS_SOCKET},
    )
    ok, checks, env, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert ok is True
    assert env["DBUS_SYSTEM_BUS_ADDRESS"] == f"unix:path={ble_bridge.HOST_BUS_SOCKET}"
    dbus_step = next(c for c in checks if c["id"] == "dbus")
    assert dbus_step["status"] == "fixed"


@pytest.mark.parametrize("container, expected_next", [
    (False, "sudo systemctl start bluetooth"),
    (True, "on the host: sudo systemctl start bluetooth"),
])
def test_prereq_bluez_not_running(container, expected_next):
    def fake_run(cmd, **kw):
        if cmd[:2] == ["bluetoothctl", "show"]:
            return 1, "", "org.bluez ServiceUnknown: not provided by any .service"
        return 0, "", ""

    probes = FakeProbes(container=container, run_handler=fake_run)
    ok, _, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert not ok
    assert "BlueZ" in err
    assert expected_next in nxt


def test_prereq_bluetooth_permission_denied():
    def fake_run(cmd, **kw):
        if cmd[:2] == ["bluetoothctl", "show"]:
            return 1, "", "org.freedesktop.DBus.Error.AccessDenied: Permission denied"
        return 0, "", ""

    probes = FakeProbes(run_handler=fake_run)
    ok, _, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert not ok
    assert "permission denied" in err.lower()
    assert "usermod -aG bluetooth" in nxt


@pytest.mark.parametrize("container, expected_err", [
    (False, "No Bluetooth adapter found"),
    (True, "No Bluetooth adapter visible inside the container"),
])
def test_prereq_no_adapter(container, expected_err):
    def fake_run(cmd, **kw):
        if cmd[:2] == ["bluetoothctl", "show"]:
            return 1, "No default controller available\n", ""
        if cmd[:2] == ["rfkill", "list"]:
            return 0, "", ""
        return 0, "", ""

    probes = FakeProbes(container=container, run_handler=fake_run)
    ok, _, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert not ok
    assert expected_err in err
    assert nxt


def test_prereq_adapter_hard_blocked():
    def fake_run(cmd, **kw):
        if cmd[:2] == ["bluetoothctl", "show"]:
            return 0, "Controller AA:BB\n\tPowered: no\n", ""
        if cmd[:2] == ["rfkill", "list"]:
            return 0, "0: hci0: Bluetooth\n\tSoft blocked: no\n\tHard blocked: yes\n", ""
        return 0, "", ""

    probes = FakeProbes(run_handler=fake_run)
    ok, _, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert not ok
    assert "hardware switch" in err
    assert "physical Bluetooth" in nxt


def test_prereq_autofix_soft_blocked_and_powered_off_adapter():
    state = {"powered": False, "unblocked": False}

    def fake_run(cmd, **kw):
        if cmd[:2] == ["bluetoothctl", "show"]:
            p = "yes" if state["powered"] else "no"
            return 0, f"Controller AA:BB\n\tPowered: {p}\n", ""
        if cmd[:2] == ["rfkill", "list"]:
            return 0, "0: hci0: Bluetooth\n\tSoft blocked: yes\n\tHard blocked: no\n", ""
        if cmd[:2] == ["rfkill", "unblock"]:
            state["unblocked"] = True
            return 0, "", ""
        if cmd[:3] == ["bluetoothctl", "power", "on"]:
            state["powered"] = True
            return 0, "Changing power on succeeded\n", ""
        return 0, "", ""

    probes = FakeProbes(run_handler=fake_run)
    ok, checks, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert ok is True
    assert state["unblocked"] and state["powered"]
    adapter = next(c for c in checks if c["id"] == "adapter")
    assert adapter["status"] == "fixed"


def test_prereq_autofix_stale_arena_perception_sync_and_rebuild():
    probes = FakeProbes(
        mtimes={
            "/upstream/src/arena_perception": 200.0,  # newer than local!
            "/repo/src/arena_perception": 100.0,
            "/repo/install/arena_perception": 110.0,
        }
    )
    ok, checks, _, rebuilt, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert ok is True
    assert rebuilt is True
    ap = next(c for c in checks if c["id"] == "arena_perception")
    assert ap["status"] == "fixed"
    assert "Synced and rebuilt" in ap["detail"]
    cmds = [c[0] for c in probes.calls]
    assert any("sync_arena_perception.sh" in " ".join(c) for c in cmds)
    assert any(c[:4] == ["colcon", "build", "--symlink-install", "--packages-select"]
               for c in cmds)


def test_prereq_missing_arena_perception_without_upstream():
    probes = FakeProbes(
        files={"/repo/scripts/sync_arena_perception.sh"},
        dirs=set(),
    )
    ok, _, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/no-such-upstream"
    )
    assert not ok
    assert "arena_perception is missing" in err
    assert "sync_arena_perception.sh" in nxt


def test_prereq_missing_colcon_when_rebuild_needed():
    probes = FakeProbes(
        bins={"ros2": "/opt/ros/lyrical/bin/ros2",
              "bluetoothctl": "/usr/bin/bluetoothctl"},
        dirs={"/upstream/src/arena_perception"},  # install/arena_perception missing
    )
    ok, _, _, _, err, nxt = robot_connect.check_and_fix_prerequisites(
        probes=probes, root="/repo", source_repo="/upstream"
    )
    assert not ok
    assert "colcon is not on PATH" in err
    assert "colcon build" in nxt


# -- persistent robot identity -----------------------------------------------


def test_robot_store_persists_across_sessions(tmp_path):
    path = str(tmp_path / "robots.json")
    s1 = robot_connect.RobotStore(path=path)
    s1.remember(3, address="aa:bb:cc:dd:ee:03")
    s1.rename(3, "Red Bot")
    s1.set_camera_link(3, {"kind": "tag", "tag": 7})
    s1.set_calibration(3, {"max_linear": 0.42}, calibrated=True)

    # New session reads the same file
    s2 = robot_connect.RobotStore(path=path)
    rec = s2.get(3)
    assert rec["id"] == 3
    assert rec["name"] == "Red Bot"
    assert rec["address"] == "AA:BB:CC:DD:EE:03"
    assert rec["camera_link"] == {"kind": "tag", "tag": 7}
    assert rec["calibrated"] is True
    assert rec["calibration"] == {"max_linear": 0.42}

    # Re-remembering on reconnect preserves name, camera_link, calibration
    s2.remember(3, address="aa:bb:cc:dd:ee:03")
    rec2 = s2.get(3)
    assert rec2["name"] == "Red Bot"
    assert rec2["camera_link"] == {"kind": "tag", "tag": 7}
    assert rec2["calibrated"] is True


# -- auto-reconnect, wiggle, and auto-calibration hook -----------------------


def _write_fake_ros2(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_auto_reconnect_on_unexpected_bridge_exit(tmp_path):
    counter = tmp_path / "runs.txt"
    fake = _write_fake_ros2(
        tmp_path / "ros2",
        f"""
echo x >> {counter}
COUNT=$(wc -l < {counter})
echo "{PREFIX}Microcontroller bridge started, sending speed drive commands"
echo "{PREFIX}Discovered robot 3 at AA:BB:CC:DD:EE:03"
echo "{PREFIX}Connected to robot 3"
if [ "$COUNT" -eq 1 ]; then
    sleep 0.1
    exit 1
fi
exec sleep 30
""",
    )
    probes = FakeProbes(bins={
        fake: fake,
        "bluetoothctl": "/usr/bin/bluetoothctl",
        "rfkill": "/usr/bin/rfkill",
        "colcon": "/usr/bin/colcon",
    })
    bridge = ble_bridge.BridgeRunner(launcher=fake, book=app_log.LogBook())
    store = robot_connect.RobotStore(path=str(tmp_path / "robots.json"))
    store.rename(3, "Spinner")

    conn = robot_connect.RobotConnector(
        bridge=bridge, store=store, probes=probes,
        root="/repo", source_repo="/upstream",
        reconnect_delay=0.05, wiggle_step=0.02,
    )
    try:
        conn.connect(skip_wiggle=True)
        wait_for(lambda: conn.status()["reconnect_count"] >= 1
                 and conn.status()["robots"].get("3", {}).get("link") == "connected",
                 seconds=5.0)
        st = conn.status()
        assert st["robots"]["3"]["name"] == "Spinner"
        assert st["robots"]["3"]["address"] == "AA:BB:CC:DD:EE:03"
        assert st["auto_reconnect"] is True
    finally:
        conn.stop()


def test_wiggle_links_camera_and_skips_rewiggle_when_camera_places_robot(tmp_path):
    fake = _write_fake_ros2(
        tmp_path / "ros2",
        f"""
echo "{PREFIX}Microcontroller bridge started, sending speed drive commands"
echo "{PREFIX}Discovered robot 2 at AA:BB:CC:DD:EE:02"
echo "{PREFIX}Connected to robot 2"
sleep 0.4
echo "{PREFIX}Robot 2 disconnected"
sleep 0.1
echo "{PREFIX}Connected to robot 2"
exec sleep 30
""",
    )
    probes = FakeProbes(bins={
        fake: fake,
        "bluetoothctl": "/usr/bin/bluetoothctl",
        "rfkill": "/usr/bin/rfkill",
        "colcon": "/usr/bin/colcon",
    })
    tags = perception.TagRobots(path=str(tmp_path / "tags.json"))
    store = robot_connect.RobotStore(path=str(tmp_path / "robots.json"))

    twists = []
    # Simulated camera: tag 7 rotates when robot 2 receives non-zero angular twist;
    # tag 8 stays still.
    cam_state = {"tag7_yaw": 0.0, "places_2": False}

    def send_twist(rid, lin, ang):
        twists.append((rid, lin, ang))
        if rid == 2 and ang != 0.0:
            cam_state["tag7_yaw"] += 25.0

    def observe():
        return [
            {"key": "tag:7", "kind": "tag", "tag": 7,
             "x_cm": 30.0, "y_cm": 40.0, "yaw": cam_state["tag7_yaw"]},
            {"key": "tag:8", "kind": "tag", "tag": 8,
             "x_cm": 80.0, "y_cm": 40.0, "yaw": 0.0},
        ]

    calibrated_calls = []

    def fake_calibrator(rid, record):
        calibrated_calls.append(rid)
        return {"max_linear": 0.35, "max_angular": 1.6}

    bridge = ble_bridge.BridgeRunner(launcher=fake, book=app_log.LogBook())
    conn = robot_connect.RobotConnector(
        bridge=bridge, tags=tags, store=store, probes=probes,
        root="/repo", source_repo="/upstream",
        send_twist=send_twist,
        camera_observer=observe,
        camera_places_robot=lambda rid: cam_state["places_2"] if rid == 2 else False,
        calibrator=fake_calibrator,
        wiggle_step=0.03,
    )
    try:
        conn.connect()
        # First connect: wiggles, links tag 7 to robot 2, and auto-calibrates once.
        wait_for(lambda: conn.status()["robots"].get("2", {}).get("wiggle") == "linked")
        assert tags.tag_of(2) == 7
        assert store.get(2)["camera_link"] == {"kind": "tag", "tag": 7}
        assert store.get(2)["calibrated"] is True
        assert calibrated_calls == [2]
        # Guaranteed stop twist sent at end of wiggle
        assert twists[-1] == (2, 0.0, 0.0)
        wiggle_count_after_first = len(twists)

        # Now tell camera it can still place robot 2 when it reconnects.
        cam_state["places_2"] = True
        wait_for(lambda: conn.status()["robots"].get("2", {}).get("wiggle") == "kept",
                 seconds=4.0)
        # No extra wiggle twists sent, and calibrator was NOT re-run!
        assert len(twists) == wiggle_count_after_first
        assert calibrated_calls == [2]
    finally:
        conn.stop()


def test_reconnect_rewiggles_when_camera_cannot_place_robot(tmp_path):
    fake = _write_fake_ros2(
        tmp_path / "ros2",
        f"""
echo "{PREFIX}Microcontroller bridge started, sending speed drive commands"
echo "{PREFIX}Discovered robot 4 at AA:BB:CC:DD:EE:04"
echo "{PREFIX}Connected to robot 4"
sleep 0.25
echo "{PREFIX}Robot 4 disconnected"
sleep 0.1
echo "{PREFIX}Connected to robot 4"
exec sleep 30
""",
    )
    probes = FakeProbes(bins={
        fake: fake,
        "bluetoothctl": "/usr/bin/bluetoothctl",
        "rfkill": "/usr/bin/rfkill",
        "colcon": "/usr/bin/colcon",
    })
    twists = []
    bridge = ble_bridge.BridgeRunner(launcher=fake, book=app_log.LogBook())
    store = robot_connect.RobotStore(path=str(tmp_path / "robots.json"))
    conn = robot_connect.RobotConnector(
        bridge=bridge, store=store, probes=probes,
        root="/repo", source_repo="/upstream",
        send_twist=lambda rid, lin, ang: twists.append((rid, lin, ang)),
        camera_observer=lambda: None,
        camera_places_robot=lambda rid: False,  # camera cannot place robot 4
        wiggle_step=0.02,
    )
    try:
        conn.connect()
        # Should wiggle twice (3 twist calls per wiggle = 6 total)
        wait_for(lambda: len(twists) >= 6, seconds=4.0)
        assert twists[-1] == (4, 0.0, 0.0)
    finally:
        conn.stop()


def test_http_connect_flow_end_to_end(tmp_path):
    fake = _write_fake_ros2(
        tmp_path / "ros2",
        f"""
echo "{PREFIX}Microcontroller bridge started, sending speed drive commands"
echo "{PREFIX}Discovered robot 5 at AA:BB:CC:DD:EE:05"
echo "{PREFIX}Connected to robot 5"
exec sleep 30
""",
    )
    probes = FakeProbes(bins={
        fake: fake,
        "bluetoothctl": "/usr/bin/bluetoothctl",
        "rfkill": "/usr/bin/rfkill",
        "colcon": "/usr/bin/colcon",
    })
    book = app_log.LogBook()
    bridge = ble_bridge.BridgeRunner(launcher=fake, book=book)
    store = robot_connect.RobotStore(path=str(tmp_path / "robots.json"))
    conn = robot_connect.RobotConnector(
        bridge=bridge, store=store, probes=probes,
        root="/repo", source_repo="/upstream",
        wiggle_step=0.02,
    )
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        gamemaster.handler(book=book, bridge=bridge, connector=conn),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"

    def req(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(
            base + path, data=data,
            headers={"Content-Type": "application/json"} if data else {},
            method="POST" if data is not None else "GET",
        )
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, json.load(resp)

    try:
        code, st = req("/api/connect", {})
        assert code == 200
        wait_for(lambda: req("/api/connect")[1]["robots"].get("5", {}).get("link") == "connected")

        code, res = req("/api/connect/rename", {"robot": 5, "name": "Blue Bot"})
        assert code == 200 and res["robot"]["name"] == "Blue Bot"

        code, st = req("/api/connect")
        assert st["robots"]["5"]["name"] == "Blue Bot"
        assert st["robots"]["5"]["address"] == "AA:BB:CC:DD:EE:05"

        code, st = req("/api/connect/stop", {})
        assert code == 200 and st["running"] is False
    finally:
        conn.stop()
        server.shutdown()


def test_permanent_bridge_error_stops_auto_reconnect(tmp_path):
    fake = _write_fake_ros2(
        tmp_path / "ros2",
        "echo \"ModuleNotFoundError: No module named 'bleak'\" >&2\nexit 1\n",
    )
    probes = FakeProbes(bins={
        fake: fake,
        "bluetoothctl": "/usr/bin/bluetoothctl",
        "rfkill": "/usr/bin/rfkill",
        "colcon": "/usr/bin/colcon",
    })
    bridge = ble_bridge.BridgeRunner(launcher=fake, book=app_log.LogBook())
    store = robot_connect.RobotStore(path=str(tmp_path / "robots.json"))
    conn = robot_connect.RobotConnector(
        bridge=bridge, store=store, probes=probes,
        root="/repo", source_repo="/upstream",
        reconnect_delay=0.05,
    )
    try:
        conn.connect(skip_wiggle=True)
        wait_for(lambda: conn.status()["phase"] == "blocked", seconds=4.0)
        st = conn.status()
        assert st["auto_reconnect"] is False
        assert "bleak" in st["error"].lower()
        assert "bleak" in st["next_step"].lower()
    finally:
        conn.stop()


def test_tagless_camera_hook_registers_robot_on_wiggle(tmp_path):
    fake = _write_fake_ros2(
        tmp_path / "ros2",
        f"""
echo "{PREFIX}Microcontroller bridge started, sending speed drive commands"
echo "{PREFIX}Discovered robot 6 at AA:BB:CC:DD:EE:06"
echo "{PREFIX}Connected to robot 6"
exec sleep 30
""",
    )
    probes = FakeProbes(bins={
        fake: fake,
        "bluetoothctl": "/usr/bin/bluetoothctl",
        "rfkill": "/usr/bin/rfkill",
        "colcon": "/usr/bin/colcon",
    })
    pos = {"x": 20.0}
    linked = []

    def send_twist(rid, lin, ang):
        if rid == 6 and ang != 0.0:
            pos["x"] += 5.0

    bridge = ble_bridge.BridgeRunner(launcher=fake, book=app_log.LogBook())
    store = robot_connect.RobotStore(path=str(tmp_path / "robots.json"))
    conn = robot_connect.RobotConnector(
        bridge=bridge, store=store, probes=probes,
        root="/repo", source_repo="/upstream",
        send_twist=send_twist, wiggle_step=0.02,
    )
    conn.register_camera_hooks(
        observer=lambda: [{"key": "blob:1", "kind": "camera",
                           "x_cm": pos["x"], "y_cm": 50.0, "yaw": 0.0}],
        on_link=lambda rid, link: linked.append((rid, link)),
    )
    try:
        conn.connect()
        wait_for(lambda: len(linked) == 1, seconds=4.0)
        assert linked[0][0] == 6
        assert linked[0][1]["kind"] == "camera"
        assert linked[0][1]["key"] == "blob:1"
        assert store.get(6)["camera_link"]["key"] == "blob:1"
    finally:
        conn.stop()

