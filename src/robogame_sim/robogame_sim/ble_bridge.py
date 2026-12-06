"""Starts and stops the real robots' BLE bridge for the Robot console.

The bridge is the repo's microcontroller_node, in arena_perception, run as
`ros2 launch arena_perception bridge.launch.py`. That package is a copy the
sync script overwrites, so it is not changed here: this reads the bridge's
log lines instead, to tell which robots it has found and whether each is
connected. parse() holds the wording it looks for, and test_ble_bridge.py
checks it against lines the bridge prints, so a change there shows up.

Every line the bridge prints goes on the Logs tab, under Bridge.

Routes, served by gamemaster.py:

- GET /api/bridge: {"running", "state", "robots", "error", "command",
  "exit"}. state is stopped, starting, searching (no robot connected yet),
  found (one or more connected) or lost (robots found, none connected now).
  robots maps each robot's number to found, connected or lost.
- POST /api/bridge {"expected_robots": N}: starts it. With N above 0 it
  stops scanning once N robots are connected.
- POST /api/bridge/stop: stops it, with Ctrl-C, as the terminal would.
"""

import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading

from robogame_sim import process_group

STOP_WAIT = 5.0  # s, from Ctrl-C to SIGKILL
SYSTEM_BUS_SOCKET = "/run/dbus/system_bus_socket"
HOST_BUS_SOCKET = "/run/host/run/dbus/system_bus_socket"

# What ble_fleet.py, ble_link.py and microcontroller_node.py print, as of
# ROBOGAME-2.0 on 2026-10-15. Each gives (event, robot number or None).
LINES = (
    (re.compile(r"Microcontroller bridge started"), "started"),
    (re.compile(r"BLE scan failed: (.*)"), "scan_failed"),
    (re.compile(r"Discovered robot (\d+) at"), "found"),
    (re.compile(r"Robot (\d+) is advertising again"), "found"),
    (re.compile(r"Connected to robot (\d+)\b"), "connected"),
    (re.compile(r"Robot (\d+) connection failed"), "lost"),
    (re.compile(r"Robot (\d+) disconnected"), "lost"),
)

ADDRESS_LINE = re.compile(
    r"(?:Discovered|Connecting to) robot (\d+) at ([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})"
)

# Log prefix from ros2 launch / rclpy lines, stripped for fallback errors.
LOG_PREFIX = re.compile(
    r"^(?:\[[^\]]+\]\s*)+(?::\s*)?"
)


def in_container():
    """True when running inside a Linux container (distrobox, Podman, Docker)."""
    return (os.path.exists("/run/.containerenv")
            or os.path.exists("/.dockerenv")
            or os.path.exists("/run/host/run"))


