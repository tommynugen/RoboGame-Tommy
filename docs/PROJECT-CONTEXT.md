# RoboGames-Fall-2026: project context

What Tommy has said about this project, newest last. If two entries disagree, the newer one is right.

## Current state

_Summary of older entries, kept current. Their full text is in `docs/PROJECT-CONTEXT-ARCHIVE.md`._

### Goals
- Build RoboGame's arena autonomy in this order: 60 fps camera, arena/zone lock, tagless robot tracking, CPU vs player robots, drive-to-corners, phone view. Add YOLO later.
- Demo: drive the robot around the floor edge with a safety margin.
- No hard deadline for Dec 7. Build it properly.

### Decisions
- Build all phases directly, with no mockup.
- Run arena autonomy phases on Antigravity (Gemini pool), not Claude.
- Camera: 60 fps, MJPG, frames read on their own thread.
- Arena and zones: set by hand on the feed and kept in place if the camera is nudged. Match against a saved reference picture first, use wall detection as backup. AprilTags are an optional fallback only.
- Robots: tracked by difference from the empty arena, with an ID that follows each robot frame to frame. Heading comes from shape plus direction of travel.
- Robot type and ID come from the starting base. When tracking is unsure, the CPU robot does a tiny wiggle so the camera can confirm its identity. Clicking a robot also registers it and sets CPU/team, with base plus wiggle as backup.
- Drive-to-corners is started from a Robot console button or a ROS 2 command. No controller.
- Edge drive reuses autopilot.py (Autopilot/Chaser) for the sim, Gazebo and the real robot, using camera pose instead of sim pose. Test in sim first, then tune on the real robot.
- Robot console sliders: corner style (smooth to snappy), speed, safety margin. One path-following algorithm for all shapes: inset outline, turn in place at sharp corners.
- Vision tab: zones 1–3, bases, arena corners and other areas (2x, decoy, no-score) are draggable, rotatable rectangles with corner handles.
- Vision tab: one hover-and-click outline tool for any floor shape. Hover shows a fast colour/edge outline. Click runs a small pre-trained cut-out model (MobileSAM-class, CPU), with the fast outline as fallback. Points can be dragged and snap to oval or rectangle.
- Tokens: click to sample, then tune hue and tolerance with sliders. Detected tokens are outlined in their colour, with per-zone counts on the feed.
- Values: sliders with tap-to-type for exact numbers. Auto-save plus named presets. Undo/redo. Manual override and full-screen projector scoreboard are toggles on the same screen. Same slider and drag style app-wide.
- Phone view background: live video (cropped and straightened) or a drawn top-down map, chosen by the gamemaster.
- Phone labels: Tokens, Own robot, Other robots, Scores. One global set with optional per-team override. Changes apply immediately.
- Team phones join through the existing sign-up QR (teams.html / teams.py). Spectators use a separate QR for a watch-only view with no team highlight.

### Constraints
- Host PC is low-powered: no heavy work per frame.
- No ML training is needed, except for the later AI robot detector.

### People
- Tommy: author of the requirements and decisions.

## Capstone: RoboGame Arena (ME capstone 2026-27)

- MVP due Dec 2, 2026: fully built modular arenas, prebuilt robots, player vs player, automated scoring, match timer, easy how-to-play instructions. Final capstone day early May 2027 (date TBD). Stretch: LEDs, sound, Jumbotrons.
- Final goal: control a robot to play different games in modular arenas against other players or autonomous CPU robots.
- Users: students playtesting; capstone-day visitors (faculty, industry).
- Team roles: software lead (repo owner), gamerule/project lead, hardware lead, CAD lead.
- Arena: 4'x4' playable, 50"x50" total with 1" walls. Tokens are colored pucks carried to zones; score = token worth x zone multiplier (Teams tab V1/V2).
- Overhead camera: tokens by color, AprilTags for bases and multiplier zones. Goal: track robots WITHOUT AprilTags on them.
- Log everything useful: robot position, velocity, heading, tokens per zone.
- Sim goals: 2D lightweight + 3D accurate, each with a fast mode; browser OK if responsive; remote multiplayer (host or downloaded copy).
- CAD: Onshape and Inventor; editor takes STL now, more formats wanted.
- Robot stack: ESP32 + PlatformIO, moving to ROS 2. Dev so far on Ubuntu; Arch support written but untested. An Ubuntu container for ROS 2 on Arch reportedly exists but isn't in this repo yet.

## Repo and install facts (Nov 27)

- GitHub repo renamed from RoboGames-Fall-2026 to Robogame-Tommy (github.com/tommynugen/Robogame-Tommy; GitHub shows it as RoboGame-Tommy). The local folder still uses the old name.
- Arch support is in `install.sh` on main: distrobox + Podman with an Ubuntu 26.04 box named `robogame` (full app + Gazebo, home shared). `--arch4edu` gives native ROS 2 from arch4edu with no Gazebo. It is not Docker.
- The install CI covers Ubuntu 22.04/24.04/26.04, ROS-free Linux and Windows, but NOT Arch. Arch is untested; BLE inside the box is unchecked.
- AIO-local files (AGENTS.md, docs/TODO.md, docs/PROJECT-CONTEXT.md) are untracked. The repo is public, so keep them out of commits unless Tommy says otherwise.

## Capstone context (restated by Tommy, Nov 27 — supersedes the cut-off Nov 25 notes)

**MVP scope:** Fully built modular arenas people can play on with prebuilt robots against other players, with automated scoring, a match timer, and easy-to-digest how-to-play instructions. Final date undecided (Dec 2 MVP date from earlier notes to be confirmed).

