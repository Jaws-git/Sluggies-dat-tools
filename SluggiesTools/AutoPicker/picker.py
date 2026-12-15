"""The auto team picker, tool side: check a match against the output game and the game running in Dolphin, send
it, and watch the hooks pass the menus.

``Picker.check`` is the start check: nothing is written unless it finds no refusal. ``Picker.send`` checks and
arms; ``Picker.wait`` follows the hooks' status byte to the Begin Screen (or the roster screen for a team with
Miis to pick by hand) and calls the pick off when it does not get there in time, so a block is never left armed.
``miis``: a call that returns the Mii database of the Dolphin the game runs in (``miis.read``).
"""

import os
import threading
import time

try:
    from ..Dol import dolfile
    from ..GameOptions import game_options
    from ..Roster import datfile
    from . import block as B, check as K, link as L, teams as T
except ImportError:
    from Dol import dolfile
    from GameOptions import game_options
    from Roster import datfile
    from AutoPicker import block as B, check as K, link as L, teams as T

TIMEOUT = 30.0                               # a pick takes about 3 s
POLL = 0.02


def open_game(output_dir: str):
    """``(DolImage, DatFile or None)`` of the output game."""
    dol_path, dat_path = os.path.join(output_dir, 'main.dol'), os.path.join(output_dir, 'dt_na.dat')
    with open(dol_path, 'rb') as f:
        image = dolfile.DolImage(f.read())
    return image, datfile.DatFile(dat_path) if os.path.isfile(dat_path) else None


class Picker:
    def __init__(self, link: L.Link, output_dir: str, miis=None):
        self.link, self.output_dir, self.miis = link, output_dir, miis or (lambda: [])
        self._stamp, self._image, self._game = None, None, None
        self._lock = threading.Lock()        # game() is called from the GUI and from the session's thread

    def game(self):
        """``(image, K.Game)`` of the output game; read again when ``main.dol`` changed on disk."""
        path = os.path.join(self.output_dir, 'main.dol')
        try:
            stat = os.stat(path)
        except OSError as exc:
            raise L.LinkError(f'{path} is missing') from exc
        stamp = (stat.st_mtime_ns, stat.st_size)
        with self._lock:
            if stamp != self._stamp:
                try:
                    image, dat = open_game(self.output_dir)
                    self._image, self._game = image, L.game_facts(image, dat)
                except (OSError, ValueError, RuntimeError) as exc:
                    raise L.LinkError(f'the output game cannot be read ({exc})') from exc
                self._stamp = stamp
            return self._image, self._game

    def check(self, match: T.Match) -> K.Verdict:
        """The start check: the output game, the running game, then the match."""
        try:
            image, game = self.game()
        except L.LinkError as exc:
            return K.Verdict([str(exc)])
        if not game_options.is_on(image, game_options.TEAM_PICKER_KEY):
            return K.Verdict(['the game option "Auto team picker" is off in the output game'])
        if game.picker_outdated:
            return K.Verdict(['the team picker in the output game is from an older version of the tool: update '
                              'it (the Team Picker tab\'s button, or --game-options --on team_picker), deploy the '
                              'files and restart the game'])
        try:
            self.link.connect()
            if not self.link.is_sluggers():
                return K.Verdict(['the game running in Dolphin is not Mario Super Sluggers (US)'])
            self.link.block()
            if not self.link.same_build(image):
                return K.Verdict(['the game running in Dolphin is not the current output game: deploy the '
                                      'patched files and restart the game (and keep Gecko codes off)'])
            if self.link.armed():
                return K.Verdict(['a pick is still running'])
            if not self.link.on_main_menu():
                return K.Verdict(['the game is not on the main menu'])
        except L.LinkError as exc:
            return K.Verdict([str(exc)])
        miis = self.miis()
        refusals = K.refusals(match, game, miis)
        return K.Verdict(refusals, [] if refusals else K.notes(match, game, miis))

    def send(self, match: T.Match) -> K.Verdict:
        """Check ``match`` and, when nothing refuses it, arm the hooks with it."""
        verdict = self.check(match)
        if verdict.ok:
            try:
                self.link.send(K.matchup(match, self.game()[1], self.miis()))
            except (L.LinkError, B.BlockError) as exc:
                self._disarm()
                return K.Verdict([str(exc)])
        return verdict

    def beep(self) -> None:
        """The game's "refused" sound, when the running game can play it now: it is the current build, idle on
        the main menu, with no pick running. Never raises."""
        try:
            image, _game = self.game()
            link = self.link
            link.connect()
            if (link.is_sluggers() and link.block() and link.same_build(image) and not link.armed()
                    and link.on_main_menu()):
                link.beep()
        except L.LinkError:
            pass

    def _disarm(self) -> None:
        try:
            self.link.disarm()
        except L.LinkError:
            pass

    def wait(self, timeout: float = TIMEOUT, on_stage=None, clock=time.monotonic, sleep=time.sleep):
        """Follow a sent pick: ``on_stage(status)`` for each new stage; returns the final status
        (``block.FINAL``), or None after calling the pick off (no progress to the end within ``timeout``, or the
        game went away)."""
        end, last = clock() + timeout, None
        try:
            while clock() < end:
                status = self.link.status()
                if status != last:
                    last = status
                    if on_stage is not None:
                        on_stage(status)
                if status in B.FINAL:
                    return status
                sleep(POLL)
        except L.LinkError:
            return None
        self._disarm()
        return None