def bridge_env(environ=None, system_socket=SYSTEM_BUS_SOCKET,
               host_socket=HOST_BUS_SOCKET):
    """Environment for the bridge subprocess.

    Disables Python/ROS output buffering so log lines arrive immediately.
    Inside a distrobox, points D-Bus at the host's system bus socket when
    the container has no /run/dbus/system_bus_socket of its own.
    """
    env = dict(os.environ if environ is None else environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["RCUTILS_LOGGING_BUFFERED_STREAM"] = "0"
    if (not env.get("DBUS_SYSTEM_BUS_ADDRESS")
            and not os.path.exists(system_socket)
            and os.path.exists(host_socket)):
        env["DBUS_SYSTEM_BUS_ADDRESS"] = f"unix:path={host_socket}"
    return env


def explain_failure(lines, container=None):
    """One plain-language reason line for why the bridge failed, from its
    recent output lines."""
    if container is None:
        container = in_container()
    joined = "\n".join(lines)
    if re.search(r"package ['\"]?arena_perception['\"]? not found",
                 joined, re.IGNORECASE):
        return ("arena_perception package not found "
                "(sync it with scripts/sync_arena_perception.sh and rebuild)")
    if re.search(r"No module named ['\"]?bleak['\"]?", joined):
        return "bleak not installed (install python3-bleak)"
    if re.search(r"No module named ['\"]?rclpy['\"]?", joined):
        return "ROS Python environment not sourced (rclpy not found)"
    mod = re.search(r"ModuleNotFoundError:\s*No module named ['\"]([^'\"]+)['\"]",
                    joined)
    if mod:
        return f"Python module '{mod.group(1)}' not installed"
    if (re.search(r"system_bus_socket.*No such file", joined, re.IGNORECASE)
            or re.search(r"Failed to connect to socket.*dbus", joined,
                         re.IGNORECASE)
            or re.search(r"org\.freedesktop\.DBus\.Error\.(?:FileNotFound|NoServer)",
                         joined)):
        return ("Cannot reach the system D-Bus socket for Bluetooth"
                + (" inside the container" if container else ""))
    if (re.search(r"org\.bluez", joined)
            and re.search(r"ServiceUnknown|NameHasNoOwner|not provided by any",
                          joined, re.IGNORECASE)):
        return "Bluetooth service (BlueZ) is not running or not reachable"
    if re.search(r"No (?:powered )?Bluetooth adapters? found"
                 r"|No default controller available", joined, re.IGNORECASE):
        return ("No Bluetooth adapter visible inside the container"
                if container else "No Bluetooth adapter found")
    if re.search(r"org\.freedesktop\.DBus\.Error\.AccessDenied"
                 r"|PermissionError|Permission denied", joined, re.IGNORECASE):
        return "Bluetooth permission denied (check user groups and D-Bus permissions)"
    # Fallback: last meaningful non-traceback line.
    for line in reversed(lines):
        cleaned = LOG_PREFIX.sub("", line).strip()
        if not cleaned or cleaned.startswith("Traceback ("):
            continue
        return cleaned
    return "Bridge exited without printing an error"


def parse(line):
    """(event, robot or None, text) for a line of bridge output that
    matters, else None."""
    for pattern, event in LINES:
        match = pattern.search(line)
        if match:
            value = match.group(1) if match.groups() else None
            if event == "scan_failed":
                return event, None, value.strip()
            return event, (int(value) if value else None), ""
    return None


def parse_address(line):
    """(robot number, MAC address) if line names a robot's BLE address, else None."""
    match = ADDRESS_LINE.search(line)
    if match:
        return int(match.group(1)), match.group(2).upper()
    return None


class BridgeRunner:
    def __init__(self, launcher="ros2", book=None, on_event=None,
                 on_exit=None):
        self.launcher = launcher
        self.book = book
        self.on_event = on_event
        self.on_exit = on_exit
        self.process = None
        self.command = None
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.started = False
        self.links = {}  # robot number: found, connected or lost
        self.addresses = {}  # robot number: BLE MAC address
        self.error = ""
        self.recent = []  # last output lines, used to explain exit != 0

    def running(self):
        return self.process is not None and self.process.poll() is None

    def feed(self, line):
        """Takes one line of bridge output."""
        if self.book is not None:
            from robogame_sim.app_log import guess_level
            self.book.add("bridge", line, guess_level(line))
        addr = parse_address(line)
        with self.lock:
            if line.strip():
                self.recent.append(line)
                if len(self.recent) > 40:
                    self.recent = self.recent[-40:]
            if addr is not None:
                self.addresses[addr[0]] = addr[1]
        parsed = parse(line)
        if parsed is None:
            return
        event, robot, text = parsed
        address = None
        with self.lock:
            if event == "started":
                self.started = True
            elif event == "scan_failed":
                self.error = explain_failure([line]) if re.search(
                    r"No (?:powered )?Bluetooth adapters?|system_bus_socket"
                    r"|org\.bluez|AccessDenied|Permission",
                    text, re.IGNORECASE) else f"BLE scan failed: {text}"
            else:
                self.links[robot] = event
                address = self.addresses.get(robot)
                if event == "connected":
                    self.error = ""
        if self.on_event is not None and robot is not None:
            try:
                self.on_event(event, robot, address)
            except Exception:
                pass

    def robots(self):
        """{robot number: link state} for the robots the bridge has
        found, while it runs."""
        with self.lock:
            return dict(self.links) if self.running() else {}

    def state(self):
        if not self.running():
            return "stopped"
        links = self.links.values()
        if "connected" in links:
            return "found"
        if "lost" in links:
            return "lost"
        return "searching" if self.started else "starting"

    def status(self):
        with self.lock:
            return {"running": self.running(), "state": self.state(),
                    "robots": {str(k): v for k, v in
                               sorted(self.links.items())},
                    "addresses": {str(k): v for k, v in
                                  sorted(self.addresses.items())},
                    "error": self.error,
                    "command": " ".join(self.command or []),
                    "exit": None if self.process is None
                    else self.process.poll()}

    def start(self, expected_robots=0, env=None, setup_bash=None):
        expected = int(expected_robots or 0)
        if expected < 0:
            raise ValueError("expected robots cannot be below 0")
        if shutil.which(self.launcher) is None:
            raise ValueError(f"no {self.launcher} on the PATH: source ROS "
                             "and the workspace, then start the app again")
        with self.lock:
            if self.running():
                raise ValueError("the bridge is already running")
            base_cmd = [self.launcher, "launch", "arena_perception",
                        "bridge.launch.py", f"expected_robots:={expected}"]
            if setup_bash and os.path.isfile(setup_bash) and self.launcher == "ros2":
                quoted = " ".join(shlex.quote(a) for a in base_cmd)
                command = ["bash", "-c",
                           f"source {shlex.quote(setup_bash)} && exec {quoted}"]
            else:
                command = base_cmd
            # Python buffers a pipe's output, which would hold the lines
            # back until it filled. Inside a distrobox, also point D-Bus at
            # the host's system bus socket so BlueZ is reachable.
            run_env = bridge_env(env)
            self.process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, start_new_session=True, env=run_env)
            self.command = base_cmd
            self.reset()
        threading.Thread(target=self.read, args=(self.process,),
                         daemon=True).start()
        return self.status()

    def read(self, process):
        for raw in process.stdout:
            self.feed(raw.decode(errors="replace").rstrip("\r\n"))
        process.stdout.close()
        code = process.wait()
        failed = code not in (0, -signal.SIGINT)
        reason = ""
        if failed:
            with self.lock:
                if not self.error:
                    self.error = explain_failure(self.recent)
                reason = self.error
            print(f"BLE bridge stopped (exit {code}): {reason}",
                  file=sys.stderr, flush=True)
        if self.book is not None:
            message = (f"The bridge stopped (exit {code}): {reason}"
                       if failed and reason
                       else f"The bridge stopped (exit {code})")
            self.book.add("bridge", message, "warn" if failed else "info")
        if self.on_exit is not None:
            try:
                self.on_exit(code, reason)
            except Exception:
                pass

    def stop(self):
        with self.lock:
            process = self.process
        if process is None or process.poll() is not None:
            return self.status()
        try:
            process_group.signal_group(process.pid, signal.SIGINT)
            process.wait(STOP_WAIT)
        except subprocess.TimeoutExpired:
            process_group.signal_group(process.pid, process_group.KILL)
            process.wait()
        except ProcessLookupError:
            pass
        return self.status()

    def get(self, path):
        if path == "/api/bridge":
            return 200, self.status()
        return None

    def post(self, path, read_body):
        try:
            if path == "/api/bridge":
                return 200, self.start(read_body().get("expected_robots", 0))
            if path == "/api/bridge/stop":
                return 200, self.stop()
        except (ValueError, TypeError) as error:
            return 400, {"error": str(error)}
        return None
