# RoboGames-Fall-2026: project context

What Tommy has said about this project, newest last. If two entries disagree, the newer one is right.

## Current state

_Summary of older entries, kept current. Their full text is in `docs/PROJECT-CONTEXT-ARCHIVE.md`._

### Goals
- Make RoboGame work for the student playtest on Dec 3 (afternoon), with automated scoring and a Gamemaster view.
- Automate the game and simulate different gamerules.
- MVP: QR team signup, team/zone/token assignments, vision scoring, manual override.
- Build a match timer (start, pause, reset, countdown) and a how-to-play screen.

### Decisions
- Install through the existing distrobox + Podman path in `install.sh` (Ubuntu 26.04 box `robogame`). No Docker unless later needed for headless or remote hosting.
- Adjustable in app: match length, start/pause/reset, token values, zone multipliers, colour calibration, zones and corners.
- Corners: click 1–4 in order on the feed, then drag to fine-tune. Use AprilTags when seen; hand-placed corners win; "Reset to tags" restores them.
- Zones come from AprilTags on the arena, with click-to-draw fallback and a printable tag sheet.
- Zones 1–3, bases, arena corners and other areas (2x, decoy, no-score) are rotatable rectangles with corner handles, dragged on the feed.
- Tokens: click one to sample its colour, then tune hue and tolerance with sliders. Detected tokens are outlined in their colour, with per-zone counts on the feed.
- Layout: camera feed fills the view, with a slim side panel of sliders. Tap a number to type it exactly.
- Score updates from live vision, with manual +/- override. Score freezes at 0:00 and shows results.
- Export a CSV of scores and tokens per zone per match. Phone sign-up is on.
- Use a USB webcam on the app machine. No robot tracking without tags for Dec 3.
- Match timer and how-to-play screen need no ROS.
- Kentaro installs with one copy-paste command and a one-page guide. Tommy's laptop is the backup host.
- Start new work only when Tommy gives the go.
- Daily AIO Slack sync of #robogame-arena into `docs/reference/slack/robogame-arena/`, including Dropbox/Google Drive links, with a summary added here.

### Constraints
- Everything must work offline, even though the room has internet.
- Must be working and automated by Dec 3.
- Full install needs ROS 2 and Gazebo.
- Current build is hardcoded to require corner AprilTags.
- Tommy's laptop must be updated to the newest main.
- Tommy's Arch PC does not yet have RoboGame installed or working.

### People
- Tommy: project owner. Provides the updated gamerule and approves starting work.
- Kentaro: TA/lab staff. Runs the playtest on his machine.

### Open questions
- Tommy's updated gamerule is still pending and will supersede older rule notes.
- Kentaro's OS is unconfirmed (Ubuntu 24.04 or 26.04).
- Zone assignment does not work yet.
- Team and previous-team docs are still to be gathered from the Slack sync.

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

## 2026-12-02

**Slack source (Dec 2, 2026):** The #robogame-arena Slack channel holds many team and previous-team files and docs. Plan: AIO's generic Slack connector (official API) will sync it daily into docs/reference/slack/robogame-arena/, follow and download any Dropbox/Google Drive links posted there, and add a summary here. This is the source for the open TODO "Gather team + previous-team docs".

**App purpose (Tommy, Dec 2):** automate the game and simulate different gamerules. For the MVP it matters most for:
- team signup by QR code;
- tracking each team's name, zone multiplier and token value assignments;
- scoring every team from camera vision, where the Vision tab defines zones 1/2/3, bases and corners, and tracks tokens by colour over zones;
- a manual override, where you enter token counts per colour per zone.

Other features: mockup arenas and Gazebo sim, chase scripts, CAD robot drop-in, 2D gamerule sims.

**Known gaps:** zone assignment doesn't work yet, and the current build is hardcoded to need the corner AprilTags.

**Desired UX:**
- click on the camera feed to mark corners 1–4 and zones;
- drag zone hitboxes, corners and token settings directly on the feed;
- everything adjustable and intuitive, with sliders and draggable bounding boxes instead of typed numbers and +/- buttons;
- no scrolling away from the feed to change values: edit everything while still seeing the camera.

**Vision/Scoring rework decisions (Dec 2, no mockup, build straight):**
- Layout: the camera feed fills the view, with a slim side panel of sliders and no scrolling.
- Corners: click 1–4 on the feed in order, then drag to fine-tune. Use AprilTags when seen; hand-placed items win; Reset to tags restores them.
- Draggable on the feed: rotatable rectangles with corner handles for zones 1–3, bases, arena corners and other areas (2x, decoy, no-score).
- Token colours: click a token to sample it, then tune hue and tolerance with sliders.
- Live feedback: detected tokens outlined in their colour, with per-zone counts on the feed.
- Values: sliders, plus tap the number to type it exactly.
- Saving: auto-save, plus named presets you can reload.
- Manual override: a toggle on the same screen to tap counts per zone on the feed.
- Undo/redo.
- Full-screen projector scoreboard toggle.
- The same slider and drag control style app-wide, starting with Vision/Scoring.

## 2026-12-06

**Arena autonomy & tagless tracking plan (Tommy, Dec 6):**
- Camera: run at the camera's full 60 fps (ask for MJPG, read frames on their own thread, do the vision work separately).
- Arena + zones: set by hand on the feed (builds on the PR #66 Vision/Scoring rework) and kept in place if the camera gets nudged. Picture matching against a saved reference comes first, rectangle/wall detection is the backup. AprilTags stay as an optional fallback, never required.
- Robots: tracked without tags or colours by how they differ from the empty arena, with an ID that follows each robot frame to frame. Heading comes from shape plus direction of travel. A trained AI detector (YOLO) is a later item.
- Autonomous vs manual robots must be told apart (method being decided; proposed: starting base + wiggle check).
- Proof of concept: the real robot drives to each arena corner on its own using camera position, started from a Robot console button or a ROS 2 command. No controller.
- No deadline: build it properly, not rushed for Dec 7.
