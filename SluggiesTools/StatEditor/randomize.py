"""The Stat Editor tab's randomizers and "reverse" tools (no Dear PyGui): ports of the Sluggers Stat Editor's.

Every function works on the tab's model (``view.Snapshot`` + ``view.Drafts``),
only sets drafts, takes its randomness from the ``random.Random`` it is given
(a seeded one makes it repeatable) and returns the lines for the "Changes
made" list, worded as the editor words them. Groupings come from the roster
(``groups.variant_groups``, ``groups.miis``, ``groups.unused``), never from
stock indices, so new IDs take part through their square; a character alone
on a square is its own group.

* ``randomize_stats``: the editor's ``randomizeStats``.
* ``randomize_sizes``: ``randomizeHitboxes`` (``mode`` 'same'),
  ``randomizeHitboxesE`` ('each') and ``randomizeHitboxesEV`` ('variants').
* ``chem_full_random`` / ``chem_graph_random``: ``chemFullRandom`` and
  ``chemGraphRandom`` (with ``chemGraphMaker``), both with ``chemColorRandom``.
* ``reverse_stats`` / ``reverse_chem`` / ``reverse_hand``.

Editor behaviour kept as it is (each looks like a slip, but changes results):

* The contact link divides by the **pitch** link's percent (``-1`` when the
  pitch link is off), not by its own; its own percent only decides between
  "limit" (0) and "force", and scales the slap size when the minimum is hit.
* The power link's forced value is the slap power itself (``c1*1 + p*0.01``
  cut to a whole number), whatever the percent.
* "Modify around current stats": the normal draw is shifted down by the range.
* A star pitch / swing "chance" is the chance of the *standard* one.
* Without "Allow double abilities" a character gets exactly one ability; with
  it, or with only one of the two ticked, never "None".
* Colours: the reserve for the minimum counts eleven colours, not twelve.
* The graph gives a group's members neutral chemistry with each other and
  with themselves.

Fixed on the way:

* A random trajectory is one of the used groups (the editor stores the index
  into its list of used names, which is the wrong group once a spare one is
  used and an earlier one is not).
* The normal draw of a ranged stat is kept inside minimum and maximum (the
  editor can leave it, down to negative numbers).
* The graph and colour code no longer fail on an empty choice (few
  characters), and the colour list is not changed while it is walked.
* Values are kept inside their storage range.
"""

from dataclasses import dataclass, field

try:
    from . import fields, groups, view
except ImportError:
    from StatEditor import fields, groups, view

STAT = {f.index: f for f in fields.CHARACTER_FIELDS if f.group == 'stats'}
SIZE = {f.index: f for f in fields.CHARACTER_FIELDS if f.group == 'size'}
CAPTAIN, STAR_PITCH, STAR_SWING, STAR_PITCH_TYPE = 5, 6, 7, 29
FIELDING_ABILITY, BASERUNNING_ABILITY, TRAJ, HIT_CURVE = 8, 9, 26, 27
PITCH_BAR, BAT_BAR, FIELD_BAR, SPEED_BAR = 18, 19, 20, 21


@dataclass(frozen=True)
class StatRange:
    low: int                      # the inputs' limits
    high: int
    default_min: int
    default_max: int
    range_high: int               # the "range (on each side)" input's upper limit
    default_range: int = 10


STAT_RANGES = {
    10: StatRange(10, 200, 45, 80, 190), 11: StatRange(10, 200, 30, 60, 190),
    12: StatRange(0, 150, 10, 65, 150), 13: StatRange(0, 150, 20, 90, 150),
    14: StatRange(0, 200, 10, 90, 200), 15: StatRange(0, 200, 10, 90, 200),
    16: StatRange(0, 200, 20, 90, 200), 17: StatRange(0, 200, 20, 85, 200),
    22: StatRange(70, 200, 70, 150, 130), 23: StatRange(70, 200, 80, 175, 130),
    24: StatRange(0, 200, 5, 90, 200), 28: StatRange(0, 100, 10, 100, 100),
}
SIMPLE_STATS = (0, 1, 2, 4, 5, 6, 7, 8, 9, 26, 27, 29)
RANDOM_STATS = (0, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 22, 23, 24, 26, 27, 28, 29)
CHANCE_STATS = (STAR_PITCH, STAR_SWING, HIT_CURVE)


