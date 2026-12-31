# Robogame testing fork: Gazebo sim

**Installing on game day? Read [docs/INSTALL-GAME-DAY.md](docs/INSTALL-GAME-DAY.md): one command, one page.**

A Gazebo sim for trying the ROBOGAME-2.0 robots and nodes: the arena, the
robots, their firmware, a chase planner, a layout editor and a robot
console. Below, "the repo" means the ROBOGAME-2.0 repo, which this sim
only ever reads.

```
src/robogame_sim       arena world, robot model, sim_firmware, launch
src/robogame_gui       the Camera view card for the Gazebo side panel (C++)
src/arena_perception   copy of the repo package, made by the sync script,
                       not kept in git
scripts/               Onshape export, Gazebo chase suite, the sync script
```

## What it simulates

`sim_firmware` takes the place of `microcontroller_node` and the ESP32 for
one robot. It listens on the same topics the BLE bridge does:

| Topic | Type | |
| --- | --- | --- |
| `/robot_N/cmd_vel` | `geometry_msgs/Twist` | from `controller_input` or `autonomy_node` |
| `/robot_N/arm_command` | `std_msgs/String` | `+ - X H o c`, as in PROTOCOL.md |

and publishes what the robot does:

| Topic | Type | |
| --- | --- | --- |
| `/model/robot_N/odometry` | `nav_msgs/Odometry` | true pose, standing in for the arena camera. `autonomy_node` reads this |
| `/robot_N/wheel_odom` | `nav_msgs/Odometry` | wheel odometry, which drifts as the four wheels skid |
| `/robot_N/joint_states` | `sensor_msgs/JointState` | wheels, shoulder, elbow, fingers |
| `/tf` | | `arena` to `robot_N/base_link` |

Like the firmware, the robot stops if no drive command arrives for 750 ms,
and each arm command moves the shoulder or elbow 5 degrees, clamped to 0 to
180 degrees, starting from 90.

`drive_model` picks how `cmd_vel` turns into wheel motion:

- `ideal` (default) follows the Twist, clamped to the bridge's full speeds
  of 0.5 m/s and 1.5 rad/s. Use it to work on autonomy.
- `firmware` copies the real path: the bridge turns the Twist into
  percentages, the firmware mixes them into left and right and lifts any
  non-zero side to the 35 percent stall floor. Wheel speed is taken as
  linear in duty, with `wheel_top_speed` (0.5 m/s, a guess) at 100 percent.
  A gentle curve such as 0.1 m/s and 0.3 rad/s becomes a near pivot at
  about 5 rad/s, which is how a real robot will react too.

## Install

One command per system. Each installs everything the Gamemaster needs,
builds it and adds it to the app menu (Start menu on Windows). Run it
again to update.

| System | ROS 2 | What works |
| --- | --- | --- |
| Ubuntu 26.04 | Lyrical, Gazebo Jetty | everything (what the sim is built and checked on) |
| Ubuntu 24.04 | Jazzy, Gazebo Harmonic | everything, the Camera view card built on Qt 5 (Gazebo Harmonic) |
| Ubuntu 22.04 | Humble, no Gazebo | the app, real robots and the BLE bridge; no Gazebo sim |
| Arch Linux | Lyrical in an Ubuntu 26.04 distrobox (`--arch4edu`: ROS 2 from arch4edu, no Gazebo) | as Ubuntu 26.04; host BlueZ reached over `/run/host/run/dbus/system_bus_socket` |
| Any Linux, `--no-ros` | none | editor, Setup, Vision, Teams, 2D chase, Logs |
| Windows 11 | Lyrical (official binary, pixi) | the app and the robot console; no Gazebo or gamepads |
| Windows 10, or `ROBOGAME_NO_ROS=1` | none | the same as `--no-ros` |

Ubuntu (asks for your password once):

```
curl -fsSL https://raw.githubusercontent.com/tommynugen/Robogame-Tommy/main/install.sh | bash
```

or `./install.sh` in a checkout. On Arch it installs distrobox and
podman with pacman, makes an Ubuntu 26.04 box named `robogame`, runs
itself inside it (home is shared, so the repo and build are the same
folder), and the menu entry starts the app with `distrobox enter
robogame --`. `--box` does the same on Fedora or any Linux with
distrobox. `--arch4edu` instead adds the arch4edu repo (its key from a
key server, or its keyring package checked by hash) and installs the
newest `ros2-DISTRO-base` it has, on Arch itself: the app, the console
and real robots, but no Gazebo. On Ubuntu it adds the ROS apt source if there is
none, installs `ros-DISTRO-ros-base`, `ros-gz` (24.04 and up), `joy`,
`ros-dev-tools`, OpenCV, pywebview and `cloudflared`, clones the repo to
`~/Robogame-Tommy` (or uses the checkout it is in), builds it, and
runs `scripts/desktop/install.sh`.

Before Gazebo it asks "Install Gazebo to simulate the RoboGame?", says
what Gazebo is for (launching arenas from the editor, simulated robots,
trying the chase without the real arena) and how much disk it needs. On
Ubuntu the sizes come from apt; on 26.04 ROS 2 takes about 0.8 GB and
Gazebo about 2 GB more. On Arch, yes means the distrobox (about 6 GB in
all) and no means arch4edu (about 1.9 GB, no Gazebo). `--sim` or
`--no-sim` answers it ahead, and with no terminal to ask (as in CI)
it says yes. Run it again with `--sim` to add
Gazebo later.

Options: `--ros DISTRO`, `--sim`, `--no-sim`, `--no-ros`
(a `.venv` with pip instead of ROS), `--dir PATH`, `--no-cloudflared`,
`--no-menu`. The app menu entry finds whichever ROS is installed, or runs
without ROS from the `.venv`.

Windows: double-click `install-windows.cmd`, or in PowerShell:

```
irm https://raw.githubusercontent.com/tommynugen/Robogame-Tommy/main/install.ps1 | iex
```

No admin rights needed. On Windows 11 it installs ROS 2 Lyrical as the
ROS docs do: pixi, the newest Lyrical Windows zip from
github.com/ros2/ros2/releases unpacked to `C:\dev\lyrical`, `pixi install`
and its `preinstall_setup_windows.py`, then builds `robogame_sim` there
with colcon. The robot console then drives robots whose sim or bridge
runs on this or another computer on the same network. Gazebo, the
Camera view card and gamepads (Linux joydev) stay Linux only. Set
`$env:ROBOGAME_NO_ROS = 1` first to skip ROS. Either way it installs Python 3.12 with winget if there is
no Python 3.10 or newer, puts the app in `%LOCALAPPDATA%\RoboGame`, makes a
venv with numpy, OpenCV and pywebview, installs `cloudflared` with winget,
and adds Start menu and desktop shortcuts. Saved layouts go to
`%LOCALAPPDATA%\RoboGame\layouts`, so an update keeps them. The
processes the app starts are stopped with `taskkill /T` on Windows
(`process_group.py`), as Windows has no process groups.

With nothing installed at all, the one-file web version
(`robogame-gamemaster.html`) opens in any browser.

The `install` GitHub workflow runs both installers on fresh Ubuntu 22.04,
24.04 and 26.04, Linux without ROS, and Windows, and starts the app on
each. (Checked 2026-11-19: all of these in the workflow, the app answering
`/api/app` on each, with the robot console on wherever ROS is.) (Checked 2026-11-19 in the same workflow: apt sizes on 26.04, ROS 2
Lyrical 818 MB and Gazebo 1952 MB more; arch4edu's three pacman steps
157, 225 and 1481 MiB. The Arch distrobox size is an estimate.)

Checked 2026-12-02: `install.sh` in a fresh `ubuntu:24.04` container ran
with no questions and built the Camera view card (`libRobogameView.so`)
against Gazebo Harmonic and Qt 5 (the card's CMake picks Qt 5 or Qt 6 by
which Gazebo it finds). It now writes `~/robogame-install.log`, prints a
red message on failure, adds you to the `video` group and opens the app
when a screen is there (`--no-launch` skips that). Not opened in Gazebo
on 24.04 here: only the build was checked.

Checked 2026-12-02, game-day run on fresh `ubuntu:24.04` and
`ubuntu:26.04` containers (a user with sudo, no display): the guide's
`curl ... | bash` line ran with no questions and finished on both
(Jazzy and Lyrical; the Camera view card built on both, again not opened
in Gazebo). The tests passed on 26.04 (399 passed, 2 skipped) but on
24.04 they crashed Python: OpenCV 4.6 there has a `DetectorParameters`
class that segfaults when set, so `vision.Detector` now uses
`DetectorParameters_create()` unless OpenCV has `ArucoDetector` (4.7 and
up). With that, 24.04 also passes 399. Then the Gamemaster's Scoring tab
in headless Chromium on each, with a made-up camera (an MJPEG stream of
a square arena with four corner tags, a zone tag and seven tokens, since
containers have no webcam): Get ready (camera on, 10 pictures a second),
Self-test (no Problem lines), Add team, Add zone and Draw it by dragging,
Calibrate red by one click, a 10 s match to the buzzer (Alpha 15 =
3 red x 3 + 2 blue x 2 + yellow + green, as expected), Final results,
the CSV download (12 rows) and the tag sheet. All passed on both. Not
checked: a real webcam, real pucks, Gazebo's window.

Checked 2026-12-01 on an Arch PC (Hyprland, NVIDIA, Podman 6.2,
distrobox 1.8.2): `./install.sh --box` ran again over an existing
`robogame` box and finished, the colcon build and pytest (364 passed, 2
skipped) ran inside the box, and the Gamemaster opened in its own window
from `scripts/desktop/gamemaster.sh`. If `distrobox enter robogame` sits
at "Setting up host's nvidia integration..." when it starts a stopped
box, start it first with `podman start robogame` and run it again: the
box's start-up writes tens of thousands of log lines with NVIDIA, and
the "setup done" line it waits for can get lost.

## Setup by hand

This runs on ROS 2 Lyrical, not the Jazzy the repo targets, and so on
Gazebo Jetty (gz-sim 10). Gazebo comes with `ros_gz`:

```
sudo apt install ros-lyrical-ros-gz
```

Then clone and build:

```
git clone https://github.com/tommynugen/Robogame-Tommy.git
cd Robogame-Tommy
source /opt/ros/lyrical/setup.bash
colcon build --symlink-install
source install/setup.bash
```

Most of the sim needs nothing else. `controller:=classic` and
`autonomy:=true` run the repo's `controller_input` and `autonomy_node`,
which need its `arena_perception` package copied in. With a ROBOGAME-2.0
checkout on the same machine:

```
scripts/sync_arena_perception.sh PATH/TO/ROBOGAME-2.0
colcon build --symlink-install
```

Run the same two lines again to pick up changes from the repo. The
Gamemaster's Upkeep tab runs both, and the Onshape export, with buttons.

## Run

```
ros2 launch robogame_sim sim.launch.py                    # robot 1
ros2 launch robogame_sim sim.launch.py robots:=0,1,2,3    # several robots
ros2 launch robogame_sim sim.launch.py gui:=false         # no window
ros2 launch robogame_sim sim.launch.py drive_model:=firmware
ros2 launch robogame_sim sim.launch.py fpv:=false         # no onboard camera
ros2 launch robogame_sim sim.launch.py gui:=false fpv:=false speed:=0 step:=0.002
```

The last runs a headless test as fast as the computer goes. `speed` is the
real time factor (1 by default, 0 as fast as it can) and `step` the physics
step (0.001 s by default). The arena's meshes keep Gazebo at about real
time with 1 ms steps however high `speed` is; with 2 ms steps a two robot
chase on test4 runs at about twice real time, and goes the same way, since
every node runs on sim time. Separate runs side by side, each with its own
`partition` and `ROS_DOMAIN_ID`, go faster still.

Every robot has an FPV camera low on the front of its chassis, under the
arm, so it does not move when the arm does; `fpv:=false` leaves it out.
Click the Gazebo window's 3D view, then:

| Key | |
|---|---|
| 1 | look straight down on the arena |
| 2 | look over the arena's front (-y) edge, where the window starts |
| 3 | look over the arena's front right corner |
| 4 | look through the driven robot's FPV |
| F1 to F9 | look through that robot's FPV instead, robots spawned for a controller too |
| Esc | leave FPV where the camera is, rather than going back over the arena |

Each key switches to its view; pressed again it does nothing, so a view
you have moved with the mouse stays put. The three views over the arena
come as close as the whole floor fits, with a little room for the walls,
and keep it in the middle of the picture. They fit the 3D view's shape
as the Camera view card reports it, and fit again when the window is
resized.

The Camera view card in the window's side panel does the same with two
drop downs, View and Robot, and follows the keys. It is a Gazebo GUI
plugin, `src/robogame_gui`, built by `colcon build` with the rest; without
it the launch says so and the keys still work. With `fpv:=false` only the
three views over the arena work.

The Gazebo window's own camera is put on the robot (`fpv_toggle.py`), so
nothing extra is rendered. Each change from FPV back to the arena logs an
"Unable to follow target" error from Gazebo: that is how the camera is let
go.

Checked on 2026-10-18 with the window up, robots 1 and 2: keys 1 to 4 and
F1, F2 sent on `/keyboard/keypress`, and views asked for on
`/robogame/view` as the card does, each moved `/gui/camera/pose` to the
view asked for and `/robogame/view/state` followed; the card loaded with
no errors. Tests check each view looks down on the arena with its front
edge at the bottom.

Checked again on 2026-10-18: with the card reporting the 3D view as 577 x
797 pixels (0.724), screenshots of 1, 2 and 3 show the floor across about
95% of the picture and in the middle of it; 1 pressed twice and 4
pressed twice each moved the camera once. Tests check every view fits
the floor to 95% of the tighter side, centred, for tall, square and wide
windows, and that a key pressed again does nothing.

Drive with a PS4 or PS5 controller, like a racing game:

```
ros2 launch robogame_sim sim.launch.py controller:=joy
```

| | Stick mode | Wheel mode |
| --- | --- | --- |
| R2 | throttle | throttle |
| L2 | reverse | reverse |
| Steer | left stick | roll the controller like a steering wheel |
| Shoulder | Triangle / Cross | tip the controller up / down, or Triangle / Cross |
| Elbow | Circle / Square | Circle / Square |
| Gripper | R1 open, L1 close | R1 open, L1 close |
| Share | | re-centre the wheel |

Options switches mode, and `/robot_N/steering_mode` says which is on. Wheel
mode takes the way the controller is held when it starts as straight ahead
and level, rolling 45 degrees is full lock, and tipping 20 degrees moves the
shoulder. Both triggers are proportional, and as in a car, steering while
reversing swings the back of the robot that way. With no throttle the
stick spins the robot in place.

The controller drives the first robot in `robots`, or the one `drive:=N`
names.

This is `racing_teleop` in this package, not the repo's `controller_input`,
so a sync does not undo it. It reads `/robot_N/joy` from `joy_node` and the
controller's motion sensor from its own `/dev/input/jsN` ("... Motion
Sensors"), found by itself or set with `motion_device:=/dev/input/js2`. If
the wheel steers or tips the arm the wrong way, add
`-p wheel_steer_inverted:=true` or `-p wheel_arm_inverted:=true`, and
`-p wheel_debug:=true` logs the angles. The repo's controls are still there
as `controller:=classic`.

Or from the keyboard, in a second terminal:

```
ros2 run teleop_twist_keyboard teleop_twist_keyboard \
    --ros-args -r cmd_vel:=/robot_1/cmd_vel -p stamped:=false
```

Move the arm by hand:

```
ros2 topic pub --once /robot_1/arm_command std_msgs/msg/String "{data: '+++'}"
ros2 topic pub --once /robot_1/arm_command std_msgs/msg/String "{data: 'c'}"
```

Send `autonomy_node` to a point (arena centre is 0, 0, walls at 0.5):

```
ros2 launch robogame_sim sim.launch.py autonomy:=true
ros2 topic pub --once /robot_1/goal geometry_msgs/msg/Point "{x: 0.2, y: 0.3}"
```

