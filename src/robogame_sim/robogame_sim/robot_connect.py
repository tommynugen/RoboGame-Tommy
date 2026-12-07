"""One-button 'Connect robots' flow for the Robot console.

Builds on ble_bridge.BridgeRunner and ble_bridge.explain_failure rather than
replacing them:

1. Checks prerequisites (ROS 2, bleak, system D-Bus including distrobox host
   socket, BlueZ service, Bluetooth adapter power/rfkill, and arena_perception
   sync/build). Fixes what it can automatically (host D-Bus in distrobox,
   unblocking/powering on the adapter, syncing and rebuilding arena_perception)
   or names the single step left in plain language.
2. Starts the BLE bridge to connect all robots and keeps an auto-reconnect
   watchdog running so dropped bridges or robots recover on their own.
3. Persists each robot's Bluetooth number, editable name, MAC address, camera
   link, and calibration state in ~/.local/share/robogame_sim/robots.json so
   identity survives drops and sessions.
4. Wiggles each newly connected robot in turn so the overhead camera links its
   Bluetooth number to the robot on screen. A reconnected robot is re-wiggled
   only if the camera can no longer place it.
5. Leaves a clean hook (register_calibrator / on_calibrate) so the upcoming
   auto-calibration step runs automatically on uncalibrated robots.

Routes, served by gamemaster.py:

- GET  /api/connect: current phase, prerequisite checks, error, next_step,
       bridge status, and known/connected robots.
- POST /api/connect: run prerequisites, fix what can be fixed, start bridge,
       enable auto-reconnect, wiggle & link connected robots.
- POST /api/connect/stop: disable auto-reconnect and stop the bridge.
- POST /api/connect/check: run prerequisite checks only (no bridge start).
- POST /api/connect/rename {"robot": N, "name": "..."}: rename a robot.
- POST /api/connect/wiggle {"robot": N}: manually queue a wiggle check.
- POST /api/connect/calibrate {"robot": N}: run or re-run auto-calibration.
"""

import importlib.util
import json
import math
import os
import queue
import re
import shutil
import subprocess
import threading
import time

from robogame_sim import ble_bridge, upkeep

FILE_NAME = "robots.json"
DEFAULT_ROBOGAME_2_0 = os.path.expanduser(
    "~/Documents/PlatformIO/Projects/RoboGames/ROBOGAME-2.0"
)

# Wiggle motion defaults: short in-place turn left then right, then stop.
WIGGLE_ANGULAR = 1.2  # rad/s
WIGGLE_STEP = 0.30  # s per half-wiggle
WIGGLE_MIN_CM = 2.0  # cm translation to count as moved
WIGGLE_MIN_DEG = 10.0  # deg yaw change to count as moved

# Auto-reconnect defaults.
RECONNECT_DELAY = 2.0  # s initial backoff after unexpected bridge exit
RECONNECT_MAX_DELAY = 15.0  # s max backoff
LOST_RESTART_AFTER = 30.0  # s with all robots lost before restarting scan


def store_file():
    return os.path.join(
        os.path.expanduser("~/.local/share/robogame_sim"), FILE_NAME
    )


def _angle_diff_deg(a, b):
    """Smallest absolute difference between two angles in degrees."""
    d = (float(a) - float(b) + 180.0) % 360.0 - 180.0
    return abs(d)


def _newest_mtime(folder):
    """Newest mtime among files in folder (skipping __pycache__), or None."""
    newest = None
    if not folder or not os.path.isdir(folder):
        return None
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d != "__pycache__" and not d.endswith(".egg-info")]
        for name in files:
            path = os.path.join(root, name)
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            if newest is None or mtime > newest:
                newest = mtime
    return newest


# -- persistent robot identity -----------------------------------------------


class RobotStore:
    """Remembers each robot's number, name, BLE address, camera link, and
    calibration across drops and Gamemaster sessions."""

    def __init__(self, path=None, log=None):
        self.path = path or store_file()
        self.log = log or (lambda text, level="info": None)
        self.lock = threading.Lock()
        self.robots = {}  # int robot_id -> dict
        self.load()

    def load(self):
        try:
            with open(self.path) as f:
                raw = json.load(f)
            loaded = {}
            for key, entry in raw.items():
                rid = int(key)
                loaded[rid] = {
                    "id": rid,
                    "name": str(entry.get("name") or f"Robot {rid}"),
                    "address": entry.get("address") or None,
                    "camera_link": entry.get("camera_link") or None,
                    "calibrated": bool(entry.get("calibrated", False)),
                    "calibration": entry.get("calibration") or None,
                    "last_seen": entry.get("last_seen"),
                }
            self.robots = loaded
        except FileNotFoundError:
            self.robots = {}
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.robots = {}
            self.log(f"Could not read {self.path}: {error}", "warn")

    def save(self):
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        payload = {
            str(rid): dict(entry)
            for rid, entry in sorted(self.robots.items())
        }
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(payload, f, indent=1)
        os.replace(tmp, self.path)

    def remember(self, robot_id, address=None, camera_link=None):
        rid = int(robot_id)
        with self.lock:
            entry = self.robots.get(rid)
            if entry is None:
                entry = {
                    "id": rid,
                    "name": f"Robot {rid}",
                    "address": None,
                    "camera_link": None,
                    "calibrated": False,
                    "calibration": None,
                    "last_seen": None,
                }
                self.robots[rid] = entry
            if address:
                entry["address"] = str(address).upper()
            if camera_link is not None:
                entry["camera_link"] = dict(camera_link)
            entry["last_seen"] = time.time()
            self.save()
            return dict(entry)

    def rename(self, robot_id, name):
        rid = int(robot_id)
        clean = str(name or "").strip()
        if not clean:
            raise ValueError("robot name cannot be empty")
        if len(clean) > 40:
            raise ValueError("robot name must be 40 characters or fewer")
        with self.lock:
            entry = self.robots.get(rid)
            if entry is None:
                entry = {
                    "id": rid,
                    "name": clean,
                    "address": None,
                    "camera_link": None,
                    "calibrated": False,
                    "calibration": None,
                    "last_seen": time.time(),
                }
                self.robots[rid] = entry
            else:
                entry["name"] = clean
            self.save()
            return dict(entry)

    def set_camera_link(self, robot_id, link):
        rid = int(robot_id)
        with self.lock:
            entry = self.robots.get(rid)
            if entry is None:
                entry = {
                    "id": rid,
                    "name": f"Robot {rid}",
                    "address": None,
                    "camera_link": None,
                    "calibrated": False,
                    "calibration": None,
                    "last_seen": time.time(),
                }
                self.robots[rid] = entry
            entry["camera_link"] = dict(link) if link is not None else None
            self.save()
            return dict(entry)

    def set_calibration(self, robot_id, data=None, calibrated=True):
        rid = int(robot_id)
        with self.lock:
            entry = self.robots.get(rid)
            if entry is None:
                entry = {
                    "id": rid,
                    "name": f"Robot {rid}",
                    "address": None,
                    "camera_link": None,
                    "calibrated": False,
                    "calibration": None,
                    "last_seen": time.time(),
                }
                self.robots[rid] = entry
            entry["calibrated"] = bool(calibrated)
            entry["calibration"] = dict(data) if isinstance(data, dict) else data
            self.save()
            return dict(entry)

    def get(self, robot_id):
        with self.lock:
            entry = self.robots.get(int(robot_id))
            return dict(entry) if entry is not None else None

    def all(self):
        with self.lock:
            return {rid: dict(entry) for rid, entry in sorted(self.robots.items())}