def _default_ranges() -> dict:
    return {i: (r.default_min, r.default_max, r.default_range) for i, r in STAT_RANGES.items()}


@dataclass
class StatOptions:
    ticked: set = field(default_factory=set)
    ranges: dict = field(default_factory=_default_ranges)            # {stat: (min, max, range)}
    chances: dict = field(default_factory=lambda: {i: 50 for i in CHANCE_STATS})
    distribution: int = 0                                            # 0 uniform ... 10 normal
    variation: bool = False                                          # modify around the current stats
    link_pitch: int | None = None                                    # None: off, else the percent
    link_contact: int | None = None
    link_power: int | None = None
    force_captain: bool = False
    swing_only_captain: bool = False
    pitch_only_captain: bool = False
    link_star_power: bool = False
    link_only_star_power: bool = False
    random_pitch_bar: bool = False
    update_pitch_bar: bool = False
    update_bars: bool = False
    double_abilities: bool = False
    traj_groups: tuple = (0, 1, 2)


def _clamp(value, low, high):
    return max(low, min(value, high))


def _put(snap, drafts, cid: int, f, value) -> None:
    """Set a draft, the value kept inside the field's storage range."""
    if f.kind != 'f32':
        _fmt, low, high = fields.KINDS[f.kind]
        value = _clamp(int(value), low, high)
    view.set_value(snap, drafts, cid, f, value)


def _range(options: StatOptions, i: int) -> tuple[int, int, int]:
    limits = STAT_RANGES[i]
    low, high, spread = options.ranges.get(i, (limits.default_min, limits.default_max, limits.default_range))
    return (_clamp(int(low), limits.low, limits.high), _clamp(int(high), limits.low, limits.high),
            _clamp(int(spread), 0, limits.range_high))


def _share(value, low, high):
    """Where ``value`` is between ``low`` and ``high`` (0-1 inside them); None when they are equal."""
    return None if high == low else (value - low) / (high - low)


def _bar(parts) -> int:
    """A displayed bar (1-9) from ``(weight, share or None)`` parts; parts without a share are left out."""
    total = sum(weight * share for weight, share in parts if share is not None)
    missing = sum(weight for weight, share in parts if share is None)
    whole = sum(weight for weight, _share_ in parts)
    value = 0.5 if missing >= whole else total / (whole - missing)
    return _clamp(round(value * 10), 1, 9)


