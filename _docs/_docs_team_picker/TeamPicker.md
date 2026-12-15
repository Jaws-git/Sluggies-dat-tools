# Team picker and added captains: technical reference

The team picker sends a whole exhibition match (teams, batting orders,
positions, stars, bench, Miis, stadium, rules, controllers, CPU level) to the
game running in Dolphin. The menus then pass by themselves and stop on the
batting order screen or on the last screen before the match (the "Begin
Screen"). Code: `SluggiesTools/AutoPicker/`, the GUI tab
`SluggiesTools/gui_team_picker.py`, the added captains
`SluggiesTools/Captains/`. User guide: `_docs/TeamPickerGuide.md`.

Addresses are US `main.dol`; r13 = `0x807961C0`. Dolphin only: the tool
writes the running game's memory from the PC.

## 1. Design

- **Resident hooks, empty by default.** The game option `team_picker` puts
  eight hooks and one parameter block into the DOL hammerspace text section.
  In the game files the block is its magic and zeros, so a game started
  without the tool never picks by itself. One deployed game serves any
  number of matches.
- **The tool arms the block.** A send writes the match into the block in
  Dolphin's RAM and sets two flags. Each hook acts only while both flags are
  set and its screen idles, and never reads the pad or a fixed heap address.
- **No key presses, no pointer.** Every screen is passed through the game's
  own "decided" state writes; team slots are written as data; Miis are loaded
  through the game's own Mii functions.
- **Facts from the file, not from RAM.** What the start check needs to know
  about the game (characters, captains, bench, options) is read from
  `3_Output_Dat/main.dol`. `Link.same_build` ties that file to the running
  game: the hammerspace code in RAM must equal the file's.

## 2. Game facts

### 2.1 Match settings

`setup = *(r13-0xB00)` (pointer at `0x807956C0`, in the DOL's data). The
object's heap address moves with the arena start, so it is always reached
through the pointer.

| Offset | Meaning |
|---|---|
| +0x05 | stadium 0..8: Mario Stadium, Bowser Castle, Wario City, Yoshi Park, Peach Ice Garden, DK Jungle, Luigi's Mansion, Daisy Cruiser, Bowser Jr. Playroom |
| +0x06 / +0x07 | night flag (both bytes) |
| +0x08 | team batting first |
| +0x09 / +0x0A / +0x0B / +0x0C | mercy, innings (1/3/5/7/9), star skills, items |
| +0x10 (u32) | CPU level: Rookie 3, Veteran 2, Pro 1, All-Star 0; 4 = the custom CPU level |
| +0x14 / +0x15 | captain index per team (into the captain table, section 8) |
| +0x16 / +0x17 | controller leading each team (`0xFF` = CPU) |
| +0x18..+0x1B | team of controller 1..4 (`0xFF` = not playing) |

Entering Exhibition resets +0xA to 7 innings, +0x10 to 2 and +0x16 / +0x18
to `FF` (traced in Dolphin, 2026-12-14).

**Rules.** The Begin Screen edits four globals, `r13-0x1E98..-0x1E95`
(`0x80794328..2B`: innings, mercy, stars, items). `CGameSettingTask::Reset`
(`0x80088118`), called before the screen is created, copies setup
+0xA / +0x9 / +0xB / +0xC into them, and the screen's commit copies them
back. So rules are sent by writing setup +8..+0xC before the screen opens; a
write to the globals before that is lost. The screen shows the written rules
(Dolphin, 2026-12-14).

### 2.2 Front-end tasks

Task manager `NpLib::Task::CTaskManager` = `*(r13-0x72C)`: +4 the sentinel of
a list of entries {prev, next, node}, +0xC an array of +0x10 more such lists
(0xC bytes each; the front end's tasks live there). Node (0x20 bytes): +4
next node of the same priority, +8 parent, +0xC first child, +0x10 next
sibling, +0x14 task, +0x1C result (what a parent's wait state polls). Task:
vtable at +4 (some classes +0) = {RTTI, 0, Update, dtor}; RTTI +0 is the
class name. Many front-end tasks are allocated in MEM2.

Each task's update is a switch over a state byte; a state that opens a child
task waits for the child's result.

| Screen | Task | Hook site (stock word) | State | Idle / decided |
|---|---|---|---|---|
| Main menu, mode list | `Select::CMainSelModeTask` | `0x803A0BF0` (`9421FFE0`) | +0x1C | 4 idle; decided: +0x20 = choice + 1 (Exhibition = 1), state 7 |
| Main menu, stadium | `Select::CMainSelStadiumTask` | `0x803A41FC` (`9421FFD0`) | +0x21 | 1 idle; decided: setup +5 / +6 / +7, +0x24 = 1, state 2 |
| Explanation screen | `Select::CMainSelSetumeiTask` | `0x803A30A4` (`9421FFD0`) | +0x19 | 2 idle; decided: +0x1C = 1, state 3 |
| Exhibition | `Select::CExhiMainTask` | `0x802CEC18` (`9421FFA0`) | +0x18 | 5 = one frame before captain select is created; 7 = roster screen |
| Roster screen | `CMemberSelectTask` | `0x8006F1A8` (`88030231`) | +0x231 | 2 picking; finish: +0x234 = 1, state `0xE` |
| Batting order / positions | `Select::COrderSelectTask` | `0x80080034` (`880300B8`) | +0xB8 | 5 ends when the "order confirmed" bytes `r13-0x1EA4 / -0x1EA3` are 1 |
| Begin Screen | `TSelect::CGameSettingTask` | `0x80086710` (`88030025`) | +0x25 | 2 idle; commits when the "confirmed" bytes `r13-0x1E9C / -0x1E9B` are 1 |
| Begin Screen commit | | `0x80086F00` (`806DF500`) | | runs once both sides confirmed |

- The mode list and the stadium select are the same visible scene. The main
  menu is `Select::CSelectTask` -> `CMainSelRootTask` -> one of the three
  menu tasks. A pick may start from any of the three while it idles.
- `CExhiMainTask` state 5 -> 7 skips captain select; the captain select
  screen's own commit writes setup +0x10 and +0x14..+0x1B, which the hook
  writes instead.
- `CExhiMemOrdTask` owns the roster, order, settings, option and controls
  screens as child tasks.

### 2.3 Team slots

A team is 9 entries of 0x10 bytes, entry 0 the captain: +0 (s16) character
id, +4 / +8 a Mii reference pair (zero for other characters), +0xC fielding
position 0..8 (P C 1B 2B 3B SS LF CF RF; `0xFF` unset), +0xD star flag.

- Roster screen: +0x2B4 / +0x2B8 point to team 0 / 1's entries. Order
  screen: +0xC0 / +0xC4. The batting order is the order of the nine entries.
- The slot setter is plain data (`sth id`, zero +4 / +8, release the old Mii
  reference) with no bound on the id, so a slot without a Mii can be written
  as bytes, new character IDs included (Dolphin, 2026-12-14).
- When the order screen opens, the game has rebuilt its default lineup:
  entries re-sorted, positions assigned, and not the same way each time. The
  order is therefore applied by character, after that rebuild.
- A star flag written on the order screen shows and plays as a star, whatever
  the save file has unlocked.

### 2.4 CPU vs CPU

A Begin Screen opened with every controller byte (setup +0x16..+0x1B) at
`FF` shows no pointer and takes no input (Dolphin, 2026-12-14). A CPU vs CPU
pick therefore keeps controller 1 on a team until "Begin" is confirmed; the
commit hook then sets +0x18..+0x1B to `FF`.

### 2.5 Miis

- A character id `0x4D..0x64` is a Mii **type** (12 shirt colours x gender),
  not a person. The person is the Mii reference pair in the slot.
- **A Mii reference is a shared pointer** {handle, control}. Handle (8
  bytes): +0 flag, +4 registry id (`-1` none). Control (0x10 bytes): +0 use
  count, +4 weak count, +8 vtable `0x8063B720`, +0xC handle. When the last
  use goes, the Mii is given back to the registry.
- **The registry is a cache of loaded Miis**, not the list of all Miis: a Mii
  is in it only after something loaded it.
- `fn_8006367C(slot, pair)` puts a Mii into a slot: it looks the type id up
  for the handle's registry id, stores it in slot +0, copies the pair and
  adds one use.
- **The Mii list** of the console's database: `fn_803A6608(out pair,
  manager, 0, 1)`. Virtual functions: +8 ready, +0xC failed, +0x14 count,
  +0x20 list index -> database slot. `fn_803A5FB4(&list, index)` takes the
  Mii into the registry, starts loading its model and returns the registry
  id. This is what the roster screen's own Mii panel does when a page is
  shown.
- `RFL_DB.dat` (Dolphin user folder, `Wii/shared2/menu/FaceLib/`): 100
  slots; `AutoPicker/miis.py` reads slot, name, the 8-byte Mii id, gender and
  colour.
- Tested in Dolphin (2026-12-14): Miis loaded this way show in their batting
  rows and positions with the right faces, also two of one type on a team and
  Miis on both teams; a wait of 30 frames between loading and the roster's
  finish was enough. Not tested: a database with empty slots between Miis.

## 3. Parameter block (`AutoPicker/block.py`)

In front of the hook code. Big-endian; "hooks" = written by the game side.

| Offset | Name | Meaning |
|---|---|---|
| +0x00 | `MAGIC` | `SLGPICK` + version byte (4) |
| +0x08 | `ARMED` | 1: pick. The hooks act only while `ARMED` and `COMPLETE` are both 1 |
| +0x09 | `COMPLETE` | 1: the body is whole |
| +0x0A | `STATUS` | hooks: the last stage passed |
| +0x0B | `CPU_PENDING` | hooks: controllers go to the CPU when "Begin" is confirmed |
| +0x0C | `CPU` | 1: CPU vs CPU |
| +0x0D | `STOP_ROSTER` | 1: fill the roster screen and stop there (a Mii to pick by hand) |
| +0x0E | `MII_PHASE` | hooks: 1 = the Miis are in, the roster waits `MII_WAIT` frames |
| +0x0F | `MII_N` | Mii slots named in the body |
| +0x10 | `MII_WAIT` | u16, frames (default 30) |
| +0x12 | `COUNTER` | u16, hooks |
| +0x14 / +0x15 | `STADIUM`, `NIGHT` | |
| +0x16 | `STOP_ORDER` | 1: stop on the batting order screen, unconfirmed |
| +0x17 | `BEEP` | 1: play the menu's "refused" sound once; the mode hook clears it |
| +0x18 | `RULES` | 5 bytes -> setup +8..+0xC |
| +0x20 | `LEVEL` | u32 -> setup +0x10 |
| +0x24 | `PLAYERS` | 8 bytes -> setup +0x14..+0x1B |
| +0x2C | `BENCH_N` | bench entries per team (0: none) |
| +0x30 | `BENCH_PTR` | 2 x u32: each team's bench pick entries in RAM |
| +0x38 / +0x3C | `DHSEL_PTR`, `DHSEL` | the bench's designated hitter pair |
| +0x40, +0xB0 | team 0, team 1 | 0x70 bytes each |

Per team: +0x00 `ROSTER` 8 x s16 (roster slots 1..8; -1 = a Mii slot);
+0x10 `LINEUP` 9 x {s16 character, u8 position, u8 star} in batting order (a
Mii the hooks load is `0x4000` + its roster slot, since two Miis can share a
type id); +0x34 `BENCH` 7 x {s16 character, u8 star, u8 0}; +0x50 `MII` 15 x
u8, the database slot for roster slots 1..8 and the 7 bench entries (`0xFF`
none); +0x60 `MII_ID` 8 x s16, hooks: the registry id each loaded roster Mii
got.

**Write order:** flags to zero, the body, `COMPLETE`, `ARMED`, each as one
write, so a block written halfway never starts a pick. `CPU_PENDING` is not
written by the tool: a new pick armed on the Begin Screen of a CPU vs CPU
pick must not change that match's controllers.

**Status values:** 0 idle, 1 Exhibition chosen, 2 stadium set, 3 explanation
passed, 4 captains and controllers set, 5 rosters filled, 6 order set, 7
stopped on the Begin Screen, 8 stopped on the roster screen, 9 a Mii could
not be loaded, 10 stopped on the batting order screen, 11 "Begin" confirmed.
7..10 end a pick; 11 only follows one of them.

## 4. Hooks (`AutoPicker/code.py`)

One blob: the block, then the stubs. `game_options.Option.code` places it;
`block_address` finds the block in a DOL or in RAM from the first site's
branch. The stubs run in `tests/ppc_sim.py` (`tests/test_auto_picker.py`).

| Stub | What it does while armed |
|---|---|
| `mode` | mode list idle: Exhibition decided. Unarmed: clears `CPU_PENDING`; with `BEEP` set, clears it and calls `fn_804A7BE8(*(r13-0x178), 0x51, 0, 1)`, the sound the menus play for a refused entry |
| `stadium` | stadium select idle: stadium and night into setup, decided |
| `explain` | explanation screen idle: decided |
| `captains` | `CExhiMainTask` state 5: rules, level, captains, controllers into setup, state 7; `CPU_PENDING` = the block's CPU flag |
| `roster` | roster state 2: slots 1..8 of both teams, bench entries and the designated hitter pair; Miis first (below); then the finish, or with `STOP_ROSTER` disarmed with the screen left open |
| `order` | order state 5: per team the entries put into the block's batting order by character id (whole entries swapped; a Mii row by its registry id), position and star per row. Then both "order confirmed" bytes = 1, or with `STOP_ORDER` nothing confirmed and disarmed |
| `settings` | Begin Screen idle: disarmed, status 7. Nothing is confirmed |
| `commit` | "Begin" confirmed: a status of 7 or later becomes 11; with `CPU_PENDING`, setup +0x18..+0x1B = `FF` |

**Miis in the roster stub** (own stack frame, r22-r31 kept): make the Mii
list, check it is ready as the panel does, and per `MII` entry find the list
index whose database slot is the wanted one, load it (`fn_803A5FB4`), build
handle {0, id} and control {0, 1, vtable, handle}, and put the pair into the
team slot (`fn_8006367C`) or the bench entry. The list is released, then
`MII_WAIT` frames pass before the finish, for the models. A Mii that is not
in the list or does not load: disarmed, status 9, the screen stays.

**Stop on screen.** With `STOP_ORDER` the pick ends on the batting order
screen: lineups set, nothing confirmed, hooks disarmed, so the user's own
changes there are kept. The rules are already in setup and reach the Begin
Screen when it opens. Tested in Dolphin (2026-12-15) with CPU vs CPU and
player modes, for both stop screens.

**Registers.** The three menu stubs and `captains` sit on their function's
first instruction (`stwu`), `roster` / `order` / `settings` on the state load
after the prologue, so r0, r4-r12, ctr and cr0 are free and r3 is the task.
`commit` sits mid-function and uses r0, r3, r4 and cr0 only.

## 5. Tool side

| Module | Role |
|---|---|
| `teams.py` | the model: `Team`, `Player`, `Match`, the team file, the picker settings |
| `check.py` | the start check as pure logic: `Game` facts, `refusals`, `notes`, `matchup` for the block |
| `link.py` | `game_facts` from `main.dol`; `Link` to the running game: block, `same_build`, main menu tasks, send / status / disarm / beep |
| `picker.py` | check -> send -> wait; a pick that does not finish is disarmed |
| `session.py` | the one thread that touches the running game for the GUI |
| `hotkey.py` | hotkey text form, key-state polling |
| `dolphin_config.py` | Dolphin's user folder, enabled Gecko codes, hotkey clashes, memory override |
| `dolphin_ram.py` | Dolphin process memory |
| `miis.py` | `RFL_DB.dat` reader |
| `migrate.py` | teams of an MSS-AutoTeam `teams.json` as teams of ours |
| `view.py` | the tab's model (no Dear PyGui) |
| `cli.py` | `start.py --team-picker example|check|send|listen|import` |

### 5.1 Files

- **Team file** `.sluggiesteams` (JSON): `{"format": "sluggies-teams",
  "version": 1, "teams": [...]}`. A team: `name`, `captain` (character id,
  also a lineup row), `lineup` (nine rows in batting order: `id`,
  `position`, `star`, and for a Mii `mii` name and `mii_id`, the 8-byte id in
  the console's database as hex), optional `bench` rows and `dh` (a lineup
  character's id, `"pitcher"` or `"off"`). Team names are unique.
- **Picker settings** `_gui/team_picker/settings.json`: team file, away,
  home, mode (`cpu`, `p1away`, `p1home`, `pvp`), stadium, night, first bat,
  innings, mercy, stars, items, level, `stop` (`begin` or `order`), hotkey,
  `listen`, and the matchday: `queue` (fixtures: away, home, stadium, night),
  `queue_on`, `queue_at`.

### 5.2 Start check

In order: the output game has the option and its code is current
(`game_options.is_outdated`: on, but written by another version of the tool);
Dolphin runs the game; the block is there; the running game is the output
game's build; no pick is armed; a main menu screen is open. Then the match:
whole teams, a stadium / time of day the game has, characters and captains
the game has, bench and designated hitter the game has, duplicates only with
their game option, each Mii once, the custom CPU level only when it is in the
game. A refused match writes nothing.

A Mii row is resolved by `mii_id`, else by a name that is unique in the
database. One that is not found is left to the user: `STOP_ROSTER`, with a
note naming the rows.

### 5.3 Dolphin memory (`dolphin_ram.py`)

MEM1 is found by content (the disc magic word at `0x80000018`), not by size,
so Dolphin's memory size override works. Dolphin maps MEM1 several times;
MEM2 lies 0x10000000 bytes behind only some of these views. A MEM2 view is
accepted only when it is a mapping of its own that starts exactly there and
is at least 64 MiB; otherwise the scan goes on to the next MEM1 view. (A
stray mapped region at that distance, taken for MEM2, made every MEM2 read
wrong and the main menu tasks invisible; seen and fixed 2026-12-15.)

### 5.4 Session, hotkey, sound

- The session thread looks where the game is every 2 s: no game, no picker,
  main menu, or elsewhere. The hotkey is polled (`GetAsyncKeyState`, every
  10 ms) **only** while a main menu screen is open and Dolphin's window is in
  front, so nothing is read from the keyboard during a match.
- Dolphin's user folder: the Dolphin of the Maintenance tab's Paths. The tab
  warns about enabled Gecko codes, a hotkey that is also a Dolphin hotkey or
  a controller mapping, and the memory override.
- **Refused sound:** after a refused send or hotkey press, `Picker.beep`
  sets `BEEP` when the running game is the current build, idle on the main
  menu with no pick armed. "Check" stays silent. Tested in Dolphin
  (2026-12-15).
- **Match over:** when the game is back on the main menu after a pick, the
  session reports `match_over` with whether the status was 11 ("Begin"
  confirmed) or not (backed out).

### 5.5 Matchday

A list of fixtures in the picker settings. While it is on,
`Settings.match` describes the next fixture with the Match page's rules,
controllers, CPU level and stop screen. `match_over` with a played match
moves `queue_at` on; the next match is sent by the user, not by itself. A
match ended by closing the game does not count. Tested in Dolphin
(2026-12-15).

### 5.6 Import of MSS-AutoTeam teams (`migrate.py`)

One way. Its `teams.json`: `{"teams": [[[id, batting slot, position] x 9],
...], "team_names": [...]}`, entries in roster order, positions in the same
order as ours. An id below the length of its character list (77 names, or the
`characters.json` beside the file) is a character id; from there on it is the
n-th Mii of the console's database whose Mii id starts with `0x8`. The lineup
becomes the entries by batting slot; the captain is the first entry's
character, or the first entry that is no Mii. Stars, bench and designated
hitter start empty. `start.py --team-picker import --picker-import FILE`, or
the Teams page's button.

## 6. Game option and carry

`team_picker` is a hooked game option (`--game-options --on team_picker`):
detected from the DOL, carried through roster runs and the options' section
rebuild. It needs the DOL hammerspace, so Gecko codes made for the stock game
stop working with it. A game whose block is another version's is reported as
outdated; applying the option again replaces the code.

`game_options.AUTOPICKER_PATCHES` are three words of a lineup reset patch
that key-press autopickers need (nop `0x800802B4` and `0x800802B8`, branch
`0x8006AED8` -> `0x8006BA58`). No option writes them; `retire_autopicker`
restores the stock words when all three are found, at the start of every
`apply` and `remove`.

## 7. GUI

Tab "Team Picker": the option's button (Enable / Disable / Update) with its
status and the Dolphin warnings; pages **Match** (teams, stadium,
controllers, CPU level, stop on screen, rules, hotkey, Send to game / Check),
**Matchday**, **Teams** (team file, team list, editor) and **Captains**.
Game access goes only through the session; its events reach the GUI thread as
queue items. Every edit is saved at once.

## 8. Added captains (`SluggiesTools/Captains/`)

`start.py --captains CHARACTER:CAPTAIN ...` (no items: list them),
`--captains-off`; the Captains page writes the same command.

### 8.1 Findings (disassembly of the clean and the patched `main.dol`, 2026-12-15)

- The captain table is `0x806318A8`, 12 x u32 character id. Its neighbour
  `0x806318D8` (star boosts) is live data, so the table cannot grow in
  place.
- 29 `lis` / low pairs build the table's address; none shares its `lis`
  with another address.
- After captain select, the captain **index** is used as a row number by:
  team logo row `0x0C + index` (`0x80395C74`), emblem (`0x80395D4C`), star
  gains `0x8062BD50` (`0x801808A0`), chance jingle `0x8062E6A0`
  (`0x803869B0`, `0x80389A30`), portraits `0x80631D30` (`0x80085BE0`),
  batting preference `0x80623428` (`0x80069E20`), records `0x8062834C`
  (`0x801394BC`). The fielding preference `0x80623440` is reached only
  through a 12-entry search.
- "Is this character a captain" searches are unrolled loops over the first
  12 entries. `0x80189640` compares the index with fixed stock values. The
  captain select screen's code is `0x802C8AB8..0x802CF418`.

### 8.2 Design

- The table moves to a longer copy in the hammerspace text section (the 12
  stock entries, then the added ones); the 29 pairs are relocated
  (`Dol/relocate.relocate_table`). Stock indices 0..11 never change. Up to 64
  captains.
- **Borrow table**, 256 bytes, identity for 0..11: an added index maps to the
  stock captain whose rows it uses. Eight hooks at the sites above translate
  the index where a reader takes it. Nothing is copied, so edits to a stock
  captain's star gains apply to its borrowers.
- Not touched: the 12-entry searches, `0x80189640`, the captain select
  screen. An added captain is therefore reachable only through the team
  picker, and shows the borrowed captain's logo, emblem, portrait and
  jingle. Its star moves come from its own stats row.
- Blob: magic `SLGCAPT` + version, u16 count, u32 table offset, borrow table
  at +0x10, stubs at +0x110, then the table. It is the only state: `detect`
  finds it from the logo site's branch.
- Carry: `Roster/runner.py` reads the list before the reset and applies it
  after; `game_options.remove` does the same around its section rebuild. A
  captain whose character the rebuilt game lacks is left out.
- The team picker reads the captains from the moved table, so a team led by
  any table captain is sent with its real index; another captain is refused.

Tested in Dolphin (2026-12-15): two added captains sent by the picker show
in the roster with the borrowed captain's logo and jingle.

## 9. Open

- What the game's 12-entry "is a captain" searches decide for an added
  captain during a match.
- An added captain index in challenge mode or saved data (the picker only
  runs Exhibition).
- A Mii database with empty slots between Miis.
- Roster runs with added captains (the carry is unit-tested, not run on a
  real roster).
