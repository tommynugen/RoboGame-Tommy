# RoboGame: archived project context

Raw entries moved out of `docs/PROJECT-CONTEXT.md` when it was compacted, oldest first. Its "Current state" section summarizes them.

## Archived 2026-12-02 (entries 2026-11-27 to 2026-12-02)

### 2026-11-27

Decision (Nov 27): the first feature agent builds the **match timer** (start, pause, reset, visible countdown) plus an **easy how-to-play screen** for players and capstone-day visitors. It needs no ROS. Start only when Tommy gives the go.

### 2026-11-28

**Arch setup decision (Tommy, Nov 28):** use the existing **distrobox + Podman** path in `install.sh` (Ubuntu 26.04 box `robogame`) on Tommy's Arch PC. Do not use Docker. Docker may come back later only for headless hosting or remote play. Tommy's PC runs Arch, and RoboGame is not yet installed or working there. His Ubuntu laptop is the only machine where it runs today.

### 2026-12-02

- **Student playtest is Dec 3 (D-day).** Must work, be automated and be adjustable in the Gamemaster: match timer, score, vision tracking of score, zones and tokens.
- **Kentaro** must install the newest RoboGame (everything incl. 2D sim) on his machine, likely Ubuntu 24.04 or 26.04 (unconfirmed). Install must be easy for him or Tommy. Fallback: Tommy hosts the game from his Ubuntu laptop.
- Tommy's laptop is behind main and must be updated to newest.
- Tommy will provide an updated gamerule; it supersedes older rule notes.

## Archived 2026-12-02 (entries 2026-12-02)

### Summary before this compaction

### Goals
- Make RoboGame work for the student playtest on Dec 3 (afternoon), with automated scoring and a Gamemaster view.
- Automate the game and simulate different gamerules. MVP: QR team signup, team/zone/token assignments, vision scoring, manual override.
- Build a match timer (start, pause, reset, visible countdown) and an easy how-to-play screen for players and capstone visitors.
- Desired UX: edit zones, corners, and token settings directly on the camera feed using sliders and draggable boxes, without scrolling away.

### Decisions
- Use the existing distrobox + Podman path in `install.sh` (Ubuntu 26.04 box `robogame`) on Tommy's Arch PC. Do not use Docker, except possibly later for headless or remote hosting.
- Match length, start, pause, reset, token values, zone multipliers, and colour calibration are adjustable in the app.
- Score updates automatically from live vision, with manual +/- override. Score freezes at 0:00 and shows results.
- Zones come from AprilTags already on the arena, with click-to-draw as fallback and a printable tag sheet.
- Use a USB webcam on the machine running the app. No robot tracking without tags for the Dec 3 playtest.
- Export a CSV of scores and tokens per zone per match. Phone sign-up is on.
- Kentaro installs with one copy-paste command and a one-page guide. Tommy's laptop is the backup host.
- The match timer and how-to-play screen need no ROS. Start only when Tommy gives the go.

### Constraints
- Everything must work offline, even though the room has internet.
- Playtest is Dec 3, so the game must work and be automated by then.
- Tommy's laptop must be updated to the newest main.
- Tommy's Arch PC does not yet have RoboGame installed or working.
- Full install needs ROS 2 and Gazebo.

### People
- Tommy: project owner. Provides the updated gamerule and approves starting work.
- Kentaro: TA/lab staff. Runs the playtest on his machine.

### Open questions
- Tommy has not yet provided the updated gamerule, which will supersede older rule notes.
- Kentaro's OS is unconfirmed (Ubuntu 24.04 or 26.04).
- Known gaps: zone assignment does not work yet, and the build requires corner AprilTags.
- Team and previous-team docs are still to be gathered from #robogame-arena Slack, via the planned daily sync to docs/reference/slack/robogame-arena/.

### 2026-12-02

Game-day decisions (Tommy, Dec 2): playtest Dec 3 afternoon. Kentaro (TA/lab staff) runs it on his machine; Tommy's laptop is backup. Kentaro installs alone with one copy-paste command plus a one-page guide; full install with ROS 2 + Gazebo. Adjustable in app: match length/start/pause/reset, token values, zone multipliers, colour calibration from the live camera, draw/move zones. Automatic live score with manual +/- override; score freezes at 0:00 with results. Zones from AprilTags (already on the arena), click-to-draw fallback, plus a printable tag sheet. USB webcam on the machine running the app. No robot tracking without tags tomorrow. CSV of scores and tokens per zone per match. Phone sign-up on; the room has internet but everything must also work offline.

## Archived 2026-12-06 (entries 2026-12-02)

