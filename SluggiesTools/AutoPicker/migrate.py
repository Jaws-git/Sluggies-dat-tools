"""Teams of the MSS-AutoTeam autopicker (its ``teams.json``) as teams of ours. One way: nothing is written back.

Its file: ``{"teams": [[[id, batting slot, position] x 9], ...], "team_names": [...]}``. A team's nine entries
are in roster order (the first is the captain's seat); the batting slot is 0..8, the position 0..8 in our
``teams.POSITIONS`` order. An id is a character id up to the length of its character list (77 names, or the
``characters.json`` beside the file, which it reads instead); every id from there on is a Mii: the n-th Mii of
the console's database that it lists (Mii id starting with 0x8).

What becomes of it here: the lineup is the nine entries in batting order; the captain is the first entry's
character (the first entry that is no Mii when it is one: the tool sent a default captain who was not on the
team, ours has to bat). Whether the game has that captain is the start check's matter. Stars, bench and
designated hitter do not exist there. A Mii is looked up in ``database`` (``miis.read``); one that is not found
stays a Mii row without a name, to be chosen on the Teams page.
"""

import json
import os

try:
    from . import teams as T
except ImportError:
    from AutoPicker import teams as T

STOCK_CHARACTERS = 77                       # the length of its built-in character list: the first Mii id
CHARACTERS_FILE = 'characters.json'


def mii_base(path: str) -> int:
    """The first Mii id of the team file at ``path``: the length of the character list beside it."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(path)), CHARACTERS_FILE), encoding='utf-8') as f:
            names = json.load(f)['characters']
        return len(names) if isinstance(names, list) and names else STOCK_CHARACTERS
    except (OSError, ValueError, KeyError, TypeError):
        return STOCK_CHARACTERS


def listed_miis(database) -> list:
    """The Miis of ``database`` that the tool lists, in its order."""
    return [mii for mii in database if mii.mii_id[:1] and mii.mii_id[0] >> 4 == 8]


def _entry(raw, what: str) -> tuple[int, int, int]:
    if (not isinstance(raw, list) or len(raw) != 3
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in raw)):
        raise T.TeamError(f'{what}: an entry is [id, batting slot, position], not {raw!r}')
    cid, bat, position = raw
    if cid < 0 or not 0 <= bat < T.ROWS or not 0 <= position < T.ROWS:
        raise T.TeamError(f'{what}: {raw!r} is out of range')
    return cid, bat, position


def convert(name: str, entries, base: int = STOCK_CHARACTERS, database=()) -> tuple[T.Team, list[str]]:
    """One of its teams as a ``teams.Team``, and what the user should know about it."""
    what = f'team "{name}"'
    if not isinstance(entries, list) or len(entries) != T.ROWS:
        raise T.TeamError(f'{what}: a team is nine entries')
    rows = [_entry(raw, what) for raw in entries]
    miis, notes, players = listed_miis(database), [], []
    for cid, bat, position in rows:
        if cid < base:
            if T.is_mii(cid):
                raise T.TeamError(f'{what}: id {cid} is neither a character nor one of its Miis')
            players.append((bat, T.Player(cid, position)))
            continue
        index = cid - base
        if index < len(miis):
            mii = miis[index]
            players.append((bat, T.Player(mii.type_id, position, mii=mii.name, mii_id=mii.mii_id.hex())))
        else:
            players.append((bat, T.Player(T.MII_FIRST, position)))
            notes.append(f'{name}: its Mii number {index + 1} is not in the Mii database: choose the Mii on the '
                         'Teams page')
    first = players[0][1]
    captain = next((p for _bat, p in players if not p.is_mii), None)
    if captain is None:
        raise T.TeamError(f'{what}: nine Miis, a team needs a captain')
    if first.is_mii:
        notes.append(f'{name}: its first player is a Mii; the captain is now the first other player (choose '
                     'another on the Teams page)')
    team = T.Team(name, captain.id, [p for _bat, p in sorted(players, key=lambda item: item[0])])
    if len({bat for bat, _p in players}) != T.ROWS:
        notes.append(f'{name}: two players shared a batting slot; check the batting order')
    notes += [f'{name}: {problem}' for problem in team.problems()]
    return team, notes


def read(path: str, database=()) -> tuple[list, list[str]]:
    """``(teams, notes)`` of the MSS-AutoTeam team file at ``path``. Raises ``teams.TeamError`` when it is not
    one."""
    try:
        with open(path, encoding='utf-8') as f:
            raw = json.load(f)
    except (OSError, ValueError) as exc:
        raise T.TeamError(f'{path} cannot be read ({exc})') from exc
    if isinstance(raw, dict) and raw.get('format') == T.FORMAT:
        raise T.TeamError(f'{path} is a team file of ours already: open it instead')
    teams, names = (raw.get('teams'), raw.get('team_names')) if isinstance(raw, dict) else (None, None)
    if (not isinstance(teams, list) or not isinstance(names, list) or len(teams) != len(names)
            or not all(isinstance(n, str) for n in names)):
        raise T.TeamError(f'{path} is not an MSS-AutoTeam teams.json ("teams" and "team_names" of one length)')
    base = mii_base(path)
    out, notes = [], []
    for name, entries in zip(names, teams):
        team, more = convert(name.strip() or 'Team', entries, base, database)
        out.append(team)
        notes += more
    return out, notes


def add(teams: list, new: list) -> list:
    """Append ``new`` to ``teams``, a number behind the names that are taken. Returns the added teams."""
    added = []
    for team in new:
        taken = {t.name.casefold() for t in teams}
        name, n = team.name, 2
        while name.casefold() in taken:
            name, n = f'{team.name} {n}', n + 1
        team.name = name
        teams.append(team)
        added.append(team)
    return added