# -- prerequisite checks & auto-fixes ----------------------------------------


class SystemProbes:
    """Thin wrapper around system calls so every prerequisite check and
    auto-fix can be tested without touching the host's Bluetooth or ROS."""

    def which(self, name):
        return shutil.which(name)

    def in_container(self):
        return ble_bridge.in_container()

    def path_exists(self, path):
        return os.path.exists(path)

    def is_file(self, path):
        return os.path.isfile(path)

    def is_dir(self, path):
        return os.path.isdir(path)

    def environ(self):
        return dict(os.environ)

    def can_import(self, module):
        return importlib.util.find_spec(module) is not None

    def run(self, command, cwd=None, env=None, timeout=20.0):
        try:
            done = subprocess.run(
                command, cwd=cwd, env=env, capture_output=True,
                text=True, timeout=timeout
            )
            return done.returncode, done.stdout, done.stderr
        except FileNotFoundError:
            return 127, "", f"{command[0]}: not found"
        except subprocess.TimeoutExpired:
            return 124, "", f"{command[0]} timed out"
        except OSError as error:
            return 1, "", str(error)

    def newest_mtime(self, folder):
        return _newest_mtime(folder)

    def hci_adapters(self):
        base = "/sys/class/bluetooth"
        if not os.path.isdir(base):
            return []
        try:
            return sorted(
                name for name in os.listdir(base) if name.startswith("hci")
            )
        except OSError:
            return []


def _step(step_id, label, status, detail, next_step=""):
    return {
        "id": step_id,
        "label": label,
        "status": status,  # ok, fixed, warn, error
        "detail": detail,
        "next_step": next_step,
    }


def _find_ros_setup(probes):
    for distro in ("lyrical", "jazzy", "humble"):
        candidate = f"/opt/ros/{distro}/setup.bash"
        if probes.is_file(candidate):
            return candidate
    return None


def _check_ros(probes, launcher):
    has_ros2 = probes.which(launcher) is not None
    has_rclpy = probes.can_import("rclpy")
    if has_ros2 and has_rclpy:
        return _step("ros", "ROS 2 setup", "ok", "ROS 2 and rclpy are ready.")
    ros_setup = _find_ros_setup(probes)
    if not has_ros2:
        if ros_setup:
            step = (f"Run: source {ros_setup} && source install/setup.bash, "
                    "then restart Gamemaster.")
        else:
            step = ("Install ROS 2 (run ./install.sh) or open Gamemaster "
                    "inside the robogame distrobox.")
        return _step(
            "ros", "ROS 2 setup", "error",
            f"ROS 2 command '{launcher}' is not on PATH.",
            step,
        )
    step = (f"Run: source {ros_setup or '/opt/ros/lyrical/setup.bash'} && "
            "source install/setup.bash, then restart Gamemaster.")
    return _step(
        "ros", "ROS 2 setup", "error",
        "ROS Python environment is not sourced (rclpy not found).",
        step,
    )


def _check_bleak(probes):
    if probes.can_import("bleak"):
        return _step("bleak", "Bluetooth library (bleak)", "ok",
                     "bleak is installed.")
    return _step(
        "bleak", "Bluetooth library (bleak)", "error",
        "bleak is not installed, so the BLE bridge cannot scan for robots.",
        "Install bleak: sudo apt install python3-bleak (or pip install bleak), "
        "then click Connect robots again.",
    )


def _check_dbus(probes, env, container):
    if env.get("DBUS_SYSTEM_BUS_ADDRESS"):
        return _step("dbus", "System D-Bus", "ok",
                     "System D-Bus address is configured."), env
    if probes.path_exists(ble_bridge.SYSTEM_BUS_SOCKET):
        return _step("dbus", "System D-Bus", "ok",
                     "System D-Bus socket is available."), env
    if probes.path_exists(ble_bridge.HOST_BUS_SOCKET):
        fixed_env = dict(env)
        fixed_env["DBUS_SYSTEM_BUS_ADDRESS"] = (
            f"unix:path={ble_bridge.HOST_BUS_SOCKET}"
        )
        return _step(
            "dbus", "System D-Bus", "fixed",
            "Pointed D-Bus at the host system bus socket inside the container.",
        ), fixed_env
    if container:
        return _step(
            "dbus", "System D-Bus", "error",
            "Cannot reach the system D-Bus socket for Bluetooth inside the container.",
            "Recreate the distrobox with host D-Bus access (re-run ./install.sh) "
            "or start dbus on the host.",
        ), env
    return _step(
        "dbus", "System D-Bus", "error",
        "System D-Bus socket (/run/dbus/system_bus_socket) is missing.",
        "Start D-Bus: sudo systemctl start dbus",
    ), env


