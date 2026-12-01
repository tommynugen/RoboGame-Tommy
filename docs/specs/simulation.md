# Simulation: 2D fast sim now, 3D and multiplayer next

Goal (Tommy, Nov 2026): the team can playtest the game rules and tune robot
automation in simulation. Wanted: a light 2D sim and an accurate 3D sim,
each with a FAST mode, then remote multiplayer and a CAD-based robot sim.
Browser is fine if it plays and responds well; Gazebo is not required.

## What exists (audited)

| Part | What it does | Use for the sims |
| --- | --- | --- |
| `chase_sim.py` | 2D stand-in for Gazebo: unicycle robots, fine height map, no ROS. Built to test `Chaser`, one hunter and one target, no tokens, no scoring | Robot model and wall/step test (`World.fits`); not a game |
| Gazebo 3D (`sim.launch.py`, `sim_runner.py`, `robot_sdf.py`) | Full physics, arena from the layout, robots, FPV camera. Real-time only (`speed:=0 step:=0.002` runs headless, flat out, but still slow) | The accurate 3D sim |
| Gazebo tab (`sim_view.py`, `gazebo.html`) | Draws the running Gazebo world in the browser with three.js, play/pause/step/reset | Browser view for 3D |
| Arena editor (`arena_layout.py`, `arena_editor.py`, `arena_view3d.js`) | Layout JSON, parts, STL import, `cells()` (2 inch cells), `triangles()` (mesh for the planner), 3D three.js view | The one source of arena truth for both sims |
| `terrain.py` | Height map and A* from the arena collision mesh | Planning in 3D; too heavy for the 2D fast loop |
| Scoring (`teams.py`) | `Teams.score`: V1 = count x team points per colour (zone aside); V2 = count x worth (decoy -1, double 2, else 1) x zone multiplier (default 2, 0, -1). Counts typed or from the camera | The score rules; the sims call it |
| `token_count.py` | Overhead camera: colour blobs to counts per zone rectangle (`zone_of`, cm). Feeds Teams | Zone rectangles shared with the 2D sim |
| Console/autopilot (`autopilot.py`, `chase.py`) | Real/sim robot driving, chase mode | Strategy ideas for CPU robots |
| Logging (`app_log.py`) | Text log lines by source; no match data | Not match telemetry |

Gaps found: nothing played the token game end to end in simulation, nothing
logged robot position, velocity, heading and tokens per zone, and no way to
run many matches fast. Gazebo has no tokens, no zones and no match scoring.

## Built: slice 1, the 2D fast sim (`match_sim.py`)

`python3 -m robogame_sim.match_sim [LAYOUT] --matches N ...` (also the
`match_sim` command after a build). Pure Python, no ROS, no numpy.

- Arena from the editor layout, at 2 inch cells. Walls, thwomps and
  platforms block; ramps and floor are open (flat 2D).
- Zones: three boxes along the far edge (`Arena.zones`, cm, as `token_count`
  takes them). Placeholder until the real zone layout is set; edit there.
- Pucks: 6 of each colour (`--tokens`), random, outside the zones, seeded.
- Robots: round unicycle with acceleration limit; carry up to 3 pucks;
  actions `grab` (puck in front) and `drop`.
- Scoring: `teams.Teams.score` itself, V1 and V2. Each robot is a team
  (V1 points or V2 picks from `match_sim.V1_POINTS` / `V2_PICKS`).
  Every robot is scored on the same pucks in the zones, as the Teams tab does.
- Policy hook: any object with `reset(seed, index)` and `act(obs)` returning
  `(speed, turn, "grab" | "drop" | None)`. Built in: `idle`, `random`,
  `greedy` (nearest wanted puck, to the best zone for its team, BFS round
  walls). Register in `match_sim.POLICIES`, or pass objects to `run_match`.
- FAST mode is the default: no rendering, no log; about 2,500x real time
  on one core (`--jobs N` for a process pool). `--seed` makes runs repeat;
  robots swap start spots on odd seeds.
- Log (`--log DIR`, first `--log-matches` matches): JSON lines, one per robot
  per 0.5 s: `t, robot, x, y, vx, vy, heading, carrying, zone, zone_tokens`.
- Summary: wins, draws, mean score and mean gain (score minus start) per
  policy, matches per second.

Limits: no puck pushing or robot arms in detail, platforms are walls, zone
shape is a guess.

## Built: slice 5a, the Robot lab (CAD robot in the 2D sim)

The Gamemaster's Robot lab tab (`#lab`, `robot_lab.html`, `robot_lab.py`)
and `robot_cad.py`. Drop in an STL, set a few numbers, see the footprint on
the arena, drive it, and run many matches fast.

