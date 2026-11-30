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

### 5. CAD robot import (large)
Robot sim like the arena editor: drop a robot STL into a part library
(copy `arena_layout.add_part` units/up handling), set wheels, mass and
reach in a small JSON next to it, emit an SDF with `robot_sdf.py` for 3D
and a footprint (outline plus drive model) for 2D. Other CAD formats
(STEP, OBJ, 3MF from Onshape and Inventor) convert to STL first, one
converter shared with the arena editor item. Onshape export script
(`scripts/export_onshape_arena.py`) is the starting point for the API side.

### 6. Remote multiplayer (large)
Host runs the sim and the Gamemaster; players join by link. Reuse the Teams
sign-up server and Public link tunnel (`teams.py`, port 8767, join code) for
joining, and the Gazebo tab's three.js stream (`sim_view.py`) or slice 2's
2D page for the picture; controls travel over a websocket to
`controller_robots.py` inputs. A downloaded copy is the 2D page plus
`match_sim` in the browser or the existing install. Decide first: host-only
authority (simplest), then lag handling.

## Recommended order
1 (done) -> 2 (people can see and play it) -> 3 (shared log format) -> 4
(accuracy, calibrated against 2D) -> 5 -> 6. Slice 2 gives playtesters
something on Dec 2; 6 needs 2 first.

## Done when
- [x] `python3 -m robogame_sim.match_sim default --matches 1000 --policy greedy,random` finishes in minutes with no ROS and no display, and prints wins and mean scores.
- [x] Scores come from `Teams.score` for V1 and V2 (test compares them).
- [x] Same seed gives the same match; a custom policy object plugs in.
- [x] `--log DIR` writes position, velocity, heading and tokens per zone.
- [x] Full pytest suite passes (260 passed, 7 skipped), Gamemaster untouched.
- [x] Slice 2: a browser page plays a 2D match with keyboard and touch control (drawn every frame, `test_sim_server.py`; not yet timed in a real browser).
- [ ] Slice 4: 100 headless Gazebo matches in one command, same log format.
- [ ] Slice 5: a dropped STL robot drives in 2D and in Gazebo.
- [ ] Slice 6: two people on different networks play one match.
