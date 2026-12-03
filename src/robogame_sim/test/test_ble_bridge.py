"""The console's BLE bridge: its log lines read, and Start and Stop with a
stand-in for ros2 that prints what the bridge does."""

import stat
import time

import pytest

from robogame_sim import app_log, ble_bridge

# Lines as `ros2 launch arena_perception bridge.launch.py` prints them,
# from ble_fleet.py, ble_link.py and microcontroller_node.py. If the
# bridge's wording changes, change these and ble_bridge.LINES together.
PREFIX = "[microcontroller_node-1] [INFO] [1762236000.1] " \
    "[microcontroller_node]: "
LINES = [
    ("Microcontroller bridge started, sending speed drive commands",
     ("started", None, "")),
    ("BLE scan failed: No Bluetooth adapters found.",
     ("scan_failed", None, "No Bluetooth adapters found.")),
    ("Discovered robot 3 at AA:BB:CC:DD:EE:03", ("found", 3, "")),
    ("Connecting to robot 3 at AA:BB:CC:DD:EE:03", None),
    ("Connected to robot 3", ("connected", 3, "")),
    ("Robot 3 disconnected", ("lost", 3, "")),
    ("Robot 3 is advertising again", ("found", 3, "")),
    ("Robot 12 connection failed, waiting for it to advertise again: "
     "TimeoutError", ("lost", 12, "")),
    ("Relaying /robot_3/cmd_vel and /robot_3/arm_command", None),
    ("Robot 3 arm command: +", None),
]


@pytest.mark.parametrize("line, expected", LINES)
def test_parses_the_bridges_lines(line, expected):
    assert ble_bridge.parse(PREFIX + line) == expected


FAKE = """#!/bin/sh
echo "args $@"
echo "%sMicrocontroller bridge started, sending speed drive commands"
sleep 0.3
echo "%sDiscovered robot 3 at AA:BB:CC:DD:EE:03"
echo "%sConnected to robot 3"
sleep 0.3
echo "[WARN] %sRobot 3 disconnected"
exec sleep 30
""" % ((PREFIX,) * 4)


@pytest.fixture
def bridge(tmp_path):
    fake = tmp_path / "ros2"
    fake.write_text(FAKE)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    runner = ble_bridge.BridgeRunner(launcher=str(fake),
                                     book=app_log.LogBook())
    yield runner
    runner.stop()


