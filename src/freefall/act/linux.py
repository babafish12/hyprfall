"""Live input on Linux: a virtual mouse and keyboard in the Wayland session.

For Hyprland, which offers both wlroots input protocols and answers where the
pointer is. Keys go out as the physical keys of the user's own layout, so the
compositor's shortcuts work too; characters the layout has no key for are put
on letter keys while they are typed (`Keymap.with_glyphs`).

Two checks a real mouse does not need. After every move the pointer is read
back, because a game or a remote desktop can hold it in place and a click
would land somewhere else. And nothing is pressed while the screen is locked:
the keys would go into the password field.
"""

from __future__ import annotations

import math
import time
from itertools import groupby
from typing import Iterator

from .. import _hyprland as hypr
from .._wayland import (
    HORIZONTAL,
    KEYBOARDS,
    POINTERS,
    SEAT,
    VERTICAL,
    Connection,
    VirtualKeyboard,
    VirtualPointer,
)
from .events import OSEvent
from .xkb import LETTER_CODES, Keymap, Stroke

# linux/input-event-codes.h
BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}
KEYS = {
    "return": 28,
    "tab": 15,
    "space": 57,
    "delete": 14,  # Backspace, as everywhere in hyprfall
    "forwarddelete": 111,
    "escape": 1,
    "home": 102,
    "end": 107,
    "pageup": 104,
    "pagedown": 109,
    "left": 105,
    "right": 106,
    "up": 103,
    "down": 108,
    "help": 138,
    "capslock": 58,
    **{f"f{n}": 58 + n for n in range(1, 11)},
    "f11": 87,
    "f12": 88,
    "mute": 113,
    "volumedown": 114,
    "volumeup": 115,
}
MODIFIERS = {
    "shift": "Shift",
    "rightshift": "Shift",
    "control": "Control",
    "rightcontrol": "Control",
    "option": "Mod1",
    "rightoption": "Mod1",
    "cmd": "Mod4",
    "rightcmd": "Mod4",
}
NO_MODS: frozenset[str] = frozenset()
SUBPIXELS = 64  # a move is sent in 1/64 pixel, so it lands on the exact one
REACH_PX = 2.0  # how far off the pointer may be read back
CLICK_S = 0.02  # a button stays down at least this long
DOUBLE_S = 0.5  # so close together, two clicks are one double click
# How long the pointer is on its way over GLIDE_PX, by `glide`; what is not in
# here jumps. A longer way takes longer, up to GLIDE_MAX times that.
GLIDE_S = {"fast": 0.12, "natural": 0.35}
GLIDE_PX, GLIDE_MAX = 800, 1.5
GLIDE_STEP_S = 0.008  # about as often as a mouse reports
# The executor drags in eight parts, 12 ms apart. That is "fast" already; at a
# hand's pace each part has steps of its own.
DRAG_STEPS = {"natural": 4}
# Apps scroll 75 to 120 pixels for one click of a wheel, and far apart for the
# same number of pixels from a touchpad. So scrolling goes out as wheel clicks.
WHEEL_CLICKS_PER_LINE = 2 / 3
WHEEL_GAP_S = 0.008
CHAR_GAP_S = 0.004
# An X11 app fetches a new keymap on its own time: let it, before typing with it.
KEYMAP_SETTLE_S = 0.06


class InputError(OSError):
    """The input was not sent."""


def user_keymap() -> Keymap:
    """The layout that is active on the user's main keyboard right now."""
    boards = hypr.query("devices").get("keyboards") or [{}]
    board = next((k for k in boards if k.get("main")), boards[0])
    layouts = str(board.get("layout") or "us").split(",")
    variants = str(board.get("variant") or "").split(",")
    index = int(board.get("active_layout_index") or 0)
    index = index if 0 <= index < len(layouts) else 0
    return Keymap(
        layouts[index].strip(),
        variants[index].strip() if index < len(variants) else "",
        str(board.get("options") or ""),
        str(board.get("model") or ""),
        str(board.get("rules") or ""),
    )


def _desktop() -> tuple[int, int, int, int]:
    """Left, top, width and height of the box around all monitors: absolute
    positions are measured on it."""
    screens = hypr.monitors()
    if not screens:
        raise InputError("no monitor is on")
    left, top = min(m["x"] for m in screens), min(m["y"] for m in screens)
    right = max(m["x"] + m["logical_width"] for m in screens)
    bottom = max(m["y"] + m["logical_height"] for m in screens)
    return left, top, right - left, bottom - top