def _check_bluez_and_adapter(probes, env, container):
    """Checks org.bluez reachability and Bluetooth adapter presence/power.
    Auto-unblocks soft rfkill and powers on the adapter if it is off."""
    has_btctl = probes.which("bluetoothctl") is not None
    if has_btctl:
        code, out, err = probes.run(["bluetoothctl", "show"], env=env, timeout=8.0)
        combined = f"{out}\n{err}"
    else:
        code, out, err, combined = 127, "", "", ""

    # Permission error
    if re.search(r"AccessDenied|PermissionError|Permission denied",
                 combined, re.IGNORECASE):
        return (
            _step(
                "bluez", "BlueZ service", "error",
                "Bluetooth permission denied by D-Bus.",
                "Add your user to the bluetooth group "
                "(sudo usermod -aG bluetooth $USER) and log back in.",
            ),
            _step("adapter", "Bluetooth adapter", "warn",
                  "Skipped until Bluetooth permissions are fixed."),
        )

    # BlueZ service down / unreachable
    if re.search(
        r"org\.bluez.*(?:ServiceUnknown|NameHasNoOwner|not provided by any)"
        r"|Failed to connect to.*dbus|Waiting to connect to bluetoothd",
        combined, re.IGNORECASE,
    ):
        next_step = (
            "Start Bluetooth on the host: sudo systemctl start bluetooth"
            if container else
            "Start Bluetooth: sudo systemctl start bluetooth"
        )
        return (
            _step("bluez", "BlueZ service", "error",
                  "Bluetooth service (BlueZ) is not running or not reachable.",
                  next_step),
            _step("adapter", "Bluetooth adapter", "warn",
                  "Skipped until BlueZ is running."),
        )

    # Fallback BlueZ check when bluetoothctl is missing
    if not has_btctl:
        if probes.which("busctl") is not None:
            bcode, bout, berr = probes.run(
                ["busctl", "status", "org.bluez"], env=env, timeout=5.0
            )
            bcomb = f"{bout}\n{berr}"
            if bcode != 0:
                if re.search(r"AccessDenied|Permission", bcomb, re.IGNORECASE):
                    return (
                        _step("bluez", "BlueZ service", "error",
                              "Bluetooth permission denied by D-Bus.",
                              "Add your user to the bluetooth group "
                              "(sudo usermod -aG bluetooth $USER) and log back in."),
                        _step("adapter", "Bluetooth adapter", "warn",
                              "Skipped until Bluetooth permissions are fixed."),
                    )
                return (
                    _step("bluez", "BlueZ service", "error",
                          "Bluetooth service (BlueZ) is not running or not reachable.",
                          "Start Bluetooth on the host: sudo systemctl start bluetooth"
                          if container else
                          "Start Bluetooth: sudo systemctl start bluetooth"),
                    _step("adapter", "Bluetooth adapter", "warn",
                          "Skipped until BlueZ is running."),
                )
        bluez_step = _step("bluez", "BlueZ service", "ok",
                           "BlueZ service is reachable.")
        adapters = probes.hci_adapters()
        if adapters:
            return bluez_step, _step(
                "adapter", "Bluetooth adapter", "ok",
                f"Found Bluetooth adapter ({', '.join(adapters)}).",
            )
        return bluez_step, _step(
            "adapter", "Bluetooth adapter", "error",
            "No Bluetooth adapter visible inside the container."
            if container else "No Bluetooth adapter found.",
            "Enable Bluetooth on the host and restart the distrobox."
            if container else "Plug in a USB Bluetooth adapter or enable Bluetooth.",
        )

    bluez_step = _step("bluez", "BlueZ service", "ok",
                       "BlueZ service is running.")

    # Adapter missing
    if (re.search(r"No default controller available|No Bluetooth adapters?",
                  combined, re.IGNORECASE)
            or (code != 0 and "Controller" not in combined)):
        # Check if rfkill explains a missing/blocked adapter
        if probes.which("rfkill") is not None:
            _, rout, _ = probes.run(["rfkill", "list", "bluetooth"], timeout=5.0)
            if re.search(r"Hard blocked:\s*yes", rout, re.IGNORECASE):
                return bluez_step, _step(
                    "adapter", "Bluetooth adapter", "error",
                    "Bluetooth is blocked by a hardware switch.",
                    "Turn on the PC's physical Bluetooth or airplane-mode "
                    "switch, then click Connect robots again.",
                )
            if re.search(r"Soft blocked:\s*yes", rout, re.IGNORECASE):
                probes.run(["rfkill", "unblock", "bluetooth"], timeout=5.0)
                probes.run(["bluetoothctl", "power", "on"], env=env, timeout=8.0)
                _, out2, err2 = probes.run(
                    ["bluetoothctl", "show"], env=env, timeout=8.0
                )
                if re.search(r"Powered:\s*yes", f"{out2}\n{err2}", re.IGNORECASE):
                    return bluez_step, _step(
                        "adapter", "Bluetooth adapter", "fixed",
                        "Unblocked and powered on the Bluetooth adapter.",
                    )
        return bluez_step, _step(
            "adapter", "Bluetooth adapter", "error",
            "No Bluetooth adapter visible inside the container."
            if container else "No Bluetooth adapter found.",
            "Check that Bluetooth is enabled on the host and restart the distrobox."
            if container else "Plug in a USB Bluetooth adapter or enable Bluetooth.",
        )

    # Adapter present but powered off -> auto-fix
    if re.search(r"Powered:\s*no", combined, re.IGNORECASE):
        if probes.which("rfkill") is not None:
            _, rout, _ = probes.run(["rfkill", "list", "bluetooth"], timeout=5.0)
            if re.search(r"Hard blocked:\s*yes", rout, re.IGNORECASE):
                return bluez_step, _step(
                    "adapter", "Bluetooth adapter", "error",
                    "Bluetooth is blocked by a hardware switch.",
                    "Turn on the PC's physical Bluetooth or airplane-mode "
                    "switch, then click Connect robots again.",
                )
            if re.search(r"Soft blocked:\s*yes", rout, re.IGNORECASE):
                probes.run(["rfkill", "unblock", "bluetooth"], timeout=5.0)

        pcode, pout, perr = probes.run(
            ["bluetoothctl", "power", "on"], env=env, timeout=8.0
        )
        _, out2, err2 = probes.run(["bluetoothctl", "show"], env=env, timeout=8.0)
        if re.search(r"Powered:\s*yes", f"{out2}\n{err2}", re.IGNORECASE):
            return bluez_step, _step(
                "adapter", "Bluetooth adapter", "fixed",
                "Powered on the Bluetooth adapter automatically.",
            )
        return bluez_step, _step(
            "adapter", "Bluetooth adapter", "error",
            "Bluetooth adapter is powered off and could not be turned on.",
            "Run: rfkill unblock bluetooth && bluetoothctl power on",
        )

    return bluez_step, _step("adapter", "Bluetooth adapter", "ok",
                             "Bluetooth adapter is powered on.")


