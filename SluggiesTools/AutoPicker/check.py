"""The auto team picker's start check: does this match fit that game, and the block that sends it.

``Game`` is what the check needs to know about the game (``link.game_facts`` reads it from ``main.dol``).
``refusals`` lists, in words for the user, everything that keeps the match from being sent; nothing is written
while it is not empty. ``matchup`` turns a match that passed into the parameter block's form (``block.Matchup``).
``miis`` is the console's Mii database (``miis.read``): a team's Mii that is found in it is loaded by the hooks,
one that is not is left for the user (the pick then stops on the roster screen).
Pure logic: no files, no Dolphin.
"""

from dataclasses import dataclass, field

try:
    from . import block as B, miis as M, teams as T
except ImportError:
    from AutoPicker import block as B, miis as M, teams as T

DH_VALUES = {T.DH_PITCHER: -2, T.DH_OFF: -1}         # Bench/layout.DH_PITCHER / DH_OFF


@dataclass
class Game:
    characters: dict                                 # character id -> name, every character the game offers
    captains: tuple                                  # the captain table: character id per captain index
    captain_sources: tuple = ()                      # per added captain (index 12 and up): the stock captain
    #                                                  index it borrows from (``Captains/table.py``)
    bench: int = 0                                   # bench slots per team (0: no bench)
    dh: bool = False                                 # the bench has the designated hitter
    bench_ptrs: tuple = (0, 0)                       # each team's bench pick entries
    dhsel_ptr: int = 0
    options: tuple = ()                              # the game options that are on (their keys)
    custom_cpu: bool = False                         # the custom CPU level is in the game
    picker_outdated: bool = False                    # the team picker's code is an older version's

    def name(self, cid: int) -> str:
        return self.characters.get(cid) or f'character 0x{cid:02X}'


def _team_refusals(side: str, team: T.Team, game: Game) -> list[str]:
    what = f'{side} team "{team.name}"'
    out = []
    unknown = sorted({p.id for p in team.lineup + team.bench if not p.is_mii and p.id not in game.characters})
    if unknown:
        out.append(f'{what}: the game has no character ' + ', '.join(f'0x{cid:02X}' for cid in unknown))
    if not T.is_mii(team.captain) and team.captain in game.characters and team.captain not in game.captains:
        out.append(f'{what}: {game.name(team.captain)} is not one of the game\'s captains (add it on the Captains '
                   'page)')
    if len(team.bench) > game.bench:
        out.append(f'{what}: {len(team.bench)} bench players, ' + (
            f'the game\'s bench has {game.bench}' if game.bench else 'the game has no bench'))
    if team.dh not in (None, T.DH_OFF) and not game.dh:
        out.append(f'{what}: a designated hitter is set, the game has none')
    return out


def _duplicates(match: T.Match, game: Game) -> list[str]:
    if 'duplicate_characters' in game.options:
        return []
    seen: dict[int, int] = {}
    for team in match.teams:
        for p in team.lineup + team.bench:
            if not p.is_mii:
                seen[p.id] = seen.get(p.id, 0) + 1
    twice = {cid for cid, n in seen.items() if n > 1}
    if 'duplicate_captains' in game.options:         # a team may repeat its own captain
        for team in match.teams:
            others = sum(1 for t in match.teams if t is not team for p in t.lineup + t.bench if p.id == team.captain)
            if not others:
                twice.discard(team.captain)
    if not twice:
        return []
    return ['picked more than once: ' + ', '.join(game.name(cid) for cid in sorted(twice))
            + ' (needs the game option "Duplicate characters")']


def found(player: T.Player, miis):
    """The database Mii a lineup row stands for, or None (not a Mii, or one to pick by hand)."""
    return M.find(miis, player.mii, player.mii_id) if player.is_mii else None


def _mii_duplicates(match: T.Match, miis) -> list[str]:
    seen: dict[int, list] = {}
    for team in match.teams:
        for p in team.lineup + team.bench:
            mii = found(p, miis)
            if mii is not None:
                seen.setdefault(mii.slot, []).append(mii.name)
    twice = [names[0] for _slot, names in sorted(seen.items()) if len(names) > 1]
    return ['a Mii plays once per match, picked more than once: ' + ', '.join(twice)] if twice else []