- Config (`robot_cad.RobotSpec`): name, drivetrain (`differential` or
  `mecanum`), wheel diameter, track width, mass, wheel speed (rpm), length
  and width, axle offset, file units, up axis, which way it faces. Saved as
  `robots/NAME.json` (and the dropped file as `NAME.cad`) beside the layouts
  (`ROBOGAME_ROBOTS` overrides the folder).
- Footprint: every vertex of the STL dropped flat, convex hull, at most 24
  corners, in metres, origin on the drive axle, facing +x. Units are guessed
  as the arena editor does (over 30 mm, 1 to 30 inch, else m) or picked. A
  typed length or width that disagrees with the file by over 25% gives a
  note. With no file the footprint is a length x width box. A hull fills in
  notches (a scoop counts as solid): safe for walls, pessimistic for
  tight gaps.
- In `match_sim.py`: `Body` (outline plus drive) per robot, passed to the
  existing `Match`/`run_match` as `bodies=`; a person drives it through the
  `Human` policy (`set(forward, turn, action, strafe)`, scaled to the
  robot's own top speeds). Round robots give identical results, tested.
  Walls and the arena edge use the outline
  against 2 inch cells (separating axis test); robot against robot likewise;
  a robot does not turn into a wall; pucks the outline touches are shoved
  clear (not into walls); grabbing reaches from the outline's nose. Drive:
  top speed = wheel rim speed at full rpm; acceleration = drive force /
  mass (capped 3 m/s^2); differential turning shares the wheels' speed with
  going (narrow track turns faster); mecanum also slides sideways (policies
  may return a 4th value, the strafe speed).
- Live: Drive starts a match on the chosen arena with the robot as robot 1
  and an optional CPU opponent. The server steps the sim to wall-clock time
  (20 steps a second) each time the page asks; keyboard (arrows/WASD, Q/E
  slide, Space grab, X drop) or gamepad (sticks, bumpers, A, B). Stop writes
  the log (`logs/live-*.jsonl`, same rows as `match_sim --log`).
- Fast: pick a script (`idle`, `random`, `greedy`, or your own in
  `match_sim.POLICIES`) and run N matches in the background; the tab shows
  wins, mean score and gain, speed vs real time, and can save the first
  match's log. Also `match_sim ... --robot wedge,-` on the command line.
  A CAD robot is about 3x slower than a round one (about 1,000x real time).
- File formats are modular: `robot_cad.READERS` maps an extension to a
  function from bytes to triangles: `.stl`, `.obj`, `.3mf` (own units, given
  in mm) and `.step`/`.stp` (needs cadquery; otherwise a clear message).

Try it: build and start the Gamemaster, open the Robot lab tab, drop
`src/robogame_sim/samples/sample_robot.stl` (a 200 x 170 x 80 mm wedge, in
mm), Save robot, Drive. Or headless:
`python3 -m robogame_sim.match_sim default --policy greedy,random --robot wedge,-`.

Limits: 2D only, no heights or ramps; a flat hull; pucks are pushed but have
no mass or friction; no arms or grabbers beyond the nose reach; the sim has
no motor model beyond speed and force; policies still steer with the
round robot's top speed and turn rate (a policy that ignores the body can
under-use a fast robot); the live view is polled over HTTP (about 30 fps on
the local machine), not a stream; the shared web build shows the tab off.

### Next slices for CAD robots
- 5b More formats, STL/OBJ/3MF/STEP DONE; IGES left (small each, one reader each in `robot_cad.READERS`):
  STEP/STP is what both Onshape and Inventor export best, so it comes first:
  `cadquery` (OpenCascade; heavy, optional install) or `gmsh`, tessellate to
  triangles. OBJ and 3MF: `trimesh` (pure Python, also reads STL and PLY;
  3MF carries units, so no guess). Keep them optional imports so the
  Gamemaster still starts without them. The same readers serve the arena
  editor's "CAD formats beyond STL" item.
- 5c URDF/SDF export for ROS 2 and Gazebo (medium): write `NAME.sdf` and a
  URDF from the saved spec: the mesh as the visual, the hull extruded as the
  collision, two wheel joints at the axle (differential) or four mecanum
  rollers, mass and inertia from the box or the mesh volume. `robot_sdf.py`
  already makes the Gazebo robot: take its wheel and sensor parts, swap the
  body.
- 5d 3D accurate sim (large): slice 4 with the CAD robot in it; compare to
  the 2D numbers on the same script and tune the 2D drive constants.
