"""The Team Picker tab's model (no Dear PyGui): what its combos offer and how its buttons change a team.

Characters are offered by name (``Choices``), from the output game (``check.Game``); a character the game does
not have keeps its place in a team and shows as ``Character 0xNN (not in the game)``. A Mii is one entry, "Mii
(picked by hand)": the picker leaves that roster slot empty for the user. Every edit keeps a team whole where it
can: changing a row's position swaps with the row that had it, changing the captain swaps the captains' rows.
"""

import os

try:
    from . import check as K, miis as M, teams as T
except ImportError:
    from AutoPicker import check as K, miis as M, teams as T

PICKER_DIR_REL = os.path.join('_gui', 'team_picker')
SETTINGS_REL = os.path.join(PICKER_DIR_REL, 'settings.json')
TEAMS_REL = os.path.join(PICKER_DIR_REL, 'teams' + T.EXTENSION)
DIR_SETTING = 'team_picker_last_dir'

MII_LABEL = 'Mii'
MII_BY_HAND = '(pick)'
DH_DEFAULT, DH_PITCHER, DH_OFF = 'Game default', 'Bats for the pitcher', 'No designated hitter'
STADIUM_NAMES = tuple(name for name, _day, _night in T.STADIUMS)
MODE_LABELS = tuple(T.MODES.values())
LEVEL_LABELS = tuple(T.LEVEL_NAMES.values())
INNINGS_LABELS = tuple(str(n) for n in T.INNINGS)
NO_GAME = K.Game({}, ())


class Choices:
    """Character labels <-> ids for one game."""

    def __init__(self, game: K.Game):
        self.game = game
        names: dict[str, list[int]] = {}
        for cid, name in game.characters.items():
            names.setdefault(name or f'Character 0x{cid:02X}', []).append(cid)
        self._label = {}
        for name, cids in names.items():
            for cid in cids:
                self._label[cid] = name if len(cids) == 1 else f'{name} (0x{cid:02X})'
        self._cid = {label: cid for cid, label in self._label.items()}
        self.players = [self._label[cid] for cid in sorted(self._label) if not T.is_mii(cid)]
        self.captains = [self.label(cid) for cid in game.captains]

    def label(self, cid: int) -> str:
        if T.is_mii(cid):
            return MII_LABEL
        return self._label.get(cid, f'Character 0x{cid:02X} (not in the game)')

    def cid(self, label: str, mii: int = T.MII_FIRST):
        """The id behind a label; ``mii``: the Mii type to keep for the Mii entry. None for an unknown label."""
        if label == MII_LABEL:
            return mii
        if label in self._cid:
            return self._cid[label]
        if label.startswith('Character 0x'):
            try:
                return int(label.split()[1], 16)
            except (IndexError, ValueError):
                return None
        return None

    def lineup_items(self, current: int) -> list[str]:
        """What a lineup row's combo offers: every character, the Mii entry, and the row's own (unknown) one."""
        items = self.players + [MII_LABEL]
        own = self.label(current)
        return items if own in items else [own] + items

    def bench_items(self, current: int) -> list[str]:
        return self.lineup_items(current)

    def captain_items(self, current: int) -> list[str]:
        own = self.label(current)
        return self.captains if own in self.captains else [own] + self.captains

    def dh_items(self, team: T.Team) -> list[str]:
        return [DH_DEFAULT, DH_PITCHER, DH_OFF] + [self.label(p.id) for p in team.lineup if not p.is_mii]

    def dh_label(self, team: T.Team) -> str:
        return {None: DH_DEFAULT, T.DH_PITCHER: DH_PITCHER, T.DH_OFF: DH_OFF}.get(team.dh) or self.label(team.dh)

    def dh_value(self, label: str):
        fixed = {DH_DEFAULT: None, DH_PITCHER: T.DH_PITCHER, DH_OFF: T.DH_OFF}
        return fixed[label] if label in fixed else self.cid(label)


# ---- teams ----------------------------------------------------------------------------------------------------

def unique_name(teams: list, base: str) -> str:
    taken = {t.name.casefold() for t in teams}
    if base.casefold() not in taken:
        return base
    n = 2
    while f'{base} {n}'.casefold() in taken:
        n += 1
    return f'{base} {n}'


def new_team(teams: list, game: K.Game) -> T.Team:
    """A whole team of the game's first captain and the next characters by id: a neutral starting point."""
    captain = game.captains[0] if game.captains else 0
    others = [cid for cid in sorted(game.characters) if cid != captain and not T.is_mii(cid)][:T.ROWS - 1]
    ids = [captain] + others + [captain] * (T.ROWS - 1 - len(others))
    return T.Team(unique_name(teams, 'New team'), captain, [T.Player(cid, row) for row, cid in enumerate(ids)])


def copy_team(teams: list, team: T.Team) -> T.Team:
    return T.Team.from_dict({**team.to_dict(), 'name': unique_name(teams, team.name + ' copy')})


