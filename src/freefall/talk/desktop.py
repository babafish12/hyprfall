"""One request's hands and eyes: run a step on the real desktop, look again.

Every step passes hyprfall's safety gate. The gate judges a click by what it
lands on. There is no element table on Linux, so Claude names the target
(`Step.on`) and that is what the gate and the user get to see. Whether a step
the gate stops at becomes a question is up to the user (consent.py).

The user can take the mouse at any time. Hyprfall then waits until their hands
are still, looks again and goes on. While it only waits for something slow, they
use the computer as they like, go to another window or lock the screen. Esc ends
the request for good: nothing more is clicked or typed, whatever Claude sends.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import re
import time
from dataclasses import dataclass, field, replace
from typing import Awaitable, Callable, Iterator

from PIL import Image, ImageChops

from .. import _hyprland as hypr
from ..act.executor import Executor
from ..act.interrupt import UserInputMonitor
from ..act.interrupt_linux import modifiers_down
from ..act.open_linux import OpenError, open_target
from ..act.events import OSEvent
from ..act.mapping import Mapping
from ..capture.gate import diff_score, encode_jpeg, thumbnail
from ..clock import SessionClock
from ..commands import Command, Rejected, parse_line
from ..config import Config
from ..safety.gate import SafetyGate, Verdict
from ..safety.killswitch import KillSwitch
from ..types import DisplayGeometry, Frame
from . import consent
from .desk import has_own_guard, theirs
from .desk import kind as desk_kind
from .lines import VERBS, Clear, Mark, Show, Step
from .open_windows import title

TOOK_OVER = "the user took over with the mouse or keyboard"
ESCAPE = "the user pressed Esc"
KEY_ESCAPE = 53  # as interrupt_linux.py passes it on
MAX_ON_CHARS = 200
JPEG_QUALITY = 75
# Steps that do no harm if the sentence goes on differently from what it seemed.
_EARLY = re.compile(r"(?i)open\b|desk (?:workspace|focus)\b")
SETTLE_FIRST_S = 0.1
SETTLE_POLL_S = 0.07
# How long a step may take until something shows, and how long the screen has
# to stand still after that. A page needs a moment before anything of it comes.
SHOWS_WITHIN_S = {"open": 2.5, "press": 1.2, "click": 1.0, "double": 1.5, "": 3.0}
STILL_S = 0.21
# A link that lights up under the pointer, a tab that starts to spin: that is
# not yet what the click was for. Then it has to stand still for longer.
SMALL_DIFF, STILL_SMALL_S = 0.35, 0.45
SETTLE_MAX_S = 6.0
SETTLE_SOON_S = 1.5  # the same after a wait, in which it had time enough, and when they have said something
# A page that comes later than that is noticed while Claude is still thinking.
WATCH_EVERY_S, LATE_DIFF = 0.1, 0.5
NOTE_HEIGHT = 70  # the top of the monitor, where hyprfall's own note comes and goes
# While it only waits: how often it looks for itself, and how many times in a
# row nothing may move once something has happened. That grows every time Claude
# then goes on waiting. An installation pauses all the time, and a conversation
# has room for only so many pictures.
GLIMPSE_EVERY_S = 1.0
RESTS = (1, 3, 5, 8, 12, 15)
DEAD_LOOKS = 5  # a step of which nothing at all is to be seen in so many has done nothing
# How much looks clearly different then, in the monitor's own pixels. A cursor
# that blinks and the pointer come to 280, the least that a command leaves
# behind, a new prompt, to 440. A percentage that counts comes to 80.
MOVES, HAPPENS = 60, 360
BLANK_MAX_S = 2.0  # how long a page may stay empty before that is how it looks
BLANK = 6  # grey levels between the darkest and the brightest spot of an empty page
TOOLBARS = 150  # what a browser has above the page
# What a browser calls a page of which it knows nothing yet.
_NO_TITLE = re.compile(r"(?i)(?:untitled|ohne titel|unbenannt|sans titre|new tab|neuer tab|about:blank)\b")
# A hand that just let go of the key, the mouse or a question is still moving.
QUIET_S = 0.35
HANDS_OFF_S = 0.8  # after a click or a key of their own: they may not be done
QUIET_MAX_S = 45.0  # this long at it, and they have taken over
PATIENCE_S = 3.0  # the same when nothing was run: then the picture is taken while they work
BACK_S = 1.5  # how long the question may take to vanish from the screen
HEAR_OUT_S = 2.0  # so long what sends, deletes or pays waits for somebody who is speaking right then
AROUND = (90, 30)  # what has to look the same around a click the user agreed to
SETTLED_DIFF = 0.25  # mean difference of two small grey pictures; a blinking cursor stays below
CHANGED_DIFF = 0.02
POPUP_DIFF = 1.0  # the same: a small popup stays below, a dialog or another window does not
POPUP_MAX_S = 3.5  # one that is up for longer is there to stay
# The longest edge and the most visual tokens of a picture that Claude gets as
# it is. A bigger one is made smaller on the way, and every coordinate is off:
# https://platform.claude.com/docs/en/build-with-claude/vision-coordinates
PICTURE_LIMITS, PICTURE_LIMITS_BEFORE_4_7 = (2576, 4784), (1568, 1568)
# What a wide monitor may get on its own. Measured on 3840x1200: with 1280
# pixels small print cannot be read, with 2040 it can, and with 2560 every
# answer takes a second longer.
QUICK_TOKENS = 1700
KEYBOARD_VERBS = {"type", "press", "hold"}
SAID_MORE = "the person has said something new"
NOT_NOW = f"not run, {SAID_MORE}"

# "delete" is Backspace in hyprfall's own key names (a Mac keyboard). Here it
# is the key with that word on it.
_DELETE_KEY = re.compile(r"(?i)^(\s*(?:press|hold|release)\b.*?)\bdelete\b")

# German names the gate's own word lists do not have.
_ASKS = re.compile(
    r"(?i)passwor[dt]|kennwort|passcode|\bpin\b|kündig|formatier|zurücksetz|deinstallier|überschreib|"
    r"\bersetzen\b|herunterfahr|neu ?start|\bposten\b|\bbuchen|bestell|abonnier|leeren\b|"
    r"kontonummer|\biban\b"
)
_DISCARDS = re.compile(
    r"(?i)verw[ei]rf|discard|(?:don.?t|without|not) sav|(?:nicht|ohne)\b.{0,12}speicher|speicher\w*\b.{0,15}\bnicht"
)
_SEARCH_WORDS = (
    r"such|search|adress(?:leiste|zeile|feld)|address bar|\burl\b|omnibox|launcher|spotlight|"
    r"schnellstart|seitenzahl|find bar|filter"
)
_SEARCH = re.compile(rf"(?i){_SEARCH_WORDS}")
_DOCUMENT = re.compile(r"(?i)textdokument|dokument|document|editor|notiz|\bnotes?\b")
_TERMINAL = re.compile(r"(?i)terminal|konsole|shell|\bbash\b|\bzsh\b|kitty|command line|befehlszeile|\bprompt\b")
_WRITES = re.compile(rf"(?i)feld|field|text|editor|eingabe|input|zelle|cell|{_SEARCH_WORDS}")


@dataclass(frozen=True)
class View:
    """One monitor as the user sees it, with the window in front and the
    desktop's own surfaces that are up (bar, popups)."""

    display: DisplayGeometry
    image: Image.Image
    front: str | None = None
    layers: frozenset[str] = frozenset()


