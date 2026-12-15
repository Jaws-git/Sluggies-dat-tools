"""Unpack the game image with the user's own Dolphin and fill ``1_Input`` (``start.py --unpack-game``).

The unpacker is DolphinTool, the command-line tool that ships next to Dolphin; nothing of it is bundled.
``DolphinTool extract -g`` writes the game partition into ``<target>/DATA/files`` and ``<target>/DATA/sys``,
the layout of ``grid_commands.GAME_SUBDIRS``, so the target folder becomes the game directory for deploying
(stored in ``3_Output_Dat/sluggiespath``).

Rules:

- Only Mario Super Sluggers (US, ``RMBE01``) images are unpacked.
- Nothing is overwritten: a target folder that exists and is not empty is refused, and files already in
  ``1_Input`` stay; only missing ones are copied there.
- DolphinTool writes into ``<target>.sluggiestmp``, renamed to the target only once the extraction succeeded and
  ``dt_na.dat`` and ``main.dol`` are there; a failed or interrupted run removes it.

"Game files available" (``input_ready``) means ``1_Input/dt_na.dat`` and ``1_Input/main.dol`` both exist;
``fst.bin`` and ``sound_NA/`` are optional and have no bearing on it.

This module has no Dear PyGui; the GUI calls its checks directly and runs the unpack through ``start.py``.

Exit code 0: the game is unpacked and the game files are in ``1_Input``. 1: refused or failed (reason logged).
"""

import argparse
import configparser
import json
import os
import shutil
import subprocess
import sys

_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import deploy_files  # noqa: E402  (the game file list and the safe copy)
import grid_commands  # noqa: E402  (the game directory rules and the sluggiespath file)
import slogger  # noqa: E402

SOURCE = 'unpack'
ROOT_DIR = os.path.dirname(_TOOLS_DIR)
INPUT_DIR_REL = '1_Input'
REQUIRED_INPUTS = ('dt_na.dat', 'main.dol')
GAME_ID = 'RMBE01'
IMAGE_EXTENSIONS = ('.iso', '.wbfs', '.rvz', '.wia', '.gcz', '.ciso')
TEMP_SUFFIX = '.sluggiestmp'
DEFAULT_TARGET_NAME = 'SluggersModded'
# The unpacked game partition of the US disc is 1,456,265,080 bytes (measured 2026-11-29); some room on top.
TARGET_SPACE = 1_600_000_000
# What goes into 1_Input: dt_na.dat 715 MB, main.dol 7 MB, sound_NA 121 MB (2026-11-29); some room on top.
INPUT_SPACE = 900_000_000
_TOOL_NAMES = ('DolphinTool.exe', 'dolphin-tool', os.path.join('Dolphin.app', 'Contents', 'MacOS', 'dolphin-tool'))
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_CHECK_TIMEOUT = 30          # seconds for `extract --help` and `header`


def input_dir(root: str) -> str:
    return os.path.join(root, INPUT_DIR_REL)


def input_ready(root: str) -> bool:
    """Whether the game files Sluggies needs (``dt_na.dat`` and ``main.dol``) are in ``1_Input``."""
    folder = input_dir(root)
    return all(os.path.isfile(os.path.join(folder, name)) for name in REQUIRED_INPUTS)


def images_in_input(root: str) -> list[str]:
    """The game images lying in ``1_Input`` (to prefill the GUI's image field)."""
    folder = input_dir(root)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, name) for name in names
            if name.lower().endswith(IMAGE_EXTENSIONS) and os.path.isfile(os.path.join(folder, name))]


# ---------------------------------------------------------------------------------------------- Dolphin

def dolphin_tool(dolphin_dir: str) -> str | None:
    """The DolphinTool executable in Dolphin's main folder, None when there is none."""
    if not dolphin_dir:
        return None
    for name in _TOOL_NAMES:
        path = os.path.join(dolphin_dir, name)
        if os.path.isfile(path):
            return path
    return None


