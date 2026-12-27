"""What freefall puts on the screen for the person: an answer to read, marks
drawn over the apps, a caption under the bar and the box for typed requests.

The desktop's own shell draws it (shell/freefall/FreefallOverlay.qml), at the
other end of the control socket. This side knows what is up there and when it
must not be: before a picture is taken or something is clicked, `hide()` waits
until a frame without any of it has been on the screen.

What is up goes by itself once there was time to read it. How long that takes is
reckoned here. The shell counts, for it knows whether they are still at it, and
says "expired" in the end.

Places are logical pixels, counted from the top left corner of the monitor.
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Callable

from .. import _hyprland as hypr

HIDE_S = 0.15  # then it goes on all the same: the shell hangs
READ_S, WORD_S = 8.0, 0.4  # to read an answer, and for each word of it: they read slowly
ANSWER_S, MARKS_S, LONGEST_S = 10.0, 20.0, 120.0  # at least, at least with marks to look for, at most
LONGER, LONGER_S = 2.5, 30.0  # times as long for who wants that, and at least
BOX_S = 8.0  # the box for typed requests, once nobody needs it any more
PLACES = {
    "circle": ("x", "y", "w", "h"),
    "box": ("x", "y", "w", "h"),
    "arrow": ("x1", "y1", "x2", "y2"),  # points at x2, y2
    "note": ("x", "y"),
}
CONTENT, TOAST, INPUT = "content", "toast", "input"
EVERYTHING = frozenset({CONTENT, TOAST, INPUT})

EVENT = "freefall-escape"
# hl.unbind("Escape") would also drop a binding of the user's own, so ours is
# kept in a variable of the compositor's Lua.
UNBIND = "if freefall_escape then pcall(function() freefall_escape:remove() end) end freefall_escape = nil"
AFTER_TYPING_S = 0.3  # so long after the box is closed, the Esc that closed it may arrive here


class Overlay:
    """`send` takes one message to the shell. Whoever has the line to it calls
    attach(), detach() and received()."""

    def __init__(self, send: Callable[[dict], None]):
        self._send = send
        self.connected = False
        self.used = False  # whether the request begun last has put anything up yet
        self.typing = False  # their keys go to the box
        self.on_dismissed: Callable[[], None] = lambda: None
        self.on_typing: Callable[[bool], None] = lambda on: None
        self.on_say: Callable[[str], None] = lambda text: None
        self.on_stop: Callable[[], None] = lambda: None
        self._stay = "reading"
        self._style = ("", "")
        self._title = self._screen = ""
        self._next = ("", "")  # the same of the request that is running
        self._text: list[str] = []
        self._part = False  # the last paragraph is still being written
        self._marks: list[dict] = []
        self._drawn = self._first = 0  # the number of the last drawing, and of the first of this answer
        self._running = False
        self._unwanted = False  # they have closed what this request put up
        self._box = False
        self._toast_ends = self._typed_at = 0.0
        self._hidden: frozenset[str] = frozenset()  # parts the shell was told to hide
        self._seen = False  # something may be on the screen since it was last known to be empty
        self._hiding: asyncio.Future | None = None  # done once the last hide() is on the screen
        self._number = 0
        self._turned = asyncio.Event()

    # --- what is on it

    @property
    def showing(self) -> bool:
        """Whether a card or marks are up, even if hidden for the moment."""
        return bool(self._text or self._marks)

    @property
    def _growing(self) -> bool:
        """Whether it is of the request that is running, so that more may come."""
        return self._running and self.used

    def begin(self, title: str, screen: str) -> None:
        """A request starts. What is up stays until the first thing it puts
        there. Called again before finish(), it is still the same request: only
        its words have changed."""
        before, self._next = self._next, (title, screen)
        if not self._running:
            self._running, self.used, self._unwanted = True, False, False
        elif title != before[0]:
            self._unwanted = False  # they want to know more
            if self.used and self.showing and title != self._title:
                self._title = title
                self._draw()

    def move(self, screen: str) -> None:
        """What comes next belongs on that monitor. The marks on the other one
        would point at something else here."""
        if not screen:  # Hyprland did not say
            return
        self._next = (self._next[0], screen)
        if self._growing and screen != self._screen:
            self._screen, self._marks = screen, []

    def say(self, paragraph: str, part: bool = False) -> None:
        """One more paragraph of the answer, in markdown. `part`: so much of it
        is there; the next one takes its place."""
        if paragraph.strip() and self._make_room():
            self._drop_half()
            self._text, self._part = [*self._text, paragraph.strip()], part
            self._draw()
            self.unhide()

    def mark(self, kind: str, *at: float, text: str = "") -> None:
        """Draw a circle, a box, an arrow or a note; see PLACES for `at`."""
        place = dict(zip(PLACES[kind], (round(float(v), 1) for v in at), strict=True))
        if self._make_room():
            self._drop_half()
            self._marks.append({"kind": kind, **place, "text": text.strip()})
            self._draw()
            self.unhide()

    def finish(self) -> None:
        """The request is over and nothing comes after this: what it has put up
        goes by itself from now on."""
        its_own = self._growing and self.showing
        self._drop_half()
        self._running = False
        if its_own:
            self._draw_rest()

    def cut_off(self) -> None:
        """The rest of the last paragraph will not come."""
        if self._part:
            self._drop_half()
            self._draw_rest()

    def _drop_half(self) -> None:
        if self._part:
            self._text, self._part = self._text[:-1], False

    def _draw_rest(self) -> None:
        if self.showing:
            self._draw()
        else:
            self._tell({"op": "clear"})
            self._turned.set()

    def clear(self, unread: bool = False) -> None:
        """Take the card, the marks and the caption away. With `unread` they
        cannot have read it yet, and it goes by itself: only the marks do not
        stay, for what they point at may have changed."""
        if unread:
            if self._marks:
                self._marks = []
                self._draw()
        elif self.showing or self._toast_ends:
            self._text, self._marks, self._toast_ends, self._part = [], [], 0.0, False
            self._tell({"op": "clear"})
            self._turned.set()

    def dismiss(self) -> None:
        """They have closed it. What else the same request has to say about it
        stays away too; an answer they are still waiting for does not."""
        self._unwanted = self._growing
        self.clear()
        self.on_dismissed()

    def toast(self, text: str, tone: str = "plain", seconds: float = 4.0) -> None:
        """A caption under the bar for a moment. `tone`: ok | problem | plain"""
        if text.strip() and self.connected:
            self._toast_ends = time.monotonic() + seconds
            self._reveal({TOAST})
            self._tell({"op": "toast", "screen": "", "text": text.strip(), "tone": tone, "seconds": seconds})

    def input(self, open: bool, hint: str = "") -> None:
        """The box to write in, on the monitor they are at."""
        self._box = open and self.connected
        if open:
            self._reveal({INPUT})
        self._tell({"op": "input", "open": open, "screen": "", "hint": hint})

    @property
    def style(self) -> tuple[str, str]:
        """The colours of the text and of what is behind it; "" is the theme's."""
        return self._style

    @style.setter
    def style(self, colors: tuple[str, str]) -> None:
        self._style = colors
        if self.showing:
            self._draw()

    @property
    def stay(self) -> str:
        """How long an answer is left up: reading | longer | until_closed"""
        return self._stay

    @stay.setter
    def stay(self, stay: str) -> None:
        self._stay = stay
        self._tell_all()

    async def until(self, showing: bool) -> None:
        """Until something is up, or nothing any more."""
        while self.showing != showing:
            self._turned.clear()
            await self._turned.wait()

    def typed_lately(self) -> bool:
        return self.typing or time.monotonic() - self._typed_at < AFTER_TYPING_S

    def _make_room(self) -> bool:
        """The first thing of a request replaces what the one before has left."""
        if self._unwanted:
            return False
        if self._running and not self.used:
            self._text, self._marks, self._part = [], [], False
        if not self.showing:
            self._title, self._screen = self._next
            self._first = self._drawn + 1
        self.used = True
        return True

    def _draw(self) -> None:
        """All of it, every time: the shell needs to remember nothing."""
        self._drawn += 1
        text, background = self._style
        card = {"title": self._title, "text": "\n\n".join(self._text), "more": self._growing} if self._text else None
        style = {"text": text, "background": background}
        drawing = {"screen": self._screen, "card": card, "marks": list(self._marks), "style": style}
        self._tell({"op": "set", "id": self._drawn, "first": self._first, **drawing, "stay": self._reading_time()})
        self._turned.set()

    def _reading_time(self) -> float:
        """For so many seconds it is left up. 0 is until they close it, or until
        the request is over."""
        if self._growing or self._stay == "until_closed":
            return 0.0
        words = sum(len(text.split()) for text in (*self._text, *(mark["text"] for mark in self._marks)))
        seconds = min(max(READ_S + WORD_S * words, MARKS_S if self._marks else ANSWER_S), LONGEST_S)
        return round(max(LONGER * seconds, LONGER_S) if self._stay == "longer" else seconds, 1)

    def _box_time(self) -> float:
        """The same for the box."""
        return {"longer": LONGER * BOX_S, "until_closed": 0.0}.get(self._stay, BOX_S)

    # --- out of the way

    async def hide(self) -> None:
        """Until nothing of ours is on the screen. At once if that is so."""
        if self._seen and self.connected:
            self._seen, self._hidden = False, EVERYTHING
            self._number += 1
            self._hiding = asyncio.get_running_loop().create_future()
            self._tell({"op": "hide", "id": self._number})
        if self._hiding is not None:
            await asyncio.wait([self._hiding], timeout=HIDE_S)

    def unhide(self, only: str = "") -> None:
        """Everything is back, or only the box ("input")."""
        if self._reveal({only} if only else EVERYTHING):
            self._tell({"op": "unhide", "only": only} if only else {"op": "unhide"})

    def _reveal(self, parts: set[str] | frozenset[str]) -> bool:
        """These may be seen again. Whether any of them was hidden."""
        if not self._hidden & parts:
            return False
        self._hidden -= parts
        self._let_go()
        return True

    def _let_go(self) -> None:
        """Nobody has to wait for the last hide() any more."""
        if self._hiding is not None and not self._hiding.done():
            self._hiding.set_result(None)
        self._hiding = None

    # --- the line to the shell

    def attach(self) -> None:
        """It is there. It may have been started anew and know nothing."""
        self.detach()
        self.connected = True
        self._tell_all()

    def _tell_all(self) -> None:
        """How long the box stays, and what is up."""
        self._tell({"op": "stay", "box": self._box_time()})
        if self.showing:
            self._draw()

    def detach(self) -> None:
        """It is gone, and everything on the screen with it."""
        self.connected = self._seen = self._box = False
        self._hidden, self._toast_ends = frozenset(), 0.0
        self._let_go()
        self._types(False)

    def received(self, message: dict) -> None:
        """What it says of a drawing can cross with the next one on the line. If
        they closed an answer that goes on, that is closed all the same. One that
        has begun since stays up."""
        what = message.get("do")
        if what == "hidden" and message.get("id") == self._number:
            self._let_go()
        elif what == "dismissed" and message.get("id", self._drawn) >= self._first:
            self.dismiss()
        elif what == "expired" and message.get("id") == self._drawn:
            self._text, self._marks = [], []
            self._turned.set()
        elif what == "typing":
            self._box = bool(message.get("open", message.get("on")))
            self._types(bool(message.get("on")))
        elif what == "say":
            self.on_say(str(message.get("text") or ""))
        elif what == "stop":
            self.on_stop()

    def _types(self, on: bool) -> None:
        if on != self.typing:
            self.typing, self._typed_at = on, time.monotonic()
            self.on_typing(on)

    def _tell(self, message: dict) -> None:
        if self.connected:
            self._send(message)
            there = {CONTENT} if self.showing else set()
            there |= {INPUT} if self._box else set()
            there |= {TOAST} if time.monotonic() < self._toast_ends else set()
            self._seen = self.connected and (self._seen or bool(there - self._hidden))


