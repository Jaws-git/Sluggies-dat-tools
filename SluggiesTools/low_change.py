"""Low models a High-only slot patch replaced, recorded for the GUI's toast.

A High model patched into a slot with no Low model named like it keeps the slot's current Low model while that fits
(``patch_dispatch``, ``--low-fallback``). When it does not, the fallback Low file goes in: the dispatcher logs a
warning and records it here (``_gui/low_changed.json``, one entry per slot), and the character grid reads the
records after Patch Game and shows them in a toast. Dependency-free: ``patch_dispatch`` and the GUI both use it.
"""

import json
import os


def record_path(root_dir: str) -> str:
    return os.path.join(root_dir, '_gui', 'low_changed.json')


def clear(root_dir: str) -> None:
    try:
        os.remove(record_path(root_dir))
    except OSError:
        pass


def read(root_dir: str) -> list[dict]:
    """The recorded changes (``{'target', 'high', 'low', 'was', 'problems'}``), oldest first; empty without any."""
    try:
        with open(record_path(root_dir), 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return [entry for entry in data if isinstance(entry, dict)] if isinstance(data, list) else []


def record(root_dir: str, target: str, high: str, low: str, was: str | None, problems: list[str]) -> None:
    """Add one change: slot ``target`` took the Low file ``low`` (a path) under the High file ``high``; ``was``: the
    geo name of the Low model it replaced; ``problems``: why that one did not fit."""
    entries = read(root_dir) + [{'target': target, 'high': os.path.basename(high), 'low': os.path.basename(low),
                                 'was': was, 'problems': list(problems)}]
    path = record_path(root_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(entries, f, indent=1)
    os.replace(tmp, path)


def toast_text(entries: list[dict]) -> str | None:
    """One line per change for the toast, or None without any."""
    if not entries:
        return None
    lines = [f'{e.get("target")}: the Low model changed, it is now based on {e.get("low")} (the current Low model '
             f'did not fit {e.get("high")})' for e in entries]
    return '\n'.join(lines) + '\nSee the log for why.'
