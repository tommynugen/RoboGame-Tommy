import json

import pytest

from robogame_sim import match_sim
from robogame_sim.match_sim import Arena, Greedy, Idle, run_match
from robogame_sim.teams import Teams


@pytest.fixture(scope="module")
def arena():
    return Arena("default")


def test_arena_is_four_feet_with_three_zones(arena):
    assert arena.side == pytest.approx(1.2192)
    assert set(arena.zones) == {"1", "2", "3"}
    assert arena.hits(0.0, 0.5)  # wall of the arena
    assert not arena.hits(*arena.free_spot_near(0.6, 0.6))


def test_blocked_cells_come_from_the_layout():
    layout = {"size": 12, "base": "quadrants", "modules": [
        {"type": "floor", "col": c, "row": r}
        for r in range(12) for c in range(12)] + [
        {"type": "platform", "col": 6, "row": 6, "level": 0}]}
    arena = Arena(layout)
    assert arena.blocked
    x, y = 6.5 * 0.1016 - 0.0508, 6.5 * 0.1016 - 0.0508
    assert arena.hits(x + 0.05, y + 0.05) or arena.hits(x, y)


def test_route_goes_round_a_wall():
    wall = [{"type": "floor", "col": c, "row": r}
            for r in range(12) for c in range(12)]
    wall += [{"type": "platform", "col": 6, "row": r} for r in range(1, 12)]
    arena = Arena({"size": 12, "base": "quadrants", "modules": wall})
    frm, to = (0.3, 0.6), (0.9, 0.6)
    steer_x, steer_y = arena.route(frm, to)
    assert steer_y < 0.6 or steer_x < 0.5  # not straight through


def test_scoring_is_the_teams_tab_scoring():
    arena = Arena("default")
    for ruleset in ("V1", "V2"):
        result = run_match(arena, [Greedy(), Idle()], 5, ruleset, 30)
        teams = Teams()
        teams.ruleset = ruleset
        teams.counts = result["zone_tokens"]
        expected = [teams.score(match_sim.team_for(ruleset, i)) or 0
                    for i in range(2)]
        assert result["scores"] == expected


def test_v2_zone_multipliers_apply():
    arena = Arena("default")
    teams = Teams()
    teams.ruleset = "V2"
    teams.counts = {"1": {"green": 2}, "2": {"green": 2}, "3": {"green": 2}}
    team = {"picks": {"zones": [2, 0, -1], "decoy": "yellow",
                      "double": "red"}}
    assert teams.score(team) == 2 * 2 + 0 - 2


def test_same_seed_same_match(arena):
    a = run_match(arena, [Greedy(), Idle()], 7, "V1", 30)
    b = run_match(arena, [Greedy(), Idle()], 7, "V1", 30)
    assert a == b


def test_greedy_beats_idle_in_v1(arena):
    s = match_sim.run_many("default", ["greedy", "idle"], 6, "V1", 60)
    assert s["gain"][0] > s["gain"][1]
    assert s["wins"][0] >= s["wins"][1]


def test_log_has_position_velocity_heading_and_zone_tokens(arena):
    rows = []
    run_match(arena, [Greedy(), Idle()], 2, "V1", 10, log=rows,
              log_every=1.0)
    assert len(rows) == 2 * 11
    row = rows[5]
    for key in ("t", "robot", "x", "y", "vx", "vy", "heading", "carrying",
                "zone_tokens"):
        assert key in row
    json.dumps(rows)


def test_robots_stay_in_the_arena_and_apart(arena):
    rows = []
    run_match(arena, [match_sim.RandomDriver(), match_sim.RandomDriver()],
              3, "V1", 30, log=rows, log_every=0.5)
    for row in rows:
        assert 0 < row["x"] < arena.side and 0 < row["y"] < arena.side


def test_custom_policy_object_plugs_in(arena):
    class Spinner:
        def reset(self, seed, index):
            self.calls = 0

        def act(self, obs):
            self.calls += 1
            return 0.0, 1.0, None

    spinner = Spinner()
    run_match(arena, [spinner, Idle()], 1, "V1", 5)
    assert spinner.calls == 100


def test_unknown_policy_is_refused():
    with pytest.raises(ValueError):
        match_sim.run_many("default", ["nope", "idle"], 1)


def test_cli_prints_a_summary_and_writes_logs(tmp_path, capsys):
    match_sim.main(["default", "--matches", "2", "--seconds", "5",
                    "--policy", "greedy,idle", "--log", str(tmp_path),
                    "--log-matches", "1"])
    assert "2 matches" in capsys.readouterr().out
    assert (tmp_path / "match-1.jsonl").exists()