**Team roles:**
- Tommy: software lead, CAD sub
- Nate: game rules / project lead, hardware sub
- Josue: hardware lead, software sub
- PJ: CAD lead, game rules sub

**Users:** Students playtesting the game; capstone-day visitors (faculty, industry professionals, etc.).

**Arena:** 4'x4' playable area, 50"x50" total (1" walls). Modular.

**Tokens & scoring:** Tokens are small colored pucks that robots pick up and bring to goals/zones with multipliers. Token score = token value × zone multiplier.

**Vision / tracking:** One overhead camera with computer vision. AprilTags mark robot start bases (used to map the arena for CPU autonomous robots) and multiplier zones. Tokens are tracked by pixel color. Robots are NOT AprilTagged, and the team wants to avoid that, so a better responsive way to track robots is needed (open problem).

**Data to collect:** Robot positions, velocity, direction of movement, tokens in each zone, and anything else that helps build and optimize the game and robots.

**Simulation:** Both 2D (lightweight, not system-heavy) and 3D (as accurate as possible for testing the game). Each needs a fast mode for optimizing robot automation. Browser-based is fine if playable and responsive.

**Remote play:** Tommy (or whoever has it installed) hosts, and others join and play together remotely.

**CAD / tools:** Tommy uses Onshape and PJ uses Inventor. The arena editor currently uses STL, and support for other formats is wanted. Software: VS Code, PlatformIO, ESP32 moving to ROS 2 for the robots. The whole RoboGame Gamemaster app is already on ROS 2. The arena editor and Tommy's other project tools live in the Gamemaster in this repo (github.com/tommynugen/Robogame-Tommy).

**Documentation sources (to be sourced later):** Team files are in a Google Drive folder. Previous teams' material came via a Slack-shared Dropbox link and other ways. Includes CAD schematics, PCB schematics, game rules and hardware docs.

## Key dates (corrected by Tommy, Nov 27)

- **Dec 2:** the arena must be *somewhat playable* for students to playtest. This is NOT the MVP deadline. The TODO heading "Capstone MVP (Dec 2)" means "aim to have these pieces usable for the Dec 2 student playtest."
- **Dec 7:** the actual capstone MVP is due (ME-443 Final: MVP, Documentation, and Peer Review, with a conference-style table).
- The final capstone-day date is still undecided.

## Decisions (Tommy, Nov 27, late)

- Merge the stray ~/Projects/RoboGame project into this repo and name the local folder **RoboGame**. Danjamin does this directly once the AIO direct-edit tools land, with no separate agent.
- The GitHub repo stays **Robogame-Tommy**. Do not rename it or change remotes.
- After the merge, start the match timer + how-to-play agent (Dec 2 student playtest target).

## 2026-12-06

**Phone view decisions (Tommy, Dec 6):**
- Background: both live camera video (cropped and straightened to the arena) and a drawn top-down map. The gamemaster picks which one.
- Label switches in the gamemaster app: Tokens, Own robot, Other robots, Scores. One global set, with an optional override per team. Changes reach phones straight away.
- Spectators: a separate spectator QR gives a watch-only view with no team highlight. Team phones join through the existing sign-up QR (teams.html / teams.py).
- Full build order: 1) 60 fps camera, 2) arena/zone lock (picture matching, wall detection as backup, AprilTags as optional fallback), 3) robot tracking without tags (difference from the empty arena, heading from shape + direction of travel), 4) CPU vs player robots told apart (starting base + wiggle check), 5) drive-to-corners (Robot console button + ROS 2 command), 6) phone view. Later: YOLO detector.

**Dec 6 — Arena autonomy build:** Tommy waived the mockup; build all six phases (60 fps camera, locked arena/zones, tagless robot tracking, CPU vs manual robots, drive-to-corners, phone view) directly. Run them on Antigravity (Gemini pool) after its 5-hour reset instead of Claude.

**Dec 6 — Click-to-outline + edge drive:** One hover-and-click outline tool across the Vision tab (floor of any shape e.g. an oval coffee table, zones, bases, tokens, robots): fast colour/edge outline on hover, small pre-trained cut-out model (MobileSAM-class, CPU, only on click, fallback to fast outline) on click; drag points with snap to oval/rectangle. Clicking a robot registers it and sets CPU/team; base + wiggle check is the backup. Demo drives around the floor edge with a safety margin using one path-following algorithm for every shape (inset outline, turn in place at sharp corners). No AI training needed except the later AI robot detector. Host PC is low-powered: nothing heavy per frame. Build is now 7 phases.

**Dec 6 — Edge drive tuning + sim:** Robot behaviour is adjustable per robot with Robot console sliders (corner style smooth↔snappy, speed, safety margin). The edge drive reuses autopilot.py (Autopilot/Chaser), so the same code runs in the 2D sim, Gazebo and on the real robot (camera pose instead of sim pose); test in sim first, then tune sliders on the real robot. No ML training is involved; only the later AI robot detector would need training data.

**Dec 6 — Connect + auto-calibration:** Getting robots connected was Tommy's biggest hurdle, so a one-button 'Connect robots' flow comes first in the build (prereq checks/fixes, connect + auto-reconnect, wiggle each robot to link its Bluetooth number to the camera, then auto-calibrate). It streamlines ble_bridge.py/pairing.py rather than rebuilding them. Robots auto-calibrate with a camera-watched test drive (speed, turn rate, drift, delay) so no slider tuning is needed; sliders remain an optional override, corner style stays a preference slider. Build is now 9 phases.