## The 2D match simulator (fast mode)

`python3 -m robogame_sim.match_sim default --matches 1000 --policy greedy,random`
(from `src/robogame_sim`; no ROS, no display) plays the token game on an
editor layout and prints wins and mean scores per robot policy. Scoring is
the Teams tab's own (`--ruleset V1` or `V2`). `--log DIR` writes each
robot's position, velocity, heading and the tokens in each zone, as JSON
lines. `--jobs N` uses N processes; `--seed` repeats a run. Plug in a
strategy by adding a class with `act(obs)` to `match_sim.POLICIES`. The
plan for a 3D fast mode, CAD robots and remote play is in
`docs/specs/simulation.md`.


Checked 2026-11-30: 12 new tests; 1000 matches run about 2,500 times
faster than real time on one core; full pytest suite passes. The zones are
a placeholder (three boxes on one edge) until the real ones are set.

### Watch or play it in the browser

`sim` (or `python3 -m robogame_sim.sim_server`, or `match_sim --play`) opens
a page at http://127.0.0.1:8768/ that draws the arena, the pucks, zones,
timer and score, and lets you drive a robot with W A S D or arrows (Space
grabs, E drops) or the on-screen stick on a phone, against or beside the
`greedy`, `random` and `idle` robots. Speeds: 1x, 4x, Fast. A finished
match can download the same log as `--log`. No ROS or Gazebo needed.

The same page is the Gamemaster's **2D sim** tab (`#match`), so it opens
from the app with no other server. Its API is at `/api/match/NAME` (also
`/api/NAME` on the `sim` server), so it does not meet the robot console's
`/api/state`. The tab's match is made the first time the tab is opened.

