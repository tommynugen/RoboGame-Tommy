"""Team sign-up from phones, for the Gamemaster's Teams tab.

The Teams tab shows a QR code. A phone that scans it opens the sign-up
page, served on every network the computer is on (port 8767), where a
team picks its name and how many points each token colour is worth to
it, say 5 for red, 3 for blue and 1 for yellow. Each sign-up is saved,
shown on the Teams tab and published on /game/teams (std_msgs/String,
JSON, latched) for any ROS node that keeps score:

    {"tokens": ["red", "blue", "yellow"],
     "teams": [{"name": "Bolt", "points": {"red": 5, "blue": 3,
                "yellow": 1}, "updated": 1730900000.0}]}

That is ruleset V1. In ruleset V2 a team instead gives each of the three
zones a different multiplier (from the Gamemaster's choices, 2x, 0x and -1x at
first, shown in the order the Gamemaster sets), picks one colour as its
decoy (worth -1 a token) and another as its 2x token (worth 2); every
other colour is worth 1. The Gamemaster enters how many tokens of each
colour sit in each zone, and each team's score is worked out from that:

    score = sum over zones and colours of count x token worth x multiplier

In V1 the score is the tokens' count times the team's points per colour,
zones aside. Ruleset Zones takes its rules from the Scoring tab's match
settings (scoring.py) instead: each token colour's value, each zone's
multiplier, and which team (if any) a zone or a colour belongs to. A team
there needs only its name. Under any ruleset the Gamemaster can add or
take points from a team by hand (adjust), and those freeze with the rest
at 0:00. Scores go out on /game/teams too, with the ruleset.

Only the sign-up page and its one API are open to the network; the rest
of the Gamemaster stays on this computer. A phone keeps its team's id,
so scanning again edits the same team.

Phones off this computer's Wi-Fi (on mobile data, say) sign up through a
public link: the tab's "Public link" switch starts a Cloudflare quick
tunnel (cloudflared, free, no account) to the sign-up server, and the QR
code then shows its https://....trycloudflare.com address with a join
code. Requests that come through the tunnel need that code, and each
start makes a new one, so an old link stops working.

Once signed up, a phone shows the arena live (/live, live.html): a drawn
map or the camera's picture, with tokens, robots and scores labelled as
the Teams tab's Phone view switches allow (phone_view.py). The tab's
second QR code is for spectators: the same view at /watch, with no team.
Changes reach the phones at once over one event stream each
(/api/live/events).
"""

import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from robogame_sim import phone_view, qr

HERE = os.path.dirname(os.path.realpath(__file__))
TAB_PAGE = os.path.join(HERE, "teams.html")
SIGNUP_PAGE = os.path.join(HERE, "signup.html")
LIVE_PAGE = os.path.join(HERE, "live.html")
FILE_NAME = "teams.json"
TOPIC = "/game/teams"
PORT = 8767
TOKENS = ["red", "blue", "yellow"]
MAX_TEAMS = 64
MAX_NAME = 24  # characters
MAX_POINTS = 100  # a token's worth, at most
RULESETS = ("V1", "V2", "Zones")
V2_COLOURS = ["red", "green", "blue", "yellow"]
MULTIPLIERS = [2, 0, -1]  # V2's zone multiplier choices, in display order
ZONES = ["1", "2", "3"]
DECOY, DOUBLE = -1, 2  # V2 token worths; any other colour is worth 1
MAX_MULTIPLIER = 10  # a multiplier choice is -10 to 10
MAX_COUNT = 99  # tokens of one colour in one zone, at most
MAX_ADJUST = 10000  # points added or taken by hand, either way, at most
DEFAULT_MATCH_SECONDS = 120  # 2:00 match length by default
MIN_MATCH_SECONDS = 10
MAX_MATCH_SECONDS = 3600
COLOUR = re.compile(r"^[a-z]{3,20}$")  # a CSS colour name
HTML = "text/html; charset=utf-8"
# The address cloudflared prints once its quick tunnel is up.
TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def parse_duration(given, strict=False):
    """Match length in whole seconds, from a number or text like '2:00',
    '90s', or '3m'. Bad values raise ValueError if strict, else the
    default comes back."""
    try:
        if isinstance(given, bool) or given is None:
            raise ValueError("give a match length")
        if isinstance(given, (int, float)):
            seconds = int(round(given))
        elif isinstance(given, str):
            text = given.strip().lower()
            if not text:
                raise ValueError("give a match length")
            if ":" in text:
                parts = text.split(":")
                if len(parts) != 2:
                    raise ValueError("use mm:ss, like 2:00")
                minutes, secs = int(parts[0]), int(parts[1])
                if minutes < 0 or not 0 <= secs < 60:
                    raise ValueError("use mm:ss, like 2:00")
                seconds = minutes * 60 + secs
            elif text.endswith("m"):
                seconds = int(round(float(text[:-1].strip()) * 60))
            elif text.endswith("s"):
                seconds = int(round(float(text[:-1].strip())))
            else:
                seconds = int(text)
        else:
            raise ValueError("give a match length in seconds or mm:ss")
        if not MIN_MATCH_SECONDS <= seconds <= MAX_MATCH_SECONDS:
            raise ValueError(
                f"match length must be {MIN_MATCH_SECONDS} s to "
                f"{MAX_MATCH_SECONDS // 60} min")
        return seconds
    except ValueError:
        if strict:
            raise
        return DEFAULT_MATCH_SECONDS