def rename(teams: list, team: T.Team, name: str) -> str:
    """Rename ``team``; returns why not ('' when done)."""
    name = name.strip()
    if not name:
        return 'A team needs a name.'
    if any(t is not team and t.name.casefold() == name.casefold() for t in teams):
        return f'Another team is called "{name}".'
    team.name = name
    return ''


def set_captain(team: T.Team, cid: int) -> None:
    """Make ``cid`` the captain. A character already in the lineup just takes the role; else the old captain's
    row (or the first) becomes the new captain."""
    old_row = next((r for r, p in enumerate(team.lineup) if p.id == team.captain), None)
    new_row = next((r for r, p in enumerate(team.lineup) if p.id == cid), None)
    team.captain = cid
    if new_row is not None or not team.lineup:
        return
    row = team.lineup[old_row if old_row is not None else 0]
    row.id, row.mii, row.mii_id = cid, '', ''


def set_player(team: T.Team, row: int, cid: int) -> None:
    player = team.lineup[row]
    if T.is_mii(cid) and player.is_mii:
        return                               # stays the Mii it was (its type is kept)
    player.id = cid
    if not player.is_mii:
        player.mii = player.mii_id = ''
    if isinstance(team.dh, int) and not any(p.id == team.dh for p in team.lineup):
        team.dh = None                       # the player the DH batted for left the lineup


def set_bench(team: T.Team, index: int, cid) -> None:
    player = team.bench[index]
    if cid is None or (T.is_mii(cid) and player.is_mii):
        return                               # an unknown label; a Mii stays the Mii it was
    player.id = cid
    if not player.is_mii:
        player.mii = player.mii_id = ''


def set_position(team: T.Team, row: int, position: int) -> None:
    """Give ``row`` a fielding position; the row that had it takes this row's."""
    other = next((p for p in team.lineup if p.position == position), None)
    if other is not None and other is not team.lineup[row]:
        other.position = team.lineup[row].position
    team.lineup[row].position = position


def move(team: T.Team, row: int, delta: int) -> int:
    """Move a lineup row up or down the batting order; returns its new row."""
    target = row + delta
    if not 0 <= target < len(team.lineup):
        return row
    team.lineup[row], team.lineup[target] = team.lineup[target], team.lineup[row]
    return target


def add_bench(team: T.Team, game: K.Game) -> bool:
    """Add a bench player: the first character by id not yet on the team."""
    if len(team.bench) >= T.MAX_BENCH:
        return False
    used = {p.id for p in team.lineup + team.bench}
    free = [cid for cid in sorted(game.characters) if cid not in used and not T.is_mii(cid)]
    if not free:
        return False
    team.bench.append(T.Player(free[0]))
    return True


# ---- the match and its files ----------------------------------------------------------------------------------

def match_or_reason(settings: T.Settings, teams: list):
    """The ``teams.Match`` the settings describe, or the text why there is none."""
    try:
        return settings.match(teams)
    except T.TeamError as exc:
        return str(exc)


def night_allowed(stadium: int) -> tuple[bool, bool]:
    """(a day game exists, a night game exists) for a stadium."""
    _name, day, night = T.STADIUMS[stadium]
    return day, night


def fix_night(settings: T.Settings) -> None:
    """Keep the time of day one the stadium has."""
    day, night = night_allowed(settings.stadium)
    if settings.night and not night:
        settings.night = False
    elif not settings.night and not day:
        settings.night = True


def load_settings(path: str) -> T.Settings:
    """The stored settings; defaults when the file is missing or unreadable."""
    try:
        return T.load_settings(path)
    except T.TeamError:
        return T.Settings()


def team_summary(team: T.Team, choices: Choices) -> str:
    problems = team.problems()
    if problems:
        return 'Not ready: ' + '; '.join(problems)
    parts = [f'captain {choices.label(team.captain)}']
    if team.bench:
        parts.append(f'{len(team.bench)} on the bench')
    if team.has_miis:
        parts.append('with Miis')
    return ', '.join(parts)


def mii_items(player: T.Player, database: list) -> tuple:
    """``(items, current)`` of a Mii row's list: by hand, every Mii of the database, and the row's own Mii when
    the database does not have it."""
    items = [MII_BY_HAND] + M.labels(database)
    mii = M.find(database, player.mii, player.mii_id)
    if mii is not None:
        return items, items[1 + database.index(mii)]
    if not player.mii:
        return items, MII_BY_HAND
    missing = f'{player.mii} (not in the Mii database: by hand)'
    return items + [missing], missing


def set_mii(player: T.Player, label: str, database: list) -> None:
    """Make a Mii row the Mii behind ``label`` (``mii_items``); its own missing Mii stays as it is."""
    labels = M.labels(database)
    if label in labels:
        mii = database[labels.index(label)]
        player.id, player.mii, player.mii_id = mii.type_id, mii.name, mii.mii_id.hex()
    elif label == MII_BY_HAND:
        player.mii = player.mii_id = ''
