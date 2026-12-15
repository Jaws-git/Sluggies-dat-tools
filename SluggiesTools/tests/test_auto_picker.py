"""The auto team picker: the parameter block's bytes, the resident stubs run in ppc_sim against a model of the
game's front-end tasks, and the ``team_picker`` game option."""

import dataclasses
import struct
import unittest

from SluggiesTools.AutoPicker import block as B
from SluggiesTools.AutoPicker import code as C
from SluggiesTools.Dol import dolfile, ppc
from SluggiesTools.GameOptions import game_options as go
from SluggiesTools.Roster import dol_hammerspace as dhs
from SluggiesTools.tests.ppc_sim import Sim
from SluggiesTools.tests.test_game_options import synthetic_dol

BASE = 0x807B7400                 # where the blob is built for the simulator
R13 = 0x807961C0
SETUP = 0x81200000                # the match settings object
TASK = 0x81300000                 # the task whose update runs
ENTRIES = (0x81310000, 0x81310100)        # each team's 9 pick entries
BENCH = (0x80810000, 0x80810090)          # each team's bench pick entries
DHSEL = 0x80810400
STACK = 0x80700000
KEY = go.TEAM_PICKER_KEY

AWAY = B.Team(captain=0, roster=[0x04, 0x17, 0x14, 0x27, 0x19, 0x0E, 0x43, 0x1C],
              lineup=[(0x1C, 8, 0), (0x43, 7, 0), (0x0E, 6, 1), (0x19, 5, 0), (0x27, 4, 1), (0x14, 3, 0),
                      (0x17, 2, 0), (0x04, 1, 0), (0x00, 0, 0)])
HOME = B.Team(captain=1, roster=[0x05, 0x34, 0x3F, 0x08, 0x41, 0x39, 0x1D, 0x66],
              lineup=[(0x01, 0, 0), (0x05, 1, 0), (0x34, 2, 0), (0x3F, 3, 0), (0x08, 4, 0), (0x41, 5, 0),
                      (0x39, 6, 0), (0x1D, 7, 0), (0x66, 8, 1)])
BENCHED = (dataclasses.replace(AWAY, bench=[(0x10, 1), (0x11, 0)]),
           dataclasses.replace(HOME, bench=[(0x1A, 0), (0x1B, 0), (0x1E, 1)]))
CAPTAIN_IDS = (0x00, 0x01)


def matchup(**changes) -> B.Matchup:
    values = dict(teams=(AWAY, HOME), mode='p1home', stadium=3, night=True, first_bat=0, mercy=True, innings=3,
                  stars=True, items=False, level=1)
    values.update(changes)
    return B.Matchup(**values)


def with_bench(**changes) -> B.Matchup:
    return matchup(**{**dict(teams=BENCHED, bench_n=5, bench_ptrs=BENCH, dhsel_ptr=DHSEL, dhsel=(0x0004, -2)),
                      **changes})


class Game:
    """The blob at ``BASE`` in a simulator, the block filled as the tool would, and the game objects the stubs
    touch."""

    def __init__(self, m: B.Matchup | None = None, armed: bool = True):
        self.asm = C.code(BASE)
        self.sim = sim = Sim()
        sim.load(BASE, self.asm.assemble())
        sim.w32(R13 + C.SETUP, SETUP)
        sim.load(SETUP, bytes(range(0x40, 0x60)))               # recognisable settings bytes
        if m is not None:
            for offset, data in B.writes(m)[:None if armed else 2]:
                sim.load(BASE + offset, data)

    def changed(self, before: dict) -> set:
        """The addresses whose byte differs from ``before`` (a copy of ``sim.mem``), the stack aside."""
        return {k for k, v in self.sim.mem.items() if before.get(k, 0) != v and not STACK - 0x100 <= k < STACK}

    def block(self, offset: int, n: int = 1):
        raw = self.sim.read(BASE + offset, n)
        return raw[0] if n == 1 else raw

    def run(self, site: C.Site, regs: dict | None = None) -> None:
        """One pass of the site's stub; checks that it comes back behind the site and keeps what it must."""
        sim = self.sim
        sim.r = [0xD0000000 + i for i in range(32)]             # any stray register use shows
        sim.r[1], sim.r[3], sim.r[13] = STACK, TASK, R13
        for reg, value in (regs or {}).items():
            sim.r[reg] = value
        before = list(sim.r)
        stop = sim.run(self.asm.labels[site.label], {site.site + 4}, limit=20_000)
        assert stop == site.site + 4
        kept = [1, 2, 13, *range(14, 32)] + ([] if site is C.COMMIT else [3])
        if site in (C.MODE, C.STADIUM, C.EXPLAIN, C.CAPTAINS):  # the replayed stwu
            before[1] = (before[1] + ppc.signed16(site.stock)) & 0xFFFFFFFF
        if site is C.COMMIT:
            kept += [5, 6, 7, 8, 9, 10, 11, 12]
        for reg in kept:
            assert sim.r[reg] == before[reg], f'{site.label}: r{reg} changed'

    def entries(self, team: int, base=ENTRIES) -> list:
        raw = self.sim.read(base[team], 9 * C.ENTRY)
        return [(struct.unpack_from('>h', raw, k * C.ENTRY)[0], raw[k * C.ENTRY + 0xC], raw[k * C.ENTRY + 0xD])
                for k in range(9)]

    def put_entries(self, team: int, rows, base=ENTRIES) -> None:
        for k, (cid, position, star) in enumerate(rows):
            at = base[team] + k * C.ENTRY
            self.sim.load(at, struct.pack('>hH', cid, 0xAAAA) + struct.pack('>II', 0x1000 + cid, 0x2000 + cid)
                          + bytes((position, star, 0xEE, 0xEE)))


