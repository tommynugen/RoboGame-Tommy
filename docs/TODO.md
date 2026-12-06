# RoboGames-Fall-2026 To-Do

Tracked tasks and features for the senior design capstone. Items here show up in AIO's AI Overview so you can launch agents directly on them.

## Up Next

<!-- Add meeting decisions and upcoming features here as `- [ ] ...` -->

## Backlog

## Done

## Dec 2 Playtest

- [ ] One-command Ubuntu 24.04/26.04 install with ROS 2 + Gazebo, Camera view on 24.04, and a one-page game-day install guide (installs verified on 24.04 and 26.04 in containers and the card builds on both; re-run over a running older app now replaces it; still to do: see the card in a real Gazebo window on 24.04)

## Capstone: Up Next

- [ ] Track robots from the overhead camera without AprilTags on them: start from the robots the gamemaster clicks with the outline tool, find robots by how they differ from the empty floor (learned when it's empty), keep each robot's ID from frame to frame, heading from shape + direction of travel; no training needed; AI detector comes later (builds on the Scoring tab's match CSV, which already logs tagged robots' place, heading and speed in scoring.Scoring.sample: extend it, don't rebuild) (builds on #61: extend what shipped, don't rebuild it) (builds on the Vision/Scoring rework: share its arena model, the hand-placed corners in match.json / Vision.hand_corners and the turned boxes in token_count.corners_of and inside, rather than a second one)
- [ ] Verify the Arch install on the Arch PC: ./install.sh (distrobox robogame box), build, pytest, Gamemaster and a headless Gazebo run; note results in README (replaces the earlier Docker item) (builds on #59: extend what shipped, don't rebuild it) (builds on #65: extend what shipped, don't rebuild it)
- [ ] Robot lab: export a URDF/SDF from a lab robot so it can spawn in Gazebo, and test it in the 3D sim (STL/OBJ/3MF/STEP drop-in and 2D sim done in #56; STEP still untested with real cadquery)
- [ ] Roll the Scoring tab's control style (controls.js sliders with tap-to-type, drag on the picture or plan) out to the other Gamemaster tabs: Teams (token values, multipliers, match length), Arena editor, Robot console, Chase, Robot lab, and the Vision tab's Tokens card; rename the Teams and How-to "Big screen" buttons to match the Scoring tab's Scoreboard (builds on controls.js: reuse it, don't rebuild) (builds on #65: extend what shipped, don't rebuild it)
- [ ] Vision: run the overhead camera at up to 60 fps (ask for MJPG, read frames on their own thread, keep the slow vision work off the feed thread, show the real fps on the Vision tab)
- [ ] Vision: keep the floor (any shape set with the hover-and-click outline tool, not only 4 corners) and zones locked in place without AprilTags when the camera is nudged (match against a saved reference picture, with wall/edge detection as backup; AprilTags stay an optional fallback) (builds on the Vision/Scoring rework #66 and the hover-and-click outline tool)
- [ ] Vision: tell autonomous (CPU) robots from manual ones: clicking a robot with the outline tool registers it and sets CPU or which team; starting base plus a short wiggle check is the backup when tracking loses or mixes up a robot; show CPU vs team labels on screen and in the match log (builds on tagless robot tracking)
- [ ] Autonomy: drive the real robot around the edge of the floor (any shape; on rectangles this visits each corner) using the camera position, with one algorithm for every shape: shrink the floor outline inward by the safety margin and feed points along it into autopilot.py's existing command queue (reuse Autopilot/Chaser, don't write a new controller); uses the auto-calibrated values, with Robot console sliders per robot as an optional override (applied live, saved): corner style (smooth to snappy, default middle), speed, safety margin; test the same code in the 2D sim and Gazebo first (reuse the Chase tab's runs), then on the real robot with the overhead camera as the position source; no ML training; started from a Robot console button or a ROS 2 command, no controller (builds on tagless robot tracking + locked floor + auto-calibration)
- [ ] Phone view: show the arena on team phones through the QR sign-up (teams.html/teams.py), with live video or a drawn map picked by the gamemaster; gamemaster on/off switches for tokens, own robot, other robots and scores, for everyone with a per-team override; separate spectator QR
- [ ] Vision: hover-and-click outline tool for everything on the Vision tab (floor of any shape, zones, bases, tokens, robots): instant colour/edge outline while hovering, a small pre-trained cut-out model (e.g. MobileSAM, CPU only, runs only on click, falls back to the fast outline if slow or missing) refines on click; then drag the outline's points, with a one-tap snap to oval or rectangle (builds on the Vision/Scoring rework #66: hand-placed corners and zones; replaces corner-clicking)
- [x] Connect: one 'Connect robots' button on the Robot console that fixes all of Tommy's past connection problems: checks the Bluetooth adapter and BlueZ/D-Bus (incl. inside distrobox), bleak and the ROS setup, and fixes what it can or names the one step left; when arena_perception is missing or stale it runs scripts/sync_arena_perception.sh and the rebuild itself; starts the BLE bridge, connects every robot and reconnects dropped ones on its own, keeping each robot's number, name and camera link across drops and sessions; then wiggles each robot in turn so the overhead camera links its Bluetooth number to the robot on screen (registers it for tracking; a reconnected robot is re-wiggled only if the camera can't place it); runs auto-calibration on robots not yet calibrated (builds on ble_bridge.py's BridgeRunner and explain_failure and pairing.py's Pair/Connect: streamline, don't rebuild; arena_perception is a synced copy, don't edit it)
- [ ] Autonomy: auto-calibrate each robot with a short test drive watched by the overhead camera (straight runs, spins, turns) to measure top speed, turn rate, drift and command delay, and set the driving values Autopilot/Chaser use for driving, navigating and chasing; runs on first connect, with a Re-calibrate button in the Robot console; values saved per robot; no ML training (builds on autopilot.py and chase.py's Chaser: feed them the values, don't fork them)

## Capstone: Later

- [ ] Add an Arch job (archlinux container) to the install GitHub workflow so the Arch path is tested in CI
- [ ] Simulation: 2D fast mode and browser view with human play DONE (match_sim.py, sim_server.py, docs/specs/simulation.md); still to do: accurate 3D with its own fast mode (builds on the spec's slice 4)
- [ ] Remote multiplayer: host a match and let others join and play remotely
- [ ] Arena editor: support CAD formats beyond STL (e.g. STEP/OBJ/3MF from Onshape and Inventor; builds on the Robot lab readers in robot_cad.READERS: reuse them, don't rebuild)
- [ ] Gather team + previous-team docs (Google Drive, Dropbox/Slack) for agents to reference
- [ ] Stretch: deck out the arena with LED lights, sound and Jumbotrons after MVP/final deliverables
- [ ] Vision: AI robot detector to replace or back up difference-based tracking (after tagless tracking ships)