def randomize_stats(snap, drafts, members, options: StatOptions, rng, everyone: bool = False) -> list[str]:
    """Randomize the ticked stats of ``members`` (listed in that order in the line; ``everyone``: the line says
    "for everyone")."""
    members = [cid for cid in members if cid in snap.pending.chars]
    if not members:
        return ['No characters to randomize']
    ranges = {}
    for i in STAT_RANGES:
        typed = options.ranges.get(i)
        if typed is not None and int(typed[0]) > int(typed[1]):
            return ['Minimum or range higher than maximum']
        ranges[i] = _range(options, i)
    ticked = [i for i in RANDOM_STATS if i in options.ticked]
    if not ticked:
        return ['No stat selected to randomize']
    chance = {i: int(options.chances.get(i, 50)) for i in CHANCE_STATS}
    pitch_link = -1 if options.link_pitch is None else int(options.link_pitch)
    contact_link = -1 if options.link_contact is None else int(options.link_contact)
    power_link = -1 if options.link_power is None else int(options.link_power)
    traj_groups = tuple(options.traj_groups) or (0,)
    one_ability = (not options.double_abilities and FIELDING_ABILITY in options.ticked
                   and BASERUNNING_ABILITY in options.ticked)

    def get(cid, i):
        return view.shown(snap, drafts, cid, STAT[i])

    def put(cid, i, value):
        _put(snap, drafts, cid, STAT[i], value)

    def star_roll(i):
        return rng.randint(1, 12) if rng.randint(1, 100) > chance[i] else 0

    d = -1
    for cid in members:
        if one_ability:
            d = rng.randint(0, 1)
        for i in ticked:
            if i in (0, 1, CAPTAIN):
                r = rng.randint(0, 1)
            elif i == 2:
                r = rng.randint(0, 3)
            elif i == 4:
                r = rng.randint(0, 4)
            elif i == STAR_PITCH:
                r = get(cid, STAR_PITCH)
                if not options.pitch_only_captain or get(cid, CAPTAIN) == 1:
                    r = star_roll(STAR_PITCH)
                if options.link_star_power and (not options.swing_only_captain or get(cid, CAPTAIN) == 1):
                    r = star_roll(STAR_SWING)
                if r == 0 and get(cid, STAR_PITCH_TYPE) == 0:
                    put(cid, STAR_PITCH_TYPE, rng.randint(1, 3))
            elif i == STAR_SWING:
                r = get(cid, STAR_SWING)
                if not options.swing_only_captain or get(cid, CAPTAIN) == 1:
                    r = star_roll(STAR_SWING)
                if options.link_star_power:
                    if not options.link_only_star_power or (get(cid, STAR_PITCH) != 0 and r != 0):
                        r = get(cid, STAR_PITCH)
                if r != 0 and options.force_captain:
                    put(cid, CAPTAIN, 1)
            elif i == FIELDING_ABILITY:
                r = rng.randint(1, 12) * d * d
            elif i == BASERUNNING_ABILITY:
                r = rng.randint(1, 7) * min(1, 1 - d)
            elif i == TRAJ:
                r = rng.choice(traj_groups)
            elif i == HIT_CURVE:
                r = int(rng.randint(1, 100) <= chance[HIT_CURVE])
            elif i == STAR_PITCH_TYPE:
                r = rng.randint(1, 3) if get(cid, STAR_PITCH) == 0 else 0
            else:
                low, high, spread = ranges[i]
                if options.variation:
                    now = get(cid, i)
                    r1 = _clamp(now + int(rng.normalvariate(0, spread / 2) - spread + 0.5), low, high)
                    r2 = _clamp(rng.randint(now - spread, now + spread), low, high)
                else:
                    r1 = _clamp(int(rng.normalvariate((high + low) / 2, (high - low) / 4) + 0.5), low, high)
                    r2 = rng.randint(low, high)
                r = r2 if rng.randint(1, 10) > options.distribution else r1
                if i == 23 and pitch_link >= 0:
                    c1 = get(cid, 22)
                    c2 = int(c1 * (1 + pitch_link * 0.01))
                    if pitch_link == 0:
                        r = max(r, c1)
                    elif c2 > high:
                        r = high
                        put(cid, 22, int(high / (1 + pitch_link * 0.01)))
                    else:
                        r = c2
                if i == 11 and contact_link >= 0:
                    c1 = get(cid, 10)
                    c2 = int(c1 / (1 + pitch_link * 0.01))            # the pitch link's percent (module docstring)
                    if contact_link == 0:
                        r = min(r, c1)
                    elif c2 < low:
                        r = low
                        put(cid, 10, int(low * (1 + contact_link * 0.01)))
                    else:
                        r = c2
                if i == 13 and power_link >= 0:
                    c1 = get(cid, 12)
                    c2 = int(c1 * 1 + power_link * 0.01)              # the slap power itself (module docstring)
                    if power_link == 0:
                        r = max(r, c1)
                    elif c2 > high:
                        r = high
                        put(cid, 12, int(high / (1 + power_link * 0.01)))
                    else:
                        r = c2
            put(cid, i, r)
        if options.random_pitch_bar:
            put(cid, PITCH_BAR, rng.randint(1, 9))
        elif options.update_pitch_bar and options.ticked & {22, 23, 24}:
            put(cid, PITCH_BAR, _bar([(weight, _share(get(cid, i), ranges[i][0], ranges[i][1]))
                                      for i, weight in ((22, 0.25), (23, 0.25), (24, 0.5))]))
        if options.update_bars:
            if options.ticked & {10, 11, 12, 13}:
                put(cid, BAT_BAR, _bar([(weight, _share(get(cid, i), ranges[i][0], ranges[i][1]))
                                        for i, weight in ((10, 0.125), (11, 0.125), (12, 0.375), (13, 0.375))]))
            if 17 in options.ticked:
                put(cid, FIELD_BAR, _bar([(1, _share(get(cid, 17), ranges[17][0], ranges[17][1]))]))
            if 15 in options.ticked:
                put(cid, SPEED_BAR, _bar([(1, _share(get(cid, 15), ranges[15][0], ranges[15][1]))]))
    what = view.join(fields.STATS_LIST[i] for i in ticked)
    if everyone:
        return [f'Randomized {what} for everyone']
    return [f'Randomized {what} for :\n{view.join(snap.name(cid) for cid in members)}']