### Summary before this compaction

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

### 2026-12-02

**Slack source (Dec 2, 2026):** The #robogame-arena Slack channel holds many team and previous-team files and docs. Plan: AIO's generic Slack connector (official API) will sync it daily into docs/reference/slack/robogame-arena/, follow and download any Dropbox/Google Drive links posted there, and add a summary here. This is the source for the open TODO "Gather team + previous-team docs".

**App purpose (Tommy, Dec 2):** automate the game and simulate different gamerules. For the MVP it matters most for:
- team signup by QR code;
- tracking each team's name, zone multiplier and token value assignments;
- scoring every team from camera vision, where the Vision tab defines zones 1/2/3, bases and corners, and tracks tokens by colour over zones;
- a manual override, where you enter token counts per colour per zone.

Other features: mockup arenas and Gazebo sim, chase scripts, CAD robot drop-in, 2D gamerule sims.

## Archived 2026-12-06 (entries 2026-12-02)

### Summary before this compaction

- Match timer and how-to-play screen need no ROS.
- Kentaro installs with one copy-paste command and a one-page guide. Tommy's laptop is the backup host.
- Start new work only when Tommy gives the go.
- Daily AIO Slack sync of #robogame-arena into `docs/reference/slack/robogame-arena/`, including Dropbox/Google Drive links, with a summary added here.
- Everything must work offline, even though the room has internet.
- Must be working and automated by Dec 3.
- Full install needs ROS 2 and Gazebo.
- Current build is hardcoded to require corner AprilTags.
- Tommy's laptop must be updated to the newest main.
- Tommy's Arch PC does not yet have RoboGame installed or working.
- Tommy: project owner. Provides the updated gamerule and approves starting work.
- Kentaro: TA/lab staff. Runs the playtest on his machine.
- Tommy's updated gamerule is still pending and will supersede older rule notes.
- Kentaro's OS is unconfirmed (Ubuntu 24.04 or 26.04).
- Zone assignment does not work yet.
- Team and previous-team docs are still to be gathered from the Slack sync.
- **Slack source (Dec 2, 2026):** The #robogame-arena Slack channel holds many team and previous-team files and docs. Plan: AIO's generic Slack connector (official API) will sync it daily into docs/reference/slack/robogame-arena/, follow and download any Dropbox/Google Drive links posted there, and add a summary here. This is the source for the open TODO "Gather team + previous-team docs".
- **App purpose (Tommy, Dec 2):** automate the game and simulate different gamerules. For the MVP it matters most for:
- team signup by QR code;
- tracking each team's name, zone multiplier and token value assignments;
- scoring every team from camera vision, where the Vision tab defines zones 1/2/3, bases and corners, and tracks tokens by colour over zones;
- a manual override, where you enter token counts per colour per zone.
- Other features: mockup arenas and Gazebo sim, chase scripts, CAD robot drop-in, 2D gamerule sims.

### 2026-12-02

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

## Archived 2026-12-06 (entries 2026-12-06)

### Summary before this compaction

- **App purpose (Tommy, Dec 2):** automate the game and simulate different gamerules. For the MVP it matters most for:
- team signup by QR code;
- tracking each team's name, zone multiplier and token value assignments;
- scoring every team from camera vision, where the Vision tab defines zones 1/2/3, bases and corners, and tracks tokens by colour over zones;
- a manual override, where you enter token counts per colour per zone.
- Other features: mockup arenas and Gazebo sim, chase scripts, CAD robot drop-in, 2D gamerule sims.
- **Known gaps:** zone assignment doesn't work yet, and the current build is hardcoded to need the corner AprilTags.
- **Desired UX:**
- click on the camera feed to mark corners 1–4 and zones;
- drag zone hitboxes, corners and token settings directly on the feed;
- everything adjustable and intuitive, with sliders and draggable bounding boxes instead of typed numbers and +/- buttons;
- no scrolling away from the feed to change values: edit everything while still seeing the camera.
- **Vision/Scoring rework decisions (Dec 2, no mockup, build straight):**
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

### 2026-12-06

