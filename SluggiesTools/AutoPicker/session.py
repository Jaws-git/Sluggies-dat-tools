"""The auto team picker's background session: one thread that owns every access to the running game.

It watches where the game is, listens for the hotkey and sends matches, and reports what happens as events
(``emit(name, payload)``, called on the session's thread). No Dear PyGui.

Where the game is (``state``), looked up every ``GAME_POLL`` seconds only, so a running match pays next to
nothing for it:

  NO_GAME    no Dolphin with a running game
  NO_PICKER  a game without the team picker's hooks (or not this game at all)
  MENU       a main menu screen is open: a match can be sent
  AWAY       anything else: other menus, the Begin Screen, a match

**The hotkey is live only in MENU** (and while Dolphin's window is in front): outside it the keys are not even
polled, so nothing is read from the keyboard during a match. Listening comes back by itself when the game
returns to the main menu or a new game is started. The same slow look-up tells when a sent match is over
(``match_over``: the game came back to the main menu after a pick had reached its end; its payload tells
whether "Begin" was confirmed, so the match was played and not backed out of), which the matchday queue builds
on.

Events: ``('state', state)``; ``('verdict', (kind, Verdict))`` for a check or a refused / accepted send
(``kind``: 'check', 'send', 'hotkey'); ``('stage', status)`` while a pick runs; ``('picked', final status or
None)``; ``('match_over', played)``; ``('error', text)``.
"""

import threading
import time

try:
    from . import block as B, check as K, hotkey as H, link as L
except ImportError:
    from AutoPicker import block as B, check as K, hotkey as H, link as L

NO_GAME, NO_PICKER, MENU, AWAY = 'no_game', 'no_picker', 'menu', 'away'
STATE_TEXT = {NO_GAME: 'No game is running in Dolphin.',
              NO_PICKER: 'The running game has no team picker (enable it, deploy, restart the game).',
              MENU: 'The game is on the main menu: ready to send.',
              AWAY: 'The game is not on the main menu (hotkey paused).'}
GAME_POLL = 2.0                  # seconds between looks at where the game is
KEY_POLL = 0.01                  # seconds between key polls while the hotkey is live
IDLE_POLL = 0.1                  # the loop's pace while it is not


class Session:
    def __init__(self, picker, emit, pressed=None, foreground_pid=None, target_pid=None, clock=time.monotonic):
        self.picker, self.emit, self.clock = picker, emit, clock
        self.pressed, self.foreground_pid, self.target_pid = pressed, foreground_pid, target_pid
        self._lock = threading.Lock()
        self._hotkey, self._listening, self._match = None, False, None       # the tab's current choices
        self._requests = []
        self._stop = threading.Event()
        self._thread = None
        self.state = None
        self.picked = False                  # a pick reached its end and the game has not been back on the menu
        self._next_look = 0.0
        self._edge = H.Edge()

    # ---- from the GUI thread ----
    def configure(self, hotkey, listening: bool, match) -> None:
        """What a hotkey press sends: ``match`` is a ``teams.Match``, or the text why there is none."""
        with self._lock:
            self._hotkey, self._listening, self._match = hotkey, bool(listening), match

    def request(self, kind: str, match) -> None:
        """Ask for a 'check' or a 'send' of ``match`` (a ``teams.Match`` or the text why there is none)."""
        with self._lock:
            self._requests.append((kind, match))

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name='team-picker-session')
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)
        self._thread = None

    # ---- on the session's thread ----
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                live = self.step()
            except Exception as exc:         # the thread must outlive one bad step
                self.emit('error', f'{type(exc).__name__}: {exc}')
                live = False
            time.sleep(KEY_POLL if live else IDLE_POLL)

    def look(self) -> str:
        """Where the game is now."""
        link = self.picker.link
        try:
            link.connect()
        except L.LinkError:
            return NO_GAME
        try:
            if not link.is_sluggers():
                return NO_PICKER
            link.block()
        except L.LinkError:
            return NO_PICKER
        return MENU if link.on_main_menu() else AWAY

    def _set_state(self, state: str) -> None:
        if state == self.state:
            return
        self.state = state
        self.emit('state', state)
        if state == MENU and self.picked:
            self.picked = False
            try:
                played = self.picker.link.status() == B.MATCH_STARTED
            except L.LinkError:
                played = False
            self.emit('match_over', played)
        if state in (NO_GAME, NO_PICKER):
            self.picked = False              # the game was closed: nothing to come back from

    def step(self) -> bool:
        """One turn of the loop; True while the hotkey is live (the caller then polls fast)."""
        with self._lock:
            requests, self._requests = self._requests, []
            hotkey, listening, match = self._hotkey, self._listening, self._match
        for kind, wanted in requests:
            self._act(kind, wanted)
        now = self.clock()
        if requests or now >= self._next_look:
            self._set_state(self.look())
            self._next_look = self.clock() + GAME_POLL
        live = bool(listening and hotkey is not None and self.state == MENU and self.pressed is not None)
        if not live:
            self._edge = H.Edge()            # a key held while paused does not fire when listening comes back
            return False
        target = self.target_pid() if self.target_pid is not None else 0
        active = bool(target) and self.foreground_pid() == target
        if self._edge.step(hotkey, self.pressed, active):
            self._act('hotkey', match)
            self._set_state(self.look())
            self._next_look = self.clock() + GAME_POLL
        return True

    def _act(self, kind: str, match) -> None:
        if isinstance(match, str) or match is None:
            self.emit('verdict', (kind, K.Verdict([match or 'no match is set up'])))
            if kind != 'check':
                self.picker.beep()
            return
        if kind == 'check':
            self.emit('verdict', (kind, self.picker.check(match)))
            return
        verdict = self.picker.send(match)
        self.emit('verdict', (kind, verdict))
        if not verdict.ok:
            self.picker.beep()               # the user is looking at the game: its own "refused" sound
            return
        final = self.picker.wait(on_stage=lambda status: self.emit('stage', status))
        if final in B.FINAL:
            self.picked = True
        self.emit('picked', final)
