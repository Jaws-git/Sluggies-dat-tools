"""Which part of a model a failed build was working on, for the error a user reads.

A build raises whatever its builders raise (``struct.error``, ``ValueError``, ``TextureEncodingError``, ...). On
its own that names neither the part of the model at fault nor what to do. ``BuildModelBlock`` runs each of its
steps inside ``stage(...)``: an exception leaving the step carries that step's part (``failure_part``; the
innermost stage wins), and ``failure_line`` turns it into the log line the GUI's dialogs show.
"""

SETTINGS = 'export options'
READ = 'reading the .sluggie'
SKELETON = 'skeleton (bones)'
SKIN_WEIGHTS = 'skin weights'
ADDED_MESHES = 'added meshes'
EDITED_MESHES = 'edited meshes'
BODY_MESH = 'body mesh'
MATERIALS = 'materials and UVs'
TEXTURES = 'textures'
MESHES = 'meshes'
FACIAL_POSES = 'facial poses'
BLOCK_CHECK = 'final model check'
TARGET = 'target slot'
LOW_MODEL = 'Low model'
WRITE = 'writing the game files'

_ATTR = 'sluggies_build_part'
# Errors whose type names the part, wherever they are raised (a mesh step reads texture PNGs too).
_PART_BY_TYPE = {'TextureEncodingError': TEXTURES}


class stage:
    """``with stage(TEXTURES): ...``: an exception leaving the block is tagged with ``part`` unless an inner
    stage tagged it already. The exception itself is re-raised unchanged."""

    def __init__(self, part: str):
        self.part = part

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, exc, _tb):
        if exc is not None and getattr(exc, _ATTR, None) is None:
            try:
                setattr(exc, _ATTR, self.part)
            except (AttributeError, TypeError):      # an exception type without instance attributes
                pass
        return False


def failure_part(exc: BaseException) -> str | None:
    """The part of the model ``exc`` was raised in, or None when no stage tagged it."""
    return _PART_BY_TYPE.get(type(exc).__name__) or getattr(exc, _ATTR, None)


def failure_hint(exc: BaseException) -> str | None:
    """What to do about a known cause, or None."""
    message = str(exc)
    if type(exc).__name__ == 'TextureEncodingError' and message.startswith('PNG not found:'):
        return ('the .sluggie names this PNG but its tex/ folder has no such file. A .sluggie copied or shared '
                'on its own has no PNGs: copy them into tex/ next to it, or share the model as a .sluggiezip')
    return None


def failure_line(model_name: str, exc: BaseException) -> str:
    """The error log line of a failed build: the model, the part, the cause and a hint when one is known."""
    part = failure_part(exc)
    hint = failure_hint(exc)
    return (f'Model build failed | Model: {model_name}'
            + (f' | Part: {part}' if part else '')
            + f' | {type(exc).__name__}: {exc}'
            + (f' | Fix: {hint}' if hint else ''))
