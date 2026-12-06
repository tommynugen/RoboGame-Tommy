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
