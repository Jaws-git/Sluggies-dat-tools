# Team Picker Guide

The **Team Picker** tab sends a whole exhibition match to the game running in
Dolphin: both teams with batting order, fielding positions, star players,
bench and Miis, plus stadium, rules, controllers and CPU level. The menus
then pass by themselves, without key presses, and stop on the screen you
chose. You press "Begin" and play.

It works in Dolphin only, and Sluggies Tools must stay open while you use it.

Technical reference: `_docs/_docs_team_picker/TeamPicker.md`.

## Quick start

1. Run the normal export first, so `3_Output_Dat` holds the game.
2. Set Dolphin's folder on the **Maintenance** tab (Paths). The picker reads
   Dolphin's Mii database and settings from it.
3. Open the **Team Picker** tab and press **Enable team picker**. This
   writes the picker's code into `main.dol` right away.
4. Deploy the files to the game directory and restart the game in Dolphin.
   Turn Gecko codes off in Dolphin: codes made for the stock game do not
   work with the picker's code area.
5. On the **Teams** page, make at least two teams (below).
6. On the **Match** page, choose away and home team, stadium and rules.
7. With the game idling on the main menu, press **Send to game**, or press
   the hotkey inside Dolphin.

The line under the buttons shows how far the pick got. A match that cannot
be sent is refused with the reasons in red, and nothing is written to the
game. **Check** runs the same check without sending.

A game that never gets a match from the tool behaves like before: nothing
is picked by itself.

If the button reads **Update team picker**, the game still carries the
picker code of another version of the tools. Press it, deploy and restart
the game.

## Match page

- **Away team / Home team**: teams of the open team file.
- **Stadium** and **Night game**: only the times of day the stadium has.
- **Controllers**: CPU vs CPU, Player 1 (away) vs CPU, CPU vs Player 1
  (home), or Player 1 (away) vs Player 2 (home). Player 1 is controller 1,
  player 2 controller 2. For the pause and management menu in CPU vs CPU,
  turn on the game option "CPU vs CPU management".
- **CPU level**: Rookie to All-Star, or the custom CPU level when it is in
  the game. It is meant as one level for the whole matchday.
- **Stop on screen**: where the pick hands over to you.
  - *Begin Screen*: the last screen before the match, with the rules and
    the "Begin" button.
  - *Batting order and fielding positions*: the lineups are set, nothing is
    confirmed, and you can still change them. The rules you chose are shown
    on the Begin Screen afterwards.
- **Innings**, **Mercy rule**, **Star skills**, **Items**, **Home team bats
  first**.
- **Hotkey** and **Listen for the hotkey**: click the field and press a
  combination (a key alone or with Ctrl, Shift, Alt; default Ctrl+Shift+T).
  While "Listen" is ticked, pressing it in Dolphin sends the match. The
  hotkey works only while the game is on the main menu and Dolphin's window
  is in front; during a match the keyboard is not read. The tab warns when
  the combination already does something in Dolphin or is mapped to a
  controller.

When a start is refused while the game idles on the main menu, the game
plays its own error sound, so you notice without looking at the tool.

## Teams page

Teams live in a team file (`.sluggiesteams`). Every change is saved at once.

- **Open team file...**, **New team file...**, **Save a copy as...**.
- **New**, **Duplicate**, **Delete** under the team list.
- Per team: name, captain, and nine players in batting order, each with a
  fielding position and a star tick. **Up / Down** change the batting
  order. A team is whole when it has nine players and every position once.
- **Star players** are a free choice; they do not depend on what the save
  file has unlocked.
- **Miis**: choose "Mii" as the character, then the Mii from Dolphin's Mii
  database. The picker loads that Mii with its own face. A Mii that is not
  found in the database is left for you: the pick then stops on the roster
  screen, you pick the Mii and set the order by hand.
- **Bench** and **designated hitter**: only with the bench players in the
  game (Bench tab), up to the game's bench size.
- **Duplicates**: the same character twice needs the game option "Duplicate
  characters" (or "Duplicate captains" for a team of its own captain).
- The **captain** must be one of the game's captains: the twelve of the
  game, or one you added on the Captains page.

### Teams from MSS-AutoTeam

**Import MSS-AutoTeam teams...** adds the teams of that tool's `teams.json`
to the open team file (the file itself is only read). Batting order and
positions are kept; stars, bench and designated hitter start empty. Miis are
looked up in Dolphin's Mii database. If the tool used a `characters.json`,
keep it beside the `teams.json` so the Mii numbers are read correctly.
Command line: `py start.py --team-picker import --picker-import teams.json`.

## Matchday page

A matchday is a list of matches played one after the other.

1. Set a match up on the Match page (teams, stadium, day or night) and press
   **Add the match of the Match page**. Repeat for every match.
2. Tick **Play the matchday**. "Send to game" and the hotkey now send the
   match marked "next"; the Match page says which one. Rules, controllers,
   CPU level and stop screen are the Match page's, the same for every match.
3. After a match, when the game is back on the main menu, the next match is
   up (it can take about two seconds). Press the hotkey again to send it.

Backing out of the Begin Screen without playing does not move the matchday
on, and neither does closing the game during a match: use **Play next** on a
row to set the mark by hand. **Up / Down** reorder, **Start over** goes back
to the first match, **Clear** empties the list.

## Captains page

The game knows a team by its captain and has twelve of them. Here more
characters become captains, so the picker can send a team led by any of
them.

- **Add captain**: pick a character, then choose under **Borrows from** which
  of the twelve it takes its team logo, emblem, portrait, star gains and
  chance jingle from.
- **Up / Down**, **Remove**, **Undo changes**.
- **Write to game** writes the list to `main.dol` right away. Deploy the
  files and restart the game afterwards. Adding the first captain adds a code
  area, so Gecko codes made for the stock game stop working.

Things to know:

- The twelve stock captains keep their places.
- An added captain is not on the game's own captain select screen. Only the
  picker reaches it.
- Its star moves are the character's own (Stat Editor: "captain", star pitch
  and star swing, or the "Every character a captain" option).
- Removing a captain that a saved team uses makes the picker refuse that
  team; the page warns before you write.
- The list survives roster patches. A captain whose character was removed
  from the roster is dropped.

Command line: `py start.py --captains` lists the captains;
`--captains 0x1C:0x04 ...` sets the added ones (character : the stock
captain it borrows from, both as character IDs); `--captains-off` removes
them.

## Command line

```
py start.py --game-options --on team_picker      enable (or update) the picker
py start.py --team-picker example                example team file and settings
py start.py --team-picker check                  run the start check
py start.py --team-picker send                   check and send the match
py start.py --team-picker listen                 send on each hotkey press (Ctrl+C ends)
```

`--picker-settings FILE` names another settings file (default
`_gui/team_picker/settings.json`).

## When it does not work

| Message | What to do |
|---|---|
| No game is running in Dolphin | Start the game. |
| The running game has no team picker | Enable it, deploy the files, restart the game. |
| The game running in Dolphin is not the current output game | Deploy the patched files again and restart the game; keep Gecko codes off. |
| The team picker in the output game is from an older version | Press **Update team picker**, deploy, restart. |
| The game is not on the main menu | Go to the main menu (mode list, stadium select or the explanation screen). |
| ... is not one of the game's captains | Add the character on the Captains page, or choose another captain. |
| Picked more than once | Turn on the duplicates game option, or change the team. |
| The pick did not reach its end and was called off | The menus did not pass in time; go back to the main menu and send again. |

The picker is not available on a real console: it needs the tool to write
the running game's memory.