_DOLPHIN_NAMES = ('Dolphin.exe', 'dolphin-emu', os.path.join('Dolphin.app', 'Contents', 'MacOS', 'Dolphin'))


def dolphin_exe(dolphin_dir: str) -> str | None:
    """The Dolphin executable in Dolphin's main folder, None when there is none."""
    if not dolphin_dir:
        return None
    for name in _DOLPHIN_NAMES:
        path = os.path.join(dolphin_dir, name)
        if os.path.isfile(path):
            return path
    return None


def start_dolphin(dolphin_dir: str, game_dir: str = '') -> tuple[str, str | None]:
    """Start Dolphin (detached), booting the unpacked game in ``game_dir`` when its ``DATA/sys/main.dol`` is
    there. Returns ``(what was started, the boot file or None)``; raises OSError when Dolphin can't be started."""
    exe = dolphin_exe(dolphin_dir)
    if exe is None:
        raise OSError(f'no Dolphin executable in {dolphin_dir}')
    boot = os.path.join(game_dir, grid_commands.GAME_SUBDIRS[1], 'main.dol') if game_dir else ''
    cmd = [exe, '-e', boot] if boot and os.path.isfile(boot) else [exe]
    flags = (getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
             if os.name == 'nt' else 0)
    subprocess.Popen(cmd, cwd=dolphin_dir, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True,
                     start_new_session=os.name != 'nt')
    return exe, (cmd[2] if len(cmd) > 2 else None)


def _tool_cmd(tool: str, *args: str) -> list[str]:
    """The command line of a DolphinTool call (a ``.py`` tool is a test stub, run with this Python)."""
    if tool.endswith('.py'):
        return [sys.executable, tool, *args]
    return [tool, *args]


def _run_tool(cmd: list[str], timeout=_CHECK_TIMEOUT) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                          timeout=timeout, creationflags=_NO_WINDOW, text=True, errors='replace')


def dolphin_problem(dolphin_dir: str) -> str | None:
    """Why ``dolphin_dir`` is no Dolphin folder Sluggies can unpack with, or None when it is one."""
    if not dolphin_dir:
        return 'no Dolphin folder given'
    if not os.path.isdir(dolphin_dir):
        return f'the Dolphin folder does not exist: {dolphin_dir}'
    tool = dolphin_tool(dolphin_dir)
    if tool is None:
        return (f'no DolphinTool in {dolphin_dir} (pick Dolphin\'s main folder, the one with Dolphin.exe; '
                'DolphinTool ships with Dolphin)')
    try:
        result = _run_tool(_tool_cmd(tool, 'extract', '--help'))
    except (OSError, subprocess.SubprocessError) as exc:
        return f'DolphinTool could not be started: {exc}'
    if result.returncode != 0 or '--gameonly' not in result.stdout:
        return 'this Dolphin is too old to unpack games from the command line: update Dolphin (2023 or newer)'
    return None


def image_header(tool: str, image: str) -> dict:
    """DolphinTool's header of the image (``game_id``, ``region``, ...); {} when it is no disc image.
    Raises OSError / subprocess.SubprocessError when DolphinTool can't be run."""
    result = _run_tool(_tool_cmd(tool, 'header', '-j', '-i', image))
    if result.returncode != 0:
        return {}
    try:
        header = json.loads(result.stdout.strip() or '{}')
    except ValueError:
        return {}
    return header if isinstance(header, dict) else {}