def format_clock(seconds):
    """Whole seconds as M:SS, rounded up so 0:00 only shows when time is up."""
    whole = max(0, int(seconds + 0.9999)) if seconds > 0 else 0
    return f"{whole // 60}:{whole % 60:02d}"


def parse_multipliers(given, strict=False):
    """V2's multiplier choices, in display order, from a list or text like
    "2x, 0x, -1x". Bad ones raise ValueError if strict, else the
    defaults come back."""
    try:
        if isinstance(given, str):
            given = [part for part in re.split(r"[\s,]+", given) if part]
        if not isinstance(given, list):
            raise ValueError("multipliers should be a list")
        clean = []
        for value in given:
            text = str(value).strip().rstrip("xX")
            try:
                value = int(text)
            except ValueError:
                raise ValueError(f"{text!r} is not a whole number")
            if abs(value) > MAX_MULTIPLIER:
                raise ValueError(f"keep multipliers to -{MAX_MULTIPLIER} "
                                 f"to {MAX_MULTIPLIER}")
            if value not in clean:
                clean.append(value)
        if len(clean) < len(ZONES):
            raise ValueError(f"give at least {len(ZONES)} multipliers, one "
                             "for each zone")
        return clean
    except ValueError:
        if strict:
            raise
        return list(MULTIPLIERS)


def parse_colours(given, strict=False):
    """V2's token colours, at least two (a decoy and a 2x token)."""
    try:
        if isinstance(given, str):
            given = re.split(r"[\s,]+", given)
        if not isinstance(given, list):
            raise ValueError("colours should be a list")
        clean = []
        for colour in given:
            colour = str(colour).strip().lower()
            if not colour:
                continue
            if not COLOUR.match(colour):
                raise ValueError(f"{colour!r} is not a colour name")
            if colour not in clean:
                clean.append(colour)
        if len(clean) < 2:
            raise ValueError("give at least two colours: a decoy and a "
                             "2x token")
        return clean
    except ValueError:
        if strict:
            raise
        return list(V2_COLOURS)


def parse_counts(given, colours, strict=False, zones=ZONES):
    """Tokens per zone and colour, {zone: {colour: count}}, keeping only
    known zones and colours and leaving out zeros."""
    if not isinstance(given, dict):
        if strict:
            raise ValueError("counts should be {zone: {colour: count}}")
        return {}
    clean = {}
    for zone, row in given.items():
        zone = str(zone)
        if zone not in zones or not isinstance(row, dict):
            continue
        for colour, count in row.items():
            if colour not in colours:
                continue
            if isinstance(count, str) and count.strip() == "":
                count = 0
            try:
                count = int(count)
            except (TypeError, ValueError):
                if strict:
                    raise ValueError(f"zone {zone} {colour}: give a "
                                     "whole number")
                continue
            if not 0 <= count <= MAX_COUNT:
                if strict:
                    raise ValueError(f"zone {zone} {colour}: 0 to "
                                     f"{MAX_COUNT} tokens")
                continue
            if count:
                clean.setdefault(zone, {})[colour] = count
    return clean


def teams_file():
    return os.path.join(os.path.expanduser("~/.local/share/robogame_sim"),
                        FILE_NAME)