class EscKey:
    """Esc takes the card and the marks away, whichever window is in front.

    It is bound in the running Hyprland, only while there are some. The key is
    not taken from anybody: the app gets it as well, and it still stops a
    running request (act/interrupt_linux.py)."""

    def __init__(self, overlay: Overlay):
        self._overlay = overlay

    async def run(self) -> None:
        """For as long as the service runs."""
        while True:
            await self._overlay.until(True)
            await self._while_showing()

    async def _while_showing(self) -> None:
        folder = hypr.instance_dir()
        if folder is None:
            raise hypr.HyprlandError("no running Hyprland session found")
        reader, writer = await asyncio.open_unix_connection(str(folder / ".socket2.sock"))
        gone = asyncio.create_task(self._overlay.until(False))
        gone.add_done_callback(lambda _: writer.close())  # which ends the lines below
        try:
            await asyncio.to_thread(self.bind)
            while line := await reader.readline():
                name, _, data = line.decode("utf-8", "replace").rstrip("\n").partition(">>")
                if name == "configreloaded":  # which drops it
                    await asyncio.to_thread(self.bind)
                elif name == "custom" and data == EVENT and not self._overlay.typed_lately():
                    self._overlay.dismiss()
        finally:
            gone.cancel()
            try:
                self.unbind()
            except hypr.HyprlandError:
                pass

    def bind(self) -> None:
        """In place of the one before, if that is still there."""
        event = hypr.lua_string(EVENT)
        own = ", ".join(map(hypr.lua_string, _own_keyboards()))
        flags = f"non_consuming = true, description = {event}, device = {{ inclusive = false, list = {{ {own} }} }}"
        hypr.lua(f'{UNBIND} freefall_escape = hl.bind("Escape", hl.dsp.event({event}), {{ {flags} }})')

    def unbind(self) -> None:
        hypr.lua(UNBIND)


def _own_keyboards() -> list[str]:
    """What Hyprland calls the keyboard freefall types on (act/linux.py): an Esc
    that is one of its own steps is meant for the app alone. It is named after
    the program, and numbered while the one before is still there."""
    names = ["hl-virtual-keyboard"]
    try:
        names.append("hl-virtual-keyboard-" + os.path.basename(os.readlink("/proc/self/exe")).lower())
    except OSError:
        pass
    return [name + number for name in names for number in ("", "-1", "-2")]