def wait_for(check, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    raise AssertionError("timed out")


def test_start_follow_and_stop(bridge):
    assert bridge.status()["state"] == "stopped"
    code, status = bridge.post("/api/bridge",
                               lambda: {"expected_robots": 2})
    assert code == 200 and status["running"]
    assert "bridge.launch.py expected_robots:=2" in status["command"]

    wait_for(lambda: bridge.status()["state"] == "found")
    assert bridge.robots() == {3: "connected"}
    wait_for(lambda: bridge.status()["state"] == "lost")
    assert bridge.status()["robots"] == {"3": "lost"}

    # Every line is on the Console tab, under Bridge.
    lines = bridge.book.since()["lines"]
    assert all(line["source"] == "bridge" for line in lines)
    assert any("Discovered robot 3" in line["text"] for line in lines)
    assert any(line["level"] == "warn" for line in lines)

    assert bridge.post("/api/bridge", lambda: {})[0] == 400  # one at a time
    code, status = bridge.post("/api/bridge/stop", lambda: {})
    assert code == 200 and status["state"] == "stopped"
    assert bridge.robots() == {}  # none while it is stopped


def test_bad_asks(bridge, tmp_path):
    assert bridge.post("/api/bridge",
                       lambda: {"expected_robots": -1})[0] == 400
    assert bridge.post("/api/bridge",
                       lambda: {"expected_robots": "x"})[0] == 400
    missing = ble_bridge.BridgeRunner(launcher=str(tmp_path / "missing"))
    code, body = missing.post("/api/bridge", lambda: {})
    assert code == 400 and "PATH" in body["error"]
    assert bridge.get("/api/other") is None


@pytest.mark.parametrize("lines, container, expected_sub", [
    (["Package 'arena_perception' not found: \"package 'arena_perception' not found\""],
     False, "arena_perception package not found"),
    (["Traceback (most recent call last):", "ModuleNotFoundError: No module named 'bleak'"],
     False, "bleak not installed"),
    (["ModuleNotFoundError: No module named 'rclpy'"],
     False, "ROS Python environment not sourced"),
    (["ModuleNotFoundError: No module named 'dbus_fast'"],
     False, "Python module 'dbus_fast' not installed"),
    (["dbus.exceptions.DBusException: org.freedesktop.DBus.Error.FileNotFound: "
      "Failed to connect to socket /run/dbus/system_bus_socket: No such file or directory"],
     True, "system D-Bus socket for Bluetooth inside the container"),
    (["dbus.exceptions.DBusException: org.freedesktop.DBus.Error.ServiceUnknown: "
      "The name org.bluez was not provided by any .service files"],
     False, "BlueZ"),
    (["BLE scan failed: No Bluetooth adapters found."],
     True, "No Bluetooth adapter visible inside the container"),
    (["BLE scan failed: No Bluetooth adapters found."],
     False, "No Bluetooth adapter found"),
    (["dbus.exceptions.DBusException: org.freedesktop.DBus.Error.AccessDenied: denied"],
     False, "permission denied"),
    (["[microcontroller_node-1] [ERROR] [1.0] [microcontroller_node]: unexpected boom"],
     False, "unexpected boom"),
    ([], False, "without printing an error"),
])
def test_explain_failure(lines, container, expected_sub):
    reason = ble_bridge.explain_failure(lines, container=container)
    assert expected_sub in reason


def test_exit_nonzero_sets_readable_error_and_logs_it(tmp_path, capsys):
    fake = tmp_path / "ros2"
    fake.write_text(
        "#!/bin/sh\n"
        "echo \"Package 'arena_perception' not found\" >&2\n"
        "exit 1\n"
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    runner = ble_bridge.BridgeRunner(launcher=str(fake),
                                     book=app_log.LogBook())
    code, _ = runner.post("/api/bridge", lambda: {})
    assert code == 200
    wait_for(lambda: not runner.running() and runner.status()["error"])
    status = runner.status()
    assert status["state"] == "stopped"
    assert status["exit"] == 1
    assert "arena_perception package not found" in status["error"]
    lines = runner.book.since()["lines"]
    assert any("The bridge stopped (exit 1): arena_perception package not found"
               in line["text"] for line in lines)
    assert "BLE bridge stopped (exit 1): arena_perception package not found" in capsys.readouterr().err


def test_bridge_env_sets_host_dbus_inside_distrobox(tmp_path):
    host_sock = tmp_path / "host_bus"
    host_sock.write_text("")
    missing_sys = str(tmp_path / "no_sys_bus")

    env = ble_bridge.bridge_env(environ={}, system_socket=missing_sys,
                                host_socket=str(host_sock))
    assert env["DBUS_SYSTEM_BUS_ADDRESS"] == f"unix:path={host_sock}"
    assert env["PYTHONUNBUFFERED"] == "1"

    # Does not override an explicit DBUS_SYSTEM_BUS_ADDRESS.
    env_custom = ble_bridge.bridge_env(
        environ={"DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/custom"},
        system_socket=missing_sys, host_socket=str(host_sock))
    assert env_custom["DBUS_SYSTEM_BUS_ADDRESS"] == "unix:path=/custom"

    # Does not touch it when the container/host already has /run/dbus/system_bus_socket.
    sys_sock = tmp_path / "sys_bus"
    sys_sock.write_text("")
    env_native = ble_bridge.bridge_env(environ={}, system_socket=str(sys_sock),
                                       host_socket=str(host_sock))
    assert "DBUS_SYSTEM_BUS_ADDRESS" not in env_native
