# RoboGames-Fall-2026 To-Do

Tracked tasks and features for the senior design capstone. Items here show up in AIO's AI Overview so you can launch agents directly on them.

## Up Next

<!-- Add meeting decisions and upcoming features here as `- [ ] ...` -->
- [x] Ship game-day work to main: install guide, one-command installer, Scoring tab, PR #59

## Backlog

## Done

## Dec 2 Playtest

- [x] MVP: count tokens per zone automatically from the overhead camera (color tracking) and feed the Teams score calculator, replacing typed counts (still to do: tune colours and zones on the real camera and pucks, now done in the app with the Scoring tab's Calibrate, Draw and Self-test)
- [x] MVP: match timer in the Gamemaster (start/pause/reset, visible countdown, freezes scores at time up)
- [x] MVP: easy how-to-play instructions screen for players and capstone-day visitors (per ruleset)
- [ ] One-command Ubuntu 24.04/26.04 install with ROS 2 + Gazebo, Camera view on 24.04, and a one-page game-day install guide (installs verified on 24.04 and 26.04 in containers and the card builds on both; re-run over a running older app now replaces it; still to do: see the card in a real Gazebo window on 24.04)
- [x] Verify a fresh game-day install on Ubuntu 24.04 and 26.04 with a full Gamemaster click-through (include the Scoring tab: Get ready, Self-test, draw zones, Calibrate, a short match to the buzzer and its CSV, the tag sheet) (re-checked Dec 2 with every tab, no 404s)
- [x] Fix: fresh one-command install on Ubuntu 26.04 (ROS 2 Lyrical) gives 404 Not Found on many Gamemaster buttons and the Scoring tab (cause: an older Gamemaster still running after the install; the installer, launcher and app now replace it, the page warns, and Update restarts it)

## Capstone: Up Next

- [ ] Track robots from the overhead camera without AprilTags on them (research and prototype in the Vision tab; builds on the Scoring tab's match CSV, which already logs tagged robots' place, heading and speed in scoring.Scoring.sample: extend it, don't rebuild) (builds on #61: extend what shipped, don't rebuild it)
- [ ] Verify the Arch install on the Arch PC: ./install.sh (distrobox robogame box), build, pytest, Gamemaster and a headless Gazebo run; note results in README (replaces the earlier Docker item) (builds on #59: extend what shipped, don't rebuild it)
- [x] Automate scoring and data logging: done in #60 (Scoring tab: token value x zone multiplier from the camera, zones from AprilTags or drawn, points by hand, results at 0:00, a CSV per match with scores, tokens per zone and tagged robots' place, heading and speed). Robots without tags: see the tracking item
- [x] Build a robot simulation like the arena editor: drop in CAD files (STL now; add Onshape/Inventor/STEP formats) and test a robot in sim — done in #53
- [ ] Robot lab: export a URDF/SDF from a lab robot so it can spawn in Gazebo, and test it in the 3D sim (STL/OBJ/3MF/STEP drop-in and 2D sim done in #56; STEP still untested with real cadquery)
- [x] Robot lab: STEP, OBJ and 3MF readers in robot_cad.READERS

## Capstone: Later

- [ ] Add an Arch job (archlinux container) to the install GitHub workflow so the Arch path is tested in CI
- [ ] Simulation: 2D fast mode and browser view with human play DONE (match_sim.py, sim_server.py, docs/specs/simulation.md); still to do: accurate 3D with its own fast mode (builds on the spec's slice 4)
- [ ] Remote multiplayer: host a match and let others join and play remotely
- [ ] Arena editor: support CAD formats beyond STL (e.g. STEP/OBJ/3MF from Onshape and Inventor; builds on the Robot lab readers in robot_cad.READERS: reuse them, don't rebuild)
- [ ] Gather team + previous-team docs (Google Drive, Dropbox/Slack) for agents to reference
- [ ] Stretch: deck out the arena with LED lights, sound and Jumbotrons after MVP/final deliverables
