"""Pack the unpacked game back into a disc image (``start.py --repack-game OUTPUT``).

The source is the game directory stored in ``3_Output_Dat/sluggiespath`` (the folder ``unpack_game`` unpacked
into and ``deploy_files`` copies the patched files into); the GUI deploys first, then runs this. The packer is
``wit copy`` from Wiimms ISO Tools (``wit.exe``, bundled with the portable build next to ``wimgt``). It writes
ISO, WBFS, CISO, WIA and WDF itself; RVZ and GCZ, which wit cannot write, are made from a temporary ISO with the
user's DolphinTool (``--dolphin``), the tool the unpack used.

What wit packs:

- the whole disc when the game directory has ``disc/header.bin`` (a full ``DolphinTool extract`` or
  ``wit extract``: game and update partitions);
- otherwise its ``DATA`` folder, the game partition alone (what Sluggies' unpack writes, ``extract -g``): a disc
  with only the game partition, which Dolphin and USB loaders run.

The image is written under a temporary name beside the output and renamed over it only once it is complete, so
the output may be the original image (or any existing file): a failed run leaves it as it was.

This module has no Dear PyGui; the GUI calls ``default_output`` / ``output_problem`` / ``find_wit`` directly.

Exit code 0: the image is written. 1: refused or failed (reason logged).
"""

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys

_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import grid_commands  # noqa: E402  (the game directory rules and the sluggiespath file)
import slogger  # noqa: E402
import unpack_game  # noqa: E402  (DolphinTool lookup and calls)

SOURCE = 'repack'
ROOT_DIR = os.path.dirname(_TOOLS_DIR)
MODDED_SUFFIX = '_Modded'
TEMP_TAG = '.sluggiestmp'
# output extension -> wit's format option
WIT_FORMATS = {'.iso': '--iso', '.wbfs': '--wbfs', '.ciso': '--ciso', '.wia': '--wia', '.wdf': '--wdf'}
# output extension -> DolphinTool convert options (from a temporary ISO)
DOLPHIN_FORMATS = {'.rvz': ('-f', 'rvz', '-b', '131072', '-c', 'zstd', '-l', '5'),
                   '.gcz': ('-f', 'gcz', '-b', '32768')}
EXTENSIONS = tuple(WIT_FORMATS) + tuple(DOLPHIN_FORMATS)
# A plain ISO of the single-layer disc is 4,699,979,776 bytes; the compressed formats need far less (the game
# partition unpacked is 1.46 GB). Free space asked for, with some room on top.
ISO_SPACE = 4_800_000_000
PACKED_SPACE = 1_700_000_000
# wit from the repo (SluggiesTools/_build/vendor) for a run from source: it needs the Cygwin DLLs of a wimgt
# install (cygwin1.dll, cygz.dll, cygncursesw-10.dll), so it runs with wimgt's folder on PATH.
_VENDORED_WIT = os.path.join(_TOOLS_DIR, '_build', 'vendor', 'wit-*', 'wit.exe')
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_PERCENT = re.compile(r'(\d{1,3})%')


def default_output(image: str) -> str:
    """``<image name>_Modded<extension>`` beside the original image; '' without one. An extension the packer
    cannot write (none such today) becomes .iso."""
    if not image:
        return ''
    base, ext = os.path.splitext(image)
    return base + MODDED_SUFFIX + (ext if ext.lower() in EXTENSIONS else '.iso')


def output_problem(output: str) -> str | None:
    """Why ``output`` cannot be written as an image, or None (an existing file is allowed: it is replaced)."""
    if not output:
        return 'no output image given'
    ext = os.path.splitext(output)[1].lower()
    if ext not in EXTENSIONS:
        return f'unknown image type "{ext or "(none)"}": use {", ".join(EXTENSIONS)}'
    folder = os.path.dirname(os.path.abspath(output))
    if not os.path.isdir(folder):
        return f'the folder does not exist: {folder}'
    if os.path.isdir(output):
        return f'{output} is a folder'
    return None


def needs_dolphin(output: str) -> bool:
    """Whether the output format is made by DolphinTool (RVZ, GCZ)."""
    return os.path.splitext(output)[1].lower() in DOLPHIN_FORMATS


def find_wit() -> tuple[str | None, dict | None]:
    """(wit executable, environment for it): wit on PATH (the portable build puts its bundled copy there), else
    the repo's vendored wit.exe run with wimgt's folder on PATH. (None, None) when there is none."""
    wit = shutil.which('wit')
    if wit:
        return wit, None
    wimgt = shutil.which('wimgt')
    vendored = sorted(glob.glob(_VENDORED_WIT))
    if wimgt and vendored and os.name == 'nt':
        env = dict(os.environ)
        env['PATH'] = os.path.dirname(wimgt) + os.pathsep + env.get('PATH', '')
        return vendored[-1], env
    return None, None


def pack_source(game_dir: str) -> str:
    """What wit packs: the game directory when it is a whole extracted disc, else its game partition."""
    if os.path.isfile(os.path.join(game_dir, 'disc', 'header.bin')):
        return game_dir
    return os.path.join(game_dir, 'DATA')


def temp_path(output: str, ext: str) -> str:
    base = os.path.splitext(output)[0]
    return f'{base}{TEMP_TAG}{ext}'


def space_needed(output: str) -> int:
    ext = os.path.splitext(output)[1].lower()
    if ext == '.iso':
        return ISO_SPACE
    if ext in DOLPHIN_FORMATS:
        return ISO_SPACE + PACKED_SPACE     # the temporary ISO and the converted image side by side
    return PACKED_SPACE