def image_problem(tool: str | None, image: str) -> str | None:
    """Why ``image`` is no Mario Super Sluggers (US) image, or None when it is one. Without a tool only the file
    is checked (the GUI shows the Dolphin problem then)."""
    if not image:
        return 'no game image given'
    if not os.path.isfile(image):
        return f'the game image does not exist: {image}'
    if tool is None:
        return None
    try:
        header = image_header(tool, image)
    except (OSError, subprocess.SubprocessError) as exc:
        return f'DolphinTool could not read the image: {exc}'
    game_id = header.get('game_id')
    if not game_id:
        return 'not a Wii or GameCube disc image Dolphin can read'
    if game_id != GAME_ID:
        name = header.get('internal_name') or 'another game'
        region = header.get('region') or '?'
        return f'this is {name} ({game_id}, {region}); Sluggies needs Mario Super Sluggers US ({GAME_ID})'
    return None


def _dolphin_registry() -> dict:
    """Dolphin's values under HKCU/Software/Dolphin Emulator (Windows; {} elsewhere or when there are none)."""
    try:
        import winreg
    except ImportError:
        return {}
    out = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Dolphin Emulator') as key:
            for name in ('LocalUserConfig', 'UserConfigPath'):
                try:
                    out[name] = winreg.QueryValueEx(key, name)[0]
                except OSError:
                    pass
    except OSError:
        pass
    return out


def dolphin_user_dirs(dolphin_dir: str) -> list[str]:
    """Where this Dolphin may keep its user folder (Config/Dolphin.ini), most likely first: ``User`` beside a
    ``portable.txt``; on Windows the registry's ``LocalUserConfig`` (``User`` beside the program) and
    ``UserConfigPath``; the ``DOLPHIN_EMU_USERPATH`` variable; then the system's usual places."""
    if dolphin_dir and os.path.isfile(os.path.join(dolphin_dir, 'portable.txt')):
        return [os.path.join(dolphin_dir, 'User')]
    dirs = []
    if os.name == 'nt':
        registry = _dolphin_registry()
        if dolphin_dir and str(registry.get('LocalUserConfig', '')).strip() == '1':
            dirs.append(os.path.join(dolphin_dir, 'User'))
        if isinstance(registry.get('UserConfigPath'), str) and registry['UserConfigPath'].strip():
            dirs.append(os.path.normpath(registry['UserConfigPath'].strip()))
    if os.environ.get('DOLPHIN_EMU_USERPATH'):
        dirs.append(os.path.normpath(os.environ['DOLPHIN_EMU_USERPATH']))
    if os.name == 'nt':
        appdata = os.environ.get('APPDATA')
        if appdata:
            dirs.append(os.path.join(appdata, 'Dolphin Emulator'))
        dirs.append(os.path.join(os.path.expanduser('~'), 'Documents', 'Dolphin Emulator'))   # older builds
    elif sys.platform == 'darwin':
        dirs.append(os.path.join(os.path.expanduser('~'), 'Library', 'Application Support', 'Dolphin'))
    else:
        config = os.environ.get('XDG_CONFIG_HOME') or os.path.join(os.path.expanduser('~'), '.config')
        dirs.append(os.path.join(config, 'dolphin-emu'))
        dirs.append(os.path.join(os.path.expanduser('~'), '.dolphin-emu'))
    seen, unique = set(), []
    for path in dirs:
        if os.path.normcase(os.path.normpath(path)) not in seen:
            seen.add(os.path.normcase(os.path.normpath(path)))
            unique.append(path)
    return unique


def read_game_folders(ini_path: str) -> tuple[list[str], bool]:
    """The game folders (``ISOPath0..n``) of a Dolphin.ini and whether Dolphin searches their subfolders
    (``RecursiveISOPaths``); ``([], False)`` when it has none or can't be read."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        with open(ini_path, encoding='utf-8', errors='replace') as f:
            parser.read_file(f)
    except (OSError, configparser.Error):
        return [], False
    if not parser.has_section('General'):
        return [], False
    general = parser['General']
    try:
        count = int(general.get('ISOPaths', '0').strip())
    except ValueError:
        count = 0
    folders = []
    for index in range(count):
        value = grid_commands.clean_game_dir(general.get(f'ISOPath{index}', ''))
        if value:
            folders.append(value)
    recursive = general.get('RecursiveISOPaths', 'False').strip().lower() in ('true', '1')
    return folders, recursive


def dolphin_paths(dolphin_dir: str) -> tuple[list[str], bool]:
    """This Dolphin's game folders and its "Search Subfolders" setting (the first Dolphin.ini found)."""
    for user_dir in dolphin_user_dirs(dolphin_dir):
        ini = os.path.join(user_dir, 'Config', 'Dolphin.ini')
        if os.path.isfile(ini):
            return read_game_folders(ini)
    return [], False