def _check_arena_perception(probes, root, source_repo, env, launcher,
                            colcon="colcon", log=None):
    """Checks if arena_perception is installed and up to date. When missing or
    stale, runs scripts/sync_arena_perception.sh and rebuilds with colcon."""
    log = log or (lambda text, level="info": None)
    if not root:
        # Installed copy outside a git checkout: just check ros2 pkg prefix.
        code, _, _ = probes.run(
            [launcher, "pkg", "prefix", "arena_perception"],
            env=env, timeout=10.0,
        )
        if code == 0:
            return _step("arena_perception", "arena_perception package", "ok",
                         "arena_perception is installed."), False
        return _step(
            "arena_perception", "arena_perception package", "error",
            "arena_perception package is not installed.",
            "Run scripts/sync_arena_perception.sh and colcon build --symlink-install "
            "from the repo checkout.",
        ), False

    src_dir = os.path.join(root, "src", "arena_perception")
    src_xml = os.path.join(src_dir, "package.xml")
    install_dir = os.path.join(root, "install", "arena_perception")
    sync_script = os.path.join(root, "scripts", "sync_arena_perception.sh")
    upstream_src = (
        os.path.join(source_repo, "src", "arena_perception")
        if source_repo else None
    )

    has_src = probes.is_file(src_xml)
    has_upstream = bool(upstream_src and probes.is_dir(upstream_src))

    needs_sync = not has_src
    if has_src and has_upstream:
        up_mtime = probes.newest_mtime(upstream_src)
        loc_mtime = probes.newest_mtime(src_dir)
        if up_mtime is not None and (loc_mtime is None or up_mtime > loc_mtime + 1.0):
            needs_sync = True

    needs_build = needs_sync or not probes.is_dir(install_dir)
    if not needs_build and has_src:
        src_mtime = probes.newest_mtime(src_dir)
        inst_mtime = probes.newest_mtime(install_dir)
        if src_mtime is not None and (inst_mtime is None or src_mtime > inst_mtime + 1.0):
            needs_build = True
    if not needs_build:
        code, _, _ = probes.run(
            [launcher, "pkg", "prefix", "arena_perception"],
            env=env, timeout=10.0,
        )
        if code != 0:
            needs_build = True

    if not needs_sync and not needs_build:
        return _step("arena_perception", "arena_perception package", "ok",
                     "arena_perception is synced and built."), False

    synced = False
    if needs_sync:
        if not has_upstream:
            if not has_src:
                return _step(
                    "arena_perception", "arena_perception package", "error",
                    "arena_perception is missing and ROBOGAME-2.0 was not found "
                    f"at {source_repo}.",
                    "Run: scripts/sync_arena_perception.sh /path/to/ROBOGAME-2.0 "
                    "&& colcon build --symlink-install",
                ), False
        elif not probes.is_file(sync_script):
            return _step(
                "arena_perception", "arena_perception package", "error",
                "scripts/sync_arena_perception.sh is missing.",
                "Copy src/arena_perception from ROBOGAME-2.0 and rebuild.",
            ), False
        else:
            log("Syncing arena_perception from ROBOGAME-2.0...")
            cmd = ["bash", sync_script]
            if source_repo:
                cmd.append(source_repo)
            code, out, err = probes.run(cmd, cwd=root, env=env, timeout=60.0)
            if code != 0:
                reason = (err or out).strip().splitlines()
                tail = reason[-1] if reason else f"exit {code}"
                return _step(
                    "arena_perception", "arena_perception package", "error",
                    f"Syncing arena_perception failed: {tail}",
                    "Run: scripts/sync_arena_perception.sh /path/to/ROBOGAME-2.0 "
                    "&& colcon build --symlink-install",
                ), False
            synced = True
            needs_build = True

    if needs_build:
        if probes.which(colcon) is None:
            return _step(
                "arena_perception", "arena_perception package", "error",
                "arena_perception needs a rebuild, but colcon is not on PATH.",
                "Source ROS 2 and run: colcon build --symlink-install "
                "--packages-select arena_perception",
            ), False
        log("Rebuilding arena_perception with colcon...")
        code, out, err = probes.run(
            [colcon, "build", "--symlink-install",
             "--packages-select", "arena_perception"],
            cwd=root, env=env, timeout=180.0,
        )
        if code != 0:
            reason = (err or out).strip().splitlines()
            tail = reason[-1] if reason else f"exit {code}"
            return _step(
                "arena_perception", "arena_perception package", "error",
                f"Rebuilding arena_perception failed: {tail}",
                "Run: colcon build --symlink-install --packages-select arena_perception",
            ), False

    msg = ("Synced and rebuilt arena_perception." if synced
           else "Rebuilt arena_perception.")
    return _step("arena_perception", "arena_perception package", "fixed", msg), True


def check_and_fix_prerequisites(
    probes=None,
    launcher="ros2",
    colcon="colcon",
    root=None,
    source_repo=None,
    log=None,
):
    """Runs all prerequisite checks in order, auto-fixing what it can.

    Returns (ok, checks, env, rebuilt, error, next_step).
    """
    probes = probes or SystemProbes()
    if root is None:
        root = upkeep.find_root()
    if source_repo is None:
        source_repo = os.environ.get("ROBOGAME_2_0_DIR", DEFAULT_ROBOGAME_2_0)

    container = probes.in_container()
    env = probes.environ()
    env["PYTHONUNBUFFERED"] = "1"
    env["RCUTILS_LOGGING_BUFFERED_STREAM"] = "0"

    checks = []
    ros_step = _check_ros(probes, launcher)
    checks.append(ros_step)

    bleak_step = _check_bleak(probes)
    checks.append(bleak_step)

    dbus_step, env = _check_dbus(probes, env, container)
    checks.append(dbus_step)

    if dbus_step["status"] == "error":
        checks.append(_step("bluez", "BlueZ service", "warn",
                            "Skipped until system D-Bus is reachable."))
        checks.append(_step("adapter", "Bluetooth adapter", "warn",
                            "Skipped until system D-Bus is reachable."))
    else:
        bluez_step, adapter_step = _check_bluez_and_adapter(
            probes, env, container
        )
        checks.append(bluez_step)
        checks.append(adapter_step)

    rebuilt = False
    if ros_step["status"] == "error":
        checks.append(_step("arena_perception", "arena_perception package",
                            "warn", "Skipped until ROS 2 is sourced."))
    else:
        ap_step, rebuilt = _check_arena_perception(
            probes, root, source_repo, env, launcher, colcon=colcon, log=log
        )
        checks.append(ap_step)

    first_error = next((c for c in checks if c["status"] == "error"), None)
    if first_error is not None:
        return (
            False, checks, env, rebuilt,
            first_error["detail"], first_error["next_step"],
        )
    return True, checks, env, rebuilt, "", ""


def _next_step_for_bridge_error(reason, container=False):
    """Maps a ble_bridge.explain_failure reason to one plain next step."""
    low = (reason or "").lower()
    if "arena_perception" in low:
        return ("Run: scripts/sync_arena_perception.sh && "
                "colcon build --symlink-install")
    if "bleak" in low:
        return ("Install bleak: sudo apt install python3-bleak "
                "(or pip install bleak)")
    if "rclpy" in low or "path" in low:
        return ("Source ROS 2 (source /opt/ros/lyrical/setup.bash && "
                "source install/setup.bash) and restart Gamemaster.")
    if "d-bus" in low or "dbus" in low:
        return (
            "Recreate the distrobox with host D-Bus access (re-run ./install.sh)."
            if container else "Start D-Bus: sudo systemctl start dbus"
        )
    if "bluez" in low:
        return (
            "Start Bluetooth on the host: sudo systemctl start bluetooth"
            if container else "Start Bluetooth: sudo systemctl start bluetooth"
        )
    if "no bluetooth adapter" in low:
        return (
            "Enable Bluetooth on the host and restart the distrobox."
            if container else "Plug in a USB Bluetooth adapter or enable Bluetooth."
        )
    if "permission denied" in low:
        return ("Add your user to the bluetooth group "
                "(sudo usermod -aG bluetooth $USER) and log back in.")
    return "Check the Logs tab under Bridge, then click Connect robots again."