# -- sizes and hitboxes ------------------------------------------------------------------------------------------------

SIZE_RANGES = {0: (0.75, 1.7), 1: (0.9, 1.7), 2: (117, 270), 3: (40, 180), 4: (30, 170), 5: (165, 435), 6: (42, 180),
               7: (220, 490), 8: (140, 440), 9: (30, 320), 10: (40, 180), 11: (140, 290), 12: (18, 179),
               13: (120, 390)}
SAME, EACH, VARIANTS = 'same', 'each', 'variants'


def _size_groups(snap, members, mode: str) -> list[tuple[int, ...]]:
    members = [cid for cid in members if cid in snap.pending.chars]
    if mode == SAME:
        return [tuple(members)] if members else []
    if mode == EACH:
        return [(cid,) for cid in members]
    chosen = set(members)
    out = [tuple(cid for cid in group if cid in chosen)
           for group in groups.variant_groups(snap.characters, with_miis=False)]
    out.append(tuple(cid for cid in groups.miis(snap.characters) if cid in chosen))     # the Miis share one value
    return [group for group in out if group]


def randomize_sizes(snap, drafts, members, ticked, ranges: dict, link_scale: bool, rng, who: str,
                    mode: str = SAME) -> list[str]:
    """Randomize the ticked size fields (indices 0-13) inside ``ranges`` (``{index: (min, max)}``, else
    ``SIZE_RANGES``): the two scales to two decimals, the others whole numbers. ``link_scale``: the select-screen
    scale takes the gameplay scale's value instead of its own."""
    chosen = [i for i in sorted(SIZE) if i in ticked and not (i == 1 and link_scale)]
    found = _size_groups(snap, members, mode)
    for i in chosen:
        low, high = ranges.get(i, SIZE_RANGES[i])
        if i >= 2 and int(low) > int(high):
            low, high = high, low
        for group in found:
            r = round(rng.random() * (float(high) - float(low)) + float(low), 2) if i < 2 else \
                rng.randint(int(low), int(high))
            for cid in group:
                _put(snap, drafts, cid, SIZE[i], r)
                if i == 0 and link_scale:
                    _put(snap, drafts, cid, SIZE[1], r)
    if not chosen:
        return []
    what = view.join(fields.SIZE_LIST[i] for i in chosen)
    if mode == EACH:
        return [f'Everyone {what} randomized']
    if mode == VARIANTS:
        return [f'Every variant {what} randomized']
    return [f'{who if who == view.EVERYONE else view.possessive(who)} {what} randomized']


# -- chemistry ---------------------------------------------------------------------------------------------------------

@dataclass
class ChemOptions:
    bad: int = 5                  # fully random: the three ratios (0-10)
    neutral: int = 5
    good: int = 5
    graph_bad: int = 5            # random graph: average bad / good chemistries per node, and the deviation (0-20)
    graph_good: int = 5
    graph_deviation: int = 5
    miis: bool = False            # randomize the Miis too (then no colours)
    colors: bool = False          # give every character one Mii colour it has good chemistry with
    color_min: int = 2
    color_max: int = 10
    separate_variants: bool = False
    self_chem: bool = False
    asymmetric: bool = False
    unused: bool = False


