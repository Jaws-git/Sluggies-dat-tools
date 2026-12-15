"""The auto team picker's teams and matches: the model, and the team file (``.sluggiesteams``).

A team is nine players in batting order (the captain among them), each with a fielding position and a star
flag, plus bench players and the designated hitter's target for a game with the bench. A match is two teams
and what the menus on the way to the Begin Screen decide. Pure data and shape checks: whether a game has these
characters is ``check.py``.

Team file (JSON, UTF-8)::

  {"format": "sluggies-teams", "version": 1,
   "teams": [{"name": "Fireballs",
              "captain": 0,                          character id (also one of the lineup rows)
              "lineup": [{"id": 0, "position": "P", "star": false},     nine rows, the batting order
                         {"id": 77, "position": "C", "mii": "Name", "mii_id": "895b18f0c28dc85d"}, ...],
              "bench": [{"id": 16, "star": true}, ...],                 optional (a Mii row as in the lineup)
              "dh": "pitcher"}]}                                        optional (``DH_*``, or a character id)

Character ids are numbers (``"0x4D"`` strings are read too). Positions are ``POSITIONS`` names or 0..8. A row
whose id is a Mii type (``is_mii``) stands for a Mii: ``mii`` is its name and ``mii_id`` its id in the console's
Mii database (8 bytes, hex). The picker loads the Mii with that id, or the only one of that name
(``miis.find``); a Mii it does not find is left for the user to pick by hand. ``dh``: who the designated hitter bats for, a lineup character's id or ``"pitcher"``; ``"off"``:
no designated hitter; left out: whatever the game does by default.
"""

import json
from dataclasses import dataclass, field

FORMAT, VERSION = 'sluggies-teams', 1
EXTENSION = '.sluggiesteams'

