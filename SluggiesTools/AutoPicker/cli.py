"""``start.py --team-picker ACTION``: the auto team picker from the command line.

Actions:
  example   write an example team file and picker settings (``_gui/team_picker/``; existing files are kept)
  check     run the start check for the match of the settings; nothing is written to the game
  send      check, then send the match to the game running in Dolphin and follow it to the Begin Screen
  listen    wait for the settings' hotkey (while Dolphin is in front) and send the match on each press; Ctrl+C ends
  import    add the teams of an MSS-AutoTeam ``teams.json`` (``--from FILE``) to the settings' team file

The settings (``--settings FILE``, default ``_gui/team_picker/settings.json``; ``teams.Settings``) name the team
file, the two teams, stadium, rules, controller mode, the matchday's CPU level and the hotkey. The game must be
the deployed output game with the game option ``team_picker`` on, idling on the main menu.
"""

import argparse
import json
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS_DIR = os.path.normpath(os.path.join(_HERE, '..'))
# Run as a script, this folder leads sys.path, and its code.py would stand in for the standard library's.
sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p or os.getcwd())) != os.path.normcase(_HERE)]
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import slogger  # noqa: E402

from AutoPicker import block as B, dolphin_config, dolphin_ram, hotkey as H, link as L, picker as P  # noqa: E402
from AutoPicker import migrate, miis, teams as T  # noqa: E402

SOURCE = 'team_picker'
ROOT = os.path.normpath(os.path.join(_TOOLS_DIR, '..'))
OUTPUT_DIR = os.path.join(ROOT, '3_Output_Dat')
PICKER_DIR = os.path.join(ROOT, '_gui', 'team_picker')
SETTINGS_FILE = os.path.join(PICKER_DIR, 'settings.json')
EXAMPLE_TEAMS = os.path.join(PICKER_DIR, 'example' + T.EXTENSION)
GUI_SETTINGS = os.path.join(ROOT, '_gui', 'settings.json')


def example_teams() -> list:
    """Two teams of stock characters with stock captains, no bench: they fit any game."""
    def team(name, captain, others, stars):
        ids = [captain] + others
        return T.Team(name, captain, [T.Player(cid, position, position in stars)
                                      for position, cid in enumerate(ids)])
    return [team('Example Away', 0x00, [0x04, 0x17, 0x14, 0x27, 0x19, 0x0E, 0x43, 0x1C], {0, 4}),
            team('Example Home', 0x01, [0x05, 0x34, 0x3F, 0x08, 0x41, 0x39, 0x1D, 0x0F], {0})]


def write_example() -> int:
    os.makedirs(PICKER_DIR, exist_ok=True)
    for path, write in ((EXAMPLE_TEAMS, lambda p: T.save(p, example_teams())),
                        (SETTINGS_FILE, lambda p: T.save_settings(p, T.Settings(
                            teams_file=EXAMPLE_TEAMS, away='Example Away', home='Example Home')))):
        if os.path.exists(path):
            slogger.info(f'kept {path}', source=SOURCE)
        else:
            write(path)
            slogger.info(f'wrote {path}', source=SOURCE)
    return 0


def _dolphin_user() -> str:
    try:
        with open(GUI_SETTINGS, encoding='utf-8') as f:
            dolphin_dir = json.load(f).get('dolphin_dir', '')
    except (OSError, ValueError, AttributeError):
        dolphin_dir = ''
    return dolphin_config.user_dir(dolphin_dir if isinstance(dolphin_dir, str) else '')


def dolphin_warnings(hotkey=None) -> list[str]:
    """What Dolphin's configuration says against a pick, in words."""
    user = _dolphin_user()
    if not user:
        return []
    out = []
    codes = dolphin_config.gecko_codes(user)
    if codes and dolphin_config.cheats_enabled(user):
        out.append('Gecko codes are enabled in Dolphin and can break the picker: ' + ', '.join(codes))
    if hotkey is not None:
        clashes = dolphin_config.hotkey_clashes(user, hotkey)
        if clashes:
            out.append(f'the hotkey {hotkey.text} is also: ' + '; '.join(clashes))
    return out


def _load(settings_path: str):
    settings = T.load_settings(settings_path)
    if not settings.teams_file:
        raise T.TeamError(f'{settings_path} names no team file')
    path = settings.teams_file
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(os.path.abspath(settings_path)), path)
    return settings, settings.match(T.load(path))


