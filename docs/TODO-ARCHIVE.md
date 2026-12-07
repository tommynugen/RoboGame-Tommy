# AIO To-Do Archive

Done items moved out of `docs/TODO.md` (by the TODO write queue, setting `agents.todoAutoArchive`), under the same section headings, newest first. Not read at startup; search it with `grep` or `project_todos {"includeDone": true}`.


## Up Next
- [x] Ship game-day work to main: install guide, one-command installer, Scoring tab, PR #59

## Dec 2 Playtest
- [x] Fix: fresh one-command install on Ubuntu 26.04 (ROS 2 Lyrical) gives 404 Not Found on many Gamemaster buttons and the Scoring tab (cause: an older Gamemaster still running after the install; the installer, launcher and app now replace it, the page warns, and Update restarts it)
- [x] Verify a fresh game-day install on Ubuntu 24.04 and 26.04 with a full Gamemaster click-through (include the Scoring tab: Get ready, Self-test, draw zones, Calibrate, a short match to the buzzer and its CSV, the tag sheet) (re-checked Dec 2 with every tab, no 404s) (the Scoring steps changed in the Vision/Scoring rework: next click-through uses Corners 1-4, dragged and turned boxes, Sample from picture, Count by hand, a preset and the Scoreboard, as in README "The app's Scoring tab")
- [x] MVP: easy how-to-play instructions screen for players and capstone-day visitors (per ruleset)
- [x] MVP: match timer in the Gamemaster (start/pause/reset, visible countdown, freezes scores at time up)
- [x] MVP: count tokens per zone automatically from the overhead camera (color tracking) and feed the Teams score calculator, replacing typed counts (still to do: tune colours and zones on the real camera and pucks, now done in the app with the Scoring tab's Calibrate, Draw and Self-test)

## Capstone: Up Next
- [x] Vision: hover-and-click outline tool for everything on the Vision tab (floor of any shape, zones, bases, tokens, robots): instant colour/edge outline while hovering, a small pre-trained cut-out model (e.g. MobileSAM, CPU only, runs only on click, falls back to the fast outline if slow or missing) refines on click; then drag the outline's points, with a one-tap snap to oval or rectangle (builds on the Vision/Scoring rework #66: hand-placed corners and zones; replaces corner-clicking)
- [x] Vision: run the overhead camera at up to 60 fps (ask for MJPG, read frames on their own thread, keep the slow vision work off the feed thread, show the real fps on the Vision tab)
- [x] Connect: one 'Connect robots' button on the Robot console that fixes all of Tommy's past connection problems: checks the Bluetooth adapter and BlueZ/D-Bus (incl. inside distrobox), bleak and the ROS setup, and fixes what it can or names the one step left; when arena_perception is missing or stale it runs scripts/sync_arena_perception.sh and the rebuild itself; starts the BLE bridge, connects every robot and reconnects dropped ones on its own, keeping each robot's number, name and camera link across drops and sessions; then wiggles each robot in turn so the overhead camera links its Bluetooth number to the robot on screen (registers it for tracking; a reconnected robot is re-wiggled only if the camera can't place it); runs auto-calibration on robots not yet calibrated (builds on ble_bridge.py's BridgeRunner and explain_failure and pairing.py's Pair/Connect: streamline, don't rebuild; arena_perception is a synced copy, don't edit it)
- [x] Vision/Scoring rework: set up the arena directly on the live camera feed (click corners 1-4, draggable zone/base boxes, click-to-sample token colours, sliders instead of typed numbers), AprilTags optional, all controls visible beside the feed with no scrolling (no mockup: decisions in docs/PROJECT-CONTEXT.md, Dec 2) — done: Scoring tab on the feed (corners, turned boxes for zones, bases and 2x/decoy/no-score areas, Sample plus hue/tolerance sliders, rings and counts on the feed, tap-to-type sliders, auto-save and presets, Count by hand, undo/redo, Reset to tags, projector Scoreboard) and the Vision tab's settings as sliders
- [x] Robot lab: STEP, OBJ and 3MF readers in robot_cad.READERS
- [x] Build a robot simulation like the arena editor: drop in CAD files (STL now; add Onshape/Inventor/STEP formats) and test a robot in sim — done in #53
- [x] Automate scoring and data logging: done in #60 (Scoring tab: token value x zone multiplier from the camera, zones from AprilTags or drawn, points by hand, results at 0:00, a CSV per match with scores, tokens per zone and tagged robots' place, heading and speed). Robots without tags: see the tracking item