class WaylandBackend:
    name = "wayland"
    max_type_chars = 1_000
    glide = "instant"  # how the pointer gets somewhere: instant | fast | natural

    def __init__(self) -> None:
        self._keymap = user_keymap()
        self._conn = Connection()
        try:
            seat = self._conn.bind(SEAT)
            self._pointer = VirtualPointer(self._conn, self._conn.bind(POINTERS), seat)
            self._keyboard = VirtualKeyboard(self._conn, self._conn.bind(KEYBOARDS), seat)
            self._keyboard.keymap(self._keymap.text)
            self._conn.roundtrip()
        except BaseException:
            self._conn.close()
            raise
        self._held: list[str] = []  # modifiers a key_down holds, by xkb name
        self._typed: frozenset[str] = NO_MODS  # modifiers for the character being typed
        self._borrowed: dict[str, list[str]] = {}  # key -> modifiers it needed on this layout
        self._button_at = 0.0

    def post(self, e: OSEvent) -> None:
        if e.kind == "sleep":
            time.sleep(e.ms / 1000.0)
            return
        # Letting go always works, so a stop never leaves a key or button down.
        if e.kind not in ("mouse_up", "key_up") and hypr.locked():
            raise InputError("the screen is locked")
        if e.kind in ("mouse_move", "mouse_drag", "mouse_down", "mouse_up", "scroll"):
            self._post_pointer(e)
        elif e.kind == "key_down":
            self._key_down(e.key or "")
        elif e.kind == "key_up":
            self._key_up(e.key or "")
        elif e.kind == "unicode":
            self._type(e.text or "")
        else:
            raise ValueError(f"unknown event kind {e.kind}")
        self._conn.roundtrip()

    def refuses_text(self, text: str) -> str | None:
        """Why `text` cannot be typed here, or None. Asked before the first
        character goes out, so a refused line leaves nothing half typed."""
        for ch in text:
            if ord(ch) > 0xFFFF:
                # Chromium and Electron keep 16 bits of such a key and would
                # show another character.
                return f"typing {ch!r} is not possible here: leave emoji out. Nothing was typed."
            if ch not in "\n\r\t" and not ch.isprintable() and self._keymap.stroke(ch) is None:
                return f"typing the control character U+{ord(ch):04X} is not possible. Nothing was typed."
        return None

    def close(self) -> None:
        try:
            self._pointer.close()
            self._keyboard.close()
            self._conn.roundtrip()
        except Exception:
            pass  # closing the socket removes both devices as well
        self._conn.close()

    # --- mouse

    def way(self, x: float, y: float) -> Iterator[float]:
        """The pointer on its way to (x, y), unless it is to jump there. Each
        step says how long to wait for the next one, and whoever stops asking
        stops the pointer where it is. It ends just short of (x, y): the event
        that comes next goes there and makes sure of it, as always."""
        if self.glide not in GLIDE_S or hypr.locked():
            return
        (x0, y0), desktop = hypr.cursor(), _desktop()
        far = math.dist((x0, y0), (x, y)) / GLIDE_PX
        seconds, began = GLIDE_S[self.glide] * min(GLIDE_MAX, math.sqrt(far)), time.monotonic()
        while seconds > GLIDE_STEP_S and (t := (time.monotonic() - began) / seconds) < 1:
            part = t**3 * (10 - 15 * t + 6 * t * t)  # a hand speeds up, then slows down
            self._put(x0 + part * (x - x0), y0 + part * (y - y0), desktop)
            yield GLIDE_STEP_S

    def _post_pointer(self, e: OSEvent) -> None:
        if e.x is not None and e.y is not None:
            if e.kind == "mouse_drag" and self.glide in DRAG_STEPS:
                self._drag_on(e.x, e.y, DRAG_STEPS[self.glide])
            if e.kind in ("mouse_down", "scroll"):
                self._nudge(e.x, e.y)
            try:
                self._move(e.x, e.y)
            except InputError:
                if e.kind != "mouse_up":
                    raise
        if e.kind in ("mouse_down", "mouse_up"):
            code = BUTTONS.get(e.button)
            if code is None:
                raise ValueError(f"unknown mouse button {e.button!r}")
            down = e.kind == "mouse_down"
            if not down:
                time.sleep(max(0.0, self._button_at + CLICK_S - time.monotonic()))
            self._pointer.button(code, down)
            self._button_at = time.monotonic()
        elif e.kind == "scroll":
            # Scroll lines: dy negative is down, dx positive is left.
            for axis, lines in ((VERTICAL, -e.dy), (HORIZONTAL, -e.dx)):
                clicks = max(1, round(abs(lines) * WHEEL_CLICKS_PER_LINE)) if lines else 0
                for _ in range(clicks):
                    self._pointer.wheel(axis, 1 if lines > 0 else -1)
                    time.sleep(WHEEL_GAP_S)

    def _nudge(self, x: float, y: float) -> None:
        """Hyprland looks for the window under the pointer when it moves. If
        something above has just gone while it rested here, a click would be
        lost, so it moves a pixel away first."""
        if time.monotonic() - self._button_at < DOUBLE_S:
            return  # the second half of a double click
        at, desktop = hypr.cursor(), _desktop()
        if abs(at[0] - x) < 1 and abs(at[1] - y) < 1:
            self._put(x - 1 if x > desktop[0] else x + 1, y, desktop)

    def _drag_on(self, x: float, y: float, steps: int) -> None:
        (x0, y0), desktop = hypr.cursor(), _desktop()
        for n in range(1, steps + 1):
            self._put(x0 + n / steps * (x - x0), y0 + n / steps * (y - y0), desktop)
            time.sleep(GLIDE_STEP_S)

    def _put(self, x: float, y: float, desktop: tuple[int, int, int, int]) -> None:
        left, top, width, height = desktop
        self._pointer.move(
            round((x - left) * SUBPIXELS), round((y - top) * SUBPIXELS), width * SUBPIXELS, height * SUBPIXELS
        )

    def _move(self, x: float, y: float) -> None:
        self._put(x, y, _desktop())
        self._conn.roundtrip()
        at = hypr.cursor()
        if abs(at[0] - x) > REACH_PX or abs(at[1] - y) > REACH_PX:
            raise InputError(f"the pointer did not reach {x:.0f},{y:.0f}: it is at {at[0]:.0f},{at[1]:.0f}")

    # --- keyboard

    def _modifier(self, name: str, down: bool) -> None:
        """The key itself and the new state: X11 apps read the first, Wayland
        apps the second."""
        code = self._keymap.modifier_codes.get(name)
        if code is None:
            raise InputError(f"this keyboard layout has no {name} key")
        if down:
            self._held.append(name)
        else:
            self._held.remove(name)
        self._keyboard.key(code, down)
        self._keyboard.modifiers(self._keymap.mask(self._held))

    def _stroke(self, key: str) -> Stroke:
        if key in KEYS:
            return Stroke(KEYS[key], NO_MODS)
        stroke = self._keymap.stroke(key) if len(key) == 1 else None
        if stroke is None:
            raise InputError(f"this keyboard has no {key!r} key")
        return stroke

    def _key_down(self, key: str) -> None:
        if key in MODIFIERS:
            if MODIFIERS[key] not in self._held:
                self._modifier(MODIFIERS[key], True)
            return
        stroke = self._stroke(key)
        borrowed = [m for m in sorted(stroke.mods) if m not in self._held]
        for m in borrowed:
            self._modifier(m, True)
        self._borrowed[key] = borrowed
        self._keyboard.key(stroke.code, True)

    def _key_up(self, key: str) -> None:
        if key in MODIFIERS:
            if MODIFIERS[key] in self._held:
                self._modifier(MODIFIERS[key], False)
            return
        self._keyboard.key(self._stroke(key).code, False)
        for m in reversed(self._borrowed.pop(key, [])):
            self._modifier(m, False)

    def _type(self, text: str) -> None:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        named = {"\n": Stroke(KEYS["return"], NO_MODS), "\t": Stroke(KEYS["tab"], NO_MODS)}
        if why := self.refuses_text(text):
            raise InputError(why)
        plan = [(ch, named.get(ch) or self._keymap.stroke(ch)) for ch in text]
        try:
            for on_layout, run in groupby(plan, key=lambda item: item[1] is not None):
                if on_layout:
                    for _, stroke in run:
                        self._shift_to(stroke.mods)
                        self._tap(stroke.code)
                else:
                    self._shift_to(NO_MODS)
                    self._type_glyphs([ch for ch, _ in run])
        finally:
            self._shift_to(NO_MODS)

    def _tap(self, code: int) -> None:
        self._keyboard.key(code, True)
        self._keyboard.key(code, False)
        time.sleep(CHAR_GAP_S)

    def _shift_to(self, mods: frozenset[str]) -> None:
        """Press and let go of Shift and AltGr as the next character needs."""
        for m in sorted(self._typed - mods):
            self._modifier(m, False)
        self._typed &= mods
        for m in sorted(mods - self._typed):
            if m not in self._held:
                self._modifier(m, True)
                self._typed |= {m}

    def _type_glyphs(self, chars: list[str]) -> None:
        try:
            for i in range(0, len(chars), len(LETTER_CODES)):
                part = "".join(chars[i : i + len(LETTER_CODES)])
                text, codes = self._keymap.with_glyphs(part)
                self._load(text)
                for ch in part:
                    self._tap(codes[ch])
        finally:
            self._load(self._keymap.text)

    def _load(self, keymap: str) -> None:
        self._conn.roundtrip()
        time.sleep(KEYMAP_SETTLE_S)
        self._keyboard.keymap(keymap)
        self._keyboard.modifiers(self._keymap.mask(self._held))
        self._conn.roundtrip()
        time.sleep(KEYMAP_SETTLE_S)