class BlockTests(unittest.TestCase):
    def test_empty_block_is_the_magic_and_zeros(self):
        self.assertEqual(B.empty(), B.MAGIC + bytes(B.SIZE - 8))
        self.assertEqual(B.SIZE % 4, 0)
        self.assertEqual(B.SIZE, B.TEAMS + 2 * B.TEAM_SIZE)
        self.assertLessEqual(B.T_BENCH + 4 * B.MAX_BENCH, B.TEAM_SIZE)

    def test_body_fields(self):
        blob = bytes(B.BODY) + B.body(with_bench())
        self.assertEqual(len(blob), B.SIZE)
        self.assertEqual((blob[B.CPU], blob[B.STOP_ROSTER], blob[B.STADIUM], blob[B.NIGHT]), (0, 0, 3, 1))
        self.assertEqual(blob[B.RULES:B.RULES + 5], bytes((0, 1, 3, 1, 0)))      # first bat, mercy, innings, stars, items
        self.assertEqual(struct.unpack_from('>I', blob, B.LEVEL)[0], 1)
        self.assertEqual(blob[B.PLAYERS:B.PLAYERS + 8], bytes((0, 1, 0xFF, 0, 1, 0xFF, 0xFF, 0xFF)))
        self.assertEqual(struct.unpack_from('>B3x3I2h', blob, B.BENCH_N), (5, *BENCH, DHSEL, 4, -2))
        home = B.TEAMS + B.TEAM_SIZE
        self.assertEqual(struct.unpack_from('>8h', blob, home + B.T_ROSTER), tuple(HOME.roster))
        self.assertEqual(struct.unpack_from('>hBB', blob, home + B.T_LINEUP + 4 * 8), (0x66, 8, 1))
        self.assertEqual(struct.unpack_from('>hBB', blob, home + B.T_BENCH + 4 * 2), (0x1E, 1, 0))
        with self.assertRaisesRegex(B.BlockError, 'room for 2'):     # a bench longer than the game's
            B.body(with_bench(bench_n=2))
        self.assertEqual(struct.unpack_from('>h', blob, home + B.T_BENCH + 4 * 3)[0], B.EMPTY)

    def test_modes(self):
        for mode, players, cpu in (('cpu', (0, 0xFF, 0, 0xFF, 0xFF, 0xFF), 1), ('p1away', (0, 0xFF, 0, 0xFF, 0xFF, 0xFF), 0),
                                   ('p1home', (0xFF, 0, 1, 0xFF, 0xFF, 0xFF), 0), ('pvp', (0, 1, 0, 1, 0xFF, 0xFF), 0)):
            blob = bytes(B.BODY) + B.body(matchup(mode=mode))
            self.assertEqual(tuple(blob[B.PLAYERS + 2:B.PLAYERS + 8]), players, mode)
            self.assertEqual(blob[B.CPU], cpu, mode)

    def test_mii_slots_and_rows(self):
        team = B.Team(0, [None, None] + AWAY.roster[2:], [(B.MII_ROW + 1, 8, 0), (B.EMPTY, 7, 0)] + AWAY.lineup[2:],
                      miis=[None, 42] + [None] * 6)
        blob = bytes(B.BODY) + B.body(matchup(teams=(team, HOME), stop_roster=True, mii_wait=45))
        self.assertEqual(blob[B.TEAMS + B.T_MII:B.TEAMS + B.T_MII + 8], bytes([0xFF, 42] + [0xFF] * 6))
        self.assertEqual(blob[B.TEAMS + B.TEAM_SIZE + B.T_MII:B.TEAMS + B.TEAM_SIZE + B.T_MII + 15], b'\xff' * 15)
        self.assertLessEqual(B.T_MII + B.MII_ENTRIES, B.T_MII_ID)
        self.assertEqual(B.T_MII_ID + 2 * B.ROSTER_SLOTS, B.TEAM_SIZE)
        benched = dataclasses.replace(BENCHED[0], bench=[(0x10, 1), (0x4E, 0)], bench_miis=[None, 7])
        with_mii = bytes(B.BODY) + B.body(with_bench(teams=(benched, BENCHED[1])))
        self.assertEqual(with_mii[B.TEAMS + B.T_MII + 8:B.TEAMS + B.T_MII + 15], bytes([0xFF, 7] + [0xFF] * 5))
        self.assertEqual(with_mii[B.MII_N], 1)
        for bad in ([None], [None, 100]):                        # not one per bench player / no such database slot
            with self.assertRaises(B.BlockError):
                B.body(with_bench(teams=(dataclasses.replace(benched, bench_miis=bad), BENCHED[1])))
        self.assertEqual((blob[B.MII_N], blob[B.MII_PHASE], blob[B.MII_WAIT:B.MII_WAIT + 4]), (1, 0, b'\x00\x2d\x00\x00'))
        self.assertEqual(struct.unpack_from('>h', blob, B.TEAMS + B.T_LINEUP)[0], B.MII_ROW + 1)
        for bad in (dataclasses.replace(team, miis=[None, 100] + [None] * 6),            # no such database slot
                    dataclasses.replace(team, miis=[None] * 2 + [5] + [None] * 5),       # a character's slot
                    dataclasses.replace(team, miis=[]),                                  # a Mii row without its Mii
                    dataclasses.replace(team, miis=[None, 42])):
            with self.assertRaises(B.BlockError):
                B.body(matchup(teams=(bad, HOME)))

    def test_a_mii_slot_is_minus_one(self):
        team = B.Team(0, [None] + AWAY.roster[1:], AWAY.lineup)
        blob = bytes(B.BODY) + B.body(matchup(teams=(team, HOME), stop_roster=True))
        self.assertEqual(struct.unpack_from('>h', blob, B.TEAMS)[0], -1)
        self.assertEqual(blob[B.STOP_ROSTER], 1)

    def test_arming_comes_last(self):
        writes = B.writes(matchup())
        self.assertEqual([offset for offset, _ in writes], [B.ARMED, B.BODY, B.COMPLETE, B.ARMED])
        self.assertEqual(writes[0][1], bytes(3))                 # disarmed and status cleared first
        self.assertEqual(B.CPU_PENDING - B.ARMED, 3)             # CPU_PENDING is the hooks' own: never written
        self.assertEqual((writes[2][1], writes[3][1]), (b'\x01', b'\x01'))
        self.assertEqual(B.ARMED + 1, B.COMPLETE)                # the stubs read both as one u16
        self.assertEqual(B.GO, 0x0101)

    def test_refusals(self):
        short = B.Team(0, AWAY.roster[:7], AWAY.lineup)
        twice = B.Team(0, AWAY.roster, [(cid, 0, 0) for cid, _p, _s in AWAY.lineup])
        for bad in (dict(mode='nope'), dict(stadium=9), dict(level=5), dict(innings=4), dict(first_bat=2),
                    dict(teams=(AWAY,)), dict(teams=(short, HOME)), dict(teams=(twice, HOME)),
                    dict(bench_n=5), dict(bench_n=8, bench_ptrs=BENCH)):
            with self.assertRaises(B.BlockError, msg=str(bad)):
                B.body(matchup(**bad))