def _run(cmd: list[str], what: str, log, env=None) -> bool:
    """Run a packer, logging every tenth of its progress (both tools redraw a percentage with \\r) and every
    other line. True on exit code 0."""
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                               creationflags=_NO_WINDOW, env=env)
    step, buffer, last = 0, b'', ''

    def line_done(raw: bytes):
        nonlocal step, last
        line = raw.decode('utf-8', errors='replace').strip()
        if not line:
            return
        match = _PERCENT.search(line)
        if match:
            percent = int(match.group(1))
            if percent // 10 > step:
                step = percent // 10
                log('info', f'{what}: {percent}%')
            return
        last = line
        log('error' if line.lower().startswith(('error', '!')) else 'info', f'{what}: {line}')
    try:
        while True:
            chunk = process.stdout.read1(4096) if hasattr(process.stdout, 'read1') else process.stdout.read(4096)
            if not chunk:
                break
            buffer += chunk
            parts = re.split(rb'[\r\n]', buffer)
            buffer = parts.pop()
            for part in parts:
                line_done(part)
        line_done(buffer)
        code = process.wait()
    except BaseException:
        process.kill()
        process.wait()
        raise
    if code != 0:
        log('error', f'{what} stopped with exit code {code}' + (f' ({last})' if last else ''))
        return False
    return True


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def repack(game_dir: str, output: str, wit: str, wit_env=None, dolphin_tool: str | None = None,
           log=None) -> bool:
    """Pack ``game_dir`` into ``output``. The checks (``game_dir_problem`` / ``output_problem`` / the tools) are
    the caller's. True when the image is written."""
    log = log or (lambda _severity, _text: None)
    output = os.path.abspath(output)
    ext = os.path.splitext(output)[1].lower()
    source = pack_source(game_dir)
    wit_ext = ext if ext in WIT_FORMATS else '.iso'
    wit_out = temp_path(output, wit_ext)
    final_temp = temp_path(output, ext)
    for path in {wit_out, final_temp}:
        _remove(path)                        # left over from an interrupted run
    what = 'the whole disc' if source == game_dir else 'the game partition'
    log('info', f'Packing {what} of "{game_dir}" with wit...')
    try:
        if not _run(unpack_game._tool_cmd(wit, 'copy', source, wit_out, WIT_FORMATS[wit_ext], '--progress'),
                    'wit', log, wit_env):
            return False
        if not os.path.isfile(wit_out):
            log('error', f'wit finished but wrote no image at "{wit_out}"')
            return False
        if ext in DOLPHIN_FORMATS:
            log('info', f'Converting to {ext[1:].upper()} with DolphinTool...')
            if not _run(unpack_game._tool_cmd(dolphin_tool, 'convert', '-i', wit_out, '-o', final_temp,
                                              *DOLPHIN_FORMATS[ext]), 'DolphinTool', log):
                return False
            _remove(wit_out)
        os.replace(final_temp, output)
    except OSError as exc:
        log('error', f'The image could not be written to "{output}": {exc}. Is it open in Dolphin?')
        return False
    finally:
        for path in {wit_out, final_temp}:
            _remove(path)
    log('info', f'Image written: "{output}" ({os.path.getsize(output) / (1024 ** 3):.2f} GB)')
    return True


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Pack the unpacked game into a disc image.')
    parser.add_argument('--output', required=True, help=f'the image to write ({", ".join(EXTENSIONS)})')
    parser.add_argument('--game-dir', default=None,
                        help="the unpacked game's main folder (default: the one stored in the sluggiespath file)")
    parser.add_argument('--dolphin', default=None, help="Dolphin's main folder (needed for RVZ and GCZ)")
    parser.add_argument('--root', default=ROOT_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    slogger.configure()

    def log(severity, text):
        (slogger.error if severity == 'error' else slogger.info)(text, source=SOURCE)

    path_file = os.path.join(args.root, grid_commands.GAME_DIR_FILE_REL)
    game_dir = grid_commands.clean_game_dir(args.game_dir) if args.game_dir else grid_commands.read_game_dir(path_file)
    output = os.path.abspath(grid_commands.clean_game_dir(args.output))
    problem = grid_commands.game_dir_problem(game_dir) if game_dir else (
        f'no game directory is stored in "{path_file}" (or given with --game-dir)')
    problem = problem or output_problem(output)
    tool = None
    if problem is None and needs_dolphin(output):
        dolphin_dir = grid_commands.clean_game_dir(args.dolphin or '')
        problem = (unpack_game.dolphin_problem(dolphin_dir) if dolphin_dir
                   else f'{os.path.splitext(output)[1].upper()[1:]} images are made with DolphinTool: give --dolphin')
        tool = unpack_game.dolphin_tool(dolphin_dir) if problem is None else None
    wit, wit_env = find_wit()
    if problem is None and wit is None:
        problem = ('wit (Wiimms ISO Tools) was not found: the portable build bundles it; from source, install '
                   'Wiimms ISO Tools or Wiimms SZS Tools (for the repo\'s vendored wit.exe)')
    if problem is None:
        free = shutil.disk_usage(os.path.dirname(output)).free
        if free < space_needed(output):
            problem = (f'not enough free space beside the output: {free / 1e9:.1f} GB free, '
                       f'{space_needed(output) / 1e9:.1f} GB needed')
    if problem is not None:
        slogger.error(f'Nothing was packed: {problem}', source=SOURCE)
        return 1
    return 0 if repack(game_dir, output, wit, wit_env, tool, log) else 1


if __name__ == '__main__':
    raise SystemExit(main())