POSITIONS = ('P', 'C', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF')
ROWS, MAX_BENCH = 9, 7
MII_FIRST, MII_LAST = 0x4D, 0x64             # 24 Mii types (12 shirt colours x gender), not people
DH_PITCHER, DH_OFF = 'pitcher', 'off'

# stadium -> (name, has a day game, has a night game) in Exhibition
STADIUMS = (('Mario Stadium', True, True), ('Bowser Castle', False, True), ('Wario City', True, True),
            ('Yoshi Park', True, True), ('Peach Ice Garden', True, True), ('DK Jungle', True, True),
            ("Luigi's Mansion", False, True), ('Daisy Cruiser', True, True), ('Bowser Jr. Playroom', True, False))
# CPU level -> the game's value (match settings +0x10); 'custom' is the custom CPU level's button
LEVELS = {'rookie': 3, 'veteran': 2, 'pro': 1, 'all-star': 0, 'custom': 4}
LEVEL_NAMES = {'rookie': 'Rookie', 'veteran': 'Veteran', 'pro': 'Pro', 'all-star': 'All-Star',
               'custom': 'Custom CPU level'}
MODES = {'cpu': 'CPU vs CPU', 'p1away': 'Player 1 (away) vs CPU', 'p1home': 'CPU vs Player 1 (home)',
         'pvp': 'Player 1 (away) vs Player 2 (home)'}
INNINGS = (1, 3, 5, 7, 9)
# where a pick stops and hands over to the user
STOPS = {'begin': '"Begin" Screen', 'order': 'Positions/Batting Order Screen'}


class TeamError(ValueError):
    pass


def is_mii(cid: int) -> bool:
    return MII_FIRST <= cid <= MII_LAST


def _id(value, what: str) -> int:
    if isinstance(value, bool):
        raise TeamError(f'{what}: {value!r} is not a character id')
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        try:
            number = int(value, 0)
        except ValueError:
            raise TeamError(f'{what}: {value!r} is not a character id') from None
    else:
        raise TeamError(f'{what}: {value!r} is not a character id')
    if not 0 <= number <= 0x7FFF:
        raise TeamError(f'{what}: character id {number} is out of range')
    return number


def _position(value, what: str) -> int:
    if isinstance(value, str) and value.upper() in POSITIONS:
        return POSITIONS.index(value.upper())
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < ROWS:
        return value
    raise TeamError(f'{what}: {value!r} is not a fielding position ({", ".join(POSITIONS)})')


@dataclass
class Player:
    id: int
    position: int = 0                    # index into POSITIONS
    star: bool = False
    mii: str = ''                        # the Mii's name when ``id`` is a Mii type
    mii_id: str = ''                     # ... and its id in the console's Mii database (hex), when chosen there

    @property
    def is_mii(self) -> bool:
        return is_mii(self.id)


@dataclass
class Team:
    name: str
    captain: int                                         # character id
    lineup: list = field(default_factory=list)           # nine Player in batting order
    bench: list = field(default_factory=list)            # Player (position unused)
    dh: object = None                                    # None, DH_PITCHER, DH_OFF or a character id

    @property
    def has_miis(self) -> bool:
        return any(p.is_mii for p in self.lineup + self.bench)

    def roster(self) -> list:
        """The lineup's players other than the captain, in batting order: roster slots 1..8."""
        rest = list(self.lineup)
        for k, player in enumerate(rest):
            if player.id == self.captain and not player.is_mii:
                del rest[k]
                break
        return rest

    def problems(self) -> list[str]:
        """What keeps this team from being a whole team, in words; empty when it is one. Duplicates are not
        judged here (a game option allows them)."""
        out = []
        if len(self.lineup) != ROWS:
            out.append(f'{len(self.lineup)} players in the batting order, a team has {ROWS}')
        else:
            missing = [POSITIONS[p] for p in range(ROWS) if p not in {q.position for q in self.lineup}]
            if missing:
                out.append('no player at ' + ', '.join(missing))
        if is_mii(self.captain):
            out.append('a Mii cannot be the captain')
        elif not any(p.id == self.captain for p in self.lineup):
            out.append('the captain is not in the batting order')
        if len(self.bench) > MAX_BENCH:
            out.append(f'{len(self.bench)} bench players, at most {MAX_BENCH}')
        if isinstance(self.dh, int) and not any(p.id == self.dh for p in self.lineup):
            out.append('the designated hitter bats for a player who is not in the batting order')
        return out

    def to_dict(self) -> dict:
        def row(p, with_position):
            out = {'id': p.id}
            if with_position:
                out['position'] = POSITIONS[p.position]
            out['star'] = bool(p.star)
            if p.mii:
                out['mii'] = p.mii
            if p.mii_id:
                out['mii_id'] = p.mii_id
            return out
        out = {'name': self.name, 'captain': self.captain, 'lineup': [row(p, True) for p in self.lineup]}
        if self.bench:
            out['bench'] = [row(p, False) for p in self.bench]
        if self.dh is not None:
            out['dh'] = self.dh
        return out

    @classmethod
    def from_dict(cls, raw) -> 'Team':
        if not isinstance(raw, dict):
            raise TeamError('a team is an object')
        name = raw.get('name')
        if not isinstance(name, str) or not name.strip():
            raise TeamError('a team needs a name')
        what = f'team "{name}"'

        def players(key, with_position):
            rows = raw.get(key, [])
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                raise TeamError(f'{what}: "{key}" is a list of players')
            return [Player(_id(r.get('id'), what),
                           _position(r.get('position'), what) if with_position else 0,
                           bool(r.get('star', False)), str(r.get('mii', '') or ''),
                           str(r.get('mii_id', '') or '')) for r in rows]
        dh = raw.get('dh')
        if dh is not None and dh not in (DH_PITCHER, DH_OFF):
            dh = _id(dh, f'{what}, designated hitter')
        return cls(name.strip(), _id(raw.get('captain'), f'{what}, captain'), players('lineup', True),
                   players('bench', False), dh)


def load(path: str) -> list:
    """The teams of a team file. Names are unique; a team that is not whole is still read (``Team.problems``)."""
    try:
        with open(path, encoding='utf-8') as f:
            raw = json.load(f)
    except (OSError, ValueError) as exc:
        raise TeamError(f'{path} cannot be read as a team file ({exc})') from exc
    if not isinstance(raw, dict) or raw.get('format') != FORMAT:
        raise TeamError(f'{path} is not a team file')
    if raw.get('version') != VERSION:
        raise TeamError(f'{path} is team file version {raw.get("version")!r}; this version of the tool reads '
                        f'{VERSION}')
    rows = raw.get('teams')
    if not isinstance(rows, list):
        raise TeamError(f'{path} has no teams')
    out = [Team.from_dict(r) for r in rows]
    names = [t.name.casefold() for t in out]
    twice = sorted({t.name for t in out if names.count(t.name.casefold()) > 1})
    if twice:
        raise TeamError(f'{path}: more than one team is called {", ".join(twice)}')
    return out


def save(path: str, teams: list) -> None:
    doc = {'format': FORMAT, 'version': VERSION, 'teams': [t.to_dict() for t in teams]}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write('\n')


def find(teams: list, name: str) -> Team:
    for team in teams:
        if team.name.casefold() == name.strip().casefold():
            return team
    raise TeamError(f'no team called "{name}" (teams: {", ".join(t.name for t in teams) or "none"})')


@dataclass
class Match:
    """Two teams and what the menus up to the Begin Screen decide. ``level`` is the matchday's CPU level."""
    away: Team
    home: Team
    mode: str = 'cpu'                    # MODES
    stadium: int = 0
    night: bool = False
    home_bats_first: bool = False
    innings: int = 9
    mercy: bool = True
    stars: bool = True
    items: bool = True
    level: str = 'veteran'               # LEVELS
    stop: str = 'begin'                  # STOPS

    @property
    def teams(self) -> tuple:
        return self.away, self.home

    def problems(self) -> list[str]:
        """What is wrong with the match itself (not its teams' characters), in words."""
        out = []
        for side, team in zip(('away', 'home'), self.teams):
            out += [f'{side} team "{team.name}": {p}' for p in team.problems()]
        if self.mode not in MODES:
            out.append(f'controller mode {self.mode!r} (known: {", ".join(MODES)})')
        if self.stop not in STOPS:
            out.append(f'stop on screen {self.stop!r} (known: {", ".join(STOPS)})')
        if self.level not in LEVELS:
            out.append(f'CPU level {self.level!r} (known: {", ".join(LEVELS)})')
        if self.innings not in INNINGS:
            out.append(f'{self.innings!r} innings (the game has {", ".join(map(str, INNINGS))})')
        if not isinstance(self.stadium, int) or not 0 <= self.stadium < len(STADIUMS):
            out.append(f'stadium {self.stadium!r} (0..{len(STADIUMS) - 1})')
        elif not STADIUMS[self.stadium][2 if self.night else 1]:
            out.append(f'{STADIUMS[self.stadium][0]} has no {"night" if self.night else "day"} game')
        return out


# ---- match settings: what the tool remembers between sessions and the command line reads -------------------------

SETTINGS_FORMAT = 'sluggies-team-picker'
DEFAULT_HOTKEY = 'Ctrl+Shift+T'


@dataclass
class Settings:
    """The picker's settings: which teams of which file meet, where and how, and the hotkey that sends them."""
    teams_file: str = ''
    away: str = ''
    home: str = ''
    mode: str = 'cpu'
    stadium: int = 0
    night: bool = False
    home_bats_first: bool = False
    innings: int = 9
    mercy: bool = True
    stars: bool = True
    items: bool = True
    level: str = 'veteran'
    stop: str = 'begin'                  # STOPS: the screen a pick stops on
    hotkey: str = DEFAULT_HOTKEY
    listen: bool = False                 # the GUI listens for the hotkey
    # the matchday: fixtures ({'away', 'home', 'stadium', 'night'}) sent one after the other with the settings'
    # rules, controllers, CPU level and stop; ``queue_at`` is the next one
    queue: list = field(default_factory=list)
    queue_on: bool = False
    queue_at: int = 0

    _FIELDS = ('teams_file', 'away', 'home', 'mode', 'stadium', 'night', 'home_bats_first', 'innings', 'mercy',
               'stars', 'items', 'level', 'stop', 'hotkey', 'listen', 'queue', 'queue_on', 'queue_at')

    def to_dict(self) -> dict:
        return {'format': SETTINGS_FORMAT, 'version': VERSION, **{k: getattr(self, k) for k in self._FIELDS}}

    @classmethod
    def from_dict(cls, raw) -> 'Settings':
        if not isinstance(raw, dict) or raw.get('format') != SETTINGS_FORMAT:
            raise TeamError('not a team picker settings file')
        out = cls()
        for key in cls._FIELDS:
            if key in raw:
                default = getattr(out, key)
                value = raw[key]
                if isinstance(default, bool) != isinstance(value, bool) or not isinstance(value, type(default)):
                    raise TeamError(f'team picker settings: {key} = {value!r}')
                setattr(out, key, value)
        for row in out.queue:
            if (not isinstance(row, dict) or not isinstance(row.get('away'), str)
                    or not isinstance(row.get('home'), str) or isinstance(row.get('stadium'), bool)
                    or not isinstance(row.get('stadium'), int) or not isinstance(row.get('night'), bool)):
                raise TeamError(f'team picker settings: matchday entry {row!r}')
        if out.queue_at < 0:
            raise TeamError(f'team picker settings: queue_at = {out.queue_at!r}')
        return out

    @property
    def queued(self) -> bool:
        """The matchday is what gets sent (on, and it has fixtures)."""
        return bool(self.queue_on and self.queue)

    def fixture(self) -> dict:
        """Who meets where next: the matchday's next fixture, or the settings' own match."""
        if not self.queued:
            return {'away': self.away, 'home': self.home, 'stadium': self.stadium, 'night': self.night}
        if self.queue_at >= len(self.queue):
            raise TeamError('the matchday is over: every match of it was played (restart it on the Matchday '
                            'page, or turn it off)')
        return self.queue[self.queue_at]

    def match(self, teams: list) -> Match:
        """The match these settings describe (the matchday's next fixture when it is on), with the two teams
        taken from ``teams`` by name."""
        f = self.fixture()
        if not f['away'] or not f['home']:
            raise TeamError('the away or the home team is not chosen')
        return Match(find(teams, f['away']), find(teams, f['home']), self.mode, f['stadium'], f['night'],
                     self.home_bats_first, self.innings, self.mercy, self.stars, self.items, self.level,
                     self.stop)


def load_settings(path: str) -> Settings:
    try:
        with open(path, encoding='utf-8') as f:
            return Settings.from_dict(json.load(f))
    except (OSError, ValueError) as exc:
        if isinstance(exc, TeamError):
            raise
        raise TeamError(f'{path} cannot be read ({exc})') from exc


def save_settings(path: str, settings: Settings) -> None:
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(settings.to_dict(), f, ensure_ascii=False, indent=1)
        f.write('\n')