def nodes(snap, options: ChemOptions) -> list[tuple[int, ...]]:
    """What the chemistry randomizers treat as one character: the variant groups, or with ``separate_variants``
    every character; without the unused characters and the Miis unless the options take them in."""
    found = groups.variant_groups(snap.characters, with_unused=options.unused, with_miis=options.miis)
    if options.separate_variants:
        return [(cid,) for group in found for cid in group]
    return found


def _between(snap, drafts, first, second, value: int, both: bool) -> None:
    for a in first:
        for b in second:
            view.set_chem(snap, drafts, a, b, value, both)


def chem_colors(snap, drafts, options: ChemOptions, rng) -> bool:
    """``chemColorRandom``: every character that is neither a Mii nor unused gets good chemistry, both ways, with
    the stock Miis of one colour; between ``color_min`` and ``color_max`` characters per colour where that works
    out. False (nothing done) for a roster without stock Miis."""
    colours: dict[int, list[int]] = {}
    for c in snap.characters:
        colour = groups.mii_colour(c.id)
        if colour is not None:
            colours.setdefault(colour, []).append(c.id)
    if not colours:
        return False
    skip = set(groups.miis(snap.characters)) | set(groups.unused(snap.characters))
    people = [cid for cid in snap.ids if cid not in skip]
    low, high = int(options.color_min), int(options.color_max)
    count = {colour: 0 for colour in colours}
    open_ = sorted(colours)
    remaining, needed = len(people), low * (len(colours) - 1)
    for cid in people:
        if not open_:
            open_ = sorted(colours)
        colour = open_[rng.randint(0, len(open_) - 1)]
        _between(snap, drafts, [cid], colours[colour], view.GOOD, True)
        count[colour] += 1
        remaining -= 1
        if count[colour] == high:
            open_.remove(colour)
        if count[colour] <= low:
            needed -= 1
        if needed == remaining:
            needed = -1
            high = low
            open_ = [c for c in open_ if count[c] < high]
    return True


def chem_full_random(snap, drafts, options: ChemOptions, rng) -> list[str]:
    """Every pair gets bad, neutral or good chemistry by the three ratios. ``asymmetric``: each direction on its
    own; ``self_chem``: also a character (or group) with itself, which is neutral otherwise."""
    total = options.bad + options.neutral + options.good
    if total <= 0:
        return ['No chemistry ratio set']
    p_bad, p_neutral = options.bad / total, (options.bad + options.neutral) / total
    found = nodes(snap, options)
    for i, first in enumerate(found):
        for j in range(len(found)) if options.asymmetric else range(i, len(found)):
            r = rng.random()
            value = int(r > p_bad) + int(r > p_neutral)
            if i == j and not options.self_chem:
                value = view.NEUTRAL
            _between(snap, drafts, first, found[j], value, not options.asymmetric)
    if options.colors and not options.miis:
        chem_colors(snap, drafts, options, rng)
    return ['Chemistry fully randomized']