class StubTests(unittest.TestCase):
    def test_the_block_leads_the_blob_and_the_first_site_finds_it(self):
        asm = C.code(BASE)
        self.assertEqual(asm.assemble()[:B.SIZE], B.empty())
        self.assertEqual(asm.labels['mode'], BASE + B.SIZE)
        self.assertEqual(C.SITES[0], C.MODE)
        word = ppc.one(C.MODE.site, lambda a: a.b(asm.labels['mode']))
        self.assertEqual(C.block_address({C.MODE.site: word}.get), BASE)
        self.assertIsNone(C.block_address({C.MODE.site: C.MODE.stock}.get))
        self.assertEqual({s.label for s in C.SITES} - set(asm.labels), set())

    def test_every_stub_replays_its_stock_word_before_returning(self):
        asm = C.code(BASE)
        words = struct.unpack(f'>{len(asm) // 4}I', asm.assemble())
        for s in C.SITES:
            back = (asm.labels[s.label + '_back'] - BASE) // 4
            self.assertEqual(words[back], s.stock, s.label)
            self.assertEqual(ppc.branch_target(words[back + 1], BASE + 4 * back + 4), s.site + 4, s.label)

    def test_an_unarmed_block_changes_nothing(self):
        for m, armed in ((None, False), (matchup(), False)):     # the DOL's block; a body without COMPLETE / ARMED
            g = Game(m, armed)
            for s, state, idle in ((C.MODE, C.MODE_STATE, C.MODE_IDLE), (C.STADIUM, C.STADIUM_STATE, C.STADIUM_IDLE),
                                   (C.EXPLAIN, C.EXPLAIN_STATE, C.EXPLAIN_IDLE),
                                   (C.CAPTAINS, C.EXHI_STATE, C.EXHI_CAPTAINS),
                                   (C.ROSTER, C.ROSTER_STATE, C.ROSTER_PICKING), (C.ORDER, C.ORDER_STATE, C.ORDER_IDLE),
                                   (C.SETTINGS, C.SETTINGS_STATE, C.SETTINGS_IDLE), (C.COMMIT, 0, 0)):
                g.sim.w8(TASK + state, idle)
                before = dict(g.sim.mem)
                g.run(s)
                self.assertEqual(g.changed(before), set(), s.label)
                g.sim.w8(TASK + state, 0)

    def test_commit_stub_marks_the_match_of_a_finished_pick_as_started(self):
        for status, after in ((B.BEGIN_SCREEN, B.MATCH_STARTED), (B.ORDER_STOP, B.MATCH_STARTED),
                              (B.ROSTER_STOP, B.MATCH_STARTED), (B.IDLE, B.IDLE), (B.ORDER_DONE, B.ORDER_DONE)):
            g = Game(matchup(), armed=False)
            g.sim.w8(BASE + B.STATUS, status)
            g.run(C.COMMIT)
            self.assertEqual(g.block(B.STATUS), after)
        self.assertNotIn(B.MATCH_STARTED, B.FINAL)

    def test_a_refused_start_plays_the_menus_sound_once(self):
        g = Game(matchup(), armed=False)
        calls = []
        g.sim.w32(R13 + C.SOUND_PLAYER, 0x80AB0000)
        g.sim.calls[C.SOUND_PLAY] = lambda sim: calls.append(tuple(sim.r[3:7]))
        g.sim.w8(BASE + B.BEEP, 1)
        before = dict(g.sim.mem)
        g.run(C.MODE)
        self.assertEqual(calls, [(0x80AB0000, C.SOUND_REFUSED, 0, 1)])
        self.assertEqual(g.changed(before), {BASE + B.BEEP})
        self.assertEqual(g.block(B.BEEP), 0)
        g.run(C.MODE)
        self.assertEqual(len(calls), 1)
        self.assertEqual(B.body(matchup())[B.BEEP - B.BODY], 0)          # a sent match never beeps

    def test_only_complete_or_only_armed_does_not_pick(self):
        for flags in (b'\x01\x00', b'\x00\x01'):
            g = Game(matchup())
            g.sim.load(BASE + B.ARMED, flags)
            g.sim.w8(TASK + C.MODE_STATE, C.MODE_IDLE)
            g.run(C.MODE)
            self.assertEqual(g.sim.u8(TASK + C.MODE_STATE), C.MODE_IDLE)

    def test_a_busy_task_is_left_alone(self):
        g = Game(with_bench())
        for s, state, busy in ((C.MODE, C.MODE_STATE, 3), (C.STADIUM, C.STADIUM_STATE, 0), (C.EXPLAIN, C.EXPLAIN_STATE, 1),
                               (C.CAPTAINS, C.EXHI_STATE, 4), (C.ROSTER, C.ROSTER_STATE, 1), (C.ORDER, C.ORDER_STATE, 4),
                               (C.SETTINGS, C.SETTINGS_STATE, 1)):
            g.sim.w8(TASK + state, busy)
            before = dict(g.sim.mem)
            g.run(s)
            self.assertEqual(g.changed(before), set(), s.label)
            g.sim.w8(TASK + state, 0)
        self.assertEqual(g.block(B.ARMED, 2), b'\x01\x01')

    def test_main_menu_stubs_write_the_decided_paths(self):
        g = Game(matchup())
        sim = g.sim
        sim.w8(TASK + C.MODE_STATE, C.MODE_IDLE)
        g.run(C.MODE)
        self.assertEqual((sim.u32(TASK + C.MODE_RESULT), sim.u8(TASK + C.MODE_STATE)), (1, 7))
        self.assertEqual(g.block(B.STATUS), B.MODE_DONE)
        sim.w8(TASK + C.STADIUM_STATE, C.STADIUM_IDLE)
        g.run(C.STADIUM)
        self.assertEqual(sim.read(SETUP + 5, 3), bytes((3, 1, 1)))               # stadium, night twice
        self.assertEqual((sim.u32(TASK + C.STADIUM_RESULT), sim.u8(TASK + C.STADIUM_STATE)), (1, 2))
        self.assertEqual((sim.u8(SETUP + 4), sim.u8(SETUP + 8)), (0x44, 0x48))   # the neighbours untouched
        sim.w8(TASK + C.EXPLAIN_STATE, C.EXPLAIN_IDLE)
        g.run(C.EXPLAIN)
        self.assertEqual((sim.u32(TASK + C.EXPLAIN_RESULT), sim.u8(TASK + C.EXPLAIN_STATE)), (1, 3))
        self.assertEqual(g.block(B.STATUS), B.EXPLANATION_DONE)
        self.assertEqual(g.block(B.ARMED, 2), b'\x01\x01')                       # still armed for the next screens

    def test_captains_stub_writes_the_settings_and_skips_captain_select(self):
        g = Game(matchup(mode='cpu'))
        sim = g.sim
        sim.w8(TASK + C.EXHI_STATE, C.EXHI_CAPTAINS)
        g.run(C.CAPTAINS)
        self.assertEqual(sim.read(SETUP + 8, 5), bytes((0, 1, 3, 1, 0)))
        self.assertEqual(sim.u32(SETUP + 0x10), 1)
        self.assertEqual(sim.read(SETUP + 0x14, 8), bytes((0, 1, 0, 0xFF, 0, 0xFF, 0xFF, 0xFF)))
        self.assertEqual(sim.read(SETUP + 0xD, 3), bytes((0x4D, 0x4E, 0x4F)))
        self.assertEqual(sim.u8(SETUP + 0x1C), 0x5C)
        self.assertEqual(sim.u8(TASK + C.EXHI_STATE), C.EXHI_ROSTER)
        self.assertEqual((g.block(B.STATUS), g.block(B.CPU_PENDING)), (B.CAPTAINS_DONE, 1))

    def test_cpu_pending_is_dropped_when_the_user_takes_over(self):
        for site, state, value in ((C.MODE, C.MODE_STATE, C.MODE_IDLE), (C.MODE, C.MODE_STATE, 2),
                                   (C.CAPTAINS, C.EXHI_STATE, C.EXHI_CAPTAINS)):
            g = Game()
            g.sim.w8(BASE + B.CPU_PENDING, 1)
            g.sim.w8(TASK + state, value)
            g.run(site)
            self.assertEqual(g.block(B.CPU_PENDING), 0, site.label)
            self.assertEqual(g.sim.u8(TASK + state), value)
        g = Game()                                       # other states of the exhibition task keep it
        g.sim.w8(BASE + B.CPU_PENDING, 1)
        g.sim.w8(TASK + C.EXHI_STATE, 8)
        g.run(C.CAPTAINS)
        self.assertEqual(g.block(B.CPU_PENDING), 1)

    def roster_game(self, m: B.Matchup) -> Game:
        g = Game(m)
        sim = g.sim
        sim.w8(TASK + C.ROSTER_STATE, C.ROSTER_PICKING)
        for team in range(2):
            sim.w32(TASK + C.ROSTER_TEAMS + 4 * team, ENTRIES[team])
            g.put_entries(team, [(CAPTAIN_IDS[team], 0xFF, 0)] + [(-1, 3, 1)] * 8)
            g.put_entries(team, [(-1, 9 + k if k < 5 else 0xFF, 0) for k in range(9)], BENCH)
        sim.load(DHSEL, struct.pack('>hhbb', -2, -2, -1, -1))
        return g

    def test_roster_stub_fills_slots_bench_and_dh_and_finishes(self):
        g = self.roster_game(with_bench())
        g.run(C.ROSTER)
        sim = g.sim
        for team, t in enumerate(BENCHED):
            self.assertEqual(g.entries(team), [(CAPTAIN_IDS[team], 0xFF, 0)] + [(cid, 0xFF, 0) for cid in t.roster])
            bench = g.entries(team, BENCH)
            want = t.bench + [(-1, 0)] * (5 - len(t.bench))
            self.assertEqual(bench[:5], [(cid, 9 + k, star) for k, (cid, star) in enumerate(want)])
            self.assertEqual(bench[5:], [(-1, 0xFF, 0)] * 4)                     # entries past N untouched
        self.assertEqual(sim.read(DHSEL, 6), struct.pack('>hhbb', 4, -2, -1, -1))
        self.assertEqual((sim.u32(TASK + C.ROSTER_DONE), sim.u8(TASK + C.ROSTER_STATE)), (1, C.ROSTER_FINISH))
        self.assertEqual(sim.r[0], C.ROSTER_FINISH)                              # the replayed load sees the new state
        self.assertEqual((g.block(B.STATUS), g.block(B.ARMED, 2)), (B.ROSTER_DONE, b'\x01\x01'))

    def test_roster_stub_without_a_bench_writes_only_the_slots(self):
        g = self.roster_game(matchup())
        g.run(C.ROSTER)
        self.assertEqual(g.entries(0, BENCH), [(-1, 9 + k if k < 5 else 0xFF, 0) for k in range(9)])
        self.assertEqual(g.sim.read(DHSEL, 4), struct.pack('>hh', -2, -2))
        self.assertEqual(g.entries(1)[1:], [(cid, 0xFF, 0) for cid in HOME.roster])

    def test_a_mii_team_stops_on_the_roster_screen(self):
        team = B.Team(0, AWAY.roster[:6] + [None, None], AWAY.lineup)
        g = self.roster_game(matchup(teams=(team, HOME), stop_roster=True))
        g.run(C.ROSTER)
        self.assertEqual(g.entries(0)[1:], [(cid, 0xFF, 0) for cid in AWAY.roster[:6]] + [(-1, 3, 1)] * 2)
        self.assertEqual(g.entries(1)[1:], [(cid, 0xFF, 0) for cid in HOME.roster])
        self.assertEqual((g.sim.u32(TASK + C.ROSTER_DONE), g.sim.u8(TASK + C.ROSTER_STATE)), (0, C.ROSTER_PICKING))
        self.assertEqual((g.block(B.STATUS), g.block(B.ARMED, 2)), (B.ROSTER_STOP, b'\x00\x00'))
        before = dict(g.sim.mem)                         # the next frames: the screen is the user's
        g.put_entries(0, [(0, 0xFF, 0), (0x4D, 1, 0)])
        g.run(C.ROSTER)
        self.assertEqual(g.entries(0)[1], (0x4D, 1, 0))
        self.assertEqual(g.block(B.STATUS), before[BASE + B.STATUS])

    def mii_game(self, m: B.Matchup, database_slots, unloadable=()):
        """A roster screen whose Mii functions are modelled: the list holds ``database_slots``, a loaded Mii's
        registry id is 100 + its list index. Returns ``(game, log)``."""
        g = self.roster_game(m)
        sim, log = g.sim, []
        manager, list_, control, vt, heap = 0x81400000, 0x81400100, 0x81400200, 0x81400300, [0x81410000]
        sim.w32(manager, manager + 0x10)
        sim.w32(list_, vt)
        sim.w32(vt + C.MII_LIST_SLOT, vt + 0x100)
        sim.load(control, struct.pack('>4I', 1, 1, vt + 0x40, list_))

        def call(fn):
            def run(sim):
                value = fn(sim)
                for reg in (0, *range(4, 13)):
                    sim.r[reg] = 0xBAD00000 + reg
                sim.r[3] = value & 0xFFFFFFFF
            return run

        def new_list(sim):
            self.assertEqual((sim.r[4], sim.r[5], sim.r[6]), (manager, 0, 1))
            sim.load(sim.r[3], struct.pack('>II', list_, control))
            return 0

        def load(sim):
            self.assertEqual(sim.u32(sim.r[3]), list_)
            log.append(('load', sim.r[4]))
            return -1 if sim.r[4] in unloadable else 100 + sim.r[4]

        def new(sim):
            heap[0] += 0x20
            return heap[0]

        def put(sim):
            slot, handle, block = sim.r[3], sim.u32(sim.r[4]), sim.u32(sim.r[4] + 4)
            self.assertEqual(sim.read(block, 12), struct.pack('>3I', 0, 1, C.MII_CONTROL_VT))
            self.assertEqual((sim.u32(block + 0xC), sim.u32(handle)), (handle, 0))
            sim.w16(slot, 0x50)
            sim.w32(slot + 4, handle)
            sim.w32(slot + 8, block)
            sim.w32(block, 1)
            return 0

        sim.calls.update({
            C.MII_MANAGER: call(lambda sim: manager), C.MII_LIST_NEW: call(new_list),
            C.MII_LIST_READY: call(lambda sim: 1),
            C.MII_LIST_COUNT: call(lambda sim: 0xABCD0000 | len(database_slots)),
            vt + 0x100: call(lambda sim: 0x77770000 | database_slots[sim.r[4]]),
            C.MII_LOAD: call(load), C.NEW: call(new), C.MII_SET: call(put),
            vt + 0x40 + 0xC: call(lambda sim: log.append('list disposed') or 0),
            vt + 0x40 + 0x10: call(lambda sim: log.append('list freed') or 0)})
        sim.w32(vt + 0x40 + 0xC, vt + 0x40 + 0xC)                # the control block's two virtual functions
        sim.w32(vt + 0x40 + 0x10, vt + 0x40 + 0x10)
        return g, log

    MII_TEAM = B.Team(0, AWAY.roster[:6] + [None, None],
                      [(B.MII_ROW + 7, 8, 1), (B.MII_ROW + 6, 7, 0)] + AWAY.lineup[2:8] + [(0x00, 0, 0)],
                      miis=[None] * 6 + [12, 3])

    def test_roster_stub_loads_miis_waits_and_finishes(self):
        g, log = self.mii_game(matchup(teams=(self.MII_TEAM, HOME), mii_wait=2), [0, 3, 5, 12, 40])
        self.assertEqual(g.block(B.MII_N), 2)
        g.run(C.ROSTER)
        sim = g.sim
        self.assertEqual(log, [('load', 3), ('load', 1), 'list disposed', 'list freed'])
        self.assertEqual(g.entries(0)[1:7], [(cid, 0xFF, 0) for cid in AWAY.roster[:6]])
        self.assertEqual(g.entries(0)[7:], [(0x50, 0xFF, 0)] * 2)
        ids = []
        for slot in (7, 8):
            handle, block = struct.unpack('>II', sim.read(ENTRIES[0] + slot * C.ENTRY + 4, 8))
            self.assertEqual(sim.u32(block), 1)                                  # one use: the slot's
            ids.append(sim.u32(handle + 4))
        self.assertEqual(ids, [103, 101])
        self.assertEqual(struct.unpack('>8h', g.block(B.TEAMS + B.T_MII_ID, 16))[6:], (103, 101))
        self.assertEqual(g.entries(1)[1:], [(cid, 0xFF, 0) for cid in HOME.roster])
        self.assertEqual((g.block(B.MII_PHASE), g.block(B.COUNTER, 2)), (1, b'\x00\x02'))
        self.assertEqual((sim.u8(TASK + C.ROSTER_STATE), g.block(B.STATUS)), (C.ROSTER_PICKING, B.IDLE))
        g.run(C.ROSTER)
        g.run(C.ROSTER)                                          # the wait: nothing is loaded twice
        self.assertEqual((sim.u8(TASK + C.ROSTER_STATE), len(log)), (C.ROSTER_PICKING, 4))
        g.run(C.ROSTER)
        self.assertEqual((sim.u32(TASK + C.ROSTER_DONE), sim.u8(TASK + C.ROSTER_STATE)), (1, C.ROSTER_FINISH))
        self.assertEqual((g.block(B.STATUS), g.block(B.ARMED, 2)), (B.ROSTER_DONE, b'\x01\x01'))

    def test_roster_stub_loads_a_bench_mii_into_the_bench_entry(self):
        benched = dataclasses.replace(BENCHED[1], bench=[(0x10, 0), (0x4E, 1)], bench_miis=[None, 5])
        g, log = self.mii_game(with_bench(teams=(BENCHED[0], benched)), [0, 3, 5])
        before = g.block(B.TEAMS + B.TEAM_SIZE + B.T_MII_ID, 16)
        g.run(C.ROSTER)
        sim = g.sim
        self.assertEqual(log, [('load', 2), 'list disposed', 'list freed'])
        self.assertEqual(g.entries(1, BENCH)[:3], [(0x10, 9, 0), (0x50, 10, 1), (-1, 11, 0)])   # position, star kept
        handle, block = struct.unpack('>II', sim.read(BENCH[1] + C.ENTRY + 4, 8))
        self.assertEqual((sim.u32(block), sim.u32(handle + 4)), (1, 102))
        self.assertEqual(g.block(B.TEAMS + B.TEAM_SIZE + B.T_MII_ID, 16), before)        # no roster Mii id written
        self.assertEqual(g.entries(1)[1:], [(cid, 0xFF, 0) for cid in HOME.roster])
        self.assertEqual(g.block(B.MII_PHASE), 1)

    def test_a_mii_that_is_not_there_stops_the_pick_on_the_roster_screen(self):
        for slots, unloadable in (([0, 3, 5], ()), ([0, 3, 5, 12], (3,))):       # not in the list / not loaded
            g, log = self.mii_game(matchup(teams=(self.MII_TEAM, HOME)), slots, unloadable)
            g.run(C.ROSTER)
            self.assertEqual(log[-2:], ['list disposed', 'list freed'])
            self.assertEqual(g.entries(0)[7:], [(-1, 3, 1), (0x50, 0xFF, 0)])    # the other Mii is in
            self.assertEqual((g.block(B.STATUS), g.block(B.ARMED, 2)), (B.MII_FAILED, b'\x00\x00'))
            self.assertEqual(g.sim.u8(TASK + C.ROSTER_STATE), C.ROSTER_PICKING)
            before = dict(g.sim.mem)
            g.run(C.ROSTER)                                      # disarmed: the screen is the user's
            self.assertEqual(g.changed(before), set())

    def test_order_stub_places_miis_by_their_registry_id(self):
        g = self.order_game(matchup(teams=(self.MII_TEAM, HOME)),
                            ([(0x00, 0, 0)] + [(cid, 1, 0) for cid in AWAY.roster[:6]] + [(0x50, 2, 0), (0x50, 3, 0)],
                             HOME.lineup))
        sim = g.sim
        for slot, registry_id in ((6, 103), (7, 101)):           # two Miis of one type id
            sim.w16(BASE + B.TEAMS + B.T_MII_ID + 2 * slot, registry_id)
            handle = 0x81420000 + 0x10 * slot
            sim.w32(handle + 4, registry_id)
            sim.w32(ENTRIES[0] + (slot + 1) * C.ENTRY + 4, handle)
        for k in range(7):                                       # the characters: no reference
            sim.w32(ENTRIES[0] + k * C.ENTRY + 4, 0)
        g.run(C.ORDER)
        self.assertEqual(g.entries(0)[:2], [(0x50, 8, 1), (0x50, 7, 0)])
        ids = [sim.u32(sim.u32(ENTRIES[0] + k * C.ENTRY + 4) + 4) for k in range(2)]
        self.assertEqual(ids, [101, 103])
        self.assertEqual(g.entries(0)[2:], AWAY.lineup[2:8] + [(0x00, 0, 0)])

    def order_game(self, m: B.Matchup, lineups) -> Game:
        g = Game(m)
        g.sim.w8(TASK + C.ORDER_STATE, C.ORDER_IDLE)
        for team in range(2):
            g.sim.w32(TASK + C.ORDER_TEAMS + 4 * team, ENTRIES[team])
            g.put_entries(team, lineups[team])
        return g

    def test_order_stub_sorts_by_character_and_sets_positions_and_stars(self):
        # the game's default lineup: its own order and positions, whatever the roster slots were
        default = ([(0x00, 0, 0), (0x14, 5, 0), (0x04, 1, 0), (0x1C, 8, 0), (0x27, 2, 0), (0x0E, 3, 0), (0x43, 4, 0),
                    (0x19, 6, 0), (0x17, 7, 0)],
                   [(cid, 8 - k, 0) for k, (cid, _p, _s) in enumerate(HOME.lineup)])
        g = self.order_game(matchup(), default)
        g.run(C.ORDER)
        self.assertEqual(g.entries(0), AWAY.lineup)
        self.assertEqual(g.entries(1), HOME.lineup)
        for team, t in enumerate((AWAY, HOME)):          # whole entries travel (a Mii's reference pair)
            for k, (cid, _p, _s) in enumerate(t.lineup):
                self.assertEqual(struct.unpack('>II', g.sim.read(ENTRIES[team] + k * C.ENTRY + 4, 8)),
                                 (0x1000 + cid, 0x2000 + cid))
        self.assertEqual(g.sim.read(R13 + C.ORDER_CONFIRMED[0], 2), b'\x01\x01')
        self.assertEqual(g.sim.u8(TASK + C.ORDER_STATE), C.ORDER_IDLE)           # the game's state 5 ends it
        self.assertEqual((g.block(B.STATUS), g.block(B.ARMED, 2)), (B.ORDER_DONE, b'\x01\x01'))
        once = dict(g.sim.mem)
        g.run(C.ORDER)                                   # a second frame in state 5 changes nothing
        self.assertEqual(g.sim.mem, once)

    def test_order_stub_can_stop_on_its_screen(self):
        default = (list(reversed(AWAY.lineup)), list(reversed(HOME.lineup)))
        g = self.order_game(matchup(stop_order=True), default)
        g.run(C.ORDER)
        self.assertEqual((g.entries(0), g.entries(1)), (AWAY.lineup, HOME.lineup))
        self.assertEqual(g.sim.read(R13 + C.ORDER_CONFIRMED[0], 2), b'\x00\x00')       # the user confirms
        self.assertEqual((g.block(B.STATUS), g.block(B.ARMED, 2)), (B.ORDER_STOP, b'\x00\x00'))
        self.assertIn(B.ORDER_STOP, B.FINAL)
        once = dict(g.sim.mem)
        g.run(C.ORDER)                                   # disarmed: the user's own changes stay
        self.assertEqual(g.sim.mem, once)

    def test_order_stub_with_duplicates_and_a_missing_character(self):
        nine = B.Team(0, [0] * 8, [(0x00, p, int(p == 4)) for p in range(9)])
        missing = B.Team(1, HOME.roster, [(0x7F, 0, 1)] + HOME.lineup[1:])
        home_default = [(0x66, 3, 0), (0x01, 0, 0)] + [(cid, 5, 0) for cid, _p, _s in HOME.lineup[1:-1]]
        g = self.order_game(matchup(teams=(nine, missing)), ([(0x00, 8 - k, 0) for k in range(9)], home_default))
        g.run(C.ORDER)
        self.assertEqual(g.entries(0), nine.lineup)
        got = g.entries(1)
        self.assertEqual(got[0], (0x66, 3, 0))           # row 0's character is not on the team: the row stays
        self.assertEqual(got[1:8], HOME.lineup[1:8])
        self.assertEqual(got[8], (0x01, 0, 0))           # 0x66 sits in the row that stayed: row 8 stays too

    def test_settings_stub_disarms_and_confirms_nothing(self):
        g = Game(matchup(mode='cpu'))
        g.sim.w8(BASE + B.CPU_PENDING, 1)
        g.sim.w8(TASK + C.SETTINGS_STATE, C.SETTINGS_IDLE)
        before = dict(g.sim.mem)
        g.run(C.SETTINGS)
        self.assertEqual(g.changed(before), {BASE + B.ARMED, BASE + B.COMPLETE, BASE + B.STATUS})
        self.assertEqual((g.block(B.STATUS), g.block(B.ARMED, 2), g.block(B.CPU_PENDING)),
                         (B.BEGIN_SCREEN, b'\x00\x00', 1))
        self.assertEqual(g.sim.r[0], C.SETTINGS_IDLE)

    def test_commit_stub_hands_the_controllers_to_the_cpu_once(self):
        g = Game()
        g.sim.w8(BASE + B.CPU_PENDING, 1)
        g.run(C.COMMIT)
        self.assertEqual(g.sim.read(SETUP + 0x14, 0xC), bytes((0x54, 0x55, 0x56, 0x57)) + b'\xff' * 4
                         + bytes((0x5C, 0x5D, 0x5E, 0x5F)))
        self.assertEqual(g.block(B.CPU_PENDING), 0)
        self.assertEqual(g.sim.r[3], SETUP)              # the replayed lwz r3,-0xB00(r13)
        g.sim.load(SETUP + 0x18, bytes((0, 0xFF, 0xFF, 0xFF)))
        g.run(C.COMMIT)                                  # a later match by hand keeps its controllers
        self.assertEqual(g.sim.read(SETUP + 0x18, 4), bytes((0, 0xFF, 0xFF, 0xFF)))
        self.assertEqual(g.sim.r[3], SETUP)

    def test_a_whole_cpu_pick(self):
        m = with_bench(mode='cpu')
        g = self.roster_game(m)
        sim = g.sim
        sim.w8(TASK + C.ROSTER_STATE, 0)
        steps = ((C.MODE, C.MODE_STATE, C.MODE_IDLE), (C.STADIUM, C.STADIUM_STATE, C.STADIUM_IDLE),
                 (C.EXPLAIN, C.EXPLAIN_STATE, C.EXPLAIN_IDLE), (C.CAPTAINS, C.EXHI_STATE, C.EXHI_CAPTAINS),
                 (C.ROSTER, C.ROSTER_STATE, C.ROSTER_PICKING))
        for s, state, idle in steps:
            sim.w8(TASK + state, idle)
            for every in C.SITES[:5]:                    # every frame runs whichever updates are alive
                if every is s:
                    g.run(every)
            sim.w8(TASK + state, 0)
        for team in range(2):                            # the positions screen's constructor: a default lineup
            sim.w32(TASK + C.ORDER_TEAMS + 4 * team, ENTRIES[team])
            rows = g.entries(team)
            g.put_entries(team, [(cid, k, 0) for k, (cid, _p, _s) in enumerate(reversed(rows))])
        sim.w8(TASK + C.ORDER_STATE, C.ORDER_IDLE)
        g.run(C.ORDER)
        sim.w8(TASK + C.SETTINGS_STATE, C.SETTINGS_IDLE)
        g.run(C.SETTINGS)
        self.assertEqual((g.entries(0), g.entries(1)), (AWAY.lineup, HOME.lineup))
        self.assertEqual((g.block(B.STATUS), g.block(B.ARMED, 2)), (B.BEGIN_SCREEN, b'\x00\x00'))
        self.assertEqual(sim.u8(SETUP + 0x18), 0)        # controller 1 holds team 0 on the Begin Screen
        g.run(C.COMMIT)
        self.assertEqual(sim.read(SETUP + 0x14, 8), bytes((0, 1, 0, 0xFF)) + b'\xff' * 4)