**Arena autonomy & tagless tracking plan (Tommy, Dec 6):**
- Camera: run at the camera's full 60 fps (ask for MJPG, read frames on their own thread, do the vision work separately).
- Arena + zones: set by hand on the feed (builds on the PR #66 Vision/Scoring rework) and kept in place if the camera gets nudged. Picture matching against a saved reference comes first, rectangle/wall detection is the backup. AprilTags stay as an optional fallback, never required.
- Robots: tracked without tags or colours by how they differ from the empty arena, with an ID that follows each robot frame to frame. Heading comes from shape plus direction of travel. A trained AI detector (YOLO) is a later item.
- Autonomous vs manual robots must be told apart (method being decided; proposed: starting base + wiggle check).
- Proof of concept: the real robot drives to each arena corner on its own using camera position, started from a Robot console button or a ROS 2 command. No controller.
- No deadline: build it properly, not rushed for Dec 7.

## Archived 2026-12-06

### Summary before this compaction

### Goals
- MVP: team sign-up by QR code; track each team's name, zone multiplier and token value assignments.
- Score every team from camera vision: zones 1/2/3, bases, arena corners, and tokens tracked by colour over zones.
- Manual override: enter token counts per colour per zone.
- Track robots without AprilTags or colours, with a stable ID per robot.
- Proof of concept: the real robot drives to each arena corner on its own, using camera position.
- Phone view: live arena labels for team phones, plus a watch-only spectator view.
- Later features: mockup arenas and Gazebo sim, chase scripts, CAD robot drop-in, 2D gamerule sims, YOLO detector.

### Decisions
- Vision/Scoring rework (PR #66): camera feed fills the view, with a slim side panel of sliders and no scrolling.
- Corners: click 1–4 on the feed in order, then drag to fine-tune. Hand-placed corners win over AprilTags; "Reset to tags" restores them.
- Draggable rotatable rectangles with corner handles for zones 1–3, bases, arena corners and other areas (2x, decoy, no-score).
- Token colours: click a token to sample it, then tune hue and tolerance with sliders.
- Live feedback: detected tokens outlined in their colour, with per-zone counts on the feed.
- Values: sliders, with tap-to-type for exact numbers. Auto-save plus named presets. Undo/redo.
- Manual override is a toggle on the same screen. Full-screen projector scoreboard toggle.
- Same slider and drag control style app-wide.
- Camera: 60 fps, MJPG, frames read on their own thread.
- Arena and zones: set by hand on the feed and kept in place if the camera is nudged. Picture matching against a saved reference first; wall detection as backup. AprilTags are an optional fallback only.
- Robots: tracked by difference from the empty arena, with an ID that follows each robot frame to frame. Heading from shape plus direction of travel.
- CPU vs player robots: type and ID come from the starting base. A tiny wiggle by the CPU robot confirms identity when tracking is unsure.
- Phone view: background is live video (cropped and straightened) or a drawn top-down map, chosen by the gamemaster.
- Phone labels: Tokens, Own robot, Other robots, Scores. One global set with optional per-team override; changes apply immediately.
- Drive-to-corners is started from a Robot console button or a ROS 2 command. No controller.
- Build order: 60 fps camera → arena/zone lock → tagless robot tracking → CPU vs player → drive-to-corners → phone view → YOLO.

### Constraints
- No deadline. Build it properly, not rushed for Dec 7.
- Vision/Scoring rework: build straight, no mockup.
- Team phones join via the existing sign-up QR (teams.html / teams.py). Spectators use a separate QR.

### People
- Tommy: author of the requirements and decisions.

## Archived 2026-12-06

### Summary before this compaction

### Goals
- MVP: team sign-up by QR code; track each team's name, zone multiplier and token value assignments.
- Score every team from camera vision: zones 1/2/3, bases, arena corners, and tokens tracked by colour over zones.
- Manual override: enter token counts per colour per zone.
- Track robots without AprilTags or colours, with a stable ID per robot.
- Proof of concept: the real robot drives to each arena corner on its own, using camera position.
- Phone view: live arena labels for team phones, plus a watch-only spectator view.
- Later: mockup arenas and Gazebo sim, chase scripts, CAD robot drop-in, 2D gamerule sims, YOLO detector.

### Decisions
- Vision/Scoring rework (PR #66): camera feed fills the view, with a slim side panel of sliders and no scrolling.
- Corners: click 1–4 on the feed in order, then drag to fine-tune. Hand-placed corners win over AprilTags; "Reset to tags" restores them.
- Zones 1–3, bases, arena corners and other areas (2x, decoy, no-score) are draggable, rotatable rectangles with corner handles.
- Token colours: click a token to sample it, then tune hue and tolerance with sliders.
- Live feedback: detected tokens outlined in their colour, with per-zone counts on the feed.
- Values: sliders, with tap-to-type for exact numbers. Auto-save plus named presets. Undo/redo.
- Manual override and full-screen projector scoreboard are toggles on the same screen.
- Same slider and drag control style app-wide.
- Camera: 60 fps, MJPG, frames read on their own thread.
- Arena and zones: set by hand on the feed and kept in place if the camera is nudged. Picture matching against a saved reference first; wall detection as backup. AprilTags are an optional fallback only.
- Robots: tracked by difference from the empty arena, with an ID that follows each robot frame to frame. Heading from shape plus direction of travel.
- CPU vs player robots: type and ID come from the starting base. When tracking is unsure, the CPU robot does a tiny wiggle so the camera can confirm its identity.
- Phone view: background is live video (cropped and straightened) or a drawn top-down map, chosen by the gamemaster.
- Phone labels: Tokens, Own robot, Other robots, Scores. One global set with optional per-team override; changes apply immediately.
- Drive-to-corners is started from a Robot console button or a ROS 2 command. No controller.
- Build order: 60 fps camera → arena/zone lock → tagless robot tracking → CPU vs player → drive-to-corners → phone view → YOLO.
- Arena autonomy phases are built directly, with no mockup, on Antigravity (Gemini pool) instead of Claude.

### Constraints
- No hard deadline. Build it properly and don't rush for Dec 7.
- Vision/Scoring rework: build straight, no mockup.
- Team phones join via the existing sign-up QR (teams.html / teams.py). Spectators use a separate QR.

### People
- Tommy: author of the requirements and decisions.

## Archived 2026-12-06 (entries 2026-12-06)

### Summary before this compaction

- Zones 1–3, bases, arena corners and other areas (2x, decoy, no-score) are draggable, rotatable rectangles with corner handles.
- Token colours: click a token to sample it, then tune hue and tolerance with sliders.
- Live feedback: detected tokens outlined in their colour, with per-zone counts on the feed.
- Values: sliders, with tap-to-type for exact numbers. Auto-save plus named presets. Undo/redo.
- Manual override and full-screen projector scoreboard are toggles on the same screen.
- Same slider and drag control style app-wide.
- Camera: 60 fps, MJPG, frames read on their own thread.
- Arena and zones: set by hand on the feed and kept in place if the camera is nudged. Picture matching against a saved reference first; wall detection as backup. AprilTags are an optional fallback only.
- Robots: tracked by difference from the empty arena, with an ID that follows each robot frame to frame. Heading from shape plus direction of travel.
- CPU vs player robots: type and ID come from the starting base. When tracking is unsure, the CPU robot does a tiny wiggle so the camera can confirm its identity.
- Phone view: background is live video (cropped and straightened) or a drawn top-down map, chosen by the gamemaster.
- Phone labels: Tokens, Own robot, Other robots, Scores. One global set with optional per-team override; changes apply immediately.
- Drive-to-corners is started from a Robot console button or a ROS 2 command. No controller.
- Build order: 60 fps camera → arena/zone lock → tagless robot tracking → CPU vs player → drive-to-corners → phone view → YOLO.
- Arena autonomy phases are built directly, with no mockup, on Antigravity (Gemini pool) instead of Claude.
- No hard deadline. Build it properly and don't rush for Dec 7.
- Vision/Scoring rework: build straight, no mockup.
- Team phones join via the existing sign-up QR (teams.html / teams.py). Spectators use a separate QR.
- Tommy: author of the requirements and decisions.

### 2026-12-06

**Decided (Tommy, Dec 6):**
- Autonomous vs manual robots: each robot gets its ID and type (CPU or player) from the base it starts on. When tracking is unsure (after a collision or a lost track), the CPU robot does a tiny wiggle so the camera can confirm which robot it is.
- New phase, phone view: phones that joined through the team sign-up QR (teams.html / teams.py) get a live arena view with labels on top (tokens, their own robot, other robots, zones, live score). The gamemaster app has switches to turn each label on or off, and changes reach phones straight away.

## Archived 2026-12-06 (entries 2026-12-06)

### Summary before this compaction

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

### 2026-12-06

**Phone view decisions (Tommy, Dec 6):**
- Background: both live camera video (cropped and straightened to the arena) and a drawn top-down map. The gamemaster picks which one.
- Label switches in the gamemaster app: Tokens, Own robot, Other robots, Scores. One global set, with an optional override per team. Changes reach phones straight away.
- Spectators: a separate spectator QR gives a watch-only view with no team highlight. Team phones join through the existing sign-up QR (teams.html / teams.py).
- Full build order: 1) 60 fps camera, 2) arena/zone lock (picture matching, wall detection as backup, AprilTags as optional fallback), 3) robot tracking without tags (difference from the empty arena, heading from shape + direction of travel), 4) CPU vs player robots told apart (starting base + wiggle check), 5) drive-to-corners (Robot console button + ROS 2 command), 6) phone view. Later: YOLO detector.