@dataclass
class Seen:
    """What a `look` brought: the picture, enlarged parts, and what to say about it."""

    frame: Frame
    zooms: list[bytes] = field(default_factory=list)
    changed: bool = True
    still: bool = True  # False: it kept moving, as a video does
    waited: float = 0.0  # so many seconds before that, for something slow
    locked: bool = False  # nothing was to be seen: the lock screen was up all the time
    about: str = ""  # what Claude has to know of the window it waits for, if that is out of sight


def picture_edge(display: DisplayGeometry, max_edge: int, model: str) -> int:
    """The longest edge of a screenshot of this monitor. `max_edge` is meant
    for one 1920 wide; a wider one gets more, so that its text can be read."""
    long, short = max(display.width_pt, display.height_pt), min(display.width_pt, display.height_pt)
    version = re.search(r"-(\d{1,2})(?:-(\d{1,2}))?(?!\d)", model)
    old = version is not None and (int(version[1]), int(version[2] or 0)) < (4, 7)
    most, tokens = PICTURE_LIMITS_BEFORE_4_7 if old else PICTURE_LIMITS

    def cost(edge: int) -> int:
        return math.ceil(edge / 28) * math.ceil(edge * short / long / 28)

    edge = round(max_edge * max(1.0, long / 1920))
    while edge > max_edge and cost(edge) > QUICK_TOKENS:
        edge -= 1
    while math.ceil(edge / 28) * 28 > most or cost(edge) > tokens:
        edge -= 1
    return edge


def look_at(screen, cfg: Config) -> View:
    from ..capture import displays

    display, front, layers = displays.pick_display(cfg.display), _front(), _layers()
    image = screen.grab(display, picture_edge(display, cfg.max_edge, cfg.talk_model))
    return View(display, image, front, layers)


def where(window: dict, cfg: Config) -> tuple[DisplayGeometry, int] | None:
    """The monitor this window is on, unless they want hyprfall to see only
    a certain one."""
    from ..capture import displays

    if cfg.display:
        return None
    try:
        (x, y), (w, h) = window["at"], window["size"]
        found = displays.display_at(x + w / 2, y + h / 2, displays.list_displays())
    except (KeyError, TypeError, ValueError, RuntimeError):
        return None
    return (found, picture_edge(found, cfg.max_edge, cfg.talk_model)) if found is not None else None


def without_popup(pressed: View | None, released: View | None) -> View | None:
    """What was in front of the user when they let go of the key. Some
    desktops show a popup when the microphone goes on. If that is all that
    changed since the key went down, the picture from then is the better one."""
    if pressed is None or released is None:
        return released
    if released.layers - pressed.layers and released.display == pressed.display:
        if diff_score(thumbnail(pressed.image), thumbnail(released.image)) < POPUP_DIFF:
            return pressed
    return replace(released, layers=pressed.layers)


SMALL_MARK = 90  # picture pixels: around less than that Claude can be a row or a column off


@dataclass(frozen=True)
class Closer:
    """An enlarged part of the picture."""

    jpeg: bytes
    width: int
    height: int
    x: int
    y: int
    zoom: float

    def moved(self, mark: Mark, at: tuple[float, ...]) -> Mark:
        """`mark` around (or, for an arrow, to) the box `at` in this part."""
        x, y, w, h = (v / self.zoom for v in at)
        x, y = x + self.x, y + self.y
        if mark.kind == "arrow":
            dx, dy = x + w / 2 - mark.at[2], y + h / 2 - mark.at[3]
            return replace(mark, at=(mark.at[0] + dx, mark.at[1] + dy, mark.at[2] + dx, mark.at[3] + dy))
        return replace(mark, at=(x - MARK_ROOM, y - MARK_ROOM, w + 2 * MARK_ROOM, h + 2 * MARK_ROOM))


MARK_ROOM = 3  # picture pixels between the target and the line around it


class Stir:
    """What happens while a request only waits, on the screen or in a title. To
    and fro, as a cursor blinks, is rest as well."""

    def __init__(self, before, differs: Callable[..., float]):
        self._differs = differs  # how much two of them do, as MOVES and HAPPENS count it
        self._seen = 0
        self.start(before)

    def start(self, before) -> None:
        """Whatever looks different from this has happened."""
        self._looks = [before]  # and what it has looked like of late
        self._happened, self._rests = False, 0  # so many times in a row nothing has moved

    def see(self, now) -> None:
        self._seen, self._rests = self._seen + 1, self._rests + 1
        if all(self._differs(look, now) >= MOVES for look in self._looks):
            self._rests, self._looks = 0, [self._looks[0], *self._looks[1:][-3:], now]
        self._happened = self._differs(self._looks[0], now) >= HAPPENS

    def over(self, rests: int) -> bool:
        """Something has happened, and then so many times nothing more."""
        return self._happened and self._rests >= rests

    @property
    def dead(self) -> bool:
        """For so long nothing has moved but, at the most, a cursor."""
        return self._seen > DEAD_LOOKS and not self._happened and len(self._looks) < 3


Confirm = Callable[[Command, Verdict, str], Awaitable[bool]]
Review = Callable[[str, float], Awaitable[bool]]
HELD_BACK = "the person has stopped it. Do not try another way; say so in done"
LEAVE_THEM = (
    "Leave their window in front: look again, or say in done what the title tells you. Bring the other one to the "
    "front only if the next step of the request needs it."
)
THEIRS = "they are working in the window in front: bring yours to the front first, or click where this belongs"