def import_teams(settings_path: str, source: str) -> int:
    """Add the teams of the MSS-AutoTeam file ``source`` to the team file of the settings (written new when it
    does not exist yet)."""
    try:
        if not source:
            raise T.TeamError('import needs the MSS-AutoTeam teams.json: --from FILE')
        settings = T.load_settings(settings_path)
        path = settings.teams_file or os.path.join(os.path.dirname(os.path.abspath(settings_path)),
                                                   'teams' + T.EXTENSION)
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(os.path.abspath(settings_path)), path)
        teams = T.load(path) if os.path.isfile(path) else []
        new, notes = migrate.read(source, miis.read(_dolphin_user()))
        added = migrate.add(teams, new)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        T.save(path, teams)
        if not settings.teams_file:
            settings.teams_file = path
            T.save_settings(settings_path, settings)
    except (T.TeamError, OSError) as exc:
        slogger.error(str(exc), source=SOURCE)
        return 1
    for line in notes:
        slogger.warning(line, source=SOURCE)
    slogger.info(f'{len(added)} team{"" if len(added) == 1 else "s"} added to {path}: '
                 + ', '.join(t.name for t in added), source=SOURCE)
    return 0


def _report(verdict) -> bool:
    for line in verdict.refusals:
        slogger.error(line, source=SOURCE)
    for line in verdict.notes:
        slogger.info(line, source=SOURCE)
    return verdict.ok


def _describe(match: T.Match) -> str:
    return (f'{match.away.name} at {match.home.name}, {T.STADIUMS[match.stadium][0]}'
            f'{" (night)" if match.night else ""}, {T.MODES.get(match.mode, match.mode)}, '
            f'{T.LEVEL_NAMES.get(match.level, match.level)}, stops on: {T.STOPS.get(match.stop, match.stop)}')


def _send(picker: P.Picker, match: T.Match) -> bool:
    slogger.info('sending ' + _describe(match), source=SOURCE)
    if not _report(picker.send(match)):
        slogger.error('not sent', source=SOURCE)
        return False
    start = time.monotonic()
    final = picker.wait(on_stage=lambda status: slogger.info(
        f'{time.monotonic() - start:6.2f} s  {B.STAGES.get(status, f"status {status}")}', source=SOURCE))
    if final is None:
        slogger.error('the pick did not reach its end and was called off', source=SOURCE)
        return False
    return True


def main(argv=None) -> int:
    slogger.configure()
    parser = argparse.ArgumentParser(description='The auto team picker: send a match to the game in Dolphin.')
    parser.add_argument('action', choices=('example', 'check', 'send', 'listen', 'import'))
    parser.add_argument('--settings', default=SETTINGS_FILE, metavar='FILE')
    parser.add_argument('--from', dest='source', metavar='FILE', help='import: the MSS-AutoTeam teams.json')
    parser.add_argument('--output-dir', default=OUTPUT_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.action == 'example':
        return write_example()
    if args.action == 'import':
        return import_teams(args.settings, args.source)
    picker = P.Picker(L.Link(dolphin_ram), args.output_dir, lambda: miis.read(_dolphin_user()))
    try:
        settings, match = _load(args.settings)
        hotkey = H.parse(settings.hotkey)
    except (T.TeamError, H.HotkeyError) as exc:
        slogger.error(str(exc), source=SOURCE)
        return 1
    for line in dolphin_warnings(hotkey if args.action == 'listen' else None):
        slogger.warning(line, source=SOURCE)
    if args.action == 'check':
        slogger.info(_describe(match), source=SOURCE)
        ok = _report(picker.check(match))
        slogger.info('the match can be sent' if ok else 'the match cannot be sent', source=SOURCE)
        return 0 if ok else 1
    if args.action == 'send':
        return 0 if _send(picker, match) else 1

    busy = threading.Lock()

    def on_press():
        if not busy.acquire(blocking=False):
            return                                   # a pick is being followed: this press is dropped
        try:
            _settings, current = _load(args.settings)        # read again: the files may have been edited
            _send(picker, current)
        except T.TeamError as exc:
            slogger.error(str(exc), source=SOURCE)
        finally:
            busy.release()

    def target_pid():
        dolphin_ram.hook()
        return dolphin_ram.pid()

    watcher = H.Watcher(hotkey, on_press, target_pid)
    try:
        watcher.start()
    except H.HotkeyError as exc:
        slogger.error(str(exc), source=SOURCE)
        return 1
    slogger.info(f'press {hotkey.text} in Dolphin on the main menu to send {_describe(match)}; Ctrl+C here ends',
                 source=SOURCE)
    try:
        while True:
            time.sleep(0.2)
    except KeyboardInterrupt:
        watcher.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
