# RoboGames-Fall-2026 To-Do

Tracked tasks and features for the senior design capstone. Items here show up in AIO's AI Overview so you can launch agents directly on them.

## Up Next

<!-- Add meeting decisions and upcoming features here as `- [ ] ...` -->

## Backlog

## Done

## Dec 2 Playtest

- [ ] One-command Ubuntu 24.04/26.04 install with ROS 2 + Gazebo, Camera view on 24.04, and a one-page game-day install guide (installs verified on 24.04 and 26.04 in containers and the card builds on both; re-run over a running older app now replaces it; still to do: see the card in a real Gazebo window on 24.04)

## Capstone: Up Next

- [ ] Track robots from the overhead camera without AprilTags on them: find robots by how they differ from the empty arena (learned when it's empty), keep each robot's ID from frame to frame, heading from shape + direction of travel; AI detector comes later (builds on the Scoring tab's match CSV, which already logs tagged robots' place, heading and speed in scoring.Scoring.sample: extend it, don't rebuild) (builds on #61: extend what shipped, don't rebuild it) (builds on the Vision/Scoring rework: share its arena model, the hand-placed corners in match.json / Vision.hand_corners and the turned boxes in token_count.corners_of and inside, rather than a second one)
- [ ] Verify the Arch install on the Arch PC: ./install.sh (distrobox robogame box), build, pytest, Gamemaster and a headless Gazebo run; note results in README (replaces the earlier Docker item) (builds on #59: extend what shipped, don't rebuild it) (builds on #65: extend what shipped, don't rebuild it)
- [ ] Robot lab: export a URDF/SDF from a lab robot so it can spawn in Gazebo, and test it in the 3D sim (STL/OBJ/3MF/STEP drop-in and 2D sim done in #56; STEP still untested with real cadquery)
- [ ] Roll the Scoring tab's control style (controls.js sliders with tap-to-type, drag on the picture or plan) out to the other Gamemaster tabs: Teams (token values, multipliers, match length), Arena editor, Robot console, Chase, Robot lab, and the Vision tab's Tokens card; rename the Teams and How-to "Big screen" buttons to match the Scoring tab's Scoreboard (builds on controls.js: reuse it, don't rebuild) (builds on #65: extend what shipped, don't rebuild it)
- [ ] Vision: run the overhead camera at up to 60 fps (ask for MJPG, read frames on their own thread, keep the slow vision work off the feed thread, show the real fps on the Vision tab)
- [ ] Vision: keep the arena and zones locked in place without AprilTags when the camera is nudged (match against a saved reference picture, with wall/edge detection as backup; AprilTags stay an optional fallback) (builds on the Vision/Scoring rework #66: hand-placed corners and zones)
- [ ] Vision: tell autonomous (CPU) robots from manual ones by starting base plus a short wiggle check when tracking is unsure; show CPU vs team labels on screen and in the match log (builds on tagless robot tracking)
- [ ] Autonomy: drive the real robot to each arena corner using the camera position, started from a Robot console button or a ROS 2 command, no controller (builds on tagless robot tracking + locked arena)
- [ ] Phone view: show the arena on team phones through the QR sign-up (teams.html/teams.py), with live video or a drawn map picked by the gamemaster; gamemaster on/off switches for tokens, own robot, other robots and scores, for everyone with a per-team override; separate spectator QR

## Capstone: Later

- [ ] Add an Arch job (archlinux container) to the install GitHub workflow so the Arch path is tested in CI
- [ ] Simulation: 2D fast mode and browser view with human play DONE (match_sim.py, sim_server.py, docs/specs/simulation.md); still to do: accurate 3D with its own fast mode (builds on the spec's slice 4)
- [ ] Remote multiplayer: host a match and let others join and play remotely
- [ ] Arena editor: support CAD formats beyond STL (e.g. STEP/OBJ/3MF from Onshape and Inventor; builds on the Robot lab readers in robot_cad.READERS: reuse them, don't rebuild)
- [ ] Gather team + previous-team docs (Google Drive, Dropbox/Slack) for agents to reference
- [ ] Stretch: deck out the arena with LED lights, sound and Jumbotrons after MVP/final deliverables
- [ ] Vision: AI robot detector to replace or back up difference-based tracking (after tagless tracking ships)