def graph(n: int, v: int, m: int, rng) -> list[list[int]]:
    """``chemGraphMaker``: a random simple graph on ``m`` nodes with ``n`` (give or take ``v``) links per node, as
    a symmetric 0/1 matrix. Links that cannot be untangled are dropped."""
    stubs = []
    for i in range(m):
        stubs += [i] * rng.randint(n - v, n + v)
    if len(stubs) % 2 == 1:
        stubs.append(rng.randint(0, m - 1))
        stubs.sort()
    chem = [[0] * m for _ in range(m)]
    for _ in range(len(stubs) // 2):
        a = stubs.pop(0)
        b = stubs.pop(rng.randint(0, len(stubs) - 1))
        chem[a][b] += 1
        chem[b][a] += 1
    for c in range(m):
        for r in range(m):
            while chem[c][r] > 1:
                others = [i for i in range(m) if i not in (c, r)]
                starts = [i for i in others if chem[i][c] == 0]
                a, ends = None, []
                if starts:
                    first = starts.index(rng.choice(starts))
                    for step in range(len(starts)):
                        a = starts[(first + step) % len(starts)]
                        ends = [i for i in others if chem[a][i] != 0 and chem[i][r] == 0]
                        if ends:
                            break
                chem[c][r] -= 1
                chem[r][c] -= 1
                if ends:
                    b = rng.choice(ends)
                    chem[a][b] -= 1
                    chem[b][a] -= 1
                    chem[c][a] = chem[a][c] = 1
                    chem[r][b] = chem[b][r] = 1
    return chem


def chem_graph_random(snap, drafts, options: ChemOptions, rng) -> list[str]:
    """Two random graphs, one of good and one of bad chemistry, over the nodes; every other pair is neutral."""
    found = nodes(snap, options)
    count = len(found)
    bad, good, deviation = options.graph_bad, options.graph_good, options.graph_deviation
    lines = []
    if options.self_chem:
        lines.append("Note : Can't enable self chem with graph")
    if options.asymmetric:
        lines.append("Note : Can't enable assymetric chem with graph")
    if deviation > bad or deviation > good:
        return lines + ['Error : Impossible to make graph, deviation is too must be lower then both averages']
    if bad + good + 2 * deviation > count - 1:
        return lines + ['Error : Impossible to make graph, reduce the number of chems/variance']
    good_chem = graph(good, deviation, count, rng)
    bad_chem = graph(bad, deviation, count, rng)
    for c in range(count):
        for r in range(c, count):
            if not (good_chem[c][r] == 1 and bad_chem[c][r] == 1):
                continue
            others = [i for i in range(count) if i not in (c, r)]
            starts = [i for i in others if good_chem[i][c] == 0 and bad_chem[i][c] == 0]
            n, ends = None, []
            if starts:
                first = starts.index(rng.choice(starts))
                for step in range(len(starts)):
                    n = starts[(first + step) % len(starts)]
                    ends = [i for i in others if bad_chem[n][i] == 1 and good_chem[i][r] == 0 and bad_chem[i][r] == 0]
                    if ends:
                        break
            bad_chem[c][r] = bad_chem[r][c] = 0
            if ends:
                m = rng.choice(ends)
                bad_chem[n][m] = bad_chem[m][n] = 0
                bad_chem[c][n] = bad_chem[n][c] = 1
                bad_chem[r][m] = bad_chem[m][r] = 1
    for i, first in enumerate(found):
        for j, second in enumerate(found):
            value = view.NEUTRAL if i == j else _clamp(1 + good_chem[i][j] - bad_chem[i][j], view.BAD, view.GOOD)
            _between(snap, drafts, first, second, value, True)
    if options.colors and not options.miis:
        chem_colors(snap, drafts, options, rng)
    return lines + ['Chem Graph Randomized']


# -- reverse -----------------------------------------------------------------------------------------------------------

def reverse_stats(snap, drafts) -> list[str]:
    """Mirror the stats of ``fields.REVERSE_SUMS`` at their sums and swap the High and Low trajectories, for
    everyone; then ``fields.REVERSE_WALUIGI``."""
    for cid in snap.ids:
        for i, total in fields.REVERSE_SUMS.items():
            _put(snap, drafts, cid, STAT[i], total - view.shown(snap, drafts, cid, STAT[i]))
        _put(snap, drafts, cid, STAT[TRAJ], (3 - view.shown(snap, drafts, cid, STAT[TRAJ])) % 3)
    cid, name, value = fields.REVERSE_WALUIGI
    if cid in snap.pending.chars:
        _put(snap, drafts, cid, fields.character_field('stats', name), value)
    return ['Current stats reversed !']


def reverse_chem(snap, drafts) -> list[str]:
    """Good becomes bad and bad good, for every pair and direction (a character's own included)."""
    now = {pair: view.shown_chem(snap, drafts, *pair) for pair in snap.pending.chem}
    for (a, b), value in now.items():
        if a == b or not view.one_byte(a, b) or a < b:            # a one-byte pair once
            view.set_chem(snap, drafts, a, b, (2 - value) % 3)
    return ['Current chem reversed !']


def reverse_hand(snap, drafts) -> list[str]:
    for cid in snap.ids:
        for i in (0, 1):
            _put(snap, drafts, cid, STAT[i], 1 - view.shown(snap, drafts, cid, STAT[i]))
    return ['Current handedness reversed !']