def _is_permanent_bridge_error(reason):
    low = (reason or "").lower()
    return any(
        needle in low for needle in (
            "bleak not installed",
            "arena_perception package not found",
            "rclpy not found",
            "system d-bus socket",
            "bluez",
            "no bluetooth adapter",
            "permission denied",
        )
    )


# -- one-button connector ----------------------------------------------------


class RobotConnector:
    """Orchestrates the Robot console's 'Connect robots' button:
    prerequisites -> sync/build -> BLE bridge -> auto-reconnect ->
    sequential wiggle camera linking -> auto-calibration hook."""

    def __init__(
        self,
        bridge=None,
        console=None,
        vision=None,
        tags=None,
        book=None,
        store=None,
        probes=None,
        root=None,
        source_repo=None,
        colcon="colcon",
        send_twist=None,
        camera_observer=None,
        camera_places_robot=None,
        on_camera_link=None,
        calibrator=None,
        wiggle_step=WIGGLE_STEP,
        wiggle_angular=WIGGLE_ANGULAR,
        reconnect_delay=RECONNECT_DELAY,
        reconnect_max_delay=RECONNECT_MAX_DELAY,
        lost_restart_after=LOST_RESTART_AFTER,
    ):
        self.book = book
        self.bridge = bridge or ble_bridge.BridgeRunner(book=book)
        self.console = console
        self.vision = vision
        self.tags = tags
        self.store = store or RobotStore(log=self._log)
        self.probes = probes or SystemProbes()
        self.root = root
        self.source_repo = source_repo
        self.colcon = colcon

        # Pluggable hooks (for ROS, tagless vision, auto-calibration, tests)
        self._send_twist = send_twist
        self._camera_observer = camera_observer
        self._camera_places_robot = camera_places_robot
        self._on_camera_link = on_camera_link
        self._calibrator = calibrator

        self.wiggle_step = wiggle_step
        self.wiggle_angular = wiggle_angular
        self.reconnect_delay = reconnect_delay
        self.reconnect_max_delay = reconnect_max_delay
        self.lost_restart_after = lost_restart_after

        self.lock = threading.Lock()
        self.phase = "idle"
        self.checks = []
        self.error = ""
        self.next_step = ""
        self.auto_reconnect = False
        self.expected_robots = 0
        self.skip_wiggle = False
        self.reconnect_count = 0
        self.wiggling = None  # int robot_id currently wiggling, or None
        self.calibrating = None  # int robot_id currently calibrating, or None
        self.wiggle_status = {}  # int robot_id -> pending|wiggling|linked|kept|unseen|no_camera|skipped
        self.calibration_status = {}  # int robot_id -> pending|running|done|failed
        self.calibration_error = {}  # int robot_id -> str last error
        self._connected_before = set()
        self._lost_since = {}  # int robot_id -> monotonic time
        self._last_env = None
        self._setup_bash = None
        self._stop_event = threading.Event()
        self._connect_thread = None
        self._watchdog_thread = None
        self._wiggle_queue = queue.Queue()
        self._wiggle_queued = set()
        self._calibrate_queued = set()
        self._wiggle_thread = threading.Thread(
            target=self._wiggle_worker, daemon=True
        )
        self._wiggle_thread.start()

        # Hook into BridgeRunner events without overwriting any prior hooks.
        prev_event = self.bridge.on_event
        prev_exit = self.bridge.on_exit

        def on_event(event, robot_id, address):
            if prev_event:
                prev_event(event, robot_id, address)
            self._on_bridge_event(event, robot_id, address)

        def on_exit(code, reason):
            if prev_exit:
                prev_exit(code, reason)
            self._on_bridge_exit(code, reason)

        self.bridge.on_event = on_event
        self.bridge.on_exit = on_exit

    def _log(self, text, level="info"):
        if self.book is not None:
            self.book.add("bridge", text, level)

    def register_calibrator(self, fn):
        """Register the auto-calibration hook: fn(robot_id, record) -> dict|bool."""
        self._calibrator = fn

    def register_camera_hooks(self, observer=None, places_robot=None,
                              on_link=None):
        """Register vision callbacks for tagless robot tracking."""
        if observer is not None:
            self._camera_observer = observer
        if places_robot is not None:
            self._camera_places_robot = places_robot
        if on_link is not None:
            self._on_camera_link = on_link

    # -- public actions ------------------------------------------------------

    def check_only(self):
        """Runs prerequisite checks & auto-fixes synchronously."""
        ok, checks, env, rebuilt, error, next_step = check_and_fix_prerequisites(
            probes=self.probes,
            launcher=self.bridge.launcher,
            colcon=self.colcon,
            root=self.root,
            source_repo=self.source_repo,
            log=self._log,
        )
        with self.lock:
            self.checks = checks
            self._last_env = env
            if not ok:
                self.error = error
                self.next_step = next_step
            else:
                self.error = ""
                self.next_step = ""
        return self.status()

    def connect(self, expected_robots=0, skip_wiggle=False):
        """Starts the one-button Connect robots flow in a background thread."""
        expected = int(expected_robots or 0)
        if expected < 0:
            raise ValueError("expected robots cannot be below 0")
        with self.lock:
            if self.phase in ("checking", "syncing", "starting"):
                return self.status()
            self.expected_robots = expected
            self.skip_wiggle = bool(skip_wiggle)
            self.phase = "checking"
            self.error = ""
            self.next_step = ""
            self.checks = []
            self.auto_reconnect = True
            self._stop_event.clear()

        self._connect_thread = threading.Thread(
            target=self._connect_flow, daemon=True
        )
        self._connect_thread.start()
        return self.status()

    def stop(self):
        """Stops auto-reconnect, cancels pending wiggles, and stops the bridge."""
        with self.lock:
            self.auto_reconnect = False
            self._stop_event.set()
            self._wiggle_queued.clear()
            self._calibrate_queued.clear()
            while True:
                try:
                    self._wiggle_queue.get_nowait()
                except queue.Empty:
                    break
            self.wiggling = None
            self.calibrating = None
            if self.phase != "blocked":
                self.phase = "idle"
        self.bridge.stop()
        return self.status()

    def rename_robot(self, robot_id, name):
        record = self.store.rename(robot_id, name)
        self._log(f"Named robot {record['id']} '{record['name']}'.")
        return record

    def request_wiggle(self, robot_id):
        rid = int(robot_id)
        if self.bridge.robots().get(rid) != "connected":
            raise ValueError(f"robot {rid} is not connected")
        self._enqueue_wiggle(rid)
        return self.status()

    def calibration_of(self, robot_id):
        """Saved calibration dict for robot_id, or None."""
        record = self.store.get(int(robot_id))
        if not record or not record.get("calibrated"):
            return None
        return record.get("calibration")

    def request_calibrate(self, robot_id):
        """Queues a (re-)calibration test drive for robot_id."""
        rid = int(robot_id)
        if self._calibrator is None:
            raise ValueError("auto-calibrator is not configured")
        connected = self.bridge.robots().get(rid) == "connected"
        has_pose = self._camera_can_place(rid)
        if not connected and not has_pose:
            raise ValueError(
                f"robot {rid} must be connected or seen by the camera to calibrate"
            )
        with self.lock:
            self._stop_event.clear()
            if rid in self._calibrate_queued or self.calibrating == rid:
                return self.status()
            self._calibrate_queued.add(rid)
            self.calibration_status[rid] = "running"
            self.calibration_error.pop(rid, None)
        self._wiggle_queue.put(("calibrate", rid))
        return self.status()

    # -- connect flow & watchdog ---------------------------------------------

    def _connect_flow(self):
        self._log("Checking Bluetooth, ROS and arena_perception prerequisites...")
        ok, checks, env, rebuilt, error, next_step = check_and_fix_prerequisites(
            probes=self.probes,
            launcher=self.bridge.launcher,
            colcon=self.colcon,
            root=self.root,
            source_repo=self.source_repo,
            log=self._log,
        )
        if self._stop_event.is_set():
            return

        with self.lock:
            self.checks = checks
            self._last_env = env
            root_dir = self.root if self.root is not None else upkeep.find_root()
            setup_bash = (
                os.path.join(root_dir, "install", "setup.bash")
                if root_dir else None
            )
            self._setup_bash = (
                setup_bash if rebuilt and setup_bash
                and self.probes.is_file(setup_bash) else None
            )

        if not ok:
            with self.lock:
                self.phase = "blocked"
                self.auto_reconnect = False
                self.error = error
                self.next_step = next_step
            self._log(f"Connect robots blocked: {error} Next step: {next_step}",
                      "warn")
            return

        for step in checks:
            if step["status"] == "fixed":
                self._log(f"Auto-fixed {step['label']}: {step['detail']}")

        with self.lock:
            self.phase = "starting"

        try:
            if not self.bridge.running():
                self.bridge.start(
                    expected_robots=self.expected_robots,
                    env=env,
                    setup_bash=self._setup_bash,
                )
        except (ValueError, OSError) as exc:
            msg = str(exc)
            with self.lock:
                self.phase = "blocked"
                self.auto_reconnect = False
                self.error = msg
                self.next_step = _next_step_for_bridge_error(
                    msg, self.probes.in_container()
                )
            self._log(f"Could not start BLE bridge: {msg}", "error")
            return

        with self.lock:
            self.phase = "connecting"
            if (self._watchdog_thread is None
                    or not self._watchdog_thread.is_alive()):
                self._watchdog_thread = threading.Thread(
                    target=self._watchdog_loop, daemon=True
                )
                self._watchdog_thread.start()

        # If bridge was already running with connected robots, sync them now.
        for rid, link in self.bridge.robots().items():
            if link == "connected":
                addr = self.bridge.status().get("addresses", {}).get(str(rid))
                self._on_bridge_event("connected", rid, addr)

    def _on_bridge_event(self, event, robot_id, address):
        if event == "found":
            self.store.remember(robot_id, address=address)
            return

        if event == "lost":
            self.store.remember(robot_id, address=address)
            with self.lock:
                self._lost_since[robot_id] = time.monotonic()
            self._log(
                f"Robot {robot_id} disconnected; keeping its name and camera "
                "link while waiting to reconnect.", "warn"
            )
            return

        if event == "connected":
            existing_tag = (
                self.tags.tag_of(robot_id) if self.tags is not None else None
            )
            link_hint = (
                {"kind": "tag", "tag": existing_tag}
                if existing_tag is not None else None
            )
            self.store.remember(
                robot_id, address=address, camera_link=link_hint
            )
            with self.lock:
                reconnected = robot_id in self._connected_before
                self._connected_before.add(robot_id)
                self._lost_since.pop(robot_id, None)
                skip_wiggle = self.skip_wiggle
                if self.phase in ("starting", "connecting"):
                    self.phase = "ready"

            if skip_wiggle:
                with self.lock:
                    self.wiggle_status[robot_id] = "skipped"
                self._maybe_calibrate(robot_id)
                return

            if reconnected and self._camera_can_place(robot_id):
                with self.lock:
                    self.wiggle_status[robot_id] = "kept"
                self._log(
                    f"Robot {robot_id} reconnected and the camera still places "
                    "it (no wiggle needed)."
                )
                self._maybe_calibrate(robot_id)
                return

            self._enqueue_wiggle(robot_id)

    def _on_bridge_exit(self, code, reason):
        with self.lock:
            want_reconnect = self.auto_reconnect and not self._stop_event.is_set()
        if not want_reconnect:
            return
        if reason and _is_permanent_bridge_error(reason):
            with self.lock:
                self.auto_reconnect = False
                self.phase = "blocked"
                self.error = reason
                self.next_step = _next_step_for_bridge_error(
                    reason, self.probes.in_container()
                )
            self._log(
                f"BLE bridge stopped with a setup error: {reason}", "error"
            )

    def _watchdog_loop(self):
        """Lightweight reconnect watchdog: restarts the bridge if it exits
        unexpectedly or if all robots stay stuck in 'lost'."""
        delay = self.reconnect_delay
        while not self._stop_event.is_set():
            if not self.auto_reconnect:
                return
            if not self.bridge.running():
                with self.lock:
                    if not self.auto_reconnect or self._stop_event.is_set():
                        return
                    self.phase = "connecting"
                self._log(
                    f"BLE bridge stopped; reconnecting in {delay:.1f} s...",
                    "warn",
                )
                if self._stop_event.wait(delay):
                    return
                if not self.auto_reconnect or self.bridge.running():
                    continue
                try:
                    self.bridge.start(
                        expected_robots=self.expected_robots,
                        env=self._last_env,
                        setup_bash=self._setup_bash,
                    )
                    with self.lock:
                        self.reconnect_count += 1
                    delay = min(delay * 1.5, self.reconnect_max_delay)
                except (ValueError, OSError) as exc:
                    with self.lock:
                        self.error = str(exc)
                    delay = min(delay * 2.0, self.reconnect_max_delay)
                continue

            # Bridge is running: reset backoff once healthy.
            delay = self.reconnect_delay

            # If all known robots have been lost for lost_restart_after s,
            # restart the bridge once to unstick BlueZ scanning.
            links = self.bridge.robots()
            if links and all(v == "lost" for v in links.values()):
                now = time.monotonic()
                with self.lock:
                    oldest = min(
                        (self._lost_since.get(r, now) for r in links),
                        default=now,
                    )
                if now - oldest >= self.lost_restart_after:
                    self._log(
                        "All robots stayed disconnected; restarting BLE scan.",
                        "warn",
                    )
                    with self.lock:
                        for r in links:
                            self._lost_since[r] = now
                    self.bridge.stop()
                    continue

            self._stop_event.wait(0.25)

    # -- wiggle & camera linking ---------------------------------------------

    def _camera_can_place(self, robot_id):
        """True if the overhead camera currently has a fresh pose for robot_id."""
        if self._camera_places_robot is not None:
            try:
                if self._camera_places_robot(robot_id):
                    return True
            except Exception:
                pass
        if self.console is not None:
            try:
                snap = self.console.state() or {}
                for r in snap.get("robots", []):
                    if r.get("id") == robot_id and r.get("fresh") and r.get("pose"):
                        return True
            except Exception:
                pass
        if self.tags is not None:
            try:
                tstate = self.tags.state()
                entry = (tstate.get("robots") or {}).get(str(robot_id))
                if entry and entry.get("state") == "seen":
                    return True
            except Exception:
                pass
        return False

    def _observe_camera(self):
        """Returns a list of visible camera candidates:
        [{"key", "kind", "x_cm", "y_cm", "yaw", ...}] or None if camera is off."""
        if self._camera_observer is not None:
            return self._camera_observer()
        if self.vision is None:
            return None
        vstate = self.vision.state()
        if not vstate.get("running") and not vstate.get("tags"):
            return None
        candidates = []
        for tag in vstate.get("tags") or []:
            tid = tag.get("id")
            if tid is None or tid in (1, 2, 3, 4):
                continue
            if "x_cm" not in tag or "y_cm" not in tag:
                continue
            candidates.append({
                "key": f"tag:{tid}",
                "kind": "tag",
                "tag": int(tid),
                "x_cm": float(tag["x_cm"]),
                "y_cm": float(tag["y_cm"]),
                "yaw": float(tag.get("yaw", 0.0)),
            })
        return candidates

    def _drive_wiggle(self, robot_id, linear, angular):
        if self._send_twist is not None:
            self._send_twist(robot_id, linear, angular)
            return
        if self.console is not None and hasattr(self.console, "send_twist"):
            self.console.send_twist(robot_id, linear, angular)

    def drive(self, robot_id, linear, angular):
        """One drive command to robot robot_id (m/s, rad/s), as a wiggle
        sends. The Vision tab wiggles a lost CPU robot with it."""
        self._drive_wiggle(robot_id, linear, angular)

    def _enqueue_wiggle(self, robot_id):
        with self.lock:
            if robot_id in self._wiggle_queued or self.wiggling == robot_id:
                return
            self._wiggle_queued.add(robot_id)
            self.wiggle_status[robot_id] = "pending"
        self._wiggle_queue.put(("wiggle", robot_id))

    def _wiggle_worker(self):
        while True:
            item = self._wiggle_queue.get()
            if isinstance(item, tuple):
                kind, robot_id = item
            else:
                kind, robot_id = "wiggle", item

            if kind == "calibrate":
                with self.lock:
                    self._calibrate_queued.discard(robot_id)
                    if self._stop_event.is_set():
                        continue
                self._maybe_calibrate(robot_id, force=True)
                continue

            with self.lock:
                self._wiggle_queued.discard(robot_id)
                if self._stop_event.is_set():
                    continue
                self.wiggling = robot_id
                self.wiggle_status[robot_id] = "wiggling"
                if self.phase == "ready":
                    self.phase = "wiggling"
            try:
                self._wiggle_one(robot_id)
            except Exception as error:
                self._log(f"Wiggle check for robot {robot_id} failed: {error}",
                          "warn")
                with self.lock:
                    self.wiggle_status[robot_id] = "unseen"
            finally:
                with self.lock:
                    self.wiggling = None
                    if self.phase == "wiggling" and self._wiggle_queue.empty():
                        self.phase = "ready"

    def _wiggle_one(self, robot_id):
        # Verify still connected before driving.
        if self.bridge.robots().get(robot_id) != "connected":
            with self.lock:
                self.wiggle_status[robot_id] = "skipped"
            return

        self._log(f"Wiggling robot {robot_id} to link it with the camera...")
        before = self._observe_camera()
        during = None
        after = None

        try:
            self._drive_wiggle(robot_id, 0.0, self.wiggle_angular)
            time.sleep(self.wiggle_step)
            during = self._observe_camera()
            self._drive_wiggle(robot_id, 0.0, -self.wiggle_angular)
            time.sleep(self.wiggle_step)
        finally:
            # Always stop the robot, even on error or cancel.
            try:
                self._drive_wiggle(robot_id, 0.0, 0.0)
            except Exception:
                pass
        after = self._observe_camera()

        if before is None and during is None and after is None:
            with self.lock:
                self.wiggle_status[robot_id] = "no_camera"
            self._log(
                f"Wiggled robot {robot_id}, but the overhead camera is off."
            )
            self._maybe_calibrate(robot_id)
            return

        best = _pick_moved_candidate(before or [], during or [], after or [])
        if best is None:
            with self.lock:
                self.wiggle_status[robot_id] = "unseen"
            self._log(
                f"Wiggled robot {robot_id}, but the camera did not see a "
                "matching robot move.", "warn"
            )
            self._maybe_calibrate(robot_id)
            return

        if best["kind"] == "tag":
            tag_id = int(best["tag"])
            if self.tags is not None:
                self.tags.set(tag_id, robot_id)
            link = {"kind": "tag", "tag": tag_id}
            self.store.set_camera_link(robot_id, link)
            self._log(
                f"Linked robot {robot_id} to camera tag {tag_id} via wiggle."
            )
        else:
            link = {
                "kind": "camera",
                "key": best["key"],
                "x_cm": best.get("x_cm"),
                "y_cm": best.get("y_cm"),
            }
            self.store.set_camera_link(robot_id, link)
            if self._on_camera_link is not None:
                self._on_camera_link(robot_id, link)
            self._log(
                f"Linked robot {robot_id} to camera track {best['key']} via wiggle."
            )

        with self.lock:
            self.wiggle_status[robot_id] = "linked"
        self._maybe_calibrate(robot_id)

    def _maybe_calibrate(self, robot_id, force=False):
        record = self.store.get(robot_id)
        if not force and record and record.get("calibrated"):
            with self.lock:
                self.calibration_status[robot_id] = "done"
            return
        if self._calibrator is None:
            with self.lock:
                self.calibration_status[robot_id] = "pending"
            return
        prev_phase = None
        with self.lock:
            self.calibrating = robot_id
            self.calibration_status[robot_id] = "running"
            self.calibration_error.pop(robot_id, None)
            if self.phase in ("ready", "wiggling"):
                prev_phase = self.phase
                self.phase = "calibrating"
        try:
            self._log(f"Running calibration test drive for robot {robot_id}...")
            result = self._calibrator(robot_id, dict(record or {"id": robot_id}))
            if result:
                data = result if isinstance(result, dict) else {}
                self.store.set_calibration(
                    robot_id,
                    data,
                    calibrated=True,
                )
                with self.lock:
                    self.calibration_status[robot_id] = "done"
                    self.calibration_error.pop(robot_id, None)
                if self.console is not None and hasattr(self.console, "apply_calibration"):
                    try:
                        if hasattr(self.console, "call"):
                            self.console.call(
                                self.console.apply_calibration, robot_id, data
                            )
                        else:
                            self.console.apply_calibration(robot_id, data)
                    except Exception:
                        pass
                self._log(f"Auto-calibrated robot {robot_id}.")
            else:
                with self.lock:
                    self.calibration_status[robot_id] = (
                        "done" if (record and record.get("calibrated")) else "pending"
                    )
        except Exception as error:
            with self.lock:
                self.calibration_status[robot_id] = "failed"
                self.calibration_error[robot_id] = str(error)
            self._log(f"Auto-calibration for robot {robot_id} failed: {error}",
                      "warn")
        finally:
            with self.lock:
                if self.calibrating == robot_id:
                    self.calibrating = None
                if self.phase == "calibrating":
                    self.phase = prev_phase or "ready"

    # -- status & HTTP routes ------------------------------------------------

    def robot_info(self, robot_id):
        """Merged metadata for one robot (used by RobotConsole.take_snapshot)."""
        rid = int(robot_id)
        saved = self.store.get(rid) or {
            "id": rid,
            "name": f"Robot {rid}",
            "address": None,
            "camera_link": None,
            "calibrated": False,
            "calibration": None,
        }
        with self.lock:
            wiggle = self.wiggle_status.get(rid)
            live_cal = self.calibration_status.get(rid)
            if live_cal in ("running", "failed"):
                cal = live_cal
            elif saved.get("calibrated"):
                cal = "done"
            else:
                cal = live_cal or "pending"
            cal_err = self.calibration_error.get(rid)
        return {
            "name": saved["name"],
            "address": saved.get("address"),
            "camera_link": saved.get("camera_link"),
            "wiggle": wiggle,
            "calibrated": bool(saved.get("calibrated", False)),
            "calibration": cal,
            "calibration_data": saved.get("calibration"),
            "calibration_error": cal_err,
        }

    def status(self):
        bstatus = self.bridge.status()
        saved = self.store.all()
        live_links = bstatus.get("robots", {})
        live_addrs = bstatus.get("addresses", {})

        all_ids = sorted(
            set(saved.keys()) | {int(k) for k in live_links.keys()}
        )
        with self.lock:
            robots = {}
            for rid in all_ids:
                entry = saved.get(rid, {
                    "id": rid,
                    "name": f"Robot {rid}",
                    "address": None,
                    "camera_link": None,
                    "calibrated": False,
                    "calibration": None,
                })
                live_cal = self.calibration_status.get(rid)
                if live_cal in ("running", "failed"):
                    cal = live_cal
                elif entry.get("calibrated"):
                    cal = "done"
                else:
                    cal = live_cal or "pending"
                robots[str(rid)] = {
                    "id": rid,
                    "name": entry["name"],
                    "address": live_addrs.get(str(rid)) or entry.get("address"),
                    "link": live_links.get(str(rid), "offline"),
                    "camera_link": entry.get("camera_link"),
                    "wiggle": self.wiggle_status.get(rid),
                    "calibrated": bool(entry.get("calibrated", False)),
                    "calibration": cal,
                    "calibration_data": entry.get("calibration"),
                    "calibration_error": self.calibration_error.get(rid),
                }
            return {
                "phase": self.phase,
                "running": self.bridge.running() or self.phase in (
                    "checking", "syncing", "starting", "connecting",
                    "wiggling", "calibrating",
                ),
                "auto_reconnect": self.auto_reconnect,
                "checks": list(self.checks),
                "error": self.error,
                "next_step": self.next_step,
                "wiggling": self.wiggling,
                "calibrating": self.calibrating,
                "reconnect_count": self.reconnect_count,
                "bridge": bstatus,
                "robots": robots,
            }

    def get(self, path):
        if path == "/api/connect":
            return 200, self.status()
        return None

    def post(self, path, read_body):
        try:
            if path == "/api/connect":
                body = read_body() or {}
                return 200, self.connect(
                    expected_robots=body.get("expected_robots", 0),
                    skip_wiggle=bool(body.get("skip_wiggle", False)),
                )
            if path == "/api/connect/stop":
                return 200, self.stop()
            if path == "/api/connect/check":
                return 200, self.check_only()
            if path == "/api/connect/rename":
                body = read_body() or {}
                if "robot" not in body:
                    raise ValueError("robot number is required")
                record = self.rename_robot(body["robot"], body.get("name", ""))
                return 200, {"ok": True, "robot": record}
            if path == "/api/connect/wiggle":
                body = read_body() or {}
                if "robot" not in body:
                    raise ValueError("robot number is required")
                return 200, self.request_wiggle(body["robot"])
            if path == "/api/connect/calibrate":
                body = read_body() or {}
                if "robot" not in body:
                    raise ValueError("robot number is required")
                return 200, self.request_calibrate(body["robot"])
        except (ValueError, TypeError) as error:
            return 400, {"error": str(error)}
        return None


def _pick_moved_candidate(before, during, after):
    """Picks the camera candidate that moved/rotated the most between before
    and (during or after) a robot wiggle, if above threshold."""
    by_key_before = {c["key"]: c for c in before}
    best = None
    best_score = 0.0

    for snapshot in (during, after):
        for cand in snapshot:
            prev = by_key_before.get(cand["key"])
            if prev is None:
                continue
            dist_cm = math.hypot(
                cand.get("x_cm", 0.0) - prev.get("x_cm", 0.0),
                cand.get("y_cm", 0.0) - prev.get("y_cm", 0.0),
            )
            dyaw = _angle_diff_deg(cand.get("yaw", 0.0), prev.get("yaw", 0.0))
            if dist_cm < WIGGLE_MIN_CM and dyaw < WIGGLE_MIN_DEG:
                continue
            score = dist_cm / WIGGLE_MIN_CM + dyaw / WIGGLE_MIN_DEG
            if score > best_score:
                best_score = score
                best = cand
    return best