def dolphin_game_folders(dolphin_dir: str) -> list[str]:
    """The game folders this Dolphin lists games from."""
    return dolphin_paths(dolphin_dir)[0]


def _usable_target(path: str) -> bool:
    return not os.path.exists(path) or (os.path.isdir(path) and not os.listdir(path))


def default_target(dolphin_dir: str) -> str:
    """``<Dolphin's first game folder>/SluggersModded`` (or the first free ``SluggersModded (N)``); '' when
    Dolphin has no game folder."""
    folders = [f for f in dolphin_game_folders(dolphin_dir) if os.path.isdir(f)]
    if not folders:
        return ''
    base = os.path.join(folders[0], DEFAULT_TARGET_NAME)
    candidate, number = base, 2
    while not _usable_target(candidate) and number < 100:
        candidate, number = f'{base} ({number})', number + 1
    return candidate


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def in_game_folders(target: str, dolphin_dir: str) -> bool:
    """Whether Dolphin's game list will show the game unpacked into ``target``: its ``DATA/sys`` is a game
    folder, or the target lies in one and Dolphin searches subfolders (``DATA/sys/main.dol`` is never directly
    in the target)."""
    folders, recursive = dolphin_paths(dolphin_dir)
    sys_dir = _norm(os.path.join(target, grid_commands.GAME_SUBDIRS[1]))
    for folder in map(_norm, folders):
        if folder == sys_dir:
            return True
        try:
            if recursive and os.path.commonpath((folder, _norm(target))) == folder:
                return True
        except ValueError:          # another drive
            continue
    return False


def game_list_hint(target: str, dolphin_dir: str) -> str | None:
    """What to change in Dolphin so its game list shows the unpacked game, or None when it will."""
    if in_game_folders(target, dolphin_dir):
        return None
    folders, recursive = dolphin_paths(dolphin_dir)
    parent = os.path.dirname(os.path.abspath(target))
    inside = any(os.path.commonpath((_norm(f), _norm(target))) == _norm(f) for f in folders
                 if os.path.splitdrive(_norm(f))[0] == os.path.splitdrive(_norm(target))[0])
    if inside and not recursive:
        return "Dolphin's game list will not show it yet: tick \"Search Subfolders\" in Dolphin (Config > Paths)."
    return (f"Dolphin's game list will not show it yet: add \"{parent}\" in Dolphin (Config > Paths) and tick "
            '"Search Subfolders".')


# ---------------------------------------------------------------------------------------------- target

def _existing_parent(path: str) -> str:
    path = os.path.abspath(path)
    while not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path


def _same_drive(a: str, b: str) -> bool:
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def space_problem(target: str, root: str) -> str | None:
    """Whether the target's drive (and 1_Input's, when the copies go there too) has room for the unpack."""
    target_base = _existing_parent(target)
    input_base = _existing_parent(input_dir(root))
    needs = [(target_base, TARGET_SPACE)]
    if _same_drive(target_base, input_base):
        needs = [(target_base, TARGET_SPACE + INPUT_SPACE)]
    else:
        needs.append((input_base, INPUT_SPACE))
    for base, needed in needs:
        try:
            free = shutil.disk_usage(base).free
        except OSError:
            continue
        if free < needed:
            return (f'not enough free space on the drive of {base}: {free / 1e9:.1f} GB free, about '
                    f'{needed / 1e9:.1f} GB needed')
    return None