class OptionTests(unittest.TestCase):
    def setUp(self):
        self.image = dolfile.DolImage(synthetic_dol())

    def block(self) -> int:
        return C.block_address(self.image.u32)

    def test_on_detect_off(self):
        stock = self.image.to_bytes()
        log = go.apply(self.image, [KEY])
        self.assertIn('on (', log[-1])
        self.assertEqual(go.detect(self.image), [KEY])
        base = self.block()
        self.assertTrue(dhs.TEXT_BASE + dhs.MARKER_SIZE <= base < dhs.TEXT_LIMIT)
        self.assertEqual(self.image.read(base, B.SIZE), B.empty())           # nothing armed in the game files
        asm = C.code(base)
        for s in C.SITES:
            self.assertEqual(ppc.branch_target(self.image.u32(s.site), s.site), asm.labels[s.label], s.label)
        self.assertEqual(self.image.read(base, len(asm)), asm.assemble())
        self.assertIn('already on', go.apply(self.image, [KEY])[0])
        go.remove(self.image, [KEY])
        self.assertEqual(self.image.to_bytes(), stock)

    def test_sites_are_stock_words_of_no_other_option(self):
        others = {h.site for o in go.OPTIONS if o.key != KEY for h in o.hooks} | \
            {p.site for o in go.OPTIONS for p in o.patches}
        self.assertEqual({s.site for s in C.SITES} & others, set())
        self.assertEqual(len({s.site for s in C.SITES}), len(C.SITES))

    def test_a_foreign_word_at_a_site_is_refused(self):
        self.image.write_word(C.ORDER.site, 0x12345678)
        with self.assertRaisesRegex(go.GameOptionError, 'another patch'):
            go.apply(self.image, [KEY])
        self.assertEqual(go.detect(self.image), [])

    def test_next_to_other_options_and_through_their_rebuild(self):
        go.apply(self.image, ['cpu_vs_cpu', KEY, 'all_items'])
        self.assertEqual(set(go.detect(self.image)), {'cpu_vs_cpu', KEY, 'all_items'})
        go.remove(self.image, ['cpu_vs_cpu'])            # no roster: the sections are rebuilt from what is on
        self.assertEqual(set(go.detect(self.image)), {KEY, 'all_items'})
        base = self.block()
        self.assertEqual(base, dhs.TEXT_BASE + dhs.MARKER_SIZE)
        self.assertEqual(self.image.read(base, B.SIZE), B.empty())
        self.assertTrue(go._current(self.image, go.BY_KEY[KEY]))

    def test_an_outdated_blob_is_replaced(self):
        go.apply(self.image, [KEY])
        base = self.block()
        hs = dhs.DolHammerspace.open(self.image)
        hs.write(base + B.SIZE + 8, b'\x60\x00\x00\x00')
        hs.commit()
        self.assertEqual(go.detect(self.image), [KEY])
        log = go.apply(self.image, [KEY])
        self.assertIn('outdated stub replaced', log[0])
        self.assertNotEqual(self.block(), base)
        self.assertIn('already on', go.apply(self.image, [KEY])[0])


if __name__ == '__main__':
    unittest.main()