Checked 2026-11-30: `test_sim_server.py` (step API, human input, server,
and the page's script run under node with a stub page); same seed gives the
same score at 1x, 4x and Fast. Not yet tried in a real browser or on a phone.
Checked 2026-12-01: the 2D sim tab in the Gamemaster in headless Chrome,
a match running at 4x with the CPU robot moving and the score and zones
drawn; two new tests (the `/api/match/` paths, and the tab's page and API
through the Gamemaster); full pytest suite passes.

## The Robot lab: test a CAD robot in 2D

The Gamemaster's Robot lab tab takes a robot's CAD file (STL, OBJ, 3MF or
STEP; export it from Onshape or Inventor), a few numbers (drivetrain, wheel size, track width, mass,
size) and shows the robot's footprint on the arena. Drive it with the
keyboard or a gamepad against a CPU opponent, or run many matches fast with
a script. The footprint is the convex hull of the STL seen from above and
it is what hits walls, robots and pucks. A sample is in
`src/robogame_sim/samples/sample_robot.stl`. From the command line:
`python3 -m robogame_sim.match_sim default --policy greedy,random --robot NAME,-`.
STL, OBJ and 3MF are read with no extra install (3MF carries its own units).
STEP needs the optional `cadquery` package (`pip install cadquery`, tried by
the install scripts); without it a STEP drop gets a message saying so. The
plan for URDF export and a 3D sim is in `docs/specs/simulation.md`.

Checked 2026-11-30: OBJ and 3MF readers with tiny box fixtures (quads, negative
indices, units, build transforms, bad files) and the STEP error without
cadquery; the STEP reader itself is untested here (cadquery not installed;
its test skips). Earlier: 18 new tests (footprint, walls, turning, mecanum,
pucks, the tab's routes); a round robot's results are unchanged; 30 matches
with the sample robot run about 1,000 times faster than real time; full
pytest suite passes (see below). The page itself was not tried
in a browser here (its script parses and the server routes are tested).

## Chase another robot

`chase_node` drives one robot after another. It reads both robots' true
poses from `/model/robot_N/odometry` and publishes the hunter's `cmd_vel`:

```
ros2 launch robogame_sim sim.launch.py robots:=1,2 chase:=1,2
```

Robot 1 hunts robot 2. Drive robot 2 from the keyboard to make it run:

```
ros2 run teleop_twist_keyboard teleop_twist_keyboard \
    --ros-args -r cmd_vel:=/robot_2/cmd_vel -p stamped:=false
```

Or be chased: the controller drives the first robot in `robots`, so have
robot 2 hunt it:

```
ros2 launch robogame_sim sim.launch.py robots:=1,2 controller:=joy chase:=2,1
```

The launch refuses a hunter that the controller is also driving, and any
misspelt argument (`controler:=joy` would otherwise quietly start no
controller).

## Launching Gazebo from the app

The editor's Run it and Test it panels each have a Launch in Gazebo
button, which starts that panel's command on the layout open in the
editor. Save the layout first: the sim reads the saved file. One sim runs
at a time. The line under Run it says which layout runs and where its
output goes (`robogame_sim.log` in the temp folder, `/tmp` on Linux), and
gives the last lines when it ends. The button says Launching… until a
robot is spawned in Gazebo (or 90 s at most), then Running; with the
pointer on it, Running turns red and reads Stop, and a click stops the
sim. Stop sends Ctrl-C to the launch, as the terminal would, and kills it
if it is still up 10 s later. Quitting the
app stops the sim too. ROS and the workspace must be sourced in the
terminal that starts the app, or Launch says there is no `ros2`.
`sim_runner.py` does this.

Checked 2026-11-02: tests (`test_sim_runner.py`, with a stand-in for
`ros2`) and the app's routes by hand without ROS. Not yet run against
Gazebo itself.

Checked 2026-11-03: Launching and Running from the stand-in's log in the
tests, and the button's Launching…, Running and Stop on hover in Chromium
(Playwright). Which line ros_gz_sim's `create` prints once a robot is in
(`Entity creation successful`, or `OK creation of entity` in older
releases) is not yet checked against Gazebo; if neither shows, the button
turns to Running after 90 s.

The Launch options panel above Run it sets every `sim.launch.py`
argument: robots, chase (empty for none), the Gazebo window (`gui`), FPV
cameras, speed, physics step, controller (none, racing `joy`, `classic`,
hotplug), the robot it drives, drive model, autonomy, and under More the
joystick index, motion device and partition. Both commands show them as
they change, and the browser keeps them between visits; Defaults puts
them back. Robots and chase always go in the command, the rest only when
not the launch file's default, so Test it keeps its hotplug controller
driving robot 2 unless another is picked. The app checks each option as
the launch file would before it starts anything (a chase robot that is
not spawned, a speed below 0, a step over 10 ms), and Launch says what is
wrong and outlines the field.

The Gazebo camera panel moves the Gazebo window's view as keys 1 to 4 in
it do: Top, Front, Corner and FPV, with the robot FPV looks through. It
talks to `fpv_toggle` over gz-transport (`/robogame/view`, and
`/robogame/view/state` for the view shown and the robots), in the sim's
partition, so it works while a sim with the window on is up; otherwise it
says why not. `sim_camera.py` does this, at GET and POST `/api/sim/view`.

Checked 2026-11-04: tests (`test_sim_runner.py`: options in the command,
16 bad ones refused, the camera route with no Gazebo), and the panel in
Chromium (Playwright): commands follow the fields and a chase robot not in
robots comes back as a 400 naming it. No ROS or gz-transport here, so the
camera panel is not yet checked against a running Gazebo window.

The panel's first look at a sim waits up to 1.5 s for `fpv_toggle`'s
state, which comes once a second, before saying there is no window, and a
click answers with the view the window moved to, not the one before it.

Checked 2026-11-04 against Gazebo Jetty (gz-sim 10.6 from conda-forge,
with its Python bindings; ROS 2 could not be installed in that machine):
every layout's world loads in `gz sim -s`, a spawned robot drives about
0.5 m for 3 s at 0.2 m/s on `/robot_1/sim/cmd_vel`, and with the Gazebo
window up under Xvfb the panel's Top, FPV and Corner buttons move it
through `fpv_toggle` (screenshots). `test_sim_camera.py` drives the panel
against a stand-in `fpv_toggle` over real gz-transport; it skips without
the bindings. The rclpy parts (console, Launch in Gazebo, bridge) say
"no ros2 on the PATH" and were not run.

## The app's status bar and tabs

Right of the Gamemaster's tabs a status bar shows, every 2 s, whether ROS
is sourced, the sim's state (No sim, Launching NAME, Sim: NAME, or Sim
stopped in red when a run ended on its own with an error code), the
BLE bridge's once it is started (searching, found or lost), how many
robots the console sees, the arena in use, and Chase N/M while chase
tests run from the Chase tab. Click one to open the tab
that deals with it: the sim's opens the Gazebo tab while a sim runs,
the Arena editor and its Launch buttons when none does, or Logs after a
failed run. The Logs tab shows in red how many
errors came since it was last looked at, and a new error pops up in the
bottom corner for 15 s while another tab shows, with Show to open Logs.
If the app stops answering, a red bar says how to start it again, and
the page reconnects by itself. Alt+1 to Alt+9 and Alt+0 switch tabs, in
the order Setup, Scoring, Arena editor, Robot console, Vision, Chase,
Logs, Upkeep, Teams, Gazebo, and opening http://localhost:8766 with no tab named opens the one shown
last (Setup the first time). Once the arena camera is on, a Camera chip
says whether it sees the four corner tags; it opens the Vision tab. Each
tab's page title is its tab's name.
GET `/api/app` gives what the bar shows.

In a window too narrow for every tab, the bar stays one row and scrolls
sideways: turn the mouse wheel over it, swipe it on a touch screen or
trackpad, or use its thin scroll bar. The tab shown (by a click, a chip
or Alt+N) is scrolled into view. The web version's bar does the same.

Checked 2026-11-19: tests, and in headless Chromium at 700 px wide the
bar stayed 38 px high, opening `#teams` scrolled Teams into view, and in
the web version a wheel turn over the bar scrolled it 600 px, bringing
Teams on screen, with no page errors.

Quit, at the top right, stops the Gamemaster after an OK: the same as
Ctrl-C in its terminal, so the sim, BLE bridge, controller robots,
camera, arena_perception nodes and Upkeep or Chase jobs it started stop
too, and autonomous robots get a stop first. The page then says how to
start it again and reloads by itself once the app is back. It is POST
`/api/quit`.

Update, left of Quit, gets the newest version after an OK: `git pull
--ff-only` in the checkout (`scripts/gamemaster_update.sh`; local edits
are put aside with `git stash push -u` first and put back with `git stash
pop`. If one clashes with the new version, the new file is kept, the stash
`gamemaster-update` stays, and the output names the files; if the pull
cannot fast-forward, the edits are put back and the update fails), then `colcon build --symlink-install` when
colcon is there (the Upkeep tab's update job, so the Upkeep tab shows its
output). If that brought a new commit, the app stops as Quit does and
starts again in the same process (`exec`, with the same options) on the
tab that was showing. The window stays open and the page reloads once
the new app answers (`/api/app` gives a new `boot` time). With nothing
new, and the app already on the code it has on disk (see stale, below),
the button says "Up to date" and nothing stops; if the pull or
build fails it says "Update failed" and opens the Upkeep tab. A copy
that is not a git checkout (the Windows install) is told to run the
installer again. The pull stops if a file it changes has local edits.
It is POST `/api/update` `{"tab": NAME}`, and GET `/api/update` says how
it goes.

Checked 2026-12-01: tests in `test_upkeep.py` (the job's pull and build,
no colcon, not a checkout, failed pull, restart only on a new commit,
the restart command, a kept window waited for by pid); and a real
Gamemaster run from a clone one commit behind: Update pulled it and the
app came back in the same process on the 2D sim tab about 5 s later, and
a second Update said up to date. The kept window was not tried on a
desktop.

An app left running while its code changes on disk (the installer run
again, Upkeep's update job, or a `git pull` by hand) is out of date in a
way that shows as "not found": each page is read from disk when it is
asked for, but the Python behind it only when the app starts, so the new
pages ask the old app for routes it does not have. So the app keeps a
stamp of its Python files (name, size, change time) from when it started,
and `/api/app` says `"stale": true` once they differ. Then:

- the page shows a yellow bar, "This app was updated while it was
  running", with Restart now (POST `/api/restart` `{"tab": NAME}`: starts
  again as Update does, with no pull). An app from before this has no
  `stale` at all, which the page also counts as stale; it has no
  `/api/restart`, so the button quits it and says to open it again;
- Update also starts again when the pull finds nothing new but the code
  on disk is newer than the app's;
- starting the app while a stale one holds port 8766 asks that one to
  quit (`/api/quit`) and takes the port, where before it opened a window
  on the old one. The app menu's `gamemaster.sh` only reuses a running
  app that says `"stale": false`;
- `install.sh` stops a running Gamemaster that is not up to date before
  it finishes, so the one it opens is the new version.

Checked 2026-12-02 (Tommy's "lots of buttons and the Scoring tab say not
found" after the one-command install on 26.04): a fresh `ubuntu:26.04`
container ran the guide's `curl ... | bash` line, and a headless
Chromium click-through of every tab plus the Scoring steps (Get ready,
Self-test, draw a zone, Calibrate, a 10 s match to the buzzer, the CSV,
the tag sheet, as in the 2026-12-02 game-day check above) got no 404s.
The 404s came only with an older Gamemaster still running: started from
the commit before the Scoring tab (#59), then the same curl line run
again, the app menu's launcher opened the old app, whose new pages
showed a Scoring tab that answered 404 (`/scoring`, and `/api/scoring`
from three other tabs). Its Update button then said "Up to date", as
the installer had already pulled. With this change, in the same
container: the installer stopped the old app, the launcher started the
new one and the click-through passed with no 404s; and from the broken
state again, Update (git pull, colcon build) brought it to this version
and `/scoring` answered 200. Also on this computer without ROS: the page's
yellow bar on an old app, Restart quitting it, Restart on a stale new
app starting it again, and a new app taking port 8766 from an old one.
Tests in `test_upkeep.py`. The same on a fresh `ubuntu:24.04` container
(Jazzy): the curl line finished, an old app gave the same 404, Update
fixed it, and after the fixed installer the click-through passed with no
404s. A first try there found a race, now fixed: the launcher started
while the old app was still stopping (port held, not answering), took
it for a running app and left nothing open. The installer now waits
for the old app to go, and the app waits up to 5 s for a port held by
one that does not answer. Both systems then passed with the launcher
started straight after the installer. Not checked: a real desktop
window, a real webcam.

The Gamemaster opens in a window of its own, with no browser tabs or
address bar (`app_window.py`): a pywebview window if pywebview is
installed (`sudo apt install python3-webview`), or else Chromium,
Chrome, Brave or Edge in app mode with its own profile under
`~/.cache/robogame/window`. Closing that window quits the app, the same
as Quit, and Quit closes the window. With neither installed it opens a
browser tab as before. `--browser` opens a browser tab instead of the
window, and the page still works at http://localhost:8766 in any
browser while the app runs. (Checked 2026-11-04 with the tests and,
headless under Xvfb, a real Chromium app window: closing it stopped the
app, and Quit closed it. pywebview not yet tried on a desktop.)

Checked 2026-11-04: `test_setup.py`, and Quit in Chromium (Playwright)
without ROS: the app exited and the page showed the restart line. The
ROS loop (spin in 0.25 s steps until Quit) is not yet run with ROS.

Checked 2026-11-04: tests (`test_app_log.py`, `test_sim_runner.py`) and
the page in Chromium (Playwright) without ROS: the badge and pop-up for a
404, Alt+3, the tab kept for a bare URL and the red bar once the app was
stopped. Not yet run with ROS or a sim.

## The app's Setup tab

The Setup tab, first of the Gamemaster's tabs, walks through getting the
real arena going, one card a step, each checked every 2 s:

1. Build: `colcon build --symlink-install`, as the Upkeep tab runs it, or
   Skip when nothing changed.
2. Start the BLE bridge, for the number of robots switched on. Done once
   one is connected.
3. Pair controllers: Find controllers, then Pair or Connect on each.
   Done once one is ready.
4. Camera and arena size: the camera (0, /dev/video0 or a URL) and the
   arena's side in cm between the corner tags, then Start camera. Done
   once tags 1 to 4 are all seen; the picture shows under it.
5. Map robot tags: which tag is on which robot. Tags seen and not mapped
   are listed with a Map button. Done once each mapped robot is seen.
6. Assign controllers: runs arena_perception's assign_controllers for the
   robots given (the mapped ones when blank).
7. Go: the robots the console sees, each with Autonomous and Hand back.

Done steps turn green and fold away, and the next one is outlined in
blue. Each card links the tab with the rest of its controls, and a
button's error shows on its card. GET `/api/setup` gives all the checks
in one reply, with null for a part the app has not got (the console's
without ROS).

Checked 2026-11-04: tests (`test_setup.py`) and the tab in Chromium
(Playwright) without ROS or OpenCV: Skip folded Build and moved blue to
the bridge, Map mapped tag 7 to robot 1, Start camera showed OpenCV's
error on its card, and Alt+4 opened Vision. Not yet run with ROS, a
camera, the bridge or controllers.

## The app's Scoring tab: running a match

The **Scoring** tab (`#scoring`, Alt+2) is game day on one screen. It
uses the Teams tab's match timer and scores and the Vision tab's camera
and token count; it adds the arena set up on the camera picture, the
match settings, points and counts by hand, the results at the buzzer, a
CSV for each match, a self-test and a tag sheet. Nothing on it needs the
internet, and AprilTags are optional.

The camera picture fills the screen. Along its top are the tools for
placing things on it; beside it, a slim panel with pages **Box**,
**Colours**, **Score**, **Match** and **Checks**, so every setting is
changed while the picture stays in view, with no scrolling (checked at
1280 x 720 and up). Numbers are sliders: drag one, or tap its number to
type the value exactly (Enter keeps it, Escape goes back). Every change
is saved at once (`Saved ✓` flashes); **Undo** and **Redo** (Ctrl+Z,
Ctrl+Shift+Z) step back and forward through them, a slider dragged or a
box nudged counting as one step.

To set up the arena (once per room; then save it as a preset):

1. Plug the USB webcam into the computer running the app, aimed down at
   the arena, and press **Get ready** (or pick the camera in the list
   and **Camera on**). Auto picks a USB camera over a laptop's own.
2. **Floor outline** opens the Vision tab: pick **Floor**, hover over
   the arena floor and click it (any shape; see "Hover-and-click outline
   tool" below). Its corners 1 to 4 show here (1 bottom right, 2 top
   right, 3 top left, 4 bottom left, as the tag sheet names them); drag
   any numbered corner to fine-tune it, and the floor outline follows.
   If the corner tags are on the arena and seen, they place the corners
   by themselves (a dashed outline); corners placed by hand (orange)
   win over them until **Reset to tags**. With neither, the whole
   picture is taken as the arena.
3. Drag the boxes onto the real zones 1 to 3 and the bases. Click a box
   to choose it: drag it to move it, drag a corner handle to stretch
   it (the corner across stays put), drag its round knob to turn it
   (it snaps to square near 0 and 90 degrees). **+ Zone**, **+ Base**,
   **+ 2x**, **+ Decoy** and **+ No-score** add one: drag it out on the
   picture, or click to drop one there. The Box page sets the chosen
   box's name, kind, **multiplier**, **team**, turn, size and tag;
   Delete removes it. A token in a 2x, decoy or no-score area counts
   for the area, even inside a zone (areas start at x2, x0 and x0).
4. On the Colours page, open a colour, press **Sample from picture** and
   click one of its tokens: its hue becomes the token's, ±10, with at
   least 55% of its saturation and brightness. Tune it with the **Hue**,
   **Tolerance**, least saturation and least brightness sliders until
   each token has a ring. Each colour's **value** is the slider beside
   its name. **Add** a new colour by name.
5. Each token found is ringed on the picture in its colour (dashed when
   it is in no box), and each box shows its name, multiplier, count of
   each colour and points. Check them against the arena.
6. **Save preset** keeps the whole set up (corners, boxes, colours,
   values, match settings; not the camera) under a name; the **Load
   preset** list puts one back (Undo goes back again), and the Match page
   removes them. Presets are kept in `match-presets.json` beside
   `match.json`.

To run a match:

1. Press **Self-test** (the Checks page). Each line says OK, Check or
   Problem and what to do: camera on and fast enough, corners placed or
   tags seen, tokens of each colour seen (and no colour seeing hundreds
   of spots), teams signed up, timer, and the CSV folder writable.
2. Add teams by name on the Score page, or let them sign up from phones
   (the Teams tab's QR code; teams only give a name under Zones).
3. **Start**. Scores follow the camera live. **+1 / +5 / −1 / −5** on the
   Score page add or take points by hand for a team ("+N by hand").
4. **Count by hand** is the fallback when the camera cannot be trusted:
   it stops the camera's count, and each box on the picture shows − and
   + beside each colour to tap its count down and up. The scores follow
   those counts. **Back to the camera** (or the button again) hands the
   counts back to the camera.
5. At 0:00 the scores freeze and **Final results** show: teams by
   score, with the tokens in each zone at the buzzer. **Fix scores**
   unlocks them (the clock stays at 0:00) to change points or counts by
   hand, then **Lock scores**. **New match** (or Reset) starts the next
   one; points by hand go back to 0.
6. **Scoreboard** shows the clock and the teams by score, big and full
   screen, for a projector; Escape leaves it.

**Match settings** are kept in `~/.local/share/robogame_sim/match.json`
and apply at once, so the game's rules change with no code edits: the
arena's corners placed by hand (as shares of the picture, so a new
camera resolution keeps them), each box (kind, multiplier, team, tag,
size and turn), each colour's ranges, value and team, and on the Match
page the match length (also the Teams tab's timer; tap to type `mm:ss`),
token size, how many frames the counts are steadied over (each zone and
colour's median, 9 by default, so a robot passing over a token does not
take its points away), how often a CSV row is written and the printed
tag size. A box with a tag follows it while the camera sees it, from
where it was drawn; dragging it by hand stops that until **Reset to
tags**. Zones and bases that overlap count a token for the one higher
in the list.

The score under ruleset Zones is, for each team,

    sum over zones and colours of count x value x multiplier

over the zones and colours that are that team's or Everyone's, plus its
points by hand. A corner tag hidden for a moment keeps the arena's last
place.

Each match writes `~/.local/share/robogame_sim/matches/match-DATE-TIME.csv`
from Start: a row each second (and at start, pause, resume, the buzzer
and reset) with the time left, each team's score and points by hand,
each zone's count of each colour and its points, and each robot tag's
place, heading and speed when robots carry tags. The tab lists the last
30 to download.

The **AprilTag sheet** (on the Checks page) is optional: corners and
zones work without tags. It opens a printable page of AprilTags (25h9, as the camera
looks for): the four corner tags and each zone's and base's tag, labelled,
at a set size (8 cm by default; print at 100%). The default zones use
tags 10, 11 and 12 and the bases 20 and 21; change them on the tab to
match the tags on the arena.

The default values (red 3, blue 2, yellow 1, green 1; zones x1, x2, x3,
bases x1) are placeholders until the game's rules are set on the tab.
API: `GET /api/scoring`, POST `/api/scoring/settings` (any of
`match_seconds`, `camera`, `colours`, `zones`, `corners`, `min_area`,
`max_area`, `smooth_frames`, `log_seconds`, `tag_cm`), `/api/scoring/zone`
(`{"id"}` or `{"kind"}` for a new one, and any of `name`, `kind`,
`multiplier`, `team`, `tag`, `box` cm, `angle` degrees, `hand`),
`/api/scoring/zone/remove`, `/api/scoring/zone/draw` and `/zone/move`
(px on the picture), `/api/scoring/corners` (`{"points": [[x, y] px] x
4}`, or `null`), `/api/scoring/reset_tags`, `/api/scoring/undo`,
`/api/scoring/redo`, `/api/scoring/preset/save`, `/preset/load` and
`/preset/remove` (`{"name"}`), `/api/scoring/manual` (`{"on"}`),
`/api/scoring/count` (`{"zone", "colour", "delta"}` or `"value"`),
`/api/scoring/colour`, `/api/scoring/colour/remove`,
`/api/scoring/calibrate` (`{"colour", "x", "y"}` px), `/api/scoring/ready`,
`/api/scoring/team`, `/api/scoring/test`; `/api/teams/adjust`
(`{"id", "delta"}`) for points by hand; `GET /scoring/tags?cm=8` and
`/api/scoring/logs/NAME.csv`. The tab shows `/vision/stream.mjpg?clean=1`,
the picture with nothing drawn on it, and draws its own marks over it.

The sliders are `controls.js`, shared by every tab (load it as
`dialogs.js` is, then `slider({label, min, max, step, value, unit,
onInput, onChange})`); the Vision tab's settings use it too.

Checked 2026-12-02 (on-feed set up): tests (`test_scoring.py`, 19:
turned boxes holding their tokens, areas counted before zones and new
boxes named, corners placed by hand on the tagless test camera giving the
expected count and score and winning over corner tags until Reset to
tags, undo and redo with a slider drag as one step, presets saved, read
back by a fresh app and loaded, counts tapped by hand while the camera's
count is ignored, and the new routes over HTTP) and the whole suite (378
passed with OpenCV 5.1, 355 without, after #65). Clicked through in headless Chromium on the app
(no ROS) with the new **Test camera, no tags**, at 1600 x 900 and
1280 x 720 with no page scrolling: corners 1 to 4 clicked and corner 3
dragged; Zone 1 dragged onto a red token (its count and score went up),
Zone 3 turned 74 degrees by its knob, stretched by a handle and its
multiplier typed as 4; a 2x area dragged out round a yellow token and a
no-score area dropped by a click; yellow and red sampled from tokens and
red's tolerance moved by its slider, with all 7 tokens ringed; the match
length typed as 0:10, Start, live scores, the buzzer, results and the
CSV; Count by hand on and + tapped on Zone 2's blue on the picture, then
back to the camera; Undo and Redo; a preset saved, Reset to tags, the
preset loaded back; the Scoreboard and Escape; and the Vision tab's
picture quality typed on its slider, applied and put back by Defaults.
No errors in the page. Not yet run on the real arena's webcam or pucks.

Checked 2026-12-02: tests (`test_scoring.py`: settings checked, saved and
read back; count x value x multiplier by owner; points by hand freezing
at 0:00, refused after it, fixable when unlocked, cleared on reset; a
made-up 1000 px camera picture with corner tags, a zone tag and tokens
giving the expected scores (Alpha 6, Bravo 10) through the real tag and
token pipeline; calibrating a new colour by a click, drawing and moving
zones, a zone following its tag; the whole picture as the arena; the
CSV's rows and columns over a match with a pause, a late team and a
reset; the self-test on the test camera; the tag sheet; the routes over
HTTP), and the whole suite (351 passed with OpenCV, 329 without).
Clicked through in headless Chromium on the app (no ROS, test camera):
Get ready, add two teams, draw two zones and drag a third on the picture,
calibrate red by clicking a token, red to 5 and the match to 0:12,
Start, +5 and −1 by hand, the buzzer freezing the scores (24 and 19) and
refusing +5, the results screen, the 13-row CSV, the self-test, Big
screen, the tag sheet (all 9 tags found again by the detector in a
screenshot of it) and Reset; and How to play under Zones, showing the
live values and multipliers. Not yet run on the real arena, its USB
webcam, its printed tags or its pucks.

Fixed the same day: the Vision tab counted tokens on the picture after
drawing its tag marks on it, so a zone over a corner tag counted the red
dot and label as red tokens; it now counts on the picture as it came. The
test camera's tokens now all sit inside its arena.

## The app's Logs tab

The Logs tab, right of Arena editor, Robot console, Vision and Chase, shows the
app's log lines as they come, once a second. Its own tabs split them by
where they came from, and All shows them together, each tagged:

- Arena editor: each save, rename or delete, and any error it gave.
- Robot console: the console node's ROS log (robots found and gone,
  autonomous on and off), and each change asked of it.
- Teleop: the ROS log of `controller_robots` and `racing_teleop`, from
  `/rosout`, so wherever they run. Needs ROS sourced, as the console does.
- Vision: the Vision tab's camera starting, stopping and failing, and the
  ROS log of arena_perception's `apriltag_node` and `gazebo_viz_node`.
- Gazebo sim: the output of a sim started with Launch in Gazebo, read from
  `robogame_sim.log` as it grows. A new launch starts it again.
- Chase: the output of chase tests run from the Chase tab.
- App: the app's own lines (started, no ROS).

Warnings show in amber and errors in red, and a tab with errors has its
count in red. Clear hides the lines so far; Follow keeps the newest line
in view. The app keeps the last 5000 lines. `app_log.py` does this, and
GET `/api/logs?after=N` gives the lines after line N.

Checked 2026-11-03: tests (`test_app_log.py`, with the app's routes over
HTTP) and the tab in Chromium without ROS. Not yet run with ROS or a sim.

## The app's Upkeep tab

The Upkeep tab runs the repo's upkeep
jobs with a button each, one at a time, and shows their output as they
run:

- Export from Onshape: `scripts/export_onshape_arena.py`, after a yes. It
  is greyed out until the Onshape keys are in
  `~/.config/onshape/keys.env`, and the card says when the CAD model was
  last written.
- Copy arena_perception: `scripts/sync_arena_perception.sh`, from the
  ROBOGAME-2.0 folder typed in (kept for next time), or the script's own
  default when it is blank. The card says when it was last copied.
- Build: `colcon build --symlink-install` in the workspace, which both
  of the others need after them. Start the app and the sim again to use
  what changed.

Stop sends Ctrl-C, then kills the job 5 s later. While a job runs, and
after one fails, a chip in the status bar says so and opens the tab. The
output also goes to the Logs tab's Upkeep source. The jobs run from the
checkout the app is in, found from `upkeep.py`'s own place, so the app
must come from a `--symlink-install` build. `upkeep.py` does this: GET
`/api/upkeep`, POST `/api/upkeep {"job": "onshape" | "perception" |
"build", "path": ...}` and POST `/api/upkeep/stop`.

Checked 2026-11-04: tests (`test_upkeep.py`, with stand-in scripts and
the app's routes over HTTP) and the tab in Chromium without ROS: the
missing keys, a failed copy with no checkout and its chip. Not yet run
against Onshape or a real build.

## The app's Teams tab

The Teams tab signs teams up from their
phones. It shows a QR code for the sign-up page, at this computer's
address on its network, port 8767 (`--signup-port` to change it). A
phone on the same Wi-Fi (or any network, with the Public link below)
that scans it opens a page where the team types its name and how many points each token colour is worth to it, 0 to 100,
with + and - buttons, say 5 for red, 3 for blue and 1 for yellow. Sign up
sends it. The phone keeps its team's id, so scanning again shows the team
and Save changes edits it; Start a new team on the phone forgets it. Two
teams cannot share a name (case is ignored), names are at most 24
letters, and 64 teams at most.

The tab lists the teams with their points and when they signed up, with
Remove for one and Remove all teams. Token colours (red, blue, yellow at
first) are set there by CSS colour name, split by commas; teams keep the
points of the colours that stay. Teams and colours are kept in
`~/.local/share/robogame_sim/teams.json`, so a restart keeps them, and
each sign-up or change goes to the Logs tab's Teams source.

To show the sign-up code to a room without giving away anyone's picks,
Hide picks (beside Remove all teams) keeps the team names but shows each
team's points or V2 picks, and its score, as dots; Show picks brings them
back. The choice is kept in that browser, so a reload stays hidden. Show
QR code fills the screen with the code, the sign-up address and the names
signed up so far, for a projector; Esc or a click closes it.

Checked 2026-11-19: both buttons in Chromium (Playwright) without ROS,
with a phone sign-up over HTTP: the row showed dots, stayed hidden after a
reload, and the full-screen code closed on Esc.

### Rulesets and the score calculator

The tab's Ruleset picks how teams score. V1 is the points per token
colour above. In V2 the phone instead asks the team for a multiplier for
each of zones 1, 2 and 3, from the Gamemaster's multiplier choices (2x,
0x and -1x at first; each zone a different one, so at least three
choices), then a decoy colour,
worth -1 a token, and a different 2x colour, worth 2, from V2's token
colours (red, green, blue and yellow at first). Every other colour is
worth 1. Under Rules, Multiplier choices and Token colours set these;
the phones show the multipliers in the order typed, so "-1x, 0x, 2x"
puts -1x first. A team keeps its V1 points and its V2 picks when the
ruleset changes; picks whose colour is taken away are cleared.

Ruleset **Zones** takes every value from the Scoring tab's match settings
instead (token value x zone multiplier, zones and colours owned by a team
or by everyone), so a phone gives only the team's name. Under any ruleset
points can be added or taken by hand per team (POST `/api/teams/adjust`,
the Scoring tab's + and − buttons); they freeze with the scores at 0:00
and go back to 0 on Reset.

The Score calculator has a box for each zone and token colour: type how
many tokens of each colour sit in each zone (0 to 99) and every team's
score shows in the Teams list as you type, worked out as

    score = sum over zones and colours of tokens x token worth x zone multiplier

Say 2 red tokens are in zone 1 and 1 blue in zone 2. A team with red as
its 2x token, blue as its decoy, zone 1 at 2x and zone 2 at -1x scores
2 x 2 x 2 + 1 x -1 x -1 = 9. A team with red as its decoy, green as its
2x token, zone 1 at 0x and zone 2 at 2x scores 2 x -1 x 0 + 1 x 1 x 2 = 2.
Under V1 the score is each colour's tokens, all zones together, times the
team's points for it. Clear tokens empties the boxes; the counts are kept
in `teams.json` with the rest.

With ROS sourced, the teams go out on `/game/teams` (std_msgs/String,
JSON, latched, so a node started later gets them at once):

```
{"tokens": ["red", "blue", "yellow"], "ruleset": "V2",
 "colours": ["red", "green", "blue", "yellow"], "zones": ["1", "2", "3"],
 "multipliers": [2, 0, -1], "counts": {"1": {"red": 2}, "2": {"blue": 1}},
 "teams": [{"name": "Bolt", "points": {"red": 5, "blue": 3, "yellow": 1},
            "picks": {"zones": [2, -1, 0], "decoy": "blue", "double": "red"},
            "score": 9, "updated": 1793979630.5}]}
```

`score` is null for a team with no V2 picks under V2.

Only the sign-up page and `/api/signup` (GET for the ruleset, colours,
multipliers and a team, POST `{"id", "name", "points"}` under V1 or
`{"id", "name", "picks"}` under V2) are open to the network; the
Gamemaster itself still answers only this computer. The Teams tab uses
GET `/api/teams`, GET `/api/teams/qr.svg` and POST
`/api/teams/tokens`, `/api/teams/rules` (`{"ruleset", "multipliers",
"colours"}`), `/api/teams/counts` (`{"counts": {zone: {colour:
count}}}`), `/api/teams/remove` and `/api/teams/clear`. The QR
code is made by `qr.py`, so nothing more needs installing.

Checked 2026-11-06: tests (`test_teams.py`: the QR code matches the
python qrcode package module for module, the sign-up rules, and a phone
sign-up over HTTP showing on the tab), opencv decoding the QR codes, and
both pages in Chromium (Playwright) without ROS, the sign-up page at
phone size. The `/game/teams` topic is not yet run with ROS, nor the
page on a real phone.

Checked 2026-11-19, rulesets: tests (`test_teams.py`: V2 sign-up rules,
both worked examples above scoring 9 and 2, V1 scoring, saving), and in
headless Chromium without ROS a phone-size V2 sign-up showed on the tab,
where typing the tokens into the calculator gave 9.

Checked 2026-11-19, no repeats: tests (`test_teams.py` refuses a
multiplier used twice and the same colour for decoy and 2x), and in
headless Chromium on the phone page: tapping a picked choice again
clears it, and picking a multiplier another zone has (or the colour the
other token has) moves it, clearing the old pick.

### Phone view: the live arena on team and spectator phones

Once a team signs up, its phone turns into a live view of the arena
(`/live` on the sign-up server); scanning the QR code again goes straight
there, and **Change team name or picks** goes back to the form. The
Teams tab's **Phone view** card has a second QR code, for spectators
(`/watch`): the same view with no sign-up and no team.

The card picks what every phone shows:

- **Phones show**: a **Drawn map** (the arena from the Scoring tab's
  match settings: floor outline, zones and bases, with the tokens and
  robots the overhead camera finds, in cm) or **Live video** (the
  camera's clean picture, with the same labels drawn over it).
- Four switches on the **Everyone** row: **Tokens**, **Own robot** (the
  Robot outline on the Vision tab whose team is this team), **Other
  robots** (CPU robots and other teams') and **Scores**. Each team, and
  the spectators as one group, has its own row where each label can be
  **On**, **Off** or **Same** (follows the Everyone row). Spectators have
  no robot of their own.

A switch reaches the phones at once: each phone holds one event stream
(`/api/live/events?id=<team id>`, server-sent events) and the server
sends it a new view when a switch flips, and otherwise only when the
arena or scores change. What a switch hides is left out of what that
phone is sent, not just hidden on the page. The match clock shows at the
top of every phone.

The Gamemaster PC may be slow, so the phones share the work: the map is
built at most 4 times a second however many phones watch, and the video
is one picture, 480 px wide, JPEG quality 55, at most 6 a second,
encoded once for every phone (`/live/video.mjpg`, sent only while Live
video is picked). The code is in `phone_view.py`; the page is
`live.html`.

The tab sets it all with POST `/api/teams/phone`: `{"mode": "map" |
"video"}`, `{"show": {label: true | false}}` for everyone, or `{"team":
<team id> | "spectator", "show": {label: true | false | null}}` for one
row (null is Same). It is kept in `teams.json` under `phone`, and the
tab's state gains `phone` and `watch_url`. GET `/api/teams/watch-qr.svg`
is the spectators' QR code. A phone can also read its view once at
`/api/live?id=<team id>` (no id: a spectator's).

Checked 2026-12-06: tests (`test_phone_view.py`: the switches for
everyone, per team and for spectators, with overrides winning, null
going back, kept over a restart and dropped with their team; bad
switches refused; what each phone is sent; the map from the Vision tab;
the pages, the join code through the tunnel, and a switch reaching an
open event stream within 2 s; the video made 320 px wide from a 1280 px
frame, once per camera frame), the full suite in the robogame distrobox
(470 pass), and live without ROS: the Gamemaster with the test camera,
a team's phone and a spectator's at 390 x 844 in headless Chrome
(Playwright) beside the Teams tab. Turning Tokens off for everyone took
them off both phones in under 50 ms, Scores off for spectators hid them
on the spectator's phone only, and Live video showed the 480 px picture
on the team's phone within 0.2 s. Not yet tried on a real phone or with
robots on the Vision tab.

### Phones on any network: the Public link

A phone on mobile data, or on another Wi-Fi, cannot reach this
computer's own address. Tick **Public link, for phones on any network**
under the QR code and the Gamemaster starts a Cloudflare quick tunnel
(`cloudflared tunnel --url http://localhost:8767`): free, no account, no
router setup. A few seconds later the QR code changes to
`https://<random words>.trycloudflare.com/?code=<join code>`, which works
from any phone with internet. The Wi-Fi address still works too and is
shown under the switch. Untick it (or quit the Gamemaster) to close the
link.

Since that address is open to the whole internet, every request that
comes through the tunnel must carry the join code, 6 letters and numbers
made fresh each time the link starts, so an old link or a guessed
address gets "This sign-up link has run out". The tunnel still reaches
only the sign-up page and `/api/signup` and the live view below, and the
64 team cap stays. The
switch is POST `/api/teams/public {"on": true | false}`; the tab's state
gains `public`, `public_up`, `public_note` and `lan_url`.

It needs `cloudflared` installed once. On Ubuntu (x86-64; use
`cloudflared-linux-arm64.deb` on a Raspberry Pi or other ARM board):

```
curl -L -o /tmp/cloudflared.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
sudo dpkg -i /tmp/cloudflared.deb
```

Without it the switch says "cloudflared is not installed". Quick
tunnels are meant for testing: Cloudflare gives no uptime promise, and
the address changes on every start, so put the QR code up after
switching it on.

Checked 2026-11-19: tests (`test_teams.py`: with a stand-in
`cloudflared` the QR address becomes the tunnel's with the code; through
the tunnel a missing or wrong code gets 403 and the right one 200, the
Wi-Fi address needs none, and stopping the link turns its code away; a
missing `cloudflared` is reported), and the tab and the sign-up page in
headless Chromium without ROS. Not yet run with the real `cloudflared`
or a phone on mobile data.

### Match timer and How-to-play screen

The Teams tab includes a **Match timer** with Start, Pause and Reset
controls, a configurable match length (default 2:00, presets 1:00 to
5:00 or custom `mm:ss` / seconds from 10 s to 60 min, kept in
`teams.json`), a Web Audio countdown tick for the last 3 seconds and
time-up buzzer at 0:00 (armed on Start, with a **Sound: On / Muted**
toggle saved in browser `localStorage`), and a **Big screen**
full-screen clock and scoreboard view (`Esc` to close). When the
countdown reaches 0:00, scores freeze: the Score calculator locks,
`/api/teams/counts` refuses edits, and phone sign-up pick edits are
blocked until the timer is reset. To count tokens by hand after the
buzzer, toggle **Unlock to enter final counts** in the frozen banner
(or in the Big screen overlay): the clock stays at 0:00 and phone picks
stay locked while the Score calculator accepts edits, and it can be
re-locked at any time before resetting. The timer state also shows as a
chip in the Gamemaster's top status bar while running, paused, finished
or unlocked for final counts, and goes out on `/game/teams` under
`timer`. The overhead camera's token count (Count tokens, Vision tab)
freezes too at 0:00: new camera counts are ignored until you unlock final
counts (then the camera feeds the score again) or reset the timer. Control it via POST `/api/teams/timer` (`{"action": "start" |
"pause" | "reset" | "unlock_counts" | "lock_counts", "duration": ...}`).

The **How to play** tab (`#howto`, also linked from the Teams
tab's Rules card) gives short, visitor-friendly instructions for the V1,
V2 and Zones rulesets (Zones shows the Scoring tab's live token values and
zone multipliers): the goal, PS4/PS5 robot controls, how tokens score
(`token value x zone multiplier` in V2, points per colour in V1), and
the live match length from the Teams tab. Its **Big screen** button
expands the guide for a projector or TV (`Esc` to exit).

Checked 2026-11-28: tests (`test_teams.py` and `test_shared_gamemaster.py`:
duration parsing, start/pause/resume/reset lifecycle, score freezing at
0:00, unlock/re-lock for final count entry with phone pick edits still
blocked, `/api/teams/timer`, `/api/app` timer chip state, and `/howto`
page content).

Checked 2026-11-30: after joining with the camera token count (#53), tests
(whole suite, 252 passed; new test that camera counts freeze at 0:00, feed
again when unlocked, and resume after reset). The browser checks could not
run here (no Playwright).

## The app's Gazebo tab

The Gazebo tab, last of the Gamemaster's tabs, shows the running Gazebo
world in the app, so no Gazebo window is needed. It asks Gazebo over
gz-transport for the world's scene (each model, link and visual with its
shape, colour and mesh) and draws it with three.js, then moves each part
as Gazebo sends out its poses (up to 60 times a second). Drag to turn the
view, right-drag to move it, wheel to zoom; Top view and Angled view
frame the arena, and Follow keeps a robot in the middle. A robot spawned
later shows up within a second.

The bar over the view gives the world's name, whether it runs or is
paused, its sim time and how fast it runs against real time, with:

- Play and Pause, and Step for one physics step while paused.
- Reset, which puts each robot and token back where the tab first saw
  it. It is not Gazebo's own reset: that goes back to the world file,
  which takes away the robots spawned after the world started.
- An arena list with Start sim and Stop sim: Start launches
  `sim.launch.py` on that layout with `gui:=false fpv:=false`, so it
  runs with no Gazebo window and shows here. A sim started from the
  Arena editor shows here too.

Gazebo still has to be installed. When it is not, the tab says so and
how to get it (the installer's Install Gazebo, or
`sudo apt install ros-lyrical-ros-gz`). When Gazebo is there but its
Python bindings are not (the app was started without ROS sourced), it
says that instead. With no world running it says how to start one.

Routes, in `sim_view.py`: GET `/api/gazebo` (installed, connected,
world, paused, sim time, real time factor, scene number, the sim's
state), GET `/api/gazebo/scene`, GET `/api/gazebo/poses`, GET
`/api/gazebo/mesh?uri=URI` (.stl, .dae and .obj files the scene names,
nothing else) and POST `/api/gazebo/control {"action": "play" | "pause"
| "step" | "reset"}`.

Checked 2026-11-19: tests, and against `gz sim -s` (Gazebo Jetty 10.6,
headless) on the default layout with robot_1 spawned over gz-transport.
The tab drew the arena's 189 STL modules, the walls, tokens and the
robot in headless Chromium; a pose set in Gazebo showed in
`/api/gazebo/poses` within 1 s; Pause, Step and Play changed the
world's paused state; Reset put robot_1 back at its spawn spot and kept
it in the world; and with no Gazebo the tab showed the install message.

## The app's Vision tab

The Vision tab (`#vision`) shows the arena camera live, with the AprilTags
it finds drawn on: corner tags 1 to 4 in red, robot tags in amber, each
with its place in cm, and the arena's outline in blue. Beside it, a plan
of the arena puts each tag where it is and points each robot tag the way
it faces, and a table gives every tag's px, cm and heading (degrees, 0
along +x, counted towards +y). Tags not seen for 1 s drop off.

Pick the camera from the list and press Start. The list has the cameras
connected (on Linux each `/dev/video` device that gives pictures, by the
name the camera gives itself; ↻ looks again after plugging one in), the
test camera, and Other for an `http://` or `rtsp://` URL. The app then finds the tags as
arena_perception's `apriltag_node` does, with the same tag family and
detector settings and the same cm mapping from the corner tags, and
publishes them on `/arena/tags` in the same JSON with `yaw` added, so
anything reading that topic works as before. Run one or the other, not
both, since only one program can hold the camera. While `apriltag_node`
holds it, the tab shows its tags from `/arena/tags` with no picture.

Settings, changed while it runs: the arena's side (112 cm, as the node
has it), how far the corners are pushed out from the corner tags (40 px,
its `resize_parameter`), the detector's threshold windows and smallest
tag, the camera's size and frame rate (defaults to 1280×720 at up to
60 fps, asking USB cameras for MJPG before size and rate so they are not
capped at ~10 fps in YUYV), the picture quality, and what is
drawn, each a slider with its number tapped to type it (as on the
Scoring tab), then Apply. Camera frames are read on their own thread
keeping only the latest frame, while tag detection and token counting run
on a separate worker thread at their own pace so the live feed stays
smooth and shows the measured camera and vision fps on the tab. Save
picture downloads the frame. `test` draws
a made-up arena with tag 5 going round, for trying the tab with no
camera; `test-notags` (Test camera, no tags) a skewed board with tokens
and no tags, for setting the arena up by hand. Corners dragged by hand on
the Scoring tab are used here too, and turn the floor outline into that
rectangle.

Checked on 2026-12-06: `test_vision.py` verifies MJPG is requested before
size and fps and that the reader thread keeps delivering frames at full
rate while slow vision work runs on the worker thread; live Vision tab
checked against a running Gamemaster server for the fps readout and
smooth MJPEG feed.

Needs OpenCV with aruco (`sudo apt install python3-opencv`); without it
the tab says so and still shows `/arena/tags` (and `test-notags` still
renders through Pillow for trying the outline tool). `vision.py` does this:
GET `/api/vision` (state, tags and outlines), `/api/vision/cameras`,
`/vision/stream.mjpg`, `/vision/frame.jpg`, POST `/api/vision` (settings),
`/api/vision/start`, `/api/vision/stop`, `/api/vision/outline/preview`,
`/api/vision/outline/click`, `/api/vision/outline/snap` and
`/api/vision/outlines`.

### Hover-and-click outline tool

The Vision tab sets up the arena floor (any shape, not only four corners),
zones, bases, tokens and robots with one hover-and-click tool
(`vision_outline.py`). Moving the cursor over the live feed previews the
surface underneath with a fast colour-and-edge flood fill (a few ms on
CPU). Clicking refines the region with a MobileSAM-class ONNX model on CPU
when weights (`mobilesam_encoder.onnx` and `mobilesam_decoder.onnx` in
`ROBOGAME_SAM_DIR` or `~/.local/share/robogame/models`) are present and
finish within the time budget, and falls back to the fast outline if the
model is missing or slow. Every point on the outline can be dragged (double-click
an edge to add a point, right-click or Shift-click a point to remove it),
and one tap snaps the outline to an oval or a rectangle. Outlines save to
`match.json` immediately and sync a floor outline to `hand_corners` so
existing Scoring and Vision views keep working.

Checked on 2026-12-06: `test_vision_outline.py` covers the fast outline on
a sample image (oval floor, rectangular zone, small token), the MobileSAM
fallback paths (missing weights, timeout, error) and working refiner hook,
snap to oval and rectangle, migration from `hand_corners`, and a live
server round-trip (start `test-notags`, hover preview in ~4 ms, click
refine, drag point, snap to oval, reload from `match.json`). The Scoring
tab's click-the-corners mode is gone: its **Floor outline** button opens
this tool, and `test_vision_outline.py` checks that dragging a corner there
turns the floor outline into the new rectangle and keeps the other
outlines. No browser on the test machine, so the page itself was checked
for script errors with `node --check`, not clicked through.

### Floor lock: outlines stay put when the camera is nudged

When the floor or any other outline is saved, the tab keeps a small grey
copy of the picture (480 px across) as the reference
(`floor_lock.py`). About once a second, not every frame, so a slow PC
keeps up, the live picture is matched to it and every outline and the
arena's corners are moved to follow, so the zones and the cm mapping
stay on the real floor. No AprilTags are needed. It tries, in turn:

1. **Picture features**: ORB corners matched between the two pictures
   and a homography fitted with RANSAC (needs OpenCV; about 2 ms).
2. **Edges**, the backup: the pictures' edges lined up by phase
   correlation, trying turns of up to 8 degrees (numpy only; about
   40 ms). It also works on plain walls where ORB finds too little.
3. **Corner tags**, optional: if tags 1 to 4 were in view when the
   reference was taken and are now.

A match that moves the picture by more than a quarter of its size, flips
it, or grows or shrinks the floor by more than about half is thrown away.
If nothing matches, the last good place is kept. The move is always
worked out from the reference, never added up frame to frame, so it does
not drift. What is saved in `match.json` stays where it was drawn; the
tab, the Scoring tab and token counting use the moved places. Saving an
outline again (or dragging the corners on the Scoring tab) takes the
picture as it is then as the new reference. The reference is kept beside
`match.json` as `floor-reference.npz`, so the lock holds over a restart.

A badge by the picture says **floor locked**, **following ... moved N
px**, **lost: outlines held**, or **off**. The Settings card's Floor lock
part turns it off, sets how often it looks (0.2 to 30 s, default 1 s), and
whether the corner tags may step in.

Checked on 2026-12-06: `test_floor_lock.py` turns and slides a made-up
arena picture (up to 4.5 degrees and 18 px) and checks the floor and zone
points land within 3 px of where they went, by features (with OpenCV) and
by edges (without); that a lost match keeps the last place and the tags
take over; that new outlines take a new reference and a saved one is
loaded on restart; and that the Vision tab gives moved outlines and
corners while the saved ones stay put. Run with and without OpenCV. Also
run through the tab's real camera and worker threads with a fake camera
nudged 15 px and 2 degrees part way: the zone followed within 1 s, to
0.2 px. Not yet nudged on the real arena camera.

### Counting tokens from the camera

The Vision tab's Tokens card counts the coloured pucks in each zone
(`token_count.py`). With the four corner tags in view, the picture is
flattened to a top-down arena at 4 px to the cm. Each colour is a hue,
saturation and value range (red wraps round hue 0); blobs of token size
(2 to 25 cm squared by default) are counted in the zone rectangle their
centre is in. Zones are `[x0, y0, x1, y1]` in cm from the arena's top left
corner, three strips by default. Colours, zones and sizes are edited on the
card and apply at once, and are saved with the Scoring tab's match settings
(`match.json`), which hand them back at the next start. White rings
and per-zone totals are drawn on the live picture, a red ring is a token
outside every zone, and the card lists the counts. If a corner tag is hidden
for a moment the arena's last place is used.

Press Count tokens, then tick "Count from the overhead camera" in the Teams
tab's score calculator. The counts then replace the typed ones and the
scores follow. Typing any count in the calculator (or Clear tokens) turns
the camera off again, so typed counts always win; it starts off after every
restart. API: `/api/vision/tokens` (colours, zones, min_area, max_area,
on) and `/api/teams/counts_from` (`{"source": "camera" | "manual"}`).

Checked 2026-11-30: tests (`test_token_count.py`: counts by colour and zone,
red across hue 0, size limits, calibration checks, camera counts into V1
and V2 scores, typing overriding the camera, the test camera end to end).
Not yet tuned on the real arena camera or its pucks.

Checked 2026-11-04: tests (`test_vision.py`: cm mapping and heading, the
test camera end to end, the routes and stream over HTTP) and the tab in
Chromium, light and dark, on the `test` camera without ROS, at 20 fps.
Not yet run on the real arena camera or with ROS.
The camera list checked the same day: tests on a made-up `/sys` folder,
and in Chromium, picking Test camera and Other.

### Robots without tags

The Vision tab can follow robots with no tags or colours on them (`robot_track.py`,
no training). Clear the arena and press **Learn empty floor** (12 frames
are averaged into a background picture). Then every **Robot** outline the
gamemaster clicked with the outline tool starts a track with that
outline's name. Each frame, robot-sized blobs (6 to 40 cm long) inside the
floor outline that differ from the empty floor are found on a shrunken
picture, 10 times a second at most (`track_fps`), and each track takes the
blob nearest to where its speed says it should be, so two robots crossing
keep their names. A robot hidden for half a second or so carries on at its
speed and is found again. Heading is the blob's long axis, pointed the way
the robot travels; standing still it keeps the last heading, and a round
blob gives it from travel alone. Driving backwards reads as turned round.
The plan draws each robot with a heading arrow, and the match CSV
(`scoring.Scoring.sample`) gets `robot NAME x_cm / y_cm / heading_deg /
speed_cm_s` columns. Learn again if the camera is moved or the light
changes a lot (the floor lock moves the outlines, not the learned floor).

Checked 2026-12-06: pytest (a crossing pair keeps names, heading from motion,
blobs found on made-up pictures, the CSV columns). Not yet tried on the real
camera or a driving robot.

#### CPU or team, and names put back

Each robot knows whether it is **CPU** (it drives itself) or a team's (a
player drives it) (`robot_ids.py`). Give each **Base** outline an
**Owner** first: CPU, a team signed up on the Teams tab, or nobody. A base
with no owner takes the team of the Scoring tab's Base zone under it, if
it has one (the Teams tab itself has no way to mark bases). Then clicking
a robot with the Robot tool registers it: its starting base is the Base
outline under it, and it takes that base's owner as its side (else Team).
Its **Side** and **Robot no.** (its Bluetooth number) can be changed in
the box under the feed. A robot clicked off every base starts on the one
base its side owns, if there is just one.

Tracking can still lose a robot (hidden for over 1.5 s) or mix two up
(they came within 12 cm of each other). Those robots read **unsure**, and
their names are put back:

1. **By base.** A robot in doubt whose starting base holds just one blob
   is that blob (before a match, or when the robots are put back).
2. **By wiggle.** A CPU robot in doubt with its Robot no. set is turned
   left and right for 0.3 s each way (as Connect robots does, through its
   drive command) and the blob that turned 10° or more in place, while
   moving under 6 cm, is it. Two blobs turning about as much means it
   cannot tell, so it tries again 5 s later. Team robots are never
   wiggled: a player is driving them.

When one of two robots that touched is put right, the other is put right
with it. The feed draws each tracked robot with its name and side (CPU
in blue, teams in amber, dashed while unsure). The robot table and the
plan show the same. The match CSV gets `robot NAME side` (CPU or the
team) and `robot NAME id` (tracked, base, wiggle or unsure) columns.

Checked 2026-12-06: pytest (`test_robot_ids.py`: a robot clicked on a base
takes its owner, a side set by hand wins, the Scoring tab's Base zone owns
a base with no owner, touching then parting puts both in doubt, a robot
hidden too long is lost, bases give back names, the tracker swaps two
back, the wiggle match on blob lists and on made-up pictures, and two
robots swapped on made-up pictures recovered by base and by wiggle with
the CSV columns). Also the Vision worker running live on a scripted
camera at 30 fps (two robots registered, swapped, and recovered by base,
then by a wiggle through a stand-in drive). Not yet tried on the real
camera or real robots, or the page in a browser.

## Real robots placed by the camera

To make a real robot autonomous, the console needs its place. Each real
robot carries an AprilTag; say which on the Vision tab's Robot tags box
(tag, robot number, and a turn in degrees if the tag is stuck on facing
another way than the robot). From then on, every time the tag is seen on
`/arena/tags` (from the Vision tab's camera or from `apriltag_node`), the
app publishes that robot's place on `/model/robot_N/odometry`, as the sim
does, so the Robot console shows it on the arena and its Autonomous button
works for a robot the BLE bridge has found. The map is kept in
`~/.local/share/robogame_sim/tag_robots.json`.

The camera's cm, from the top left corner (tag 3) with y down the picture,
become m on the arena with its middle at 0, 0 and y up the picture:
`x = (x_cm - side/2) / 100`, `y = (side/2 - y_cm) / 100`, side being the
Vision tab's arena side, so set that to the real arena's. A robot faces
the way its tag's top points. A robot whose odometry another node
publishes, such as the sim's, is left to it and shows as such.

The console's Perception nodes box runs arena_perception's programs as a
terminal would: `autonomy_node` (drives robot 1 to the goal typed there,
sent on `/robot_1/goal`, from robot 1's odometry, so from the camera
once its tag is mapped) and `gazebo_viz_node` (the tags as markers), each
with Start and Stop. It also shows `controllers.yaml`, which PS4
controller drives each real robot under `robot_control.launch.py`: set or
remove a robot's address there, or press Assign by button, which runs
`assign_controllers` with the robots given; its prompts show in the box.
The file is the package's own (the source copy with a symlink install),
read again each second. `perception.py` does both: GET and POST
`/api/tag_robots`, GET `/api/perception`, POST
`/api/perception/<node>/start|stop`, `/api/perception/goal`,
`/api/perception/controllers` and `/api/perception/assign`.

Checked 2026-11-04: tests (`test_perception.py`: cm to arena poses and
headings, the tag map, odometry out with a stand-in node, left alone when
the sim has the topic, controllers.yaml read, checked and written, the
nodes run with a stand-in `ros2`, the routes over HTTP) and both boxes in
Chromium with the app's answers stood in. Not yet run with ROS, the real
camera or real robots.

## The app's Chase tab

The Chase tab (`#chase`) runs the chase tests and shows their scores, so
there is no need for a terminal to try a change to the hunter:

- 2D chase runs `chase_sim` (see Chase another robot) on the layouts
  picked, against the targets ticked, for so many seeds and seconds. A
  table gives, for each target, how many runs reached it, how soon on
  average, the share of time with it after, the longest it was stuck and
  how often it was blocked; Every run has each run's line. It needs no
  ROS or Gazebo, and a run takes a second or two.
- Gazebo chase suite runs `scripts/gazebo_chase_suite.sh` on the
  scenarios ticked, so many at once, each capped at so many seconds of
  sim time. Each scenario's row fills in as its run ends, with
  `gazebo_chase_score.py`'s numbers: when it reached robot 2, how high it
  got, falls, worst tilt, longest stall, how often it freed itself, and
  any notes on the tower's legs and the slots. It needs ROS sourced and a
  `colcon build --symlink-install` (the scripts are found from the
  package's real path), or `ROBOGAME_SCRIPTS` set to the scripts folder.
  Results go to `robogame_chase_suite/` in the temp folder.

Each has Stop, which for the suite ends the sims it started too (their
launch ids are kept in `.launches` there), and quitting the app stops
both. Their output shows under Output and on the Logs tab's Chase tab.
`chase_runs.py` does this: GET `/api/chase`, POST `/api/chase/2d`,
`/api/chase/gazebo` and `/api/chase/stop`. `chase_sim --json` prints one
JSON line a run for it.

Checked 2026-11-04: tests (`test_chase_runs.py`: real 2D runs, the suite
and its scoring and Stop with stand-in scripts) and the tab in Chromium
without ROS, 12 2D runs on default and mazetest. The Gazebo suite from
the tab is not yet run with ROS.

## A robot for every controller

The editor's Test it command, for the sim only:

```
ros2 launch robogame_sim sim.launch.py layout:=NAME robots:=1,2 chase:=1,2 \
    controller:=hotplug drive:=2
```

Robot 1 chases robot 2, and the first controller connected drives robot 2.
Every controller connected after it gets a robot of its own, numbered on
from the highest there (3, 4, ...), spawned on open ground facing somewhere
it can drive, with racing controls and wheel steering from that
controller's own motion sensor. A controller that drops and comes back
drives the same robot again; its robot waits where it stopped. 4 shows
FPV on robot 2, and F3 looks through robot 3's camera.

`controller_robots` does this. It finds each controller by its Bluetooth
address and reads its `/dev/input/jsN` itself, publishing `/robot_N/joy`
as `joy_node` would: `joy_node` picks a controller by index or by name, and
every DualSense has the same name.

Virtual pads are left out while a real controller is connected or has
driven: Sunshine makes an X-Box pad for a Moonlight stream, and Steam Input
a copy of a controller already there, so each would otherwise spawn a robot
nobody holds. One drives while it is all there is, and a real controller
connecting later takes over its robot. A pad counts as virtual when the
kernel has it under `/sys/devices/virtual` with no Bluetooth address, so
Bluetooth LE controllers, which come through `uhid` too, still count.

This is not in the editor's Run it command, which stays as the real arena
runs. There `robot_control.launch.py` binds each controller to the robot
`controllers.yaml` gives it, on the same `/robot_N/joy` and
`/robot_N/cmd_vel` topics, and hotplug would bind them in the order they
connect instead. With `real:=true`, `controller_robots` binds controllers
to real robots from the robot console instead (see Robot console).

Checked on 2026-11-04 without ROS, which this machine lacked:
`test_controller_robots.py` checks which program runs each robot's
controls and which topics count as real robots, and `controller_robots`
run with `real:=true` against stand-ins for ROS found robots 2 and 5 by
their `cmd_vel`, started `controller_input` for a controller given robot
5, swapped it for `racing_teleop` when its controls were changed, and
refused to add or remove robots. A new test in `test_robot_console.py`
gives a controller to a robot with no pose and changes its controls
through the page's API; it needs ROS, so it was not run here. Not yet
tried with real robots.

Checked headless on 2026-10-16 on a layout with ramps stacked on a 1"
platform up to a 2" one: a DualSense was bound to robot 2 with its motion
sensor; a virtual gamepad made through `/dev/uinput` spawned robot 3, drove
it about 2 m on R2, dropped, and drove robot 3 again on coming back; robot
1 came down the ramps to robot 2 on the floor and stopped 0.25 m away, and
after robot 2 was moved onto the 2" platform, climbed both levels (height
0.071 m) and stopped 0.23 m from it. F and 3 put the view on robots 2 and
3, and Ctrl-C stopped every process, robot 3's included.

Before it sets off, the hunter stows its arm: shoulder straight up, elbow
folded back over the chassis. It sends `+` and `X` on
`/robot_N/arm_command` one a tick, as the BLE bridge takes them, and holds
still until the arm is up. In the sim it sees that on
`/robot_N/joint_states`, in about 2 s; on a real robot it sends all 72
steps, which take 3.6 s and leave both servos at 180 degrees from wherever
they were. Stowed, the arm cannot catch on a wall as the hunter turns, and
its footprint is just its body, 10 by 7 cm with the wheels. It stows it
again whenever it starts tracking after losing a pose, in case the robot
was restarted, and `stow_arm:=false` leaves the arm alone.

It always heads for the target. When the way is clear it drives straight
at it, aiming where the target will be by the time it gets there. That
comes from the target's speed and turn rate, so a robot driving an arc is
led round the arc, and never more than `lead_time` (0.6 s) ahead, so it is
not sent off after a guess. Once it has caught up it adds the target's
speed to its own so it keeps pace, fading that out over the last 2 cm. It
stops with its front `clearance` (3 cm) short of the target: 0.13 m between
centres from behind or beside it, 0.23 m head on to an arm that is out. In
the sim it reads where the target's arm is from its `joint_states`; on the
real arena it takes the arm to be out. If the target comes closer it holds
its ground facing it, rather than backing off, and when the target circles
it, it drives after it rather than turning on the spot. If either pose is
older than 0.5 s, it stops.

The hunter knows the arena's terrain and plans its way to the target
(`terrain.py`). At start up it builds the arena from the same layout as the
sim (see Arena layouts below; `layout:=cad` reads
`models/robogame_arena_cad/model.sdf` instead) and turns its collision
geometry into a height map on a half inch grid. On a layout every module
edge is on that grid, so the middle of every gap between two modules is a
cell centre. The steps, walls, platform and ramp sides and the edge of the
floor, are found on a raster four times finer, so each cell knows how far
it is from the nearest wall and the nearest drop to a couple of millimetres.

- Where it has 6.3 cm to any wall, it can turn on the spot.
- Where it has less, down to 4.5 cm either side, it can still drive
  through lined up with the gap, along the grid or a diagonal, if its body
  fits that way round. A 4.5 inch gap at the end of a wall, or the 4 inch
  strip between a wall and the edge of the floor, is a way through, where
  before only gaps it could turn in were.
- A drop, the edge of the floor or of the platform it is on, only has to
  stay clear of its wheels, so the ends of its body may hang over it.
- On and within 7 cm of sloped ground it may only drive within 15 degrees
  of the slope, so it lines up before a ramp and goes straight up or down
  it, at least `ramp_speed` (0.15 m/s) either way so it does not stall on
  the steep top. Each ramp near it counts on its own: on a one module
  landing where one ramp comes up from one side and the next goes on up
  from another, as on the tower in test4, it drives along either, and once
  its body is clear of a ramp it may drive across the ramp's top edge. The
  ramps round it used to be averaged into one diagonal, which left such a
  landing, and so everything above it, out of reach.

Whenever it cannot drive straight at the target, it plans with A* over the
cells and, in the narrow ones, the way it faces. A plan can step sideways
into a lane beside it, a cell over in six along. It then pulls the path
straight, but never closer to a wall than the plan went, so a shortcut does
not shave a corner. It curves round corners in the open, no faster than
it can turn onto the curve, so it does not swing wide into a wall beside
it. At a corner where the next leg goes into a gap too narrow to turn in,
or up or down a ramp, it stops, turns to line up, and drives in, as a
player would. It stops back along the line of that leg, up to 5 cm short
of the corner, where it has the most room to turn, since the corner is
often right at the edge of where it can: stopping a centimetre wide of it
there would leave it unable to turn. Lined up in such a gap it plans as
lined up the way it faces, from the gap's cell beside it when a few
millimetres off a diagonal put it in one only lined up along the grid, and
keeps going the way it is unless backing out is 20 cm shorter, rather than
switching back and forth. It backs out when the target goes the other way,
heads for a point 12 cm on
along the gap so it eases back to the middle, and straightens up only
gently as it goes. Where it would creep a wheel over an edge doing that,
it turns where it stands instead, and where only a drop, not a wall,
stops it turning, as in a corner of the floor, it pivots slowly. It slows to `narrow_speed`
(0.15 m/s) in narrow gaps and a little near walls. If it has been pressed
against something for a second, or got nowhere for three, it backs off or
pulls forward for half a second, the other way the next time, but never a
way that would leave it over an edge. A target it
cannot get to, on a platform no ramp leads to, it waits for at the nearest
place it can turn. Where the way to the target goes round, it is as far
away as the way round, so a hunter on a ramp right under a target on the
platform above keeps climbing rather than stopping there as if with it. A
step takes about 3 ms, 25 ms at worst on a maze.

Try it without Gazebo:

```
python3 -m robogame_sim.chase_sim mazetest default --seeds 4
```

`chase_sim` runs `Chaser`, the steering `chase_node` uses, in a 2D stand-in
for the sim: both robots accelerate like the light robots they are, pose
noise and a tick of latency included, and a move is refused when the body
would hit a wall or a step or put a wheel over a drop. The target drives
itself still, wandering the arena, orbiting a spot, circling the hunter,
running from it or like a person on a joystick, and each run reports how
soon the hunter reached it, how much of the time after it stayed within
6 cm, and the longest it got nowhere while not with the target.

Checked on 2026-10-17. In `chase_sim`, 6 runs of 40 s for each kind of
target on each of seven layouts (the default, a flat floor, a maze and four
layouts with ramps, towers and walls), against the chase as it was before:

| | Before | Now |
| --- | --- | --- |
| Runs the target was reached in, six layouts | 155 of 216 | 216 of 216 |
| With the seventh | | 252 of 252 |
| Longest the hunter got nowhere | 40 s, the whole run | 3.5 s |
| Moves refused, body or arm against something | thousands a layout | tens |
| Planning a step, average | 2 to 14 ms | 1 to 4 ms |

Before, the hunter's arm caught on walls as it turned and it never found
the 4.5 inch gaps it could only drive through lined up, so in the maze and
walled layouts it mostly sat stuck from the start.

Headless in Gazebo, robot 2 driven by a script, robot 1 hunting it. With
it is the time after first reaching it that its front was within 6 cm:

| Layout | Robot 2 | Reached | With it | Longest stall |
| --- | --- | --- | --- | --- |
| default | circling robot 1 | 2.3 s | 100% | 0.2 s |
| default | joystick-like | 2.4 s | 100% | 0.2 s |
| maze | to the far room, up the 4 inch strip by the floor's edge | 9.8 s | 100% | 1.5 s |
| maze | joystick-like, two runs | 9.4, 11.1 s | 100, 99% | 1.7 s |
| maze | wandering | 8.2 s | 100% | 1.6 s |
| maze | running away | 10.0 s | 100% | 1.6 s |
| ramps and walls | wandering | 3.6 s | 85% | 1.6 s |
| ramps and walls | joystick-like | 3.6 s | 98% | 0.8 s |
| ramps, towers | wandering | 3.4 s | 100% | 0.9 s |

In every run the arm was up within 2 s and stayed there (shoulder +1.57,
elbow +1.48 rad). The maze runs also found three ways the hunter could end
up over the floor's edge in a corner, which the 2D stand-in had not shown,
and each is now guarded against.

Checked again on 2026-10-18 on test4: a tower in the middle with a ramp
spiralling up its outside, one module wide with a drop on the outer side,
four legs turning on one module landings, up to its 8 inch top; round it a
box of walls with an 8 inch gap in the middle of each side and, at each
corner, a diagonal slot between the walls' ends that the robot only gets
through lined up with it. Headless in Gazebo at 2 ms steps, four runs at a
time, robot 2 put somewhere by the script or driven like a player, robot 1
hunting it. Lane is the furthest the hunter's centre got from the middle
of a spiral leg, which leaves 1.6 cm either side of its wheels:

| Robot 2 | Reached | Through the slot | Lane | Freed itself |
| --- | --- | --- | --- | --- |
| just outside each corner slot, hunter inside the box, four runs | 3.0 to 4.2 s | 0 to 5 degrees off its line, 0.1 to 0.9 cm off its middle | | 0 |
| inside past a corner slot, hunter outside it, two runs | 2.5, 3.8 s | 2 and 5 degrees, 0.5 cm | | 0 |
| driving out through a corner slot, hunter after it | 5.1 s | 5 degrees, 0.7 cm | | once |
| on the tower top, hunter on the floor, four starts | 18.8 to 25.9 s | | 1.2 cm | 0 |
| driving up the spiral, hunter after it | to the top | | 1.1 cm | once |
| on the top, hunter knocked 1.2 cm off line and turned 11 degrees toward the drop, twice on the way up, two runs | 21.9, 24.0 s | | 1.5 cm | at most once |

It never fell, and the heading error after a knock was gone within half
a second. Run them again with

```
scripts/gazebo_chase_suite.sh /tmp/chase_runs              # all 14
scripts/gazebo_chase_suite.sh /tmp/chase_runs tower_nudge  # just one
```

which takes a few minutes for all of them, four at a time
(`gazebo_chase_test.py` has the scenarios, `gazebo_chase_score.py` scores
a run and with `--plot` draws it). Before, the top of the tower was out of reach: the hunter waited
at the foot of the spiral. Through the slots, it would stop on a corner at
the very edge of where it could turn, end up a centimetre off it and press
against the end of a wall, and on its way to the foot of the spiral it
swung wide into a strip by the wall too narrow to turn in.

In `chase_sim`, 18 runs of 40 s on each layout, against the chase before
these changes: every run on the default, flat, maze and test1 and test4
layouts still reaches the target; on test2 and test3, 16 of 18, as a target
running away can now loop round the arena over the corner platforms, which
both robots can use now, and in two runs stayed ahead for the whole 40 s.
On test4 moves refused fell from 54 to 12.

## Robot console

A page for every robot in the arena: which controller drives which
robot, which robots drive themselves, and where those go.

```
ros2 run robogame_sim robogame_gamemaster
```

The console is the Robot console tab of the RoboGame Gamemaster, which has the
arena editor (see Arena layouts) in its other tab. It opens
http://localhost:8766 in its own window (see Quit above; only this
computer can reach it; `--port`, `--browser`, `--no-browser` and
`--tab editor|console|vision|chase|logs|upkeep` change that);
`#console` and `#editor` in the address pick the tab, and `#editor/NAME`
opens a saved layout in the editor. If it is already running, starting it
again opens another window on it instead.

To start it from the desktop's app menu instead, run
`scripts/desktop/install.sh` once (Linux; `--remove` takes it off again,
and run it again if the repo moves). It adds a RoboGame Gamemaster entry
with an icon that sources ROS (`/opt/ros/$ROS_DISTRO`, Lyrical if unset)
and this workspace's `install/`, then starts the app in its own window, or only opens a
window on it if it is already up. Its output goes to
`~/.cache/robogame/gamemaster.log`; if ROS or the build is missing it says
so in a desktop notice. (Checked 2026-11-04: the entry is written with the
repo path filled in, and the launcher reports missing ROS; not yet clicked
on a desktop.)

(`robogame_gamemaster` is the only
command for it: `arena_editor`, `robot_console` and `robogame_app` were
removed on 2026-11-03; checked with the tests, 156 pass.) Both tabs stay loaded, so unsaved
edits are kept while you look at the console. The console's Edit link,
beside the Arena list, opens the arena in use in the editor, and a layout
saved there is the one the console uses next, unless a sim publishes its
own. Without ROS sourced the editor still works, and the console tab says
ROS is needed.

Start it beside a sim,
or on the real arena: it finds robots by their `/model/robot_N/odometry`,
which the sim and the arena camera both publish, and leaves a robot off
the page 10 s after its odometry goes.

The arena is drawn as the editor draws it, with every robot on it, in its
colour and the way it faces. It is the arena in use:

- In the sim, the layout `sim.launch.py` built the world from. The launch
  publishes it, latched, on `/arena/layout` (`active_arena`).
- With nothing published there, as on the real arena, the layout last
  saved in the arena editor, since that is where the modules on the table
  are mapped. To pin one, run
  `ros2 run robogame_sim active_arena --ros-args -p layout:=NAME`.
- The Arena list on the page picks any saved layout, or `cad`, over both.

The planner uses the same arena, and a new one is loaded as soon as it
changes, a layout saved again included.

Controllers: each one `controller_robots` has is listed with the robot it
drives, and picking another robot moves it there, its racing controls
and wheel steering with it. A controller moved onto a robot another one
drives swaps robots with it; No robot takes it off every robot. This needs
`controller_robots`, which the sim launch starts unless `controller:=joy`
or `classic` is given. With `controller:=none`, the default, it lists every
controller connected to the computer the sim runs on and gives none of
them a robot until one is picked here; with `controller:=hotplug` each new
controller gets a robot of its own as well.

Real robots: on the real arena no `controller_robots` runs, and Start for
real robots under Controllers starts one with `real:=true` (or run
`ros2 run robogame_sim controller_robots --ros-args -p real:=true`). It
spawns nothing. Each robot whose bridge listens on its `/robot_N/cmd_vel`
is listed, a robot with no pose from the camera too, and controllers are
given robots and swapped here as in the sim, with no `controllers.yaml`
and no restart. Use it in place of `robot_control.launch.py`'s
controllers, not beside them, or two would drive each robot. Each robot
keeps its controls until they are changed in the list under its
controller: Classic, the repo's `controller_input` as
`robot_control.launch.py` runs it, which real robots start on, or Racing,
`racing_teleop` with the triggers and wheel steering, which sim robots
start on. Classic needs `arena_perception` in the workspace. Add robot and
Remove are hidden for real robots. Stop takes down the `controller_robots`
the page started, and it stops with the app too.

Robots: with `controller_robots` running, Add robot under the robot list
spawns a new one on open ground, with its own firmware and bridge,
numbered on from the highest there has been, and Remove beside a robot's
name takes it out of the world (it asks first). A removed robot's
controller is left on no robot, and an autonomous one is made manual
first. A robot the launch started keeps its firmware and bridge, idle,
until the sim stops, so its number is not used again.

BLE bridge: Start, at the top of the console, runs the real robots'
bridge, `ros2 launch arena_perception bridge.launch.py`, and Stop stops it
with Ctrl-C. Its output goes on the Logs tab under Bridge, and the
panel says whether it is searching, has robots connected, or has lost
them. `arena_perception` is a synced copy that is not changed here, so the
console reads the bridge's log lines to tell this (`ble_bridge.py`); if
the bridge's wording changes, `test_ble_bridge.py` fails until the two
are matched again. Each robot the bridge finds is listed straight away,
as is one found by a bridge run in a terminal (it takes the robot's
`/robot_N/cmd_vel`). Until the arena camera gives it a position it is not
drawn on the arena and can only be driven by hand: Autonomous is greyed
out. If the bridge stops with a non-zero exit code, `ble_bridge.py`
turns its last output into a plain-language reason (missing
`arena_perception`, missing `bleak`, D-Bus or BlueZ error, no adapter,
or permissions), prints it to stderr and the Bridge log, and the Robot
console, Setup tab and status bar show it next to `Stopped (exit N)`.
Inside a distrobox without `/run/dbus/system_bus_socket`, both
`ble_bridge.py` and `scripts/desktop/gamemaster.sh` point
`DBUS_SYSTEM_BUS_ADDRESS` at `/run/host/run/dbus/system_bus_socket`.
Checked on 2026-11-28 with `pytest` and against host BlueZ from inside
the `robogame` distrobox (adapters visible over host D-Bus), not yet
with a real robot.

Connect robots (`robot_connect.py`): the single **Connect robots** button
at the top of the Robot console runs the full connection setup in one
click. It checks ROS 2, `bleak`, system D-Bus (pointing at the host
socket inside a distrobox automatically), BlueZ, the Bluetooth adapter
(unblocking and powering it on if soft-blocked or off), and
`arena_perception` (running `scripts/sync_arena_perception.sh` and
rebuilding it with `colcon` when missing or stale). If something still
needs manual action it stops and names the one step left. Once checks
pass, it starts `BridgeRunner` with auto-reconnect enabled, saves each
robot's number, editable name, MAC address, camera link, and calibration
state in `~/.local/share/robogame_sim/robots.json` across drops and
sessions, wiggles each newly connected robot in turn so the overhead
camera links its Bluetooth number to the robot on screen (skipping
re-wiggle on reconnect when the camera still places it), and calls the
registered auto-calibration hook for robots not yet calibrated.
`pairing.py` now also passes the distrobox D-Bus environment to
`bluetoothctl`. Checked on 2026-12-06 with `pytest` (prerequisite
failures, auto-fixes, auto-reconnect, wiggle camera linking, and
auto-calibration hook) and a live Gamemaster HTTP run against a
simulated BLE bridge.

Auto-calibration (`robot_calibrate.py`): no sliders to tune by hand.
After a robot's first wiggle, and whenever **Re-calibrate** is clicked in
its panel, the console drives it through a short test drive (about 5 s,
ending near where it started; leave about 40 cm of clear floor round it):
0.8 s forward and back at 0.5 m/s, 0.6 s spins each way at 3 rad/s, and a
curve each way at 0.25 m/s and 1.5 rad/s. The overhead camera's places
for it (the console's `/model/robot_N/odometry`, else the Vision tab's
tagless robots or its tag) are read 20 times a second, and from them it
measures:

- top speed (m/s) and turn rate (rad/s), from the second half of each run,
  once the robot has sped up;
- drift (rad/s), from a straight line fitted through its heading on the
  straight runs, so a robot that pulls to one side is caught;
- command delay (s), from the command to the first real movement.

`Chaser`'s steering is proportional only (no I or D terms): turn =
`angular_gain` × heading error, speed = `linear_gain` × distance left,
both capped. The calibration sets those caps to 85 % of what was
measured, sets the two gains from the delay (gain × (delay + 0.12 s) ≈
0.5, which gives about Chaser's hand-tuned 3.0 at a 0.05 s delay and backs
off as the delay grows, so a slow link does not weave), and scales
`approach_speed`, `ramp_speed`, `narrow_speed`, `turn_in_place`,
`lead_time` and `stuck_time` to match. A drift over 0.05 rad/s gets a
trim, in rad/s per m/s, that `Autopilot` adds to the turn while driving.
The values are saved with the robot in `robots.json` and fed to its
`Autopilot` and `Chaser` (made Autonomous later, or at once if it already
is); Chaser's steering itself is unchanged. The panel shows what was
measured, or why the last try failed (for example the camera lost it), in
which case the old values are kept. If the robot was Autonomous it is made
Manual for the drive and Autonomous again after. The API is
`POST /api/connect/calibrate {"robot": N}`.

Checked on 2026-12-06 with `pytest` (`test_robot_calibrate.py`, 20 tests):
the test drive recorded in `match_sim`'s 2D arena measures its 0.5 m/s,
3 rad/s, added delays of 0.1 and 0.2 s and drifts of +0.3 and −0.2 rad/s;
with 3 mm and 0.01 rad of camera noise the values stay within 10 % and no
false trim is added; the trim drives a drifting robot straight; the
values reach a running Autopilot's Chaser; the live drive, run on a fake
clock against `match_sim`, measures the robot and always ends with a stop;
and Re-calibrate through `/api/connect/calibrate` saves values per robot,
runs again when asked, and keeps the old values when a drive fails. Not
yet run on a real robot.

Pick a robot in the list, or with keys 1 to 9, and make it Autonomous.
The console then drives it on `/robot_N/cmd_vel` with `Chaser`, the
steering `chase_node` uses, so it plans round platforms, lines up for
narrow gaps and climbs ramps the same way. It first stows its arm, as
`chase_node` does. Its controller is taken off it while it is autonomous,
and given back when it is made Manual again. If anything else publishes
its `cmd_vel`, such as `chase_node` or the real arena's
`controller_input`, the page names it, since the two would fight. Its
planned path is drawn on the arena in its colour, bold for the robot
picked and faint for the others.

It has two modes:

- Commands, the default. Go to a robot, picked from a list, stops just
  short of it as the chase does. Go to a spot takes x and y in metres from
  the middle of the arena, +x right and +y up, or a click on the arena.
  Clicking a robot goes to it. Go replaces what it is doing; Queue, or a
  Shift-click, adds the command to the end of its queue, and it does them
  one after another. Queued spots are numbered on the arena. A spot is
  reached within 3 cm. A spot it cannot reach, on a platform no ramp leads
  to, it goes as close to as it can and moves on. Stop and clear, or Esc,
  stops it.
- Chase follows the robot picked, or clicked, for as long as it is left
  on, as `chase_node` does.

When a robot's pose is older than 0.5 s it is stopped, and it stows its
arm again when the pose comes back. Ctrl-C in the console's terminal stops
every robot it drives.

Checked on 2026-10-18. 17 tests: `test_autopilot.py` runs the autopilot
in `chase_sim`'s 2D stand-in (up the default platform's ramp to a spot on
top, a spot then a robot from its queue, a spot it cannot reach, a chase
after a robot that moves, the arm stowed first), and
`test_robot_console.py` runs the console on a ROS domain of its own
against a stand-in sim and `controller_robots`, through the page's API.
Then headless in Gazebo on test4 with three robots: robot 1, sent to the
top of the tower by the page, climbed the spiral to it (z 0.223 m) in
about 45 s and stopped within 3 cm of the spot; robot 2 in chase mode
went after robot 3 and held beside it; clicks on the arena, in headless
Chromium, queued spots and robots where they were clicked to a millimetre,
and the Chase and Manual buttons switched mode. With `controller_robots`
and a DualSense, the controller moved from robot 3 to robot 1, came off
robot 1 when it was made autonomous and back when it was made manual, and
went to no robot and back to 3. Stopping the sim stopped robot 2 and
switched the arena to the layout last saved in the editor. The editor,
which now loads its drawing code from `arena_draw.js` shared with the
console, was checked in headless Chromium to draw test4 as before.

Checked on 2026-11-02, with the editor and console made one app: the
tests (129 pass; `test_robot_console.py` skipped, as ROS was not
installed where this was checked, so the console tab and its Edit link
were not run against robots), then the app without ROS in headless
Chromium: `#editor/test4` opened test4 in the editor tab, the Robot
console tab hid the editor and said ROS is not sourced, and
`#editor/default` then opened default in the editor.

Checked on 2026-11-02, with robots added and removed from the console:
the tests (151 pass, 2 skipped; `test_robot_console.py`, which now also
removes a robot and adds one back through the page's API, was skipped as
ROS was not installed where this was checked, and neither was Gazebo, so
spawning and removing in a real sim is not yet checked). The page's
script was checked to parse.

### Pairing

The Pairing panel, under Controllers, shows what Bluetooth makes of each
game controller on this computer, and what is wrong with it. It reads
`bluetoothctl` and the `/dev/input/jsN` devices every 2 s (`pairing.py`):

- Connected but not bonded: Linux drops its input (the `!bonded` line in
  the system log), though bluetoothctl says it is connected. Pair.
- Connected but no joystick device: no js node was made for it. Load the
  driver (`sudo modprobe joydev`) or Pair.
- Not trusted: it works, but will not reconnect by itself. Pair.
- Paired but off: press its PS button, or Connect.
- Ready on /dev/input/jsN: nothing to do.

Pair forgets the controller, waits up to 20 s to see it again (hold Create
and PS until the light flashes fast first), then pairs, trusts and
connects it. Find controllers scans for 15 s for new ones. Steps and
errors go to the Logs tab. Devices that are not controllers, like
keyd's virtual pointer or a mouse, are left out here and in
`controller_robots`. Without bluetoothctl only wired and virtual pads are
listed.

Checked on 2026-11-04 with `test_pairing.py` (10 tests, bluetoothctl
faked; the full suite passes, 177). Not yet tried on a real controller.

## Arena layouts

The arena is a 12 x 12 grid of 4 inch (10.16 cm) squares, 48 inches
square, on four bare quadrant plates. Floor tiles lie on the plates where
a layout puts them, and the modules of the CAD's MODULES part studio stand
on the tiles or on the bare plates, moved about between games:

| Module | In the layout | |
|---|---|---|
| 1" platform | `platform` | what ramps lead up to |
| 2" platform | `platform_2` | too high for a ramp, so an obstacle |
| Curved ramp | `ramp` | rises 1 inch over one square |
| Wall | `wall` | 1 x 4 inches, 2 high, pegged on one side of a square |
| Thwomp | `thwomp` | 1 x 4 inches, 6 high, pegged like a wall; fixed in the sim |
| Floor tile | `floor` | 4 x 4 inches, half an inch thick, on a whole square, under everything |

A floor tile is a module like the others: a new layout starts as bare
plates, and the Floor tile tool (6) puts tiles down. A module on the bare
plate stands half an inch lower than one on a tile, and must be all on
tiles or all on the plate. Deleting a tile takes what stands on it too.
The plates are plain boxes in the sim, as the CAD export leaves them out,
with their top half an inch under z = 0, so the tiles' top stays at
z = 0 as before. A layout file has `"base": "quadrants"` and its tiles
among its modules; one without `base`, from before, gets a tile on every
square when it opens, so it is the arena it was. The layouts in
`layouts/` have their tiles written in. The edge of a tile on the bare
plate is under the planner's 1.3 cm step, so chase_node drives over it,
and the editor's checks count it as crossable too; whether a robot does
in Gazebo is not yet checked.

Checked 2026-11-03: tests (`test_arena_layout.py`: bare plates, old
layouts' tiles, modules on the plate a tile lower, the checks), `chase_sim
mazetest default --seeds 4` the same as before for every run (the layouts
with their tiles written in), and the editor in Chromium without ROS:
Clear left bare plates, tiles and a platform across two of them placed,
a tile put under a platform, and delete taking the platform then the
tile. The 3D view (three.js from unpkg.com, not reachable there) and
Gazebo itself are not yet checked.

Every module pegs into the same 2 inch grid of holes, four to a tile and
evenly spaced across the joins between tiles, so a module can go half a
square along and stand across two tiles. A wall or thwomp takes one row of
two holes, so two fit on a tile side by side, or one each way.

Anything stacks on anything: a platform on a wall, a ramp on a thwomp, a
wall on a ramp. A stacked module rests on the highest top under any of its
cells, so one half over a wall and half over nothing sits on the wall, and
one across a 1" and a 2" platform sits on the 2". A ramp on a 1" platform
still climbs onto a 2" platform or onto two 1" platforms stacked. Checked
on 2026-11-05 with the tests (a platform on a wall, a thwomp on a ramp,
modules across two heights) and in the editor page in Chromium: a platform
stacked on a wall stands at the wall's top, 2.5 inches up, and a ramp on
that platform at 3.5 inches.

Map how they are set up on the table in the layout editor:

```
ros2 run robogame_sim robogame_gamemaster
```

It opens the RoboGame Gamemaster (http://localhost:8766) in its own window, on its
Arena editor tab (see Robot console for the app itself). The editor starts
on a blank map named `new`; pick a saved layout from Open to change it, or
add modules and Save under a name of your own. (Checked 2026-11-19: tests,
and the shared editor in headless Chromium opened on an empty grid with
Open blank.) Pick a module (keys 1
to 5) and click or drag on the grid, which is seen from above with +x to
the right and +y up, each square drawn with its tile's four peg holes.
The module goes where the pointer is, to the nearest half square; turn off
Half squares (H) to keep to whole squares. A wall or thwomp goes on the
line of peg holes under the pointer, along the way it faces.
Click a ramp, wall or thwomp with its own tool to turn it a quarter turn,
or press R over it. A ramp's arrow points uphill.
Shift-click, or turn on Stack (S), to put the tool on top of whatever is
there instead of replacing it; a stack shows how many inches up its top is in
its corner. A plain click replaces whatever is in the way, at the height
of the top of what is there. Right-click takes the top module under the
pointer off, and what stood on it drops onto what is left under it (a
floor tile takes what stands on it with it); Ctrl+Z undoes. X, or
the Delete button, is delete mode, where clicks and drags take modules
off; X again, Esc or picking a tool goes back to placing. P, or the
Paint button, is paint mode: pick a colour in the box beside it, and
clicks and drags give the top module under the pointer that colour, in
the top view, the 3D view and the robot console; right-click gives it its
part's colour back. The colour is saved with the module as
`"colour": "#e0a030"`, and Gazebo builds the part in it. Help, under the
tools, opens these instructions in short. As
you edit it checks the layout and outlines in red any ramp whose low end
runs into the edge, a module, a wall facing it, the side of a ramp or a
drop, any ramp whose high end is not a platform (or the foot of another
ramp) exactly an inch above where it starts, and any platform robots are
meant to reach (a 1" one, or one a ramp leads to) that no robot can get
onto from the floor. Ramps chain, so a ramp on a platform can carry on
from the top of one on the floor, and a chain can turn on a one module
landing. The checks go by which module edges meet at the same height;
chase_node's planner is more cautious: the robot only turns where it has
6.3 cm to any wall, so it may not get round a one module landing against
a wall that a robot driven by hand gets over. Name the layout and Save,
and it is written to
`src/robogame_sim/layouts/NAME.json`, one module per line so it diffs
well. The name may have spaces, which are - in the file name, so
`my arena` is saved as `my-arena.json` and the editor then shows
`my-arena`.

Every question the app asks (renaming or deleting a part, discarding
unsaved changes, removing a robot) is its own dialog, the same on both
tabs: Enter is OK and Esc is Cancel, and the page's keys (V, X, the tool
numbers and so on) do nothing while one is open.

Checked 2026-11-03: tests, and in Chromium (Playwright) against the app
without ROS: saving `my  arena` wrote `my-arena.json`, X then a click took
a module off and Esc left delete mode, Enter and Esc in the dialogs, and
V typed into a dialog did not change the view.

Checked 2026-11-04: tests (a painted platform keeps `#e0a030` through
save and load and gets diffuse `0.878 0.627 0.188` in the arena SDF, the
others keep their part's colour), and in Chromium against the app without
ROS: Paint then three clicks coloured a platform and two floor tiles red
and `layout()` listed three modules with a colour. `http://localhost:8766/#editor/NAME` opens a saved one directly.

The editor also shows the layout in 3D, built from the same CAD meshes
and posed as the sim poses them, so what it shows is what Gazebo loads.
Top, 3D and Both above the grid pick the views (V switches, and the page
remembers the choice). The 3D view edits as the top view does, with the
same tools, keys and checks: click or drag on a floor tile or a module to
place the tool's module there (seen see-through first, red where it does
not fit), on any module's top to stack on it, and right-click to take the
top module off. Right-drag turns the view, middle-drag moves it and the
wheel zooms. Modules the checks find a problem with glow red. The app
serves three.js 0.160 itself, from `robogame_sim/three`, so the 3D view
and the Gazebo tab need no internet.

Checked 2026-12-31 on an Arch laptop, in the `robogame` box with no
network but the loopback: tests (513 passed, 2 skipped), and in headless
Chromium the editor drew test4 in 3D, the app launched it in Gazebo with
robot 1 chasing robot 2, and the Gazebo tab drew both robots, paused,
played and stopped the sim. The pages asked no other host for anything.

The 3D view fills its column at any window size: square beside the top
view (never taller than the window), and the window's full height when
shown alone. Checked on 2026-11-04 in headless Chromium at 1920 x 1080,
1280 x 800, 1000 x 700 and 390 x 844 (a phone, where Both stacks the two
views): the 3D canvas matched its box each time, and Place cards with
long CAD names such as HIGH-PLATFORM-idk-what-to-call-this stayed inside
the panel, the names breaking at - and _. The view used to shrink to a
300 pixel box because the Gazebo camera panel's buttons shared its id.

The tool buttons and the STL parts list show a picture of each module
made from its mesh: seen from straight above with Top or Both picked, and
from the side and above (isometric) with 3D picked. Modules that turn are
drawn turned the way new ones face, so R turns their pictures too. This
is the same for the CAD modules and for STL parts, whose pictures are made
as soon as they are added. Until three.js and the mesh load, the buttons
show the old flat drawings.

Layouts made for the old 9 x 9 grid of 5 inch modules still open, with a
warning; pick 12 x 12 under Grid to grow one about the middle and Save.

Then run the sim on it, no rebuild needed:

```
ros2 launch robogame_sim sim.launch.py layout:=NAME robots:=1,2 chase:=1,2
```

The launch builds the world from the layout with the meshes and collision
shapes `scripts/export_onshape_arena.py` exported from the CAD, so a
layout looks and collides like the real modules, prints the same checks,
spawns robots on top of whatever is under their spawn spot, lifts the
tokens onto it too, and hands the layout to `chase_node` so the planner
and the sim agree. Walls and thwomps are obstacles to the planner like a
platform's edge. `layout:=default` (the default) is a 4 x 4 platform in
the middle with four ramps on its -y side. `layout:=cad` uses the Onshape
export as it is, MAIN ASSEMBLY's modules where it puts them. A module on a platform has
`"level": 1` in the file (2 on top of that, and so on), and is left
without one on the floor. `rotation`
in the file is degrees anticlockwise from above: a ramp at 0 rises toward
+y, 90 toward -x, 180 toward -y, 270 toward +x, and a wall or thwomp at
those stands on the +y, -x, -y or +x side of its square, an inch from
the middle. `col` and `row` go in halves: `"col": 5.5` is across the tiles
at cols 5 and 6.

Robots spawn on a circle round the middle, and one whose spot is on a
ramp or wedged against a module (closer than 8 cm, as at the corners of
the default platform) is moved to the nearest open, level ground at the
same height, and the launch prints where. A robot that would face a module
less than 25 cm away is turned to face open ground, as its arm, reaching
15 cm past its centre, would pin it there.

Only one sim can run at a time in a Gazebo partition, since they share the
world's name. If one is already running the launch stops straight away and
says so; before, the second one looked frozen, as its windows and nodes
attached to the first. Stop the first, or add `partition:=NAME` to run the
second beside it. That separates the two in Gazebo only: both still use
`/robot_N/...` in ROS, so the two would drive each other's robots. Give the
second its own ROS domain as well, `ROS_DOMAIN_ID=42 ros2 launch ...`, and
the same in any terminal that talks to it.

After changing the modules in Onshape, run
`scripts/export_onshape_arena.py` and rebuild. It exports every part of
the MODULES part studio, and the layouts place each by its mesh, so a
module that changes size or height needs no code change; a new kind of
module needs an entry in `PARTS` in `arena_layout.py` and a tool in
`arena_editor.html`.

### The team's modules

`layouts/parts` has the 19 modules from the team's CAD, as STL parts:
the four BLOCKERs, BRIDGE, the three FLOORs, both HIGH-PLATFORMs, RAMP,
RAMP-0_5inch, RAMP-1_5inchFLAT and RAMP-3inchFLAT (a `.` cannot be in a
part's name), both SHIFTING-FLOORs and the three TERRAINs. Each is 8 x 8
inches. They were exported with y up, so they were turned upright, and the
4 inch ramps were turned a quarter turn so every ramp rises toward +y at
rotation 0, as RAMP-0_5inch does; TERRAIN-Waves was turned a quarter turn
to match the CAD. Like any STL part they are blocks that robots go round,
not surfaces they drive on. They are in the palette, and in the shared
editor file built from this checkout.

They replace the old CAD modules (the 1" and 2" platforms, ramp, wall,
thwomp and floor tile) in the palette: `layouts/parts/builtin.json` marks
those deleted. They are still module types, so layouts that use them, such
as default, still open and run, and Restore in the editor's archive brings
one back.

Checked 2026-11-08: tests, and in headless Chromium the shared editor
file showed all 19 in the palette and placed them in the top and 3D views
the right way up.

### Sharing the editor with teammates

Share editor, in the Arena editor tab's top bar, downloads
`robogame-arena-editor.html`: the editor as one file, about 350 KB, that
opens in any browser with nothing installed. Send it to teammates. Save
there keeps their layouts in their own browser, an STL file dropped on the
page is added as a part just as in the Gamemaster (same units and up axis
questions, same sizes), and Export downloads a layout as a `.json` file to
send back, with the STL parts it uses inside it under `"parts"`. In the
Gamemaster, Import (or dropping the file on the page) adds those parts to
`layouts/parts`, keeping a part of the same name you already have, and
opens the layout as a new, unsaved one named after the file, with `-2`
added if that name is taken; Save puts it with the others. Export works in
the Gamemaster too, so a layout with your parts can go the other way.

The file has the saved layouts as starting points, the module sizes and
the CAD meshes in it, so build it again after adding parts or changing the
editor. Without the Gamemaster there are no ramp and platform checks, sim,
or renaming and deleting parts; the checks run once the layout is
imported. The 3D view in this file, unlike the app's, gets
three.js from unpkg.com, so it needs the internet; the top view does not.
Without the app, `python3 -m robogame_sim.shared_editor OUT.html` from
`src/robogame_sim` writes the same file.

Checked 2026-11-05: tests (`test_shared_editor.py`), and in headless
Chromium the file opened from disk, placed a module, saved, reloaded,
exported and imported again, with the 3D view drawn; then the
Gamemaster's Share editor downloaded it and Import opened the exported
layout, which passed its checks.

### Sharing the whole Gamemaster

`python3 -m robogame_sim.shared_gamemaster OUT.html` from `src/robogame_sim`
writes `robogame-gamemaster.html`: the Gamemaster as one file, about 9 MB
(the CAD meshes), that opens in any browser with nothing installed. It has
every tab, in the same order, but only the Arena editor works there: it is
the shared editor above, with Save, STL parts and Export. Every other tab
is tagged "App only" in the tab bar and shown as it looks, greyed out, with
a note at the top saying why it needs the Gamemaster app on the arena
computer (ROS, the sim, robots, camera, BLE bridge, controllers, jobs). A
note under the tabs says the same once, until Got it. The tabs and pages
come from `gamemaster.html` and each tab's own page, so build it again
after the app changes; a new tab fails the build until
`shared_gamemaster.PAGES` says why it is off.

Checked 2026-11-16: tests (`test_shared_gamemaster.py`), and in headless
Chromium the file opened from disk with no page errors, the editor showed
its palette and drew the 3D view (three.js served locally, as unpkg.com
is blocked here), and the console, setup and teams tabs showed greyed out
under their notes.

Checked 2026-11-05, STL parts: in headless Chromium an 8 inch STL dropped
on the file became a part of the same size, cells and poses as `add_part`
makes, as did a 3 x 1 x 5 inch ASCII box with y up; it stayed after a
reload, went out with Export, and Import in the Gamemaster added it to
`layouts/parts` and opened the layout with it placed.

### STL parts

Drag an STL file from your desktop onto the editor to add it as a module
of its own. It asks for a name (letters, digits, spaces, - and _), the file's
units (millimetres, centimetres, inches, metres, or a guess from its size:
over 30 is millimetres, over 1.3 inches, else metres) and which axis
points up (Z, or Y as some CAD exports have it). The part is turned so z
is up, scaled to metres, centred, stood on the floor and saved as
`src/robogame_sim/layouts/parts/NAME.stl`. It gets a tool of its own
(7 on, in the order of their names), goes where it was dropped if that was
on the grid, and the status line says how big it came out, so a wrong
guess at the units shows; drop it again with the right ones to replace it.
A file copied into `layouts/parts` by hand is picked up too.

In a layout a part is `{"type": "NAME", "col": 5, "row": 5,
"rotation": 0}`. It is a block over the 2 inch cells under it, its size
rounded up to whole cells and centred on the square (half a cell off it
along a side of an odd number of cells), it turns a quarter at a time,
and can stand on platforms but carries nothing. The checks treat it as an
obstacle on every side. The world uses the mesh itself for its look and
collisions, by its full path (`file://...`), and the planner's terrain
from the same mesh. A layout with a part only opens where that part's
file is.

A part's name may have spaces: its file, and its type in layouts, has a
- for each space (`big crate` is `parts/big-crate.stl`), and the name as
typed is kept in the STL's header for the editor to show.

The editor's Parts panel lists the dropped parts, each with Rename and
Delete. Rename renames the file and the part's modules in the layouts
saved in `layouts`, and refuses a name that is taken. Rename and Delete also take
away the copy of the part that colcon installs in
`install/robogame_sim/share/robogame_sim/layouts/parts`, which before
2026-11-03 stayed on as a second module under the old name. Delete moves the file to
`layouts/parts/archive`, as `NAME.stl`, or `NAME.2.stl` and on if that is
taken, and takes the part's modules off the board; layouts that use it
are left as they are, and do not open until it is back. The Archive, under
the panel, lists what was deleted and when, and Restore brings a part
back under its own name, or asks for another if a part has it now.

The six CAD modules (the two platforms, ramp, wall, thwomp and floor tile)
are in the Parts panel too, with Rename and Delete. They keep their type,
so renaming one only changes the name the palette and the checks show,
and no layout is changed. Delete takes one off the palette and puts it in
the Archive; layouts that use it still open, run in Gazebo and show it on
the board. Restore puts it back on the palette. Both are kept in
`layouts/parts/builtin.json`; renaming one back to its own name, or
deleting that file, undoes them.

The Place palette shows the parts in groups, guessed from their names
(Ramp, Floor, Wall, Platform, Thwomp, Terrain, or Other). Click a group's
name to fold it shut. Drag a card onto another card to move it there, into
another group too, or onto a group's name to put it at that group's end;
right click a card to type a new group for it. The number keys 1 to 9
follow the order on screen, folded groups included. The order, groups and
folds are kept in the browser, so layouts and other browsers do not change.

Checked on 2026-11-04 in headless Chromium: a platform dragged into the
Ramp group, the floor tile dropped on the Ramp heading, the Wall group
folded, key 1 picking the new first card, and all of it the same after a
reload.

Checked on 2026-11-04 with the tests (the ramp renamed to slope, deleted
with a saved layout still opening, restored under a new name and renamed
back) and in headless Chromium: the ramp renamed, the wall deleted off the
palette and restored from the Archive.

Checked on 2026-11-02 with the tests (rename in a saved layout, delete
twice under one name, restore, and refusing the CAD's modules) and in
headless Chromium: a dropped crate renamed to box, deleted, and restored.
Names with spaces, and renaming a part that has an installed copy, were
checked with the tests on 2026-11-03.

Checked on 2026-11-02 with the tests (scaling, Y up, refusing a bad file
or a name of the CAD's, cells and offsets at each rotation, a ramp running
into a part, the world's mesh uri and the terrain's height on the part,
and the editor's upload), and in headless Chromium by dropping a 3 x 3 x 2
inch box in millimetres onto the grid. Not yet loaded in Gazebo.

Checked headless on 2026-10-16 with the 4 inch modules, on a layout of a
3 x 3 1" platform with three ramps on its -x side, two 2" platforms, two
walls and a thwomp: the world loaded every mesh, robot 2 spawned on top of
the platform (z 0.045 m), and robot 1 went round to the ramps and up them
(z 0.045 m) and held 0.24 m from robot 2. The editor was checked in
headless Chromium, in light and dark, with a layout of every module and
with an old 9 x 9 layout.

The 3D view was checked on 2026-11-02 in headless Chromium, light and
dark, on `default` and `mazetest`: the modules stand where the top view
has them, a click on a tile in 3D placed a 1" platform and a right-click
took it off again, and a right-drag turned the view without editing. A
test checks the poses the editor is given add up to the sim's.

The module pictures were checked on 2026-11-03 in headless Chromium: the
five CAD modules' buttons showed top-down pictures under Top and Both and
isometric ones under 3D, and R turned the ramp's.

## Tests

```
cd src/robogame_sim && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest test
```

With ROS sourced, its pytest plugins stop pytest finding the tests, hence
`PYTEST_DISABLE_PLUGIN_AUTOLOAD`. `python3 -m pytest` from the repo's top
folder runs the same tests (`pytest.ini`). Tests that need OpenCV skip
without it. These check the firmware maths against
motors.cpp and arm.cpp, the racing controls and steering wheel maths, that
the robot model is valid XML, the chase and path planning, the chase
against moving targets in `chase_sim` (`test_chase_dynamic.py`), the
arena layouts and their editor, and the robot console
(`test_autopilot.py`, and `test_robot_console.py`, which needs ROS
sourced). Print a robot's SDF with `ros2 run robogame_sim
robot_sdf 2`, and check it with `gz sdf -k`.

## Checked in Gazebo

Run headless on 2026-10-16:

- Spawning one robot or four (`robots:=0,1,2,3`), each at its own spot.
- Driving: 0.2 m/s for about 2.7 s covered 0.54 m, then the 750 ms
  timeout stopped the robot.
- Turning, true pose against command: a 1.5 rad/s spin for 2 s turned 183
  degrees for 172 asked, and a 0.2 m/s, 0.5 rad/s arc for 3 s turned 87
  for 86. A spin in place drifts about 5 cm. Wheel odometry stayed within
  about 10 degrees of the truth.
- Arm: `+++++` gave shoulder +25 degrees, `HHHH` elbow -20, `c` shut the
  fingers and `o` opened them.
- The repo's unchanged `autonomy_node` reached (0.2, 0.3) and then
  (-0.3, -0.3), stopping within its 5 cm tolerance.
- `drive_model:=firmware`: 0.1 m/s with 0.3 rad/s pivoted about 290 degrees
  in a second.
- The GUI opens, and Ctrl-C stops everything, server and window included.

## Known issues

- `parameter_bridge` segfaults (exit -11) as the launch shuts down. It
  happens when the Gazebo server stops before the bridge, which also
  happens running the bridge alone with no launch, so it is a bug in the
  Lyrical `ros_gz_bridge` 3.0.10 rather than here. It only happens at exit
  and does no harm.
- If an older run was killed hard, a `gz-sim-main` or `gz-sim-gui-client`
  can be left behind and the next launch reports "Another world of the
  same name is running". Stop it with `pkill -x gz-sim-main` or
  `pkill -f gz-sim-gui-client`.

## Differences from the repo's arena_sim

- The world is the same arena, cleaned so it parses. The original has a
  stray `-----` line in the world and `<! --- JOINTS --- >` in
  `robot_1/model.sdf`, and neither is valid XML.
- Robots are spawned by the launch file from a template, one per robot
  number, each with its own colour and topics.
- The model has the shoulder, elbow and gripper from the firmware in place
  of the single lifting arm.
- Gazebo is started with `ros_gz_sim`'s `GzServer` action and the GUI
  client directly. Going through `gz_sim.launch.py` stops only the `gz`
  ruby wrapper on Ctrl-C, and leaves the real server running.
- Wheel links stay square with the chassis and only the cylinder is turned,
  so the wheel axle is plainly the link's Y axis.

## Not done yet

- No overhead camera in the sim, so no AprilTags there. `apriltag_node`,
  `gazebo_viz_node` and the Vision tab still need the real camera.
- Arm lengths and the servo angle that counts as level are guesses. Measure
  a real robot and change `robot_sdf.py`.
- `wheel_top_speed` is a guess. Time a real robot across the arena at full
  speed.

Checked 2026-12-06: the Update button over local edits. Tests with real
git in a temp repo (a dirty tracked file and an untracked one survive the
update; a clashing edit keeps the new file, leaves the stash and names the
file; a pull that cannot fast-forward fails and gives the edits back).