async def _wait(what: str, seconds: float) -> bool:
    await asyncio.sleep(seconds)
    return True


def target_elements(cmd: Command, on: str) -> list[dict]:
    """What a key press reaches, as an element the gate can judge: Return
    sends a chat message but only searches from a search field."""
    if not on or cmd.verb not in KEYBOARD_VERBS:
        return []
    if _SEARCH.search(on):
        return [{"role": "AXSearchField", "title": on}]
    if _DOCUMENT.search(on):
        return [{"role": "AXTextArea", "title": on}]
    if re.search(r"(?i)\b(?:button|knopf|schaltfläche|taste)\b", on):
        return [{"role": "AXButton", "title": on}]
    return [{"role": "AXTextField", "title": on}]


def linux_line(line: str) -> str:
    return _DELETE_KEY.sub(lambda m: m.group(1) + "del", line)


class Desktop:
    def __init__(
        self,
        *,
        display: DisplayGeometry,
        screen,  # .grab(display, max_edge) -> PIL image
        backend,  # .post(OSEvent), .close()
        confirm: Confirm,
        clear: Callable[[], None] = lambda: None,  # take hyprfall's own note off the screen
        working: Callable[[], None] = lambda: None,  # it may be up again: nothing is looked at now
        hide: Callable[[], Awaitable[None]] | None = None,  # hyprfall's text and drawings, before a picture or a click
        draw: Callable[[str, tuple[float, ...], str], None] = lambda kind, at, text: (
            None
        ),  # in the monitor's own pixels
        desk: Callable[[str], Awaitable] | None = None,  # tell the window manager; .problem, .what
        trace: Callable[[str], None] = lambda line: None,  # what runs, for whoever is watching
        max_edge: int = 1280,
        gate: SafetyGate | None = None,
        killswitch: KillSwitch | None = None,
        asks: dict[str, str] | None = None,  # kind of step (consent.KINDS) -> never | unless_said | always
        stops_on_touch: bool = False,  # any use of the mouse or keyboard ends the request
        where: Callable[[dict], tuple[DisplayGeometry, int] | None] = lambda window: None,
        review_s: float = 0.0,  # a pause before what sends or deletes without a question; 0 = none
        review: Review = _wait,
        announce: Callable[[Command, str], str] = lambda cmd, on: on,  # what `review` is to say about it
        draws: Callable[[], bool] = lambda: True,  # whether anything drawn can be seen
        resting: Callable[[], None] = lambda: None,  # it only waits for a while: everything may be up again
    ):
        """`where(window)`: the monitor it is on and the longest edge of a
        picture of that one; None to stay with `display`. `review(text, seconds)`
        shows what is about to happen for that long; False when they do not want
        it. It is cancelled when they take the mouse or stop the request."""
        self.words: list[str] = []  # what the user has said that this is about, the newest last
        self.asides: list[str] = []  # which of these may have been for somebody else
        self.display = display
        self.screen = screen
        self.backend = backend
        self.max_edge = max_edge
        self.killswitch = killswitch or KillSwitch()
        self.clock = SessionClock()
        self.executor = Executor(backend, self.clock, self.killswitch, live=True)
        self.executor.user_event_count = lambda: self._touches
        self.gate = gate or SafetyGate(None, platform="linux")
        self.gate.live = True
        self.gate.confirm = self._ask
        self.asks = asks or {}
        self._confirm = confirm
        self._clear, self._working = clear, working
        self._hide, self._draw, self._desk = hide, draw, desk
        self.early = False  # what does no harm may run while they are still speaking
        self._trace = trace
        self._reviewing = False
        self.asking = False  # a question to the user is open
        self._lost = ""  # why a step does not run although it may
        self._on = ""
        self.monitor: UserInputMonitor | None = None
        self._stops_on_touch, self._where = stops_on_touch, where
        self._review_s, self._review, self._announce = review_s, review, announce
        self._careful = False  # this step had its pause: their hand on the mouse still stops it
        self._elsewhere = False  # on another monitor since the last look
        self._draws, self._resting = draws, resting
        self.waiting = False  # for something slow
        self._waited = False  # and nothing was run since
        self.unwatched = False  # nobody has minded the screen since the last picture
        self._pauses = 0  # so often in a row a wait ended early, and it was not the end yet
        self._mine: dict | None = None  # the window it works in, as it was then
        self._inputs = self._inputs_then = 0  # how often they have used the mouse or the keyboard
        self._locked = False  # it waits, and the lock screen is up
        self._armed = False  # the user's input counts from now on
        self._touches = 0  # clicks and keys of theirs
        self._moved = self._touched = False  # since the last look: the pointer, and anything that can change the screen
        self._held = False  # the user is speaking: nothing runs
        self._by_voice = False  # and only that: they are not at the key or in the box
        self.speaking = False  # somebody is, and it is not known yet whether that changes anything
        self.void = False  # they said something new: the steps on their way are out of date
        self.frame: Frame | None = None
        self._image: Image.Image | None = None  # what Claude has seen last
        self._thumb: Image.Image | None = None
        self._usual: frozenset[str] = frozenset()  # the desktop's surfaces that are no passing popup
        self._window: str | None = None  # the window in front, as last seen
        self._zooms: list[bytes] = []
        self.last = ""  # the last step that can have changed something
        self.done: list[str] = []  # what ran, for the next conversation's history

    # --- the user

    def watch(self, monitor: UserInputMonitor) -> None:
        """Mind the user's own mouse and keyboard. The monitor's thread calls in."""
        self.monitor = monitor
        monitor.on_user_input = self._user_input

    def _user_input(self, kind: str, keycode: int | None, at: float) -> None:
        if self.killswitch.stopped:
            return
        self._inputs += 1
        if self.asking or self._held and not self._by_voice or self._locked:
            return  # they answer, are at the key or in the box, or unlock the screen; Esc twice still stops
        if keycode == KEY_ESCAPE:
            self.stop(ESCAPE)
        elif self._armed and self._stops_on_touch and not self._waited:
            self.stop(TOOK_OVER)
        elif kind in ("mouse_move", "mouse_drag"):
            self._moved = True
        elif self._armed:
            self._touches += 1
            self._touched = True
        if self._armed:
            self._trace(f"the user's own {kind}")  # what it was, never which key

    def hold(self, voice: bool = False) -> None:
        """The user speaks: whatever is next waits. Unless it is only their
        `voice`, their hands are at the key or in the box, and that is no use of
        the computer."""
        self._by_voice = voice and (self._by_voice or not self._held)
        self._held = True

    def go_on(self) -> None:
        if not self._by_voice:
            self._touched = self._moved = False
        self._held = self._by_voice = False

    async def nobody_speaks(self) -> None:
        """Until they are silent, or what they say makes the steps so far void."""
        while self._held and not self.void and not self.killswitch.stopped:
            await asyncio.sleep(0.02)

    @property
    def waits_for_user(self) -> bool:
        return self.asking or self._reviewing or self._held or self._touched

    async def _hands_off(self, step: bool = True, early: bool = False, patient: bool = True) -> str | None:
        """Wait until the user's hands are still and nobody speaks. A key they
        keep holding would turn everything typed into shortcuts. Why the step
        must not run after all, or None. Not `patient`: nothing was run, so they
        may be at work, and it goes on all the same after a moment."""
        monitor, deadline = self.monitor, time.monotonic() + (QUIET_MAX_S if patient else PATIENCE_S)
        while not self.killswitch.stopped and not (step and self.void):
            quiet = HANDS_OFF_S if self._touched else QUIET_S
            busy = monitor is not None and (monitor.idle_for() < quiet or modifiers_down(monitor))
            if not busy and (not self._held or early):
                break
            if time.monotonic() > deadline and not self._held:
                if patient:
                    self.stop(TOOK_OVER)
                break
            await asyncio.sleep(0.03)
        self._armed, self._moved = True, False
        if self.killswitch.stopped:
            return "stopped"
        if self.void:
            return NOT_NOW
        if step and hypr.locked():
            return "not run, the screen was locked"
        return "not run, the person has used the mouse or the keyboard in between" if self._touched else None

    def stop(self, reason: str) -> None:
        self.killswitch.trigger(reason)

    @property
    def _surely(self) -> list[str]:
        """Their words without what may have been for somebody else."""
        return [words for words in self.words if words not in self.asides]

    def _must_ask(self, kind: str, on: str) -> bool:
        """What was said aside can take a yes back, but never give one."""
        setting = self.asks.get("close" if kind == "discard" else kind, "unless_said")
        return any(consent.must_ask(setting, kind, on, words) for words in (self._surely, self.words))

    async def _ask(self, cmd: Command, verdict: Verdict) -> bool:
        kind = consent.kind_of(self._on, verdict.reason, self._surely)
        if not self._must_ask(kind, self._on):
            return await self._reviewed(cmd, kind)
        self._clear()
        await asyncio.sleep(0.15)  # what the last step did is on the screen
        front, pointer, before = _front(), hypr.cursor(), await self._grab()
        self.asking = True  # the answer is not a takeover
        try:
            ok = await self._confirm(cmd, verdict, self._on)
            self.void = self.void and not ok  # whatever was said while it was open: the yes is for this step
        finally:
            self.asking = self._touched = False
            await self._hands_off()
        self._trace(f"asked about {cmd.verb} on {self._on!r} ({kind}): {'yes' if ok else 'no'}")
        if not ok or self.killswitch.stopped:
            return ok
        await self._hear_out(cmd, kind)  # "ja", and at once "nein, doch nicht"
        there = self.void or await self._as_before(cmd, front, pointer, before)
        if self.void:
            self._lost = SAID_MORE
        elif not there:
            self._lost = "the screen changed while the question was open"
        return not self._lost

    def _is_final(self, cmd: Command, kind: str) -> bool:
        return consent.is_final(kind, cmd.args.get("text", self.gate.typed_line if kind == "terminal" else None))

    async def _hear_out(self, cmd: Command, kind: str) -> None:
        """Somebody is speaking right before a step that cannot be taken back,
        and it can be a no. For a moment only: it may as well be a film."""
        if kind == "pay" or self._is_final(cmd, kind):
            until = time.monotonic() + HEAR_OUT_S
            while self.speaking and not self.void and not self.killswitch.stopped and time.monotonic() < until:
                await asyncio.sleep(0.02)
        await self.nobody_speaks()

    async def _reviewed(self, cmd: Command, kind: str) -> bool:
        """Whether a step may run that asks nothing."""
        if self._review_s > 0 and self._is_final(cmd, kind) and not await self._let_pass(cmd, kind):
            return False
        await self._hear_out(cmd, kind)
        if self.void:
            self._lost = SAID_MORE
        return not self.void

    async def _let_pass(self, cmd: Command, kind: str) -> bool:
        """The pause before a step that sends or deletes, for those who want
        one. Whether it may run: Esc and "stop" end the request, a hand on the
        mouse or the keyboard keeps just this step from running, and so does
        anything they say instead."""
        self._clear()
        await asyncio.sleep(0.15)  # what the last step did is on the screen
        front, before, ok = _front(), await self._grab(), False
        self._moved = False
        self._reviewing = True
        showing = asyncio.create_task(self._review(self._announce(cmd, self._on), self._review_s))
        try:
            while not (self.killswitch.stopped or self.void or self._moved or self._touched):
                if showing.done() and not self._held:
                    ok = showing.result()
                    break
                await asyncio.sleep(0.02)
        finally:
            self._reviewing = False
            showing.cancel()
            await asyncio.wait([showing])
        there = ok and await self._still_there(cmd, front, before)
        if self.void:
            self._lost = SAID_MORE
        elif not ok or self._moved or self._touched:
            self._lost = HELD_BACK
        elif not there:
            self._lost = "the screen changed in the pause before it"
        self._careful = not self._lost
        self._trace(
            f"a pause before {cmd.verb} on {self._on!r} ({kind}): {'went on' if self._careful else 'held back'}"
        )
        return self._careful

    async def _still_there(self, cmd: Command, front: str | None, before: Image.Image) -> bool:
        """Whether the same window is in front and the place of the click looks
        as it did, a moment from now at the latest."""
        deadline = time.monotonic() + BACK_S
        while _front() != front or not same_place(before, await self._grab(), cmd):
            if time.monotonic() > deadline:
                return False
            await asyncio.sleep(0.05)
        return True

    async def _as_before(
        self, cmd: Command, front: str | None, pointer: tuple[float, float], before: Image.Image
    ) -> bool:
        """The user said yes to what was on the screen when they were asked.
        Whether that is back, a moment after the question is gone."""
        if front is not None:
            try:
                hypr.focus_window(front)
            except hypr.HyprlandError:  # it was closed meanwhile
                return False
        self.backend.post(OSEvent("mouse_move", *pointer))  # what it hovers over is lit up again
        return await self._still_there(cmd, front, before)

    async def _pause(self, seconds: float) -> None:
        """A `wait` that a stop cuts short, and anything they say."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0 and not self.void and not self.killswitch.stopped:
            await asyncio.sleep(min(left, 0.05))

    # --- eyes

    def saw(self, view: View) -> Frame:
        """Go by this picture from now on."""
        frame, front = self._keep(view.image), _in_front()
        self._usual, self._window = view.layers, view.front
        self._mine = front if front is not None and front["address"] == view.front else None
        return frame

    async def look(self, wait: float = 0.0, up_to: float = math.inf) -> Seen:
        """The screen, once what the last step did is there and at rest. `wait`:
        for something slow, in so many seconds or once it has happened. The lock
        screen is not looked at: it waits until that is gone, or `up_to`."""
        waited, locked = await self._sit_out(wait, up_to) if wait > 0 else 0.0, False
        if self._held:
            self._resting()  # what they write in may be hidden still
        await self._hands_off(step=False, patient=not waited and self.last != "")
        while not self.killswitch.stopped and (locked := hypr.locked()) and waited < up_to:
            waited += await self._sit_out(0.0, up_to - waited)
        if self.killswitch.stopped or locked:
            return Seen(self.frame, changed=False, waited=waited, locked=locked)
        self._clear()
        self._touched = False
        before, last, t0 = self._thumb, self.last, time.monotonic()
        began, most = t0 - waited, SETTLE_MAX_S
        if self.void and not last:  # it looks because of their words: nothing on the screen comes from those
            last, most = "words", SETTLE_SOON_S
        shows_by, deadline = began + SHOWS_WITHIN_S.get(last, 0.3), max(t0 + SETTLE_SOON_S, began + most)
        await asyncio.sleep(SETTLE_FIRST_S)
        untitled, image = _untitled(), await self._grab()
        small, still_since, blank_until = thumbnail(image), time.monotonic(), None
        while (now := time.monotonic()) < deadline and not self.killswitch.stopped:
            differs = 255.0 if before is None else diff_score(before, small)
            shown = differs >= CHANGED_DIFF
            still = STILL_S if differs >= SMALL_DIFF or last not in SHOWS_WITHIN_S else STILL_SMALL_S
            if (shown or now >= shows_by) and now - still_since >= still:
                if last not in ("open", "press", "click") or not (untitled or shown and self._blank(image)):
                    break
                blank_until = blank_until or now + BLANK_MAX_S
                if now >= blank_until:
                    break
            await asyncio.sleep(SETTLE_POLL_S)
            untitled, image = _untitled(), await self._grab()
            earlier, small = small, thumbnail(image)
            if diff_score(earlier, small) >= SETTLED_DIFF:
                still_since = time.monotonic()
        changed = before is None or diff_score(before, small) >= CHANGED_DIFF
        zooms, self._zooms, self.last = self._zooms, [], ""
        frame, self._elsewhere = self._keep(image), False
        out_of_sight, self._usual = self._where_they_are(), self._usual | _layers()
        after = f" after {waited:.0f} s" if waited else ""
        self._trace(f"look{after}: {time.monotonic() - t0:.2f} s{'' if changed else ', nothing new'}")
        if self._held:
            self._resting()  # they have begun to write since
        else:
            self._working()
        about, self.unwatched = out_of_sight if waited else "", waited > 0
        return Seen(frame, zooms, changed, still=now < deadline, waited=waited, about=about)

    @property
    def lingers(self) -> bool:
        """Since the last step it has only waited, also while Claude looks in between."""
        return self._waited

    async def _sit_out(self, seconds: float, up_to: float) -> float:
        """Wait for something slow: so long, or until something has happened on
        the screen and is at rest again. While they speak or write it does not
        end by itself, and no picture is taken. Nor while the screen is locked,
        but then it ends after `up_to`. How long it was."""
        start, rests, width = time.monotonic(), RESTS[min(self._pauses, len(RESTS) - 1)], self.display.width_pt
        self._mine = self._mine or _in_front()
        stir = Stir(self._below_note(self._image), lambda one, other: changed_area(one, other, width))
        name = Stir(_title(self._mine), lambda one, other: 0.0 if one == other else math.inf)
        stepped, glimpse_at = self.last != "", start
        self.waiting = self._waited = True
        self._resting()
        try:
            while not self.killswitch.stopped:
                now = time.monotonic()
                over = self.void or not self._held and (now - start >= seconds or stepped and stir.dead)
                if due := now >= glimpse_at:
                    self._locked, glimpse_at = hypr.locked(), now + GLIMPSE_EVERY_S
                if over and not self._locked or self._locked and now - start >= up_to:
                    break
                if due and not self._locked and not self._held and await self._glimpse(stir, name, rests):
                    self._pauses += 1
                    break
                await asyncio.sleep(0.05)
        finally:
            self.waiting = self._locked = False
        return time.monotonic() - start

    async def _glimpse(self, stir: Stir, name: Stir, rests: int) -> bool:
        """Hyprfall looks for itself, with all that it shows on the screen.
        Whether the wait is over. Something of its own that came or went, an
        answer or the box, is no reason, and neither is a page that is still
        empty. That is only known once all of its own is hidden for a moment.
        If they have gone to another window, what moves is their own work, and
        only the title of the one it waits for (`name`) counts, or its end."""
        there = self._mine_now()
        name.see(_title(there))
        if self._have_left(_in_front()):
            return there is None or name.over(rests)
        with contextlib.suppress(OSError, RuntimeError):  # no picture: the next one will do
            now = self._below_note(await self._shot())
            stir.see(now)
            if stir.over(rests):
                known, bare = self._below_note(self._image), await self._grab()
                happened = changed_area(known, self._below_note(bare), self.display.width_pt) >= HAPPENS
                if happened and not self._blank(bare):
                    return True
                stir.start(now)
                self._resting()
        return False

    def _at(self, front: dict | None) -> None:
        """This is the window in front, and it works there."""
        self._mine, self._window, self._inputs_then = front, (front or {}).get("address"), self._inputs

    def _landed(self, surely: bool) -> None:
        """Wherever a step brought us, it works there from now on. If the step
        went nowhere, the window in front may be one they have gone to."""
        front = _in_front()
        if surely or not self._have_left(front):
            self._at(front)

    def _mine_now(self) -> dict | None:
        """The window it works in as it is now, None if it has been closed."""
        try:
            there = hypr.query("clients")  # one behind another in a group is hidden, and there all the same
        except hypr.HyprlandError:
            return self._mine
        return next((window for window in there if window["address"] == (self._mine or {}).get("address")), None)

    def _have_left(self, front: dict | None) -> bool:
        """They have gone to another window themselves, and the one it works in
        is not to be seen on any monitor."""
        mine = (self._mine or {}).get("address")
        if mine in (None, (front or {}).get("address")) or self._inputs == self._inputs_then:
            return False
        try:
            return all(window["address"] != mine for window in hypr.visible_windows())
        except hypr.HyprlandError:
            return False

    def _where_they_are(self) -> str:
        """Take note of the window in front. If they have left the one it works
        in, that stays the one, and this is what Claude has to know about it."""
        if not self._have_left(front := _in_front()):
            self._at(front)
            return ""
        was, now, app = _title(self._mine), self._mine_now(), self._mine.get("class") or "unknown app"
        self._mine, self._window = now or front, (front or {}).get("address")
        about = f"They are working in another window now. The one you wait for, {f'{was!r} ({app})' if was else app},"
        if now is None:
            return f"{about} has been closed. Leave theirs alone."
        renamed = "still the same" if _title(now) == was else f"now {_title(now)!r}"
        return f"{about} is not on the screen. {f'Its title is {renamed}. ' if _title(now) else ''}{LEAVE_THEM}"

    async def changes(self) -> None:
        """Wait until the screen is clearly not what Claude was shown last. Not
        while they speak or write: the box they write in would be gone for every
        picture."""
        shown = thumbnail(self._below_note(self._image))
        while True:
            if self._held:
                self._resting()
            while self._held:
                await asyncio.sleep(0.02)
            if diff_score(shown, thumbnail(self._below_note(await self._grab()))) >= LATE_DIFF:
                return
            await asyncio.sleep(WATCH_EVERY_S)

    def _below_note(self, image: Image.Image) -> Image.Image:
        """That part of it in grey."""
        top = round(NOTE_HEIGHT * image.width / self.display.width_pt)
        return image.crop((0, top, image.width, image.height)).convert("L")

    async def _grab(self) -> Image.Image:
        if self._hide is not None:
            await self._hide()
        return await self._shot()

    async def _shot(self) -> Image.Image:
        return await asyncio.to_thread(self.screen.grab, self.display, self.max_edge)

    def _blank(self, image: Image.Image) -> bool:
        """A page that is on its way: the window is there, nothing in it yet."""
        try:
            window = hypr.active_window() or {}
            (x, y), (w, h) = window["at"], window["size"]
        except (KeyError, TypeError, ValueError, hypr.HyprlandError):
            return False
        k = image.width / self.display.width_pt
        x, y = x - self.display.x, y - self.display.y
        box = [round(v * k) for v in (x + 0.03 * w, y + TOOLBARS, x + 0.95 * w, y + 0.95 * h)]
        box = [max(0, box[0]), max(0, box[1]), min(image.width, box[2]), min(image.height, box[3])]
        if box[2] - box[0] < 50 or box[3] - box[1] < 50:
            return False
        darkest, brightest = image.crop(tuple(box)).convert("L").getextrema()
        return brightest - darkest < BLANK

    def _keep(self, image: Image.Image) -> Frame:
        self._image, self._thumb = image, thumbnail(image)
        self.frame = Frame(
            encode_jpeg(image, JPEG_QUALITY), image.width, image.height, self.clock.now(), display=self.display
        )
        return self.frame

    async def _zoom(self, cmd: Command) -> bytes:
        """`inspect X Y W H`: that part of the screen in full resolution."""
        if self._hide is not None:
            await self._hide()
        a, frame = cmd.args, self.frame
        edge = int(max(self.display.width_pt, self.display.height_pt) * self.display.scale)
        full = await asyncio.to_thread(self.screen.grab, self.display, edge)
        k = full.width / frame.width
        box = [round(v * k) for v in (a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"])]
        part = full.crop((max(0, box[0]), max(0, box[1]), min(full.width, box[2]), min(full.height, box[3])))
        return encode_jpeg(part, 85)

    # --- hands

    async def run(self, step: Step) -> str | None:
        """Run one step. None when it went through, else why it did not."""
        if self.killswitch.stopped:
            return "stopped"
        early = self.early and self._held and _early(step.line)
        problem = await self._hands_off(early=early)
        self._waited, self._pauses = False, 0  # they could use the computer until now
        problem = problem or await self._step(step)
        self.unwatched = False
        if problem is not None:
            self.last = self.last or "failed"  # nothing new to wait for
        if self.killswitch.stopped:
            self.executor.release_all()
            problem = "stopped"
        self._trace(f"{step.line.strip()} [{step.on}]: {problem or 'done'}")
        return problem

    async def _step(self, step: Step) -> str | None:
        frame = self.frame
        if step.line.lower().startswith("desk "):
            return await self._tell_desk(step.line[5:].strip())
        if self._hide is not None:
            await self._hide()
        cmd = parse_line(linux_line(step.line), width=frame.width, height=frame.height)
        if cmd is None:
            return "not a command"
        if isinstance(cmd, Rejected):
            return cmd.reason
        if cmd.verb not in VERBS:
            return f"`{cmd.verb}` does not exist here"
        if cmd.verb == "inspect":
            self._zooms.append(await self._zoom(cmd))
            return None
        on = " ".join(step.on.split())[:MAX_ON_CHARS]
        if cmd.verb in KEYBOARD_VERBS:
            front, known = _in_front(), self._window
            self._window = (front or {}).get("address")
            if self._window != known:  # one that opened by itself would get the keys
                return "not run, another window came to the front"
            if self._have_left(front):
                return f"not run, {THEIRS}"
        if cmd.verb == "press" and (own := await self._own_key(cmd.args["keys"])):
            return own
        if self._elsewhere and _target(cmd):
            return "not run, this is another monitor now: look first"
        if self.unwatched and cmd.verb in ("click", "double", "drag"):
            if not same_place(self._image, await self._grab(), cmd):
                return "not run, the screen has changed there since the picture"
        self._on, problem = on, None
        parts, ran = in_parts(cmd, on), []
        for part, judged in parts:
            problem = await self._hands_off() if ran else None  # they may have said no to the rest of it
            problem = problem or await self._part(part, judged, frame)
            if problem is not None:
                break
            ran.append(part)
        self._landed(problem is None and cmd.verb not in ("move", "wait", "release"))
        did = f"{cmd.verb} on {on}" if on else cmd.verb
        if problem is None:
            self.done.append(did)
            if cmd.verb not in ("move", "wait", "release", "open"):
                self.last = cmd.verb
        elif ran:
            self.done.append(f"{did}, not to its end")
            problem = f"{_so_far(ran, parts[len(ran)][0])}: {problem.removeprefix('not run, ')}"
        return problem

    async def _part(self, cmd: Command, judged: Command | None, frame: Frame) -> str | None:
        self._lost, self._careful = "", False
        await self._uncovered(cmd)
        verdict = await self._judge(judged, self._on) if judged is not None else Verdict("allow")
        if self.killswitch.stopped:
            return "stopped"
        if self._lost:
            return f"not run, {self._lost}"
        if verdict.action == "deny":
            return f"refused: {verdict.reason}. Do not try another way; say so in done"
        return await self._carry_out(cmd, frame)

    async def _own_key(self, keys: list[str]) -> str:
        """A key that closes something or ends the session in their Hyprland
        goes the way that is asked about: `desk`. Why it is not pressed."""
        if len(all_keys := [*self.executor.held.keys, *keys]) < 2:
            return ""
        pressed = " + ".join(all_keys)
        return await asyncio.to_thread(theirs, pressed)

    async def _tell_desk(self, what: str) -> str | None:
        if self._desk is None:
            return "`desk` does not exist here"
        if (why := await self._desk_denied(what)) is not None:
            return why
        outcome = await self._desk(what)
        self._landed(outcome.problem is None)
        if outcome.problem is None:
            self.done.append(outcome.what or f"desk {what}")
            self.last = "desk"
            self._follow()
        return outcome.problem

    async def _desk_denied(self, what: str) -> str | None:
        """Closing windows and ending the session have a setting of their own.
        Why it does not run, or None."""
        kind = desk_kind(what)
        if self.asks.get(kind, "unless_said") == "unless_said" and has_own_guard(what):
            return None  # it only does what they have said in full
        if not kind or not self._must_ask(kind, what):
            return None
        self._clear()
        self.asking = True
        try:
            cmd = Command("desk", {}, f"desk {what}")
            ok = await self._confirm(cmd, Verdict("confirm", f"desk {kind}"), what)
            self.void = self.void and not ok  # the yes is for this step, as in _ask
        finally:
            self.asking = self._touched = False
            await self._hands_off()
        if self.killswitch.stopped:
            return "stopped"
        if not ok:
            return "the person said no"
        return NOT_NOW if self.void else None

    def _follow(self) -> None:
        """Another monitor may have the focus now."""
        try:
            window = hypr.active_window()
        except hypr.HyprlandError:
            return
        if window is not None and (found := self._where(window)) is not None and found[0] != self.display:
            (self.display, self.max_edge), self._elsewhere = found, True

    def closer(self, mark: Mark, wide: float = 1.0) -> Closer | None:
        """The part of the picture around a mark, enlarged, to check its place.
        None for one that needs no check: it is large, or only words."""
        w, h = self._image.size
        if mark.kind == "note" or self._elsewhere or not self._draws():
            return None
        if mark.kind == "arrow":
            (x, y), mw, mh = mark.at[2:], 0.0, 0.0
        else:
            left, top, mw, mh = mark.at
            x, y = left + mw / 2, top + mh / 2
            if min(mw, mh) > SMALL_MARK:
                return None
        pw, ph = min(w, max(270, 2 * mw) * wide), min(h, max(180, 3 * mh) * wide)
        x0, y0 = min(max(0, x - pw / 2), w - pw), min(max(0, y - ph / 2), h - ph)
        part = self._image.crop((round(x0), round(y0), round(x0 + pw), round(y0 + ph)))
        zoom = min(3.0, 1100 / part.width, 2576 / part.height)
        part = part.resize((round(part.width * zoom), round(part.height * zoom)), Image.Resampling.LANCZOS)
        return Closer(encode_jpeg(part, 85), part.width, part.height, round(x0), round(y0), zoom)

    def draw(self, line: Show | Mark | Clear, part: bool = False) -> None:
        """Put an answer or a mark on the screen, or take all of it away.
        Claude gives it in pixels of its picture. `part`: the paragraph is
        still being written."""
        if isinstance(line, Clear):
            self._draw("clear", (), "")
        elif isinstance(line, Show):
            self._draw("part" if part else "show", (), line.text)
        elif not self._elsewhere:  # else its numbers are for another monitor
            k = self.display.width_pt / self.frame.width
            self._draw(line.kind, tuple(v * k for v in line.at), line.text)

    async def _carry_out(self, cmd: Command, frame: Frame) -> str | None:
        if cmd.verb == "open":
            return await self._open(cmd.args["text"])
        if cmd.verb == "wait":
            await self._pause(cmd.args["ms"] / 1000)
            return None
        if (why := await self._go_there(cmd, frame)) is not None:
            return why
        problem = (await self.executor.execute(cmd, frame)).error
        if problem is not None and self._moved and not self._touched and _target(cmd):
            # Their hand was on the mouse at that very moment, nothing was clicked.
            if (why := await self._after_them()) is not None:
                return why
            problem = (await self.executor.execute(cmd, frame)).error
        if cmd.verb != "type":
            await asyncio.sleep(0.03)
        return problem

    async def _go_there(self, cmd: Command, frame: Frame) -> str | None:
        """Let the pointer glide to where the command lands, if it is not to
        jump. A stop, their hand on the mouse or their voice halts it on the
        spot; then it waits and sets out again from there. Why the command must
        not run after all, or None."""
        way, target = getattr(self.backend, "way", None), _target(cmd)
        if way is None or target is None:
            return None
        there = Mapping.for_frame(frame).to_global(*target)
        while await self._interrupted(way(*there)):
            if (why := await self._after_them()) is not None:
                return why
        return None

    async def _after_them(self) -> str | None:
        """They came in between before anything was clicked. It waits and goes
        on, unless they were just told that they can stop it like that. Why the
        command must not run after all, or None."""
        if self._careful and (self._moved or self._touched):
            return f"not run, {HELD_BACK}"
        return await self._hands_off()

    async def _interrupted(self, way: Iterator[float]) -> bool:
        """Go that way. Whether something came in between."""
        try:
            for wait in way:
                await asyncio.sleep(wait)
                if self.killswitch.stopped or self.void or self._held or self._moved or self._touched:
                    return True
        except (OSError, RuntimeError):  # then it jumps, and the command itself says what is wrong
            pass
        return False

    async def _uncovered(self, cmd: Command) -> None:
        """Let a popup pass that lies over the target: it would take the
        click. The one about the microphone does on some desktops."""
        deadline = time.monotonic() + POPUP_MAX_S
        while not self.killswitch.stopped and _target(cmd) and (new := _layers() - self._usual):
            if same_place(self._image, await self._grab(), cmd):
                return
            if time.monotonic() > deadline:
                self._usual |= new
                return
            await asyncio.sleep(0.05)

    async def _open(self, name: str) -> str | None:
        was_in_front = _front()
        try:
            opened = await open_target(name)
        except (OpenError, hypr.HyprlandError) as exc:
            return str(exc)
        if opened.window is None:
            return f"{opened.name} was started, but no window has appeared yet"
        # An app that was in front already looks no different now.
        there = opened.kind == "app" and opened.window["address"] == was_in_front
        self.last = "move" if there else "open"
        if (found := self._where(opened.window)) is not None and found[0] != self.display:
            (self.display, self.max_edge), self._elsewhere = found, True
        return None

    async def _judge(self, cmd: Command, on: str) -> Verdict:
        request = " ".join(self.words)
        targets = target_elements(cmd, on)
        verdict = await self.gate.assess(
            cmd, self.frame, f"Task: {request}", under=on, targets=targets, request=request
        )
        if verdict.action == "allow" and (why := asks_here(cmd, on)):
            verdict = replace(verdict, action="confirm", reason=why)
        verdict = await self.gate.finalize(cmd, verdict)
        if verdict.action == "allow" and verdict.reason.endswith("(confirmations off)"):  # else _ask has seen to it
            await self._reviewed(cmd, consent.kind_of(on, verdict.reason, self._surely))
        return verdict


def _target(cmd: Command) -> tuple[int, int] | None:
    """Where on the screenshot it lands; for a drag, where that starts."""
    a = cmd.args
    return next(((a[x], a[y]) for x, y in (("x", "y"), ("x1", "y1")) if x in a and y in a), None)


def same_place(before: Image.Image, now: Image.Image, cmd: Command) -> bool:
    """Whether the picture around a click is still what it was. A blinking
    cursor does not count, another button does."""
    if (target := _target(cmd)) is None:
        return True
    if before.size != now.size:
        return False
    (x, y), (dx, dy) = target, AROUND
    box = (max(0, x - dx), max(0, y - dy), min(now.width, x + dx), min(now.height, y + dy))
    diff = ImageChops.difference(before.crop(box).convert("L"), now.crop(box).convert("L"))
    counts = diff.histogram()
    return sum(counts[32:]) <= 0.02 * sum(counts)


def changed_area(before: Image.Image, now: Image.Image, width: float) -> float:
    """How much clearly looks different, in the own pixels of a monitor that is
    `width` wide."""
    if before.size != now.size:
        return math.inf
    return sum(ImageChops.difference(before, now).histogram()[32:]) * (width / now.width) ** 2


def in_parts(cmd: Command, on: str) -> list[tuple[Command, Command | None]]:
    """The command as it is carried out, each part with what the gate judges
    (None: judged with the part before).

    Return sends in a chat, so a line break inside a text goes out as
    Shift+Return there: a new line in every message box and text field. In a
    document Return is that. In a terminal every Return runs a command, so
    the text stays whole and the gate asks."""
    text = cmd.args.get("text", "") if cmd.verb == "type" else ""
    if "\n" not in text or _TERMINAL.search(on):
        return [(cmd, cmd)]
    body = text.rstrip("\n")
    whole = replace(cmd, args={**cmd.args, "text": " ".join(body.split("\n"))})
    if _DOCUMENT.search(on):
        return [(cmd, whole)] if body else [(cmd, cmd)]
    parts: list[tuple[Command, Command | None]] = []
    line_break = replace(cmd, verb="press", args={"keys": ["shift", "return"]}, raw="press shift+return")
    for n, line in enumerate(body.split("\n") if body else []):
        if n:
            parts.append((line_break, None))
        if line:
            parts.append((replace(cmd, args={**cmd.args, "text": line}), None))
    if parts:
        parts[0] = (parts[0][0], whole)
    if len(body) < len(text):  # a Return at the end sends, or goes to the next field
        enter = replace(cmd, verb="press", args={"keys": ["return"]}, raw="press return")
        parts.append((enter, enter))
    return parts


def _so_far(ran: list[Command], missing: Command) -> str:
    """How far a text has come that is typed in parts."""
    if missing.args.get("keys") == ["return"]:
        return "the text is in the field, but Return was not pressed"
    text = " ".join(part.args["text"] for part in ran if part.verb == "type")
    return f"typed only as far as {text[-40:]!r}"


def asks_here(cmd: Command, on: str) -> str:
    """Why a step asks that the gate would let through, or ""."""
    if cmd.verb in ("click", "double", "type", "press"):
        if _ASKS.search(on) or _DISCARDS.search(on):
            return f"target is {on}"
    if cmd.verb == "press" and cmd.args["keys"] == ["forwarddelete"] and not _WRITES.search(on):
        return f"deletes: {on or 'what is selected'}"
    return ""


def _in_front() -> dict | None:
    try:
        return hypr.active_window()
    except hypr.HyprlandError:
        return None


def _front() -> str | None:
    return (_in_front() or {}).get("address")


def _title(window: dict | None) -> str | None:
    """What Claude may know of it, None for a window that is not there."""
    return title(window, 100) if window is not None else None


def _untitled() -> bool:
    try:
        return bool(_NO_TITLE.match(str((hypr.active_window() or {}).get("title") or "")))
    except hypr.HyprlandError:
        return False


def _layers() -> frozenset[str]:
    try:
        return frozenset(hypr.layers())
    except hypr.HyprlandError:
        return frozenset()


_ENDING = re.compile(
    r"(?i)log ?out|power|shut|reboot|restart|suspend|abmeld|ausschalt|herunterf|neu ?start|ruhezustand"
)


def _early(line: str) -> bool:
    return _EARLY.match(line.strip()) is not None and not _ENDING.search(line)


def describe_front() -> str:
    try:
        window = hypr.active_window()
    except hypr.HyprlandError:
        window = None
    if window is None:
        return "No window is in front."
    text = title(window, 100)
    return f"In front: {window.get('class') or 'unknown app'}{f', {text!r}' if text else ''}."