def lan_address():
    """This computer's address on its network, the one a phone on the same
    Wi-Fi reaches it at. Sends nothing: connecting a UDP socket only picks
    the way out."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))
            return probe.getsockname()[0]
        except OSError:
            return "127.0.0.1"


class Teams:
    """The teams signed up and the token colours they give points to.
    path is the JSON file they are kept in, or None to keep them in
    memory only."""

    def __init__(self, book=None, path=None, port=PORT, host=None,
                 clock=time.monotonic):
        self.book = book
        self.path = path
        self.port = port
        self.host = host
        self._clock = clock
        self.lock = threading.Lock()
        self.tokens = list(TOKENS)
        self.ruleset = "V1"
        self.multipliers = list(MULTIPLIERS)
        self.v2_colours = list(V2_COLOURS)
        self.counts = {}  # zone: {colour: tokens there}
        # "manual" (typed) or "camera" (the Vision tab's count, which
        # keeps replacing counts). Typing a count goes back to manual.
        self.counts_from = "manual"
        # id: {"name", "points" (V1), "picks" (V2), "updated"}
        self.teams = {}
        # id: points added (or taken, under 0) by hand this match
        self.adjust = {}
        # Ruleset Zones' rules: a function giving the Scoring tab's match
        # settings, and one giving a team's points from them, (rules,
        # counts, team name) -> points. Set by scoring.Scoring.
        self.rules = None
        self.points = None
        # Match timer: configurable length, start/pause/reset, freezes scores
        # when time runs out.
        self.match_duration = DEFAULT_MATCH_SECONDS
        self._timer_state = "ready"  # ready | running | paused | finished
        self._timer_remaining = float(DEFAULT_MATCH_SECONDS)
        self._timer_end = None
        self._frozen_scores = None  # {team_id: score} while finished
        self._counts_unlocked = False  # referee final-count entry at 0:00
        self._match = 1  # counts up at each reset, so a log knows a new match
        self.publish = None
        self.server = None
        self.error = None
        # The public link: cloudflared's process, its address, the join code
        self.cloudflared = "cloudflared"
        self.tunnel = None
        self.public = None
        self.code = None
        self.public_note = ""
        # The phones' live view: the Gamemaster's switches, and functions
        # giving the arena's map (phone_view.arena_map) and the small
        # video (phone_view.SmallVideo.next). Set by scoring.Scoring.
        self.phone = phone_view.PhoneView()
        self.arena = None
        self.video = None
        self.load()

    def say(self, text, level="info"):
        if self.book is not None:
            self.book.add("teams", text, level)

    # Saving

    def load(self):
        if not self.path or not os.path.exists(self.path):
            return
        try:
            with open(self.path) as file:
                saved = json.load(file)
            self.tokens = [t for t in saved.get("tokens", TOKENS)
                           if isinstance(t, str) and COLOUR.match(t)]
            if saved.get("ruleset") in RULESETS:
                self.ruleset = saved["ruleset"]
            self.multipliers = parse_multipliers(
                saved.get("multipliers", MULTIPLIERS))
            self.v2_colours = parse_colours(
                saved.get("v2_colours", V2_COLOURS))
            self.counts = parse_counts(saved.get("counts", {}),
                                       self.all_colours())
            self.adjust = {key: int(value) for key, value in
                           saved.get("adjust", {}).items()
                           if isinstance(value, (int, float))}
            self.match_duration = parse_duration(
                saved.get("match_duration", DEFAULT_MATCH_SECONDS))
            self._timer_remaining = float(self.match_duration)
            self.teams = {key: team for key, team in
                          saved.get("teams", {}).items()
                          if isinstance(team, dict) and "name" in team}
            self.phone.load(saved.get("phone"))
        except (OSError, ValueError, AttributeError) as error:
            self.say(f"Could not read {self.path}: {error}", "warn")

    def save(self):
        """Saves and publishes. Called with the lock held."""
        if self.path:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w") as file:
                json.dump({"tokens": self.tokens, "ruleset": self.ruleset,
                           "multipliers": self.multipliers,
                           "v2_colours": self.v2_colours,
                           "match_duration": self.match_duration,
                           "counts": self.counts, "teams": self.teams,
                           "adjust": self.adjust,
                           "phone": self.phone.saved()},
                          file, indent=1)
        if self.publish is not None:
            self.publish(json.dumps(self.message()))
        self.phone.poke()

    def message(self):
        self._sync_timer()
        return {"tokens": list(self.tokens), "ruleset": self.ruleset,
                "colours": self.colours(), "zones": self.zones(),
                "multipliers": list(self.multipliers),
                "counts": self.counts, "counts_from": self.counts_from,
                "timer": self._timer_snapshot(),
                "teams": [{"name": team["name"],
                           "points": dict(team.get("points", {})),
                           "picks": team.get("picks"),
                           "score": self.score(team, key),
                           "adjust": self.adjust.get(key, 0),
                           "updated": team["updated"]}
                          for key, team in
                          sorted(self.teams.items(),
                                 key=lambda kv: kv[1]["updated"])]}

    # Match timer

    def _sync_timer(self):
        """Advances a running match timer and freezes scores when time is up.
        Called with self.lock held. Returns True on the transition to finished."""
        if self._timer_state != "running":
            return False
        left = self._timer_end - self._clock()
        if left > 0:
            self._timer_remaining = left
            return False
        self._timer_remaining = 0.0
        self._timer_end = None
        self._timer_state = "finished"
        self._counts_unlocked = False
        self._frozen_scores = {
            key: self._compute_score(team, key)
            for key, team in self.teams.items()
        }
        return True

    def _timer_snapshot(self):
        return {
            "duration": self.match_duration,
            "remaining": round(self._timer_remaining, 2),
            "state": self._timer_state,
            "match": self._match,
            "frozen": self._timer_state == "finished",
            "counts_unlocked": (
                self._timer_state == "finished" and self._counts_unlocked
            ),
        }

    def timer_state(self):
        """Compact timer status for the Gamemaster shell's status bar."""
        with self.lock:
            finished = self._sync_timer()
            snap = self._timer_snapshot()
            if finished and self.publish is not None:
                self.publish(json.dumps(self.message()))
        if finished:
            self.say("Match time is up; scores are frozen.")
        return snap

    def set_timer(self, body):
        """Controls the match timer: {"action": "start"|"pause"|"reset",
        "duration": seconds or "mm:ss"}, either or both."""
        if not isinstance(body, dict):
            raise ValueError("send a JSON object")
        log_note = None
        with self.lock:
            finished = self._sync_timer()
            if "duration" in body and body["duration"] is not None:
                duration = parse_duration(body["duration"], strict=True)
                self.match_duration = duration
                if self._timer_state == "ready":
                    self._timer_remaining = float(duration)
                log_note = f"Match length set to {format_clock(duration)}."
                self.save()
            action = body.get("action")
            if action is not None:
                if action == "start":
                    if self._timer_state == "finished":
                        raise ValueError(
                            "time is up — reset the timer to start a new match")
                    if self._timer_state in ("ready", "paused"):
                        self._timer_state = "running"
                        self._timer_end = self._clock() + self._timer_remaining
                        log_note = ("Match timer started "
                                    f"({format_clock(self._timer_remaining)}).")
                        if self.publish is not None:
                            self.publish(json.dumps(self.message()))
                elif action == "pause":
                    if self._timer_state == "running":
                        self._timer_remaining = max(
                            0.0, self._timer_end - self._clock())
                        self._timer_end = None
                        self._timer_state = "paused"
                        log_note = ("Match timer paused "
                                    f"({format_clock(self._timer_remaining)} left).")
                        if self.publish is not None:
                            self.publish(json.dumps(self.message()))
                elif action == "reset":
                    self._timer_state = "ready"
                    self._timer_remaining = float(self.match_duration)
                    self._timer_end = None
                    self._frozen_scores = None
                    self._counts_unlocked = False
                    self._match += 1
                    self.adjust = {}
                    self.save()
                    log_note = ("Match timer reset "
                                f"({format_clock(self.match_duration)}).")
                    if self.publish is not None:
                        self.publish(json.dumps(self.message()))
                elif action == "unlock_counts":
                    if self._timer_state != "finished":
                        raise ValueError(
                            "counts are only locked after time is up")
                    self._counts_unlocked = True
                    log_note = (
                        "Final count entry unlocked (clock stays at 0:00).")
                    if self.publish is not None:
                        self.publish(json.dumps(self.message()))
                elif action == "lock_counts":
                    if self._timer_state != "finished":
                        raise ValueError(
                            "counts are only locked after time is up")
                    self._counts_unlocked = False
                    self._frozen_scores = {
                        key: self._compute_score(team, key)
                        for key, team in self.teams.items()
                    }
                    log_note = "Final counts re-locked."
                    if self.publish is not None:
                        self.publish(json.dumps(self.message()))
                else:
                    raise ValueError(
                        "action should be start, pause, reset, unlock_counts "
                        "or lock_counts")
        if finished:
            self.say("Match time is up; scores are frozen.")
        if log_note:
            self.say(log_note)

    # Rules and scores

    def zone_rules(self):
        """The Scoring tab's match settings, or None without them."""
        return self.rules() if self.rules is not None else None

    def colours(self):
        """The token colours of the ruleset in use."""
        if self.ruleset == "Zones":
            rules = self.zone_rules()
            return list(rules["colours"]) if rules else []
        return list(self.tokens if self.ruleset == "V1" else self.v2_colours)

    def zones(self):
        """The zones of the ruleset in use."""
        if self.ruleset == "Zones":
            rules = self.zone_rules()
            return [zone["id"] for zone in rules["zones"]] if rules else []
        return list(ZONES)

    def all_colours(self):
        rules = self.zone_rules()
        extra = list(rules["colours"]) if rules else []
        return self.tokens + [c for c in dict.fromkeys(self.v2_colours + extra)
                              if c not in self.tokens]

    def all_zones(self):
        rules = self.zone_rules()
        extra = [zone["id"] for zone in rules["zones"]] if rules else []
        return list(dict.fromkeys(ZONES + extra))

    def _compute_score(self, team, key=None):
        """Live score from the tokens in the zones, by the ruleset in use,
        plus what was added by hand; None for a team with no V2 picks
        under V2."""
        if key is None:
            key = next((k for k, t in self.teams.items() if t is team), None)
        total = self._token_score(team)
        if total is None:
            return None
        total += self.adjust.get(key, 0)
        return int(total) if float(total).is_integer() else round(total, 2)

    def _token_score(self, team):
        total = 0
        if self.ruleset == "Zones":
            rules = self.zone_rules()
            if rules is None or self.points is None:
                return 0
            return self.points(rules, self.counts, team["name"])
        if self.ruleset == "V1":
            points = team.get("points", {})
            for zone in ZONES:
                for colour, count in self.counts.get(zone, {}).items():
                    total += count * points.get(colour, 0)
            return total
        picks = team.get("picks")
        if not picks:
            return None
        for index, zone in enumerate(ZONES):
            multiplier = picks["zones"][index]
            for colour, count in self.counts.get(zone, {}).items():
                if colour not in self.v2_colours:
                    continue
                worth = DECOY if colour == picks["decoy"] else \
                    DOUBLE if colour == picks["double"] else 1
                total += count * worth * multiplier
        return total

    def score(self, team, key=None):
        """The team's score, frozen once match time runs out until reset."""
        if self._frozen_scores is not None:
            if key is None:
                for k, candidate in self.teams.items():
                    if candidate is team:
                        key = k
                        break
            if key in self._frozen_scores:
                return self._frozen_scores[key]
        return self._compute_score(team, key)

    def check_picks(self, given):
        """A V2 team's picks from a phone: {"zones": [three multipliers],
        "decoy": colour, "double": colour}."""
        if not isinstance(given, dict):
            raise ValueError("pick the zone multipliers and tokens")
        zones = given.get("zones")
        if not isinstance(zones, list) or len(zones) != len(ZONES):
            raise ValueError(f"give all {len(ZONES)} zones a multiplier")
        clean = []
        for number, value in zip(ZONES, zones):
            try:
                value = int(str(value).strip().rstrip("xX"))
            except ValueError:
                raise ValueError(f"pick a multiplier for zone {number}")
            if value not in self.multipliers:
                raise ValueError(f"zone {number}: pick one of " + ", ".join(
                    f"{m}x" for m in self.multipliers))
            if value in clean:
                raise ValueError(f"zone {number}: {value}x is already used; "
                                 "give each zone a different multiplier")
            clean.append(value)
        decoy, double = given.get("decoy"), given.get("double")
        for colour, what in ((decoy, "decoy"), (double, "2x token")):
            if colour not in self.v2_colours:
                raise ValueError(f"pick a colour for the {what}")
        if decoy == double:
            raise ValueError("the decoy and the 2x token must be "
                             "different colours")
        return {"zones": clean, "decoy": decoy, "double": double}

    def set_rules(self, body):
        """The Gamemaster's rules: {"ruleset", "multipliers" (V2's choices,
        in display order), "colours" (V2's token colours)}, each
        optional."""
        with self.lock:
            ruleset = body.get("ruleset", self.ruleset)
            if ruleset not in RULESETS:
                raise ValueError("ruleset should be V1 or V2")
            multipliers = self.multipliers
            if "multipliers" in body:
                multipliers = parse_multipliers(body["multipliers"],
                                                strict=True)
            colours = self.v2_colours
            if "colours" in body:
                colours = parse_colours(body["colours"], strict=True)
            self.ruleset = ruleset
            self.multipliers = multipliers
            self.v2_colours = colours
            for team in self.teams.values():
                picks = team.get("picks")
                if picks and (picks["decoy"] not in colours
                              or picks["double"] not in colours):
                    team["picks"] = None
            self.save()
        self.say(f"Ruleset {ruleset}: multipliers " + ", ".join(
            f"{m}x" for m in multipliers) + "; V2 colours " +
            ", ".join(colours))

    def set_counts(self, counts):
        """The tokens in each zone, from the score calculator: {zone:
        {colour: count}}. Blocked once match time is up until unlocked for
        final counts or reset."""
        finished = False
        with self.lock:
            finished = self._sync_timer()
            if self._timer_state == "finished" and not self._counts_unlocked:
                if finished and self.publish is not None:
                    self.publish(json.dumps(self.message()))
                blocked = True
            else:
                blocked = False
                self.counts = parse_counts(counts, self.all_colours(),
                                           strict=True,
                                           zones=self.all_zones())
                if self.counts_from == "camera":
                    self.counts_from = "manual"
                    self.say("Counts typed by hand; the camera count is off")
                if self._timer_state == "finished":
                    self._frozen_scores = {
                        key: self._compute_score(team, key)
                        for key, team in self.teams.items()
                    }
                self.save()
        if finished:
            self.say("Match time is up; scores are frozen.")
        if blocked:
            raise ValueError(
                "time is up — unlock final counts or reset the match timer "
                "to change scores")

    def set_counts_from(self, source):
        """"camera" lets the Vision tab's token count replace the counts;
        "manual" keeps what is typed."""
        if source not in ("manual", "camera"):
            raise ValueError("counts come from manual or camera")
        with self.lock:
            if source != self.counts_from:
                self.say(f"Token counts from the {source}")
            self.counts_from = source

    def camera_counts(self, counts):
        """The Vision tab's count, {zone: {colour: n}}. Used only while
        the counts come from the camera; colours and zones not known are
        left out."""
        with self.lock:
            if self.counts_from != "camera":
                return
            self._sync_timer()
            if self._timer_state == "finished" and not self._counts_unlocked:
                return  # time is up: the camera cannot change the scores
            clean = parse_counts(counts, self.all_colours(),
                                 zones=self.all_zones())
            if clean != self.counts:
                self.counts = clean
                if self._timer_state == "finished":
                    self._frozen_scores = {
                        key: self._compute_score(team, key)
                        for key, team in self.teams.items()
                    }

    def listed(self):
        return sorted(self.teams.values(), key=lambda t: t["updated"])

    # ROS side

    def attach(self, node):
        """Publishes /game/teams on node, latched, now and on each
        change."""
        from rclpy.qos import DurabilityPolicy, QoSProfile
        from std_msgs.msg import String
        publisher = node.create_publisher(String, TOPIC, QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.publish = lambda data: publisher.publish(String(data=data))
        with self.lock:
            self.publish(json.dumps(self.message()))

    # Changes

    def sign_up(self, body):
        """A team from a phone: {"id" (to edit it, or none for a new
        team), "name", and under V1 "points": {colour: points}, under V2
        "picks" (see check_picks)}. Returns the team with its id."""
        name = " ".join(str(body.get("name", "")).split())
        if not name:
            raise ValueError("give the team a name")
        if len(name) > MAX_NAME:
            raise ValueError(f"keep the name to {MAX_NAME} letters")
        finished = False
        blocked = False
        with self.lock:
            finished = self._sync_timer()
            if self._timer_state == "finished":
                if finished and self.publish is not None:
                    self.publish(json.dumps(self.message()))
                blocked = True
            else:
                key = body.get("id")
                if key not in self.teams:
                    key = None
                old = self.teams.get(key, {})
                points = dict(old.get("points", {}))
                picks = old.get("picks")
                if self.ruleset == "V2":
                    picks = self.check_picks(body.get("picks"))
                elif self.ruleset == "V1":
                    points = self.check_points(body.get("points"))
                for other_key, other in self.teams.items():
                    if other_key != key and \
                            other["name"].casefold() == name.casefold():
                        raise ValueError(f"{other['name']} is taken; "
                                         "pick another name")
                if key is None:
                    if len(self.teams) >= MAX_TEAMS:
                        raise ValueError("the game is full")
                    key = secrets.token_hex(4)
                    verb = "signed up"
                else:
                    verb = "changed"
                team = {"name": name, "points": points, "picks": picks,
                        "updated": time.time()}
                self.teams[key] = team
                self.save()
        if finished:
            self.say("Match time is up; scores are frozen.")
        if blocked:
            raise ValueError(
                "time is up — team picks are locked until the match timer "
                "is reset")
        if self.ruleset == "Zones":
            self.say(f"Team {name} {verb}")
        elif self.ruleset == "V2":
            self.say(f"Team {name} {verb}: zones " + ", ".join(
                f"{m}x" for m in picks["zones"]) +
                f"; 2x {picks['double']}, decoy {picks['decoy']}")
        else:
            self.say(f"Team {name} {verb}: " + ", ".join(
                f"{colour} {value}" for colour, value in points.items()))
        return {"id": key, **team}

    def add_points(self, key, delta=None, value=None):
        """Adds delta points to a team by hand (or sets its hand-given
        points to value). Locked once time is up, as the counts are,
        until final counts are unlocked or the timer reset. Gives the
        change made."""
        with self.lock:
            finished = self._sync_timer()
            if key not in self.teams:
                raise ValueError("no such team")
            if self._timer_state == "finished" and not self._counts_unlocked:
                if finished and self.publish is not None:
                    self.publish(json.dumps(self.message()))
                raise ValueError(
                    "time is up — unlock final counts or reset the match "
                    "timer to change scores")
            try:
                if value is not None:
                    new = int(value)
                else:
                    new = self.adjust.get(key, 0) + int(delta)
            except (TypeError, ValueError):
                raise ValueError("give the points as a whole number") \
                    from None
            if abs(new) > MAX_ADJUST:
                raise ValueError(f"keep points by hand to -{MAX_ADJUST} to "
                                 f"{MAX_ADJUST}")
            old = self.adjust.get(key, 0)
            if new:
                self.adjust[key] = new
            else:
                self.adjust.pop(key, None)
            if self._timer_state == "finished":
                self._frozen_scores = {
                    k: self._compute_score(team, k)
                    for k, team in self.teams.items()}
            self.save()
            name = self.teams[key]["name"]
        change = new - old
        if change:
            self.say(f"{name}: {change:+d} by hand (now {new:+d} in all)")
        return change

    def check_points(self, given):
        """A V1 team's points per token colour."""
        if not isinstance(given, dict):
            raise ValueError("points should be one number per colour")
        points = {}
        for colour in self.tokens:
            value = given.get(colour, 0)
            if isinstance(value, str) and value.strip() == "":
                value = 0
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise ValueError(f"{colour} should be a whole number")
            if not 0 <= value <= MAX_POINTS:
                raise ValueError(
                    f"{colour} should be 0 to {MAX_POINTS} points")
            points[colour] = value
        return points

    def set_tokens(self, tokens):
        if isinstance(tokens, str):
            tokens = re.split(r"[\s,]+", tokens)
        if not isinstance(tokens, list):
            raise ValueError("tokens should be a list of colours")
        clean = []
        for token in tokens:
            token = str(token).strip().lower()
            if not token:
                continue
            if not COLOUR.match(token):
                raise ValueError(f"{token!r} is not a colour name")
            if token not in clean:
                clean.append(token)
        if not clean:
            raise ValueError("give at least one token colour")
        with self.lock:
            self.tokens = clean
            for team in self.teams.values():
                old = team.get("points", {})
                team["points"] = {c: old.get(c, 0) for c in clean}
            self.save()
        self.say("Token colours: " + ", ".join(clean))

    def remove(self, key):
        with self.lock:
            team = self.teams.pop(key, None)
            if team is None:
                raise ValueError("no such team")
            self.adjust.pop(key, None)
            self.phone.forget(key)
            if self._frozen_scores is not None:
                self._frozen_scores.pop(key, None)
            self.save()
        self.say(f"Team {team['name']} removed.")

    def clear(self):
        with self.lock:
            for key in self.teams:
                self.phone.forget(key)
            self.teams.clear()
            self.adjust.clear()
            if self._frozen_scores is not None:
                self._frozen_scores.clear()
            self.save()
        self.say("All teams removed.")

    # The phones' live view

    def set_phone(self, body):
        """The Phone view switches, from the Teams tab: see
        phone_view.PhoneView.change."""
        with self.lock:
            said = self.phone.change(body, self.teams)
            who = body.get("team")
            if who == phone_view.SPECTATOR:
                said = f"Spectators: {said}"
            elif who is not None:
                said = f"{self.teams[who]['name']}: {said}"
            self.save()
        if said:
            self.say(f"Phone view: {said}")

    def live(self, key):
        """What the phone of team key (None or unknown: a spectator)
        sees now: phone_view.for_phone, plus the timer and ruleset."""
        with self.lock:
            finished = self._sync_timer()
            if finished and self.publish is not None:
                self.publish(json.dumps(self.message()))
            team = self.teams.get(key)
            if team is None:
                key = None
            scores = [{"id": k, "name": t["name"],
                       "score": self.score(t, k)}
                      for k, t in sorted(self.teams.items(),
                                         key=lambda kv: kv[1]["updated"])]
            timer = self._timer_snapshot()
            ruleset = self.ruleset
        arena = self.arena() if self.arena is not None else None
        out = phone_view.for_phone(self.phone, arena, scores, key,
                                   team["name"] if team else None)
        out.update(timer=timer, ruleset=ruleset)
        return out

    # The Gamemaster's routes, for the Teams tab

    def lan_url(self):
        return f"http://{self.host or lan_address()}:{self.port}/"

    def url(self):
        """The QR code's address: the public link while it is up."""
        if self.public:
            return f"{self.public}/?code={self.code}"
        return self.lan_url()

    def watch_url(self):
        """The spectators' QR code's address: the live view, no team."""
        if self.public:
            return f"{self.public}/watch?code={self.code}"
        return self.lan_url() + "watch"

    # The public link, for phones on any network

    def start_public(self):
        if self.tunnel is not None:
            return
        program = shutil.which(self.cloudflared)
        if program is None:
            self.public_note = ("cloudflared is not installed; see the "
                                "README's Teams section")
            self.say(f"Public link is off: {self.public_note}.", "error")
            return
        self.code = secrets.token_hex(3)
        self.public = None
        self.public_note = "Starting…"
        self.tunnel = subprocess.Popen(
            [program, "tunnel", "--no-autoupdate", "--url",
             f"http://localhost:{self.port}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, text=True)
        threading.Thread(target=self.watch_tunnel, args=(self.tunnel,),
                         daemon=True).start()

    def watch_tunnel(self, tunnel):
        """Reads cloudflared's log for its address, then waits it out."""
        last = ""
        for line in tunnel.stderr:
            found = TUNNEL_URL.search(line)
            if found and self.tunnel is tunnel and not self.public:
                self.public = found.group(0)
                self.public_note = ""
                self.say(f"Public sign-up link on {self.url()}")
            elif line.strip():
                last = line.strip()[-160:]
        tunnel.wait()
        if self.tunnel is tunnel:  # it ended by itself
            self.tunnel = self.public = None
            self.public_note = f"cloudflared stopped: {last or 'no reason'}"
            self.say(f"Public link is off: {self.public_note}", "error")

    def stop_public(self):
        tunnel, self.tunnel = self.tunnel, None
        self.public = None
        self.public_note = ""
        if tunnel is not None:
            tunnel.terminate()
            try:
                tunnel.wait(timeout=5)
            except subprocess.TimeoutExpired:
                tunnel.kill()
            self.say("Public link off; phones must be on this Wi-Fi.")

    def allows(self, headers, query):
        """Whether a phone's request may go ahead. One that came through
        the tunnel (cloudflared adds Cf-Connecting-Ip) needs the code."""
        if headers.get("Cf-Connecting-Ip") is None:
            return True
        given = parse_qs(query).get("code", [""])[0]
        code = self.code if self.tunnel is not None else None
        return bool(code) and secrets.compare_digest(given, code)

    def state(self):
        with self.lock:
            finished = self._sync_timer()
            if finished and self.publish is not None:
                self.publish(json.dumps(self.message()))
            reply = {"url": self.url(), "lan_url": self.lan_url(),
                     "public": self.tunnel is not None,
                     "public_up": bool(self.public),
                     "public_note": self.public_note,
                     "tokens": list(self.tokens),
                     "ruleset": self.ruleset, "rulesets": list(RULESETS),
                     "multipliers": list(self.multipliers),
                     "v2_colours": list(self.v2_colours),
                     "colours": self.colours(), "zones": self.zones(),
                     "counts": self.counts, "max_count": MAX_COUNT,
                     "counts_from": self.counts_from,
                     "timer": self._timer_snapshot(),
                     "teams": [{"id": key, **team,
                                "score": self.score(team, key),
                                "adjust": self.adjust.get(key, 0)}
                               for key, team in
                               sorted(self.teams.items(),
                                      key=lambda kv: kv[1]["updated"])],
                     "serving": self.server is not None, "error": self.error,
                     "topic": TOPIC, "watch_url": self.watch_url(),
                     "phone": dict(self.phone.saved(),
                                   labels=list(phone_view.LABELS),
                                   modes=list(phone_view.MODES),
                                   video=self.video is not None)}
        if finished:
            self.say("Match time is up; scores are frozen.")
        return reply

    def get(self, path):
        if path == "/api/teams":
            return 200, self.state()
        if path == "/api/teams/qr.svg":
            return 200, qr.svg(self.url()).encode(), "image/svg+xml"
        if path == "/api/teams/watch-qr.svg":
            return 200, qr.svg(self.watch_url()).encode(), "image/svg+xml"
        return None

    def post(self, path, read_body):
        try:
            if path == "/api/teams/tokens":
                self.set_tokens(read_body().get("tokens"))
                return 200, self.state()
            if path == "/api/teams/rules":
                self.set_rules(read_body())
                return 200, self.state()
            if path == "/api/teams/counts":
                self.set_counts(read_body().get("counts", {}))
                return 200, self.state()
            if path == "/api/teams/counts_from":
                self.set_counts_from(read_body().get("source"))
                return 200, self.state()
            if path == "/api/teams/timer":
                self.set_timer(read_body())
                return 200, self.state()
            if path == "/api/teams/adjust":
                body = read_body()
                self.add_points(body.get("id"), body.get("delta"),
                                body.get("value"))
                return 200, self.state()
            if path == "/api/teams/phone":
                self.set_phone(read_body())
                return 200, self.state()
            if path == "/api/teams/remove":
                self.remove(read_body().get("id"))
                return 200, self.state()
            if path == "/api/teams/public":
                if read_body().get("on"):
                    self.start_public()
                else:
                    self.stop_public()
                return 200, self.state()
            if path == "/api/teams/clear":
                self.clear()
                return 200, self.state()
        except ValueError as error:
            return 400, {"error": str(error)}
        return None

    # The sign-up server, open to the network

    def serve(self):
        """Starts the sign-up page on every network, port self.port."""
        try:
            self.server = ThreadingHTTPServer(("0.0.0.0", self.port),
                                              signup_handler(self))
        except OSError as error:
            self.error = f"port {self.port} is busy: {error.strerror}"
            self.say(f"Phone sign-up is off: {self.error}", "error")
            return
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()
        self.say(f"Phone sign-up on {self.url()}")

    def stop(self):
        self.stop_public()
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


DENIED = (b"<!doctype html><meta name=viewport content='width=device-width'>"
          b"<p style='font:18px sans-serif;margin:2em'>This sign-up link has "
          b"run out. Scan the QR code on the Gamemaster again.</p>")


# A phone's event stream sends what changed at most this often, and a
# comment line after this long quiet so it is not taken for dead (s).
LIVE_EVERY = 1.0 / phone_view.MAP_HZ
LIVE_PING = 15.0


def live_key(view):
    """What a phone's view is compared by: all but the seconds left on a
    running clock, which the phone counts down itself."""
    timer = dict(view.get("timer") or {})
    if timer.get("state") == "running":
        timer.pop("remaining", None)
    return json.dumps(dict(view, timer=timer), sort_keys=True)


def signup_handler(teams):
    """The phones' side: the sign-up page and /api/signup, and the live
    view (/live for a team, /watch for spectators) with /api/live, its
    event stream and the small video. Nothing else."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "robogame_signup"

        def log_message(self, format, *args):
            pass

        def reply(self, status, body, kind="application/json"):
            data = body if isinstance(body, bytes) else \
                json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlsplit(self.path)
            if not teams.allows(self.headers, url.query):
                if url.path.startswith("/api/"):
                    return self.reply(403, {"error": "this link has run "
                                            "out; scan the QR code again"})
                return self.reply(403, DENIED, HTML)
            if url.path in ("/", "/index.html"):
                with open(SIGNUP_PAGE, "rb") as file:
                    return self.reply(200, file.read(), HTML)
            if url.path in ("/live", "/watch"):
                with open(LIVE_PAGE, "rb") as file:
                    return self.reply(200, file.read(), HTML)
            if url.path == "/api/live":
                key = parse_qs(url.query).get("id", [None])[0]
                return self.reply(200, teams.live(key))
            if url.path == "/api/live/events":
                return self.events(parse_qs(url.query).get("id", [None])[0])
            if url.path == "/live/video.mjpg":
                return self.video()
            if url.path == "/api/signup":
                key = parse_qs(url.query).get("id", [None])[0]
                with teams.lock:
                    team = teams.teams.get(key)
                    return self.reply(200, {
                        "tokens": list(teams.tokens),
                        "ruleset": teams.ruleset,
                        "colours": teams.colours(),
                        "zones": teams.zones(),
                        "multipliers": list(teams.multipliers),
                        "max_points": MAX_POINTS, "max_name": MAX_NAME,
                        "team": {"id": key, **team} if team else None})
            self.reply(404, {"error": "not found"})

        def events(self, key):
            """Server-sent events: the phone's view at once, then each
            time it changes (a switch at once, the arena up to MAP_HZ a
            second), until the phone goes."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            # wait() gives at once on a switch, else after LIVE_EVERY.
            version, sent, quiet = None, None, time.monotonic()
            try:
                while teams.server is not None:
                    version = teams.phone.wait(version, LIVE_EVERY)
                    view = teams.live(key)
                    now = time.monotonic()
                    key_now = live_key(view)
                    if key_now != sent:
                        self.wfile.write(phone_view.event(view))
                        sent, quiet = key_now, now
                    elif now - quiet > LIVE_PING:
                        self.wfile.write(b": still here\n\n")
                        quiet = now
                    else:
                        continue
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        def video(self):
            """The camera's small picture as MJPEG, while the phones are
            set to video."""
            if teams.video is None or teams.phone.mode != "video":
                return self.reply(409, {"error": "the phones show the map"})
            boundary = "robogameframe"
            self.send_response(200)
            self.send_header("Content-Type",
                             f"multipart/x-mixed-replace; boundary={boundary}")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            number = 0
            try:
                while teams.server is not None and \
                        teams.phone.mode == "video":
                    number, jpeg = teams.video(number)
                    if jpeg is None:
                        time.sleep(0.5)
                        continue
                    self.wfile.write(
                        f"--{boundary}\r\nContent-Type: image/jpeg\r\n"
                        f"Content-Length: {len(jpeg)}\r\n\r\n".encode()
                        + jpeg + b"\r\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        def do_POST(self):
            url = urlsplit(self.path)
            if url.path != "/api/signup":
                return self.reply(404, {"error": "not found"})
            if not teams.allows(self.headers, url.query):
                return self.reply(403, {"error": "this link has run out; "
                                        "scan the QR code again"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length > 4096:
                    raise ValueError("that is too long")
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("send a JSON object")
                self.reply(200, teams.sign_up(body))
            except ValueError as error:
                self.reply(400, {"error": str(error)})

    return Handler