def target_problem(target: str, root: str) -> str | None:
    """Why the game can't be unpacked into ``target``, or None when it can."""
    if not target:
        return 'no target folder given'
    target = os.path.abspath(target)
    if os.path.isfile(target):
        return f'the target is a file, not a folder: {target}'
    if os.path.isdir(target) and os.listdir(target):
        return f'the target folder is not empty (nothing is overwritten): {target}'
    parent = os.path.dirname(target)
    if not os.path.isdir(parent):
        return f'the folder the target goes into does not exist: {parent}'
    if not os.access(parent, os.W_OK):
        return f'the folder the target goes into is not writable: {parent}'
    return space_problem(target, root)


# ---------------------------------------------------------------------------------------------- unpack

def input_copies(game_dir: str) -> list[tuple[str, str]]:
    """``(source in the game, name in 1_Input)`` of every game file Sluggies reads: ``deploy_files``' list, read
    in the other direction."""
    pairs = [(os.path.join(game_dir, dst), src) for src, dst in deploy_files.FIXED_FILES]
    stream = os.path.join(game_dir, deploy_files._FILES_DIR, deploy_files.STREAM_DIR)
    try:
        names = sorted(os.listdir(stream))
    except OSError:
        names = []
    for name in names:
        if name.lower().endswith('.brstm'):
            pairs.append((os.path.join(stream, name), os.path.join(deploy_files.STREAM_DIR, name)))
    return [(src, dst) for src, dst in pairs if os.path.isfile(src)]


def fill_input(game_dir: str, root: str, log) -> tuple[list[str], list[str], list[str]]:
    """Copy the game files that are missing in 1_Input from ``game_dir``. ``(copied, kept, failed)``."""
    copied, kept, failed = [], [], []
    folder = input_dir(root)
    for src, name in input_copies(game_dir):
        target = os.path.join(folder, name)
        if os.path.exists(target):
            kept.append(name)
            continue
        try:
            deploy_files.copy_one(src, target)
        except OSError as exc:
            failed.append(name)
            log('error', f'Could not copy {name} into {INPUT_DIR_REL}: {exc}')
        else:
            copied.append(name)
    return copied, kept, failed


def _remove_tree(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


def _extract(tool: str, image: str, out: str, log) -> bool:
    """Run ``DolphinTool extract -g``; logs every tenth of the progress. True when it finished."""
    cmd = _tool_cmd(tool, 'extract', '-i', image, '-o', out, '-g')
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                               creationflags=_NO_WINDOW, text=True, errors='replace', bufsize=1)
    step, last_error = 0, ''
    try:
        for line in process.stdout:
            line = line.strip()
            if not line:
                continue
            if line.lower().startswith('error'):
                last_error = line
                log('error', f'DolphinTool: {line}')
                continue
            percent = line.rsplit('|', 1)[-1].strip().rstrip('%') if '|' in line else ''
            if percent.isdigit() and int(percent) // 10 > step:
                step = int(percent) // 10
                log('info', f'Unpacking: {int(percent)}%')
        code = process.wait()
    except BaseException:
        process.kill()
        process.wait()
        raise
    if code != 0:
        log('error', f'DolphinTool stopped with exit code {code}' + (f' ({last_error})' if last_error else ''))
        return False
    return True


