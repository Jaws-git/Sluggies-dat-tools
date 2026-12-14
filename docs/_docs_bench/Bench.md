# Bench players: technical reference

Code: `SluggiesTools/Bench/` (`layout.py` offsets and constants, `code.py` the
hook code, `hooks.py` the site table, `section.py` the DOL section and the
`dt_na.dat` writes, `dat.py` the select layout transform, `carry.py`,
`runner.py`), `SluggiesTools/Roster/messages.py` (the shared popup caption
table). Tests: `tests/test_bench*.py`. User guide: `_docs/BenchGuide.md`.

Ported from the Slugout 0.8 patcher's bench module (reuse permitted;
`_Sluggers Characters Beta External Tool/Slugout_0.8/scripts/bench.py`, with
`dir121_messages.py` and `patcher/game_options.py`; the `docs/bench.md` that
`bench.py` cites does not ship) with its hook sites and labels; every stock
word below was re-read from the US `main.dol` on 2026-11-29 and 2026-11-30.
The hook code is unit-tested in `tests/ppc_sim.py` against stand-ins for the
game's functions (the `Machine` harnesses in `tests/test_bench_code.py`).

**Dolphin (2026-11-30 / 12-01): works and runs stable** with small benches,
7-slot benches, empty and full benches, the DH on and off, human-managed
games and CPU vs CPU (the CPU managed both teams with human management off).
The first sessions found four bugs, fixed on 2026-11-30 / 12-01 and noted at
their sites below: the DH-off layout, S6's automatic CPU bench fill, the H1
register save, and (GUI) staging. Confirmed in the game: the OK button's
Random Fill leaves the bench empty, each team's Random button re-rolls its
bench. Not separately checked: pinch runners, bench players' voices,
Challenge mode, the FO slot's swaps and "no DH" through it.

## How it works

The game's 9-slot structures never grow. The bench lives in the data block of
the bench's DOL section: per team N pick-style entries (the roster screen's
own 0x10-byte entry: s16 id, +0xC position byte, +0xD star flag) and N roster
records (0x8E bytes, as `*(r13-0x2C8) + team*0x4FE + slot*0x8E`). A
substitution swaps a roster record with a bench record, then frees and
reloads the models of the changed slots. Rules: never the captain, no
re-entry. Miis substitute like anyone ("Miis" below). Bench slot 0 is the
designated hitter.

N is a build-time constant of the code, 1..7 (`layout.MAX_BENCH`): every data
offset, cursor index, widget number, D-pad table and bound patch is derived
from it (`layout.Layout(n, dh)`), so the code size is the same for every N
and only the data block grows. Limits and what they rest on:

- **7**: the position -> frame table (below) has exactly 7 spare bytes. More
  would need a 9 + N byte copy of the table in the data block and the
  readers near M6 (`0x80089F44`) re-pointed at it.
- `FAKE` holds 9 pick entries per team (stride 0x90, the stock list's), so
  the roster panel's pointer trick (`FAKE - 0x90`, entry k read as slot
  9 + k) works up to 9 bench slots.
- Positions-screen cursor indices go up to `0x35` (DH off) / `0x37` (DH on)
  at N = 7; 7-slot games ran without trouble, so no stock code indexes a
  table by cursor index past the stock `0x27` in a way that matters.
- `BUF` holds 128 pick-pool ids; the 12 x 5 grid offers at most 60.
- Layout room is adaptive per N, not a global retune: roster row step
  `min(44, 220 // N)` at scale `0.75 * step / 44`; bench column step
  `min(40, 160 // max(1, cells in the column))`. Fine at N = 7 in Dolphin.

## Hook sites

Letters as in the Slugout source. `Hook`: the stock instruction becomes
`b <stub>`, the stub replays it and comes back. `BlSite`: a `bl` to a game
function becomes `bl <wrapper>`. `Word`: a word rewritten in place.
`Pointer`: a data word (jump table, vtable) pointing at our code.

### Roster screen (Exhibition `Select::CExhiMemOrdTask`)