def refusals(match: T.Match, game: Game, miis=()) -> list[str]:
    """Why ``match`` cannot be sent to ``game``; empty when it can."""
    out = match.problems()
    for side, team in zip(('away', 'home'), match.teams):
        out += _team_refusals(side, team, game)
    out += _duplicates(match, game)
    out += _mii_duplicates(match, miis)
    if match.level == 'custom' and not game.custom_cpu:
        out.append('the custom CPU level is not in the game')
    return out


def notes(match: T.Match, game: Game, miis=()) -> list[str]:
    """Things worth telling the user about a match that can be sent."""
    out = []
    for side, team in zip(('away', 'home'), match.teams):
        rows = ', '.join(f'{p.mii or "a Mii"} ({T.POSITIONS[p.position]}, batting {row + 1})'
                         for row, p in enumerate(team.lineup) if p.is_mii and found(p, miis) is None)
        if rows:
            out.append(f'{side} team "{team.name}" has Miis that are not found in Dolphin\'s Mii database: the '
                       f'picker stops on the roster screen; pick {rows} by hand, then set the batting order and '
                       'positions yourself')
        bench = ', '.join(p.mii or 'a Mii' for p in team.bench if p.is_mii and found(p, miis) is None)
        if bench:
            out.append(f'{side} team "{team.name}" has bench Miis that are not found in Dolphin\'s Mii database: '
                       f'the picker stops on the roster screen; pick {bench} by hand once the nine are full. They '
                       'go to the end of the bench')
    if match.mode == 'cpu' and 'cpu_management' not in game.options:
        out.append('CPU vs CPU: the pause / team management menu needs the game option "CPU vs CPU management"')
    return out


def _dh(team: T.Team) -> int:
    if team.dh is None:
        return DH_VALUES[T.DH_PITCHER]               # the game's own default with the designated hitter on
    return DH_VALUES.get(team.dh, team.dh)


def matchup(match: T.Match, game: Game, miis=()) -> B.Matchup:
    """``match`` as the parameter block takes it. Call only when ``refusals`` is empty."""
    sides, by_hand = [], False
    for team in match.teams:
        rest = team.roster()                                         # roster slots 1..8
        slots = [None if mii is None else mii.slot for mii in (found(p, miis) for p in rest)]
        by_hand = by_hand or any(p.is_mii and slot is None for p, slot in zip(rest, slots))
        lineup = []
        for p in team.lineup:
            slot = next((k for k, q in enumerate(rest) if q is p), None)
            if not p.is_mii:
                lineup.append((p.id, p.position, p.star))
            elif slot is None or slots[slot] is None:
                lineup.append((B.EMPTY, p.position, p.star))
            else:
                lineup.append((B.MII_ROW + slot, p.position, p.star))
        roster = [None if p.is_mii else p.id for p in rest]
        bench = [(p, found(p, miis)) for p in team.bench]
        by_hand = by_hand or any(p.is_mii and mii is None for p, mii in bench)
        bench = [(p, mii) for p, mii in bench if not p.is_mii or mii is not None]     # by hand: no hole left
        sides.append(B.Team(game.captains.index(team.captain), roster, lineup, [(p.id, p.star) for p, _m in bench],
                            slots, [None if mii is None else mii.slot for _p, mii in bench]))
    out = B.Matchup(tuple(sides), match.mode, match.stadium, match.night, int(match.home_bats_first), match.mercy,
                    match.innings, match.stars, match.items, T.LEVELS[match.level], stop_roster=by_hand,
                    stop_order=match.stop == 'order')
    if game.bench:
        out.bench_n, out.bench_ptrs = game.bench, tuple(game.bench_ptrs)
        if game.dh and game.dhsel_ptr and any(t.dh is not None for t in match.teams):
            out.dhsel_ptr, out.dhsel = game.dhsel_ptr, tuple(_dh(t) for t in match.teams)
    return out


@dataclass
class Verdict:
    """A start check's outcome."""
    refusals: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.refusals