def unpack(tool: str, image: str, target: str, root: str, log=None) -> bool:
    """Unpack ``image`` into ``target``, fill 1_Input and store ``target`` as the game directory. The checks
    (``dolphin_problem`` / ``image_problem`` / ``target_problem``) are the caller's. True when the game files
    are available afterwards."""
    log = log or (lambda _severity, _text: None)
    target = os.path.abspath(target)
    temp = target + TEMP_SUFFIX
    _remove_tree(temp)                       # a leftover of an interrupted run (ours: our suffix)
    log('info', f'Unpacking "{image}" into "{target}"')
    try:
        if not _extract(tool, image, temp, log):
            _remove_tree(temp)
            return False
    except BaseException:
        _remove_tree(temp)
        raise
    files_dir, sys_dir = (os.path.join(temp, sub) for sub in grid_commands.GAME_SUBDIRS)
    missing = [rel for rel in (os.path.join(files_dir, 'dt_na.dat'), os.path.join(sys_dir, 'main.dol'))
               if not os.path.isfile(rel)]
    if missing:
        log('error', 'DolphinTool finished, but the unpacked game has no ' +
            ' or '.join(os.path.relpath(path, temp) for path in missing) + '. Nothing was kept.')
        _remove_tree(temp)
        return False
    try:
        if os.path.isdir(target):
            os.rmdir(target)                 # empty (checked before); the rename needs it gone
        os.rename(temp, target)
    except OSError as exc:
        log('error', f'The unpacked game could not be moved to "{target}": {exc}')
        _remove_tree(temp)
        return False
    log('info', f'Unpacked the game into "{target}"')

    copied, kept, failed = fill_input(target, root, log)
    if copied:
        log('info', f'Copied into {INPUT_DIR_REL}: {", ".join(_short(copied))}')
    if kept:
        log('info', f'Kept what was already in {INPUT_DIR_REL}: {", ".join(_short(kept))}')

    path_file = os.path.join(root, grid_commands.GAME_DIR_FILE_REL)
    try:
        os.makedirs(os.path.dirname(path_file), exist_ok=True)
        grid_commands.write_game_dir(path_file, target)
    except OSError as exc:
        log('error', f'The game directory could not be stored in {grid_commands.GAME_DIR_FILE_REL}: {exc}')
    else:
        log('info', f'Game directory for deploying patched files: "{target}"')

    if failed or not input_ready(root):
        log('error', f'The game files are not complete in {INPUT_DIR_REL} (dt_na.dat and main.dol are needed).')
        return False
    return True


def _short(names: list[str]) -> list[str]:
    """The copied names with the stream files summed up."""
    streams = [n for n in names if n.startswith(deploy_files.STREAM_DIR + os.sep)]
    rest = [n for n in names if n not in streams]
    if streams:
        rest.append(f'{deploy_files.STREAM_DIR.replace(os.sep, "/")}/ ({len(streams)} files)')
    return [n.replace(os.sep, '/') for n in rest]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Unpack the game image with Dolphin and fill 1_Input.')
    parser.add_argument('--image', required=True, help='the game image (ISO, WBFS, RVZ, WIA, GCZ, CISO)')
    parser.add_argument('--dolphin', required=True, help="Dolphin's main folder (the one with DolphinTool)")
    parser.add_argument('--target', default=None,
                        help="the folder to unpack into; must not exist or be empty (default: Dolphin's first "
                             "game folder/SluggersModded)")
    parser.add_argument('--root', default=ROOT_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    slogger.configure()

    def log(severity, text):
        (slogger.error if severity == 'error' else slogger.info)(text, source=SOURCE)

    dolphin_dir = grid_commands.clean_game_dir(args.dolphin)
    image = grid_commands.clean_game_dir(args.image)
    problem = dolphin_problem(dolphin_dir)
    if problem is None:
        problem = image_problem(dolphin_tool(dolphin_dir), image)
    target = grid_commands.clean_game_dir(args.target) if args.target else default_target(dolphin_dir)
    if problem is None and not target:
        problem = 'Dolphin has no game folder to unpack into: give a target folder'
    if problem is None:
        problem = target_problem(target, args.root)
    if problem is not None:
        log('error', f'Nothing was unpacked: {problem}')
        return 1
    if not unpack(dolphin_tool(dolphin_dir), image, target, args.root, log):
        return 1
    hint = game_list_hint(target, dolphin_dir)
    if hint:
        log('info', hint)
    log('info', 'Done: the game files are ready in 1_Input.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
