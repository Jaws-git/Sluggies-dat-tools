# Bench Players Guide

Bench players let each team draft extra characters who start off the field
and can be brought in during a match. Up to 7 per team (default 5), with an
optional designated hitter (DH) who bats for the pitcher. The feature is a
port of the Slugout patcher's bench (reused with permission) into this tool's
pipeline; the technical reference is `_docs/_docs_bench/Bench.md`.

**Status (2026-12-01):** tested in Dolphin and stable: small and 7-slot
benches, empty and full benches, with and without the DH, human-managed
games and CPU vs CPU. Not tried yet together with a 128 MB player memory
level.

## Turning it on

GUI: Gameplay tab -> **Bench Players**. Choose the slot count (1..7) and
whether the first bench player is the designated hitter (off by default;
off, there is no DH cell and no "FO" square, and every bench player is a
plain substitute),
then **Enable bench players**. While the bench is on (or staged on), every
change of the slider or the switch is staged at once, like a game option;
setting them back to what the game files have drops the pending change.
**Patch Game** writes it.

Command line:

```
python start.py --bench 5 --dh        # on, 5 slots per team, with the designated hitter
python start.py --bench 3 --no-dh     # on, 3 plain substitutes per team
python start.py --bench-off
python start.py --bench 5 --dh --dry-run
```

What it writes: `main.dol` (a section of its own behind the roster's data
section, plus about 70 patched instructions) and `dt_na.dat` (the select
screen layout file dir 119 file 19 with the bench's slots, cells and three
pictures; the popup caption table dir 121 file 4 with the "Substitute" entry).
Like CPU vs CPU it moves the game memory, so Gecko codes made for the stock
game stop working (the tool asks before the first such change).

**Roster-built games.** Turning the bench on edits the roster's own copy of
the layout file. Changing the slot count / the DH switch, or turning the
bench off, needs that file without the bench's additions, so the tool writes
the new settings into `main.dol` and then runs the roster again from the
game's own state (a few seconds longer; the log says so). Roster runs, slot
edits and roster pack loads carry the bench over on their own, like the
custom CPU level.

Games without a roster start from the stock layout copies every time, so on,
off and changes are direct.

## Drafting

On the Exhibition roster screen each team's row gets N extra slots to the
right of the nine. A pick once the nine are full lands in the first free
bench slot (your own team's, then a CPU team's). Rules:

- never the captain;
- the two **Random** buttons re-roll the bench too; the OK button's Random
  Fill leaves it alone (so a team may play without a bench);
- **A on a bench slot** with nothing held takes that player off the bench
  (the later ones move up);
- the benches stay as drafted when both sides are ready: nothing is filled
  in automatically, a CPU team's included (draft its bench yourself, or use
  its Random button);
- Challenge mode is untouched.

The positions / batting-order screen shows the bench as a column left of the
field: with the DH, slots 1.. there and the DH cell at the field's bottom
right (slot 0); without it, every slot in the column. The pointer and the
D-pad reach them (down from C / 1B into the DH cell, left from LF / SS / 3B
into the column, right back). Swaps with A: bench <->
field slot, bench <-> order slot, bench <-> bench. The info card does not
show for bench players on this screen.

**The captain cannot be substituted**, on this screen or in a match. He
can still move between field positions. With the game's own placement the
captain usually pitches, so "the pitcher cannot go to the bench" means he is
the captain: move him to another position, and the new pitcher can be
replaced.

## The designated hitter

With the DH on, bench slot 0 is the DH. He bats in the pitcher's spot by
default and never fields; the pitcher does not bat. A 10th batting-order
slot per team, right of the order panel with an "FO" (fielder only) mark,
shows who sits: drop another player of the order onto it and the DH bats
for that player instead; drop the DH himself onto it and the team plays
without a DH ("no DH"). Dropping the DH on an order slot does the same as the
10th slot (it sets whom he bats for; nothing moves). The DH's target's cell
on the field is greyed and the DH shows in his batting-order place.

During the match the records swap at every half-inning: the DH is in the
lineup while his team bats, the fielder while it fields. The results screen
shows everyone in their fielding spots.

## In the match

Pause menu:

- **Substitute** (batting team): the defense screen opens for the batting
  team with the bench on it. Drop a bench player on the batter's cell for a
  pinch hitter, on a runner's cell (marked 1B / 2B / 3B) for a pinch runner.
  The DH's own cell is locked while he bats for someone; a pinch hitter for
  the DH goes onto the cell of the player he bats for.
- **Change the defense** (fielding team): the stock screen with the bench
  cells added. Drop a bench player on any fielder, the pitcher included
  (relief pitcher: full stamina, no pitches thrown). Bench 0 (the DH) may take
  the field; the fielder he replaces becomes the DH. The batting-order spot
  (1..9) shows on every cell for double switches.

A player who came out cannot come back in (his bench cell turns dark). Never
the captain (except a pinch hitter for the DH while the DH bats for the
captain). Miis substitute like everyone else. After OK the changed players'
models reload before
play goes on.

## CPU vs CPU and management

- Both teams CPU: the benches are what you draft for them on the roster
  screen (or what their Random buttons roll); you may still edit them on the
  positions screen. **A CPU never substitutes
  on its own** (the custom CPU level's "Substitutions" behaviour only shuffles
  the nine on the field).
- With **CPU vs CPU management** you manage the fielding team each
  half-inning, so **Change the defense** is where relief pitchers and
  defensive substitutes come in; the batting team's **Substitute** belongs to
  the computer and is never offered to you.

## Known limits

- 7 slots at most: the position -> frame table of the game has exactly 7
  spare bytes.
- 6 and 7 slots pack the roster row (31..36 px apart instead of 44) and the
  bench column tighter (checked in Dolphin at 7, 2026-12-01).
- The captain is never substituted (see the positions screen above).
- The pitcher stamina HUD of the Slugout patcher and its "start in a game"
  bench preset are not part of this port.