- 5e Robot parts: mark grabber/scoop areas on the model so the reach and
  puck pickup come from the CAD and not the nose; per-robot policies that
  read the body's size and speeds.

## Follow-up slices

### 2. Watch and play the 2D sim in the browser (DONE)
Run `sim` (after a build), `python3 -m robogame_sim.sim_server` or
`match_sim --play`, from `src/robogame_sim`; it opens
http://127.0.0.1:8768/. No ROS, no Gazebo. One page (`sim.html`, canvas)
and a small server (`sim_server.py`). The page draws the layout (walls,
platforms, ramps), the zones, pucks and robots, with the 2:00 timer, the
live score (`Teams.score`, V1 and V2), tokens per zone and what you carry.

- Drive: W A S D or arrows, Space grabs, E drops, Enter starts or pauses;
  on a phone, the on-screen stick and Grab and Drop buttons.
- CPU robots: pick `human`, `greedy`, `random` or `idle` for each of up to
  four robots in Setup, or `--policy human,greedy` (the default).
- Speed: 1x, 4x, Fast (flat out, the headless engine). Pause is Start.
- `match_sim.Match` is the step API: FAST mode, the page and a person all
  step the same class, so one seed gives one match at any speed (tested).
  A person is the `human` policy, driven through `act(obs)`.
- Scores freeze at 0:00. A finished match offers the same JSON-lines log
  as `match_sim --log` (`/api/log`, or `sim --log DIR` writes it).
- The server holds the game state; the page only draws and sends input
  (`/api/input`), so a host could take input from remote players later.
- Zones: `match_sim.default_zones(side)`, the one place to change them.

Not done: gamepad input, the Gamemaster tab (a new tab needs
`gamemaster.html`; PR #54 touches it, so the page is standalone for now).

### 3. Match telemetry on real matches (small)
The same log format written from the overhead camera (`token_count.py`
counts, Vision tab robot places from `perception.py`) so sim and real runs
compare. Builds on the "Automate scoring and data logging" item.

### 4. 3D accurate sim with its own FAST mode (large)
Gazebo already gives the physics. Add: pucks as models (`robot_sdf.py`
style), zone boxes from the layout, a referee node calling
`Teams.score` and writing the same log as slice 1, and a match runner that
resets the world between matches (`sim_view.py` already has reset). FAST
mode: headless, `speed:=0 step:=0.002`, no GUI, many seeds back to back
(`scripts/gazebo_chase_suite.sh` is the pattern; `chase_runs.py` scores
and lists runs in the Chase tab). Compare 2D and 3D results on the same
policy to calibrate the 2D numbers. Alternative if Gazebo is too slow: a
three.js/Rapier browser sim fed by the same layout triangles.

### 5. CAD robot import (5a BUILT, above; 5b-5e are the rest)
See "Next slices for CAD robots" above.

### 6. Remote multiplayer (large)
Host runs the sim and the Gamemaster; players join by link. Reuse the Teams
sign-up server and Public link tunnel (`teams.py`, port 8767, join code) for
joining, and the Gazebo tab's three.js stream (`sim_view.py`) or slice 2's
2D page for the picture; controls travel over a websocket to
`controller_robots.py` inputs. A downloaded copy is the 2D page plus
`match_sim` in the browser or the existing install. Decide first: host-only
authority (simplest), then lag handling.

## Recommended order
1 (done) -> 2 (done) -> 3 (shared log format) -> 4
(accuracy, calibrated against 2D) -> 5b/5c -> 6. Slice 2 gives playtesters
something on Dec 2; 6 needs 2 first.

## Done when
- [x] `python3 -m robogame_sim.match_sim default --matches 1000 --policy greedy,random` finishes in minutes with no ROS and no display, and prints wins and mean scores.
- [x] Scores come from `Teams.score` for V1 and V2 (test compares them).
- [x] Same seed gives the same match; a custom policy object plugs in.
- [x] `--log DIR` writes position, velocity, heading and tokens per zone.
- [x] Full pytest suite passes (260 passed, 7 skipped), Gamemaster untouched.
- [x] Slice 2: a browser page plays a 2D match with keyboard and touch control (drawn every frame, `test_sim_server.py`; not yet timed in a real browser).
- [ ] Slice 4: 100 headless Gazebo matches in one command, same log format.
- [x] Slice 5a: a dropped STL robot drives in 2D (Robot lab tab) and runs fast matches.
- [ ] Slice 5c: a dropped STL robot drives in Gazebo.
- [ ] Slice 6: two people on different networks play one match.