| Site | Stock | What |
|---|---|---|
| S1 `0x802C91E0` | `9421FFD0` | pick-list init: benches empty, select mode on, bench invalid, DHSEL = the pitcher (`DH_OFF` with the DH switch off) |
| S2 `bl 0x8007372C` at `0x80073E08` | | a grid pick past a full 9 goes to the team's first empty bench slot (9 + k), then a CPU team's |
| S3 `0x80073E30` | `40840074` | slots 9.. store id and star flag in our entry (the star from the screen object's per-head flags at `flags_off`) |
| `bl 0x8007372C` at `0x8007414C`; `0x80074174` | `40840118` | the same two for a pick from the Mii panel (the function's cursor kind 2; S2's wrapper as it is, `s3_mii`): our entry takes the picked Mii with `SET_MII` from the pick's temporary entry (pair at `0x24(r1)`), star off, then the stock clean-up at `0x800743D8` releases the temporary one. Stock sends a slot >= 9 to `0x8007428C` (the Mii is held), as the grid pick does at `0x80073EA4` |
| S4 `0x80071ABC` | `9421FFD0` | "available?": bench characters are taken |
| S5 `bl 0x800722EC` at `0x8006F5D0`, `0x8006FC24` | | the Random buttons re-roll the bench; the OK button's Random Fill (`0x8006FA58`, `0x8006FB44`) is left alone |
| S6 `0x80070344` | `38600001` | **retired 2026-11-30** (`hooks.RETIRED`): it filled the CPU teams' empty benches when both were ready, which left a human team's empty bench empty and the CPU's full. Benches now stay as drafted. Left stock; `section.unhook` still restores it on a game patched before. |
| S7 `0x80066124` | `81CD00D8` | N more Base + portrait widgets per team and the FO widget (`mkw`: heap `0x803A57C4`, `new` `0x80521224`, init `0x8008E81C`, add `0x8051E688`), vtable copies in the data block whose draw entry is ours (`draw_base` / `draw_kao`) |
| S8 `0x802C9458` | `BA810010` | commit epilogue: bench records built (`0x8046DD60`), re-entry flags cleared, `VALID` = 1, DHSEL resolved to a slot (`DHFOR`) |
| S9 `0x8046DDF0` | `9421FFE0` | every mode's roster commit: bench invalid |
| S10 `0x8064AB88` (pointer) | `0x801893E4` | Challenge mode's pick-list init: select mode off |
| S11 `0x8006F560` | `801902D8` | A on a bench slot with nothing held: the player comes off the bench (`take`; later slots move up; cancel sound `0x804B2714`, code `0x50`); the stock handler is skipped (`b 0x8006FD38`) |
| `0x8006F184`, `0x80080010` | `9421FFA0` | the roster / positions screen's update: `ON_ROSTER` set / cleared |

### Positions screen

Cursor indices past the stock `0x27`: bench cell k of team t is
`0x28 + N*t + k`; the 10th order slot of team t is `0x28 + 2N + t`
(`Layout.slot10`). `classify` maps an index to (team, kind) through a byte
table in the data block (`Layout.CLS`).

| Site | Stock | What |
|---|---|---|
| P2 `0x8008042C` | `7EA32214` | pointer: field cell >= 9 -> bench cursor index |
| P3 `0x80082428` | `2C050003` | index valid? bench and 10th-slot indices follow the stock rules (own team or a CPU's, not confirmed, a filled slot) |
| P4 `0x80080544` | `40800190` -> `bge 0x800806B8` | the A dispatch lets indices >= `0x28` reach P5 |
| P5 `0x800828B4` | `9421FFB0` | A: pick up / put down; bench <-> field, bench <-> order slot, bench <-> bench; the DH cell and the 10th slot (below) |
| P6 `bl` at `0x80080908` (up `0x80082EBC`), `0x80080968` (down `0x800833A8`), `0x800809CC` / `0x80080A30` (side `0x8008388C`) | | D-pad: C / 1B down into the DH cell, up to 1B, left to C; LF / SS / 3B left into the column (slots 1..3, clamped to the last filled), right back; order slot 9 right to the 10th slot |
| P7 `0x80081698` | `38800000` | hover / held highlights of the field groups |
| P8 `0x80064234` (`9421FFE0`), `0x800643F0` (`9421FFC0`) | | the stock panel draws: the DH's target's order slot shows the DH (the panel's pick-list pointer aimed at bench 0 for that draw) |
| P9 `bl 0x800663B4` at `0x800803CC` | | hit test for the 10th slot's widget |
| `bl 0x80082684` at `0x8007E81C`; `0x8007E844` (`808400C0`) | | the info card: a bench player's entry. In Dolphin (2026-12-01) no info card shows for bench players on this screen; accepted as is, not investigated |

### Match

| Site | Stock | What |
|---|---|---|
| M1 `0x80386904` (`881E000F`), `0x803868A0` (`7C0402AE`) | | voice groups: N more slots per team while `VALID`; slots 9.. read the bench record's id |
| M2 `0x801346D0` | `80010030` | batting pause menu `0x5E` gets "Substitute" (code 11) while `VALID`: the 10 words at `0x806D2D38` are copied from `MENU_ON` / `MENU_OFF` in the data block |
| M3 jump table `0x80643D44` entries 10 / 11 | `0x80134748` / `0x80134990` | Change the defense -> mode 1, Substitute -> mode 2; both continue into the stock defense state `0x1D` |
| M4 `0x803176D4` | `8863002B` | mode 2 opens the defense screen (`Gm2d_Bb::CGm2d_bb_KoutaiTask`) for the batting team (game +0x2A) |
| M5 `0x8032029C` | `83ADF860` | the screen's constructor: source map `SRC` (identity), the bench list `SCR` (bench k at position 9 + k), `NBEN` |
| M6 `0x80089F44` | `2C120009` | the cell loop runs 9 + the bench count (positions screen: the team's filled slots) |
| M7 `0x80088E50`, `0x8008915C`, `0x800892E0`, `0x800893F8` (cell draws), `0x80088D3C` (the base) | | cells 9.. read our list; the base draws the colours (grey; dark once subbed out), the "DH" / "FO" pictures, the 1B / 2B / 3B marks of runners and the batting-order digits |
| balloon `0x8031CE10` (`9421FFD0`), `0x8031CEC0` (`2C83000A` + N) | | the info balloon reads a bench cell's entry |
| M8 six `cmpwi` bounds + N (`0x8031E5B4`, `0x8031E600`, `0x8031E70C`, `0x8031E8C0`, `0x8031E8EC`, `0x8031E924`); `bl` at `0x8031E800` / `0x8031E818` (`0x8031FD38`) and `0x8031E830` / `0x8031E848` (`0x8031FEC8`) | | cursor bounds and the D-pad over the bench cells (indices 11..) |
| M9 `bl 0x8031F9BC` at `0x8031E718` | | A: bench swaps (rules below) |
| M10 `0x8031EAD8` | `381B0090` | the balloon's id for a hovered bench cell |
| M11 `bl 0x803207C0` at `0x80320B30` | | OK: the records follow the source map (snapshot of all 9 + N into `SCRATCH`, then copies), fresh players get full stamina (`0x8015C914`; `*(r13-0x1570)+team*0x120+slot*0x20+0x358`) and no pitches thrown (`*(r13-0x163C)+team*0x12+slot*2+0x60`), re-entry flags set, the fielding team asks for the stock re-placement (lineup +0x83) |
| M12 `0x80134E60` | `4801CB91` | state `0x1D` sub-state 6: the changed slots' models freed (`0x8014B8EC`, `0x8014B588`) and loaded again (fielder `0x8014B3D8` + animation `0x8014B83C` + P / C gear `0x8014B934` / `0x8014B9C4`; batter / runners `0x80154774`, `0x80154AE4`, `0x80154A64`, runner re-init `0x80175630`, backdrop `0x802C3C24` / `0x802C3DC0` / `0x802C3DC8`), waiting for the loads (`0x80381CA4`, `0x80381E84`) before the stock code goes on (`0x80134EEC` while busy) |

Position -> frame table `0x8063CAF0`: `04 03 00 01 02 05 06 07 08`, then 7
zero bytes, then a pointer. While the bench is on, bytes 9..9+N-1 hold the
frames 10..10+N-1 (element `0xB`'s appended cell frames); off restores the
zeros.

M9 rules: nothing held + a bench cell -> picked up; a bench player on a
field cell (or a fielder on a bench cell) swaps ids, stars and source map
entries; never the captain's slot (except, when batting, the slot the DH bats
for), never a bench player who already came out (`OUT` flag) or,
with a DH, the old DH after he left slot 0 during this screen; bench <->
bench swaps; a fielder who just came out cannot become the DH; batting (mode
2): no field-to-field changes and the DH's cell is locked.

The captain rule is by slot (`*(lineup + team*4)`), not by position: the
stock field <-> field swap (`0x8031F9BC`, which only trades the two position
bytes; cell index - 2 = position) moves the captain freely, but no bench
swap takes him out. With the stock auto-placement the captain usually
pitches, so in the game it looks like "the pitcher cannot be benched"
(2026-12-01). Kept on purpose: the stock game never substitutes, so code
keyed to the captain slot (star moves, team identity, the rematch lineup
rebuild H2 already repairs) may assume he is always on the field. Allowing
it would first need a survey of what reads `lineup + t*4` during a match.

### Miis

Until 2026-12-14 every bench swap refused a Mii (ids 0x4D..0x64, 24 type ids:
12 shirt colours x 2) and a Mii could neither be the DH nor the player he bats
for. The reason was that the swaps moved an id and a star flag only, and a Mii
is more than that. From the US `main.dol` (disassembly, 2026-12-14):

- A pick entry (`Select::CMemberSlot`) holds a Mii as a shared pointer at
  +4 (handle: +0 flag byte, +4 registry id) / +8 (count block: use count,
  weak count, vtable `0x8063B720`, handle). `CMemberSlot::Set(entry, id)`
  (`0x8006345C`, `hooks.SET_ENTRY`) writes the id and releases that pair;
  the Mii variant `0x8006367C` (`hooks.SET_MII`: entry, pair) takes a pair
  with one more use and looks the type id up in the registry. All the
  game's release code skips a null count block.
- The roster commit (`0x802C9280`) stores the registry id per team and slot
  in the game mode object, `*(r13-0x2C8) + team*0x24 + slot*4 + 0xA44`
  (`hooks.MII_IDS`; -1 = no Mii), and sets the handle's flag byte, which
  keeps the Mii in the registry when the reference is released (deleter
  `0x8007A9FC`). The roster record itself comes from the type id alone.
- The match reads that table, not the record: the model loaders (fielder
  `0x8014B3D8`, batter / runner `0x80154774`) load a Mii when the slot's
  entry is not -1, and the defense screen's constructor (`0x80320418`)
  builds each Mii cell a fresh handle from it.
- The stock field <-> field swap (`0x8031F9BC`) has no Mii rule: it trades
  position bytes. A Mii that "cannot move" between field positions is on the
  batting team's "Substitute" screen (mode 2), where nobody changes
  positions.

What the bench does now (unit-tested in the simulator, `test_bench_miis.py`):

- **Positions screen (P5):** a swap trades id, reference pair and star as
  they are (no count changes), so a Mii's reference travels to and from
  the bench entry (`FAKE`). Picking a bench Mii up gives the held icon his
  reference through `SET_MII`. A Mii may be the DH, the DH's target and the
  10th slot's player.
- **Roster screen:** a Mii picked from the Mii panel with the nine full goes
  to the first empty bench slot, like a grid pick (added 2026-12-14, after
  the Dolphin run showed that the panel's pick has its own target call,
  which was not hooked; unit-tested, not run in Dolphin). S4 takes a candidate Mii as "taken" when the same Mii
  (same registry id) sits on a bench; another Mii of that type goes to the
  stock check. S11 (`take`) and the Random buttons' re-roll release a bench
  Mii through `SET_ENTRY`; `take` moves the later slots' pairs up.
- **Commit (S8):** `BMII` (2N words in the data block) gets each bench
  Mii's registry id (-1 otherwise) and his handle's flag byte is set, as the
  game does for the nine.
- **Defense screen:** M5 builds `MIIH`, 9 + N handles `{flag 1, registry
  id}` by record source (the nine from the game's table, the bench from
  `BMII`), and points a bench Mii's cell entry (+4) at his, with a null
  count block. An M9 swap sets the field entry by `SET_ENTRY` (the game's
  own reference is released) and then points both entries at the handles
  of their new sources; a picked-up bench cell hands its handle to the held
  icon (+0x98). M11 writes the game's table and `BMII` from the source map.
- **DH:** `dh_sync` trades the target slot's table entry with `BMII[team][0]`
  whenever it trades the records.

### Designated hitter

| Site | Stock | What |
|---|---|---|
| H1 `0x80137598` | `80630044` | the sides flip: `dh_sync(1)` puts the batting team's DH record into its target's slot and the fielding team's fielder back. The replayed word is `lwz r3, 0x44(r3)` on the game object (a virtual call follows), so the stub saves r0 and r3..r12 around the call. Slugout's stub replays it as `lwz r3, 0x44(r31)` (the stock code copied the game object to r31 at `0x80137564`); the port replayed the stock word unchanged without saving r3, so a DH swap left `memcpy`'s return (a record address) there and the game crashed at the first change of sides (seen in Dolphin, fixed 2026-12-01) |
| H2 `0x801372D8` | `7C7A1B78` | match start / rematch: `dh_sync(1)`, and a captain slot (`lineup + t*4`) a rematch's lineup rebuild lost while the DH sat in it is restored |
| H3 `0x80152DE8` | `88030003` | the winner scene, every frame: `dh_sync(0)`: everyone fielding for the results |

**The DH switch off** (`Layout.dh` False, 2026-11-30): there is no DH at
all. No DH cell (bench 0 heads the left column: LF / SS / 3B lead to bench
0 / 1 / 2, `Layout.left_column`, `col0` 0), no 10th order slot (no node in
the roster rows, no widget, `widget_end` = 9 + N, no `classify` kind 4), no
"DH" / "FO" labels (`dh_cell` returns 0), and P5 never routes bench 0 to the
DH drops: he swaps like any bench player. `DHSEL` starts and stays `DH_OFF`,
so `DHFOR` is -1 and every match-side DH path (M9, M11, H1-H3) is idle. The
three picture elements are still added, so the element ids do not depend on
the switch. Before this, the switch only set `DHSEL`'s default and the
positions screen still showed the DH cell and the FO slot (seen in Dolphin,
2026-11-30).

`DHSEL` per team: `-2` the pitcher (default), `-1` off, else the id the DH
bats for; S8 resolves it to `DHFOR` (a slot, -1 none). The positions screen's
10th order slot ("FO", fielder only) sets it: slot <-> an order slot or field
player trades the two whole pick entries and DHSEL takes the player's id;
the DH himself onto it = `DH_OFF`; a bench player (k >= 1) onto it comes in
there. The DH cell <-> a field player swaps the two (the fielder becomes the
DH); when the DH bats for that very player, DHSEL follows the new DH's
target. The DH (bench 0) dropped on an order slot only sets whom he bats for.

## Data block (`layout.Layout`)

Offsets are computed in order, aligned as noted; sizes 0xAE0 (N = 1) to
0x15A0 (N = 7). Fields: `SEL_ON VALID MODE STEP NCHG BD TEAM NBEN` (8 bytes),
`CHG` (9), `SRC` (9 + N), `OUT` (2N re-entry flags), `NOUT` (N), `ON_ROSTER`,
`CARD` (u32), `FAKE` (2 x 9 pick entries; entry k position 9 + k, N.. position
-1; the roster panel's draw aims its pick-list pointer at `FAKE - 0x90` so
slot 9 + k reads entry k; the defense screen's draws search the 9 entries by
position byte), `SCR` (9 entries), `REC` (2N x 0x90 records), `SCRATCH`
((9 + N) x 0x90), `BUF` (0x100: the pick pool, up to 128 ids; `fill` clamps
the count), `VT` (two 0x10 vtable copies of `0x8063A348` / `0x8063A278`
with entry +8 = our draw), `MENU_ON` / `MENU_OFF` (0x28 each), `BW` (2N
widget pointers), `DHSEL` (2 x s16), `DHFOR` (2 x s8), `DHIN` (2), `DHDX`
(f32 -34), `BASETXT` (3 x "1B".."3B"), `BASEDX` (32), `SLOT10W` (2 pointers),
`SLOT10DX` (-40), `NUMDX`, `CLS` (the classify table), `BMII` (2N s32, -1
none), `MIIH` ((9 + N) x 8). `tests/test_bench.py`
checks that no two fields overlap for N 1..7.

## The DOL section

`Roster/dol_hammerspace`: magic `SLUGGIES BENCH\x01\x00`, a text slot at the
next 0x1000 boundary behind the data section (`0x807C1000` without a
roster); the custom CPU section goes behind it (`cpu_base`), so the custom CPU
level is rebuilt whenever the bench is applied while it is on, in either
order of deployment. Behind the hammerspace marker: a 0x20-byte header
(magic `SLGBENCH\0\1`, N, DH switch, the "Substitute" message index, the
star-flag offset, the three layout element ids, `owns_layout`, data and code
offsets), the data block, the code (16.5 to 16.7 KB). `section.detect`
reads the settings from the header; roster runs (`Bench/carry`, after the
game options and before the custom CPU carry) and the game options' section
rebuild (`GameOptions/game_options.remove`) rebuild the section from them.
`section.unhook` writes every stock word back, restores the frame table and
drops the section. The reset of a roster run drops it with the other
sections.

Star flags: S3 reads the pick's star at `screen object + flags_off + head`;
`flags_off` is the stock 0x260, or `grid.FLAGS` (0x6BC) once the roster's
12 x 5 grid remapped the head sites (`section.flags_offset` reads the first
HEAD_SITES load).

## `dt_na.dat`

**Dir 119 file 19** (`dat.layout_bytes`, through `Icons/layout2d.Layout`):
N roster slots per team as nodes 9.. of elements `0xB8` / `0xB9` (x0 535 +
the roster screen's shift of the grid in use, 44 px apart at scale 0.75; 6
and 7 slots pack into 220 px) and, with the DH, the 10th slot's node (219 px
right of slot 9); the stat cards `0xB5` / `0xB4` moved from x 567 to -103 at
scale 0.88; N cell frames appended to element `0xB` (frames 10..: with the DH,
his cell at (84, 84) and a column at x -121 from y -72; without it, all N in
that column; 40 px apart, closer for 6 and 7); three
new elements: the "DH" picture (two glyphs of dir 119 file 21's CI4 page 6),
the digits 1..9 (the stock digit rows `0x11A`..`0x122`) and the "FO"
picture (an F of file 21, an O of the stock file 19), each on an RGB5A3 page
of its own, all cut from the player's own game. The element ids come out of
the transform and go into the code, so the grid, wheels and names steps may
grow the file first. The transform must start from a file without the
bench's nodes: the stock copies (a game without a roster: the bench routes
the record to its own copies, `owns_layout`), or the roster's fresh copies
(the carry). A roster game with the bench already on therefore runs the
roster again for a change (`Bench/runner`).

**Dir 121 file 4** (`Roster/messages`): message `0x124` is the custom CPU
level's caption, `0x125` the bench's "Substitute" (`<F000>` prefix, fullwidth
ASCII). Both features rebuild the file from the stock copies with the union
of the messages they need (each asks whether the other is on); an unused
lower index holds an empty message so the indices never move.

## Other features

- **CPU teams**: `is_cpu` tests the sign of `*(r13-0xB00) + 0x16 + team`
  (S2's overflow onto a CPU bench, S11, P3). No CPU fills or uses its bench
  on its own: every bench is what the manager drafts (or a Random button
  rolls), and a CPU never substitutes.
- **CPU vs CPU / management** (`GameOptions/game_options.py`): no shared
  sites. Nearest neighbours: management's half-inning flip `0x80137584` is
  0x14 before H1 in the same function (different words, both replay their
  stock word); M3 / M12 sit in the state `0x1D` handler (`0x80134BE8`) like
  the custom CPU level's substitution site `0x80134D04` (sub-state 2, ours
  6). With management on, the human holds the fielding team, so "Change
  the defense" brings relief pitchers in; "Substitute" is on the batting
  (CPU) team's menu and never reached by the human. The DH swap at H1 runs
  for both teams whoever controls them.
- **The custom CPU level's "Substitutions"** reads the runtime roster
  records, so a bench player who came in counts like any of the nine; it
  never takes anyone from the bench.
- **Gecko codes**: deploying the section to a stock-layout DOL moves the
  game memory like CPU vs CPU does (`gecko_compat` asks first).

## Differences from the Slugout module

Behaviour-preserving unless noted:

- Own hammerspace section with a header (N, DH, message index, star-flag
  offset, element ids, `owns_layout`), so `detect` reads the settings and a
  roster run carries the exact configuration; Slugout used a slice of one
  merged section.
- A typed site table (`Hook` / `BlSite` / `Word` / `Pointer`) with stock-word
  refusal and `unhook`, instead of bare asserting patches.
- `classify` reads a byte table (`Layout.CLS`) instead of eight range
  compares inlined at every use; `s1`, `s8`, `m5`, `m11`, `dh_sync` and the
  draws loop instead of unrolling per slot.
- Nav tables, layout positions and every data offset generated from N (and
  the DH switch) instead of hand tuples for N = 5.
- The layout element ids are taken from the file at build time instead of
  asserting 204 / 205 / 206, so the grid, wheels and names steps may grow
  file 19 first.
- Dir 121 file 4 rebuilt from stock with reserved indices, shared with the
  custom CPU level (Slugout chained edits through a pending list).
- Changed behaviour: no automatic CPU bench fill (S6 retired); the DH switch
  off removes the DH cell and the FO slot; Miis substitute (Slugout: never a
  Mii on the bench).

**Not ported**: Slugout's pitcher stamina HUD (its bench owned that hook),
the team-profile and quickboot bench presets, and its `cpu-subs` (ours is
the custom CPU level's "Substitutions" behaviour, above). M11 could move only
the swapped records instead of snapshotting all 9 + N into `SCRATCH` (about
1.3 KB less data at N = 5); not done, the copies run once per OK press.

## Open

- **Miis on the bench** (built 2026-12-14). Dolphin, user, 2026-12-14: the
  in-match swaps (field and bench) work and behave as expected. Not run
  yet: drafting a Mii to the bench from the roster screen's Mii panel (the
  face on the bench row, taking him off again with A, the panel showing
  him as taken, the Random button's re-roll with a Mii on the bench).
  Known gaps: (1) a bench Mii's reference is never released when the roster
  task ends (S1 clears the entries; 0x18 bytes per bench Mii, and after a
  cancelled roster screen the registry keeps him until it is reset); which
  heap the handles come from (`0x805211E0`) is not read. (2) `DHSEL` is a
  character id: with two Miis of one type on a team the DH bats for the
  first in the order. (3) A Mii type id that reached a bench without a reference (random
  fill) plays as before, with no entry in `BMII`.
- Untested combination: the bench with a 128 MB player memory level (the
  section takes about 19-22 KB of MEM1 behind the data section: 16.5-16.7 KB code
  plus the data block; arena low must stay at or below `ARENA_LO_MAX`). A
  game options rebuild carries the bench section (unit-tested with the CPU
  vs CPU options).
- Not confirmed on its own: that `is_cpu`'s flag bytes go negative for a
  team whose controllers are `0xFF` (CPU vs CPU). It decides whether a human
  may draft onto, take from or edit a CPU team's bench; if it reads wrong,
  those three need our own CPU test.
- Captain substitutions (above) and a CPU auto-substitution from the bench:
  not planned.
