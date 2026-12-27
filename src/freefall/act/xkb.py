"""Which key makes which character on the user's keyboard layout (libxkbcommon).

Shortcuts and text go out as the physical keys of the user's own layout: on a
Swiss keyboard `ctrl+z` is the key a US keyboard labels Y, and `@` is AltGr+2.
That way the compositor's own key bindings fire too. Characters the layout has
no key for (on a Swiss one `^`, `~` and even `Ä`, which take two presses) are
put on letter keys for a moment (`Keymap.with_glyphs`).

libxkbcommon is on every Wayland desktop: the compositor itself needs it.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import re
from dataclasses import dataclass
from functools import lru_cache

EVDEV_OFFSET = 8  # XKB key codes are the kernel's plus 8
TEXT_V1 = 1
SHIFT, ALTGR = "Shift", "Mod5"
MODIFIERS = ("Shift", "Control", "Mod1", "Mod4", "Mod5")
# Kernel codes of the letter keys: what `with_glyphs` uses, so that an app
# reading the physical key never takes a glyph for Escape, Tab or Return.
LETTER_CODES = (*range(16, 26), *range(30, 39), *range(44, 51))
# Shift, Ctrl, Super, Alt left and right, then Caps Lock: which of them does
# what is up to the layout and its options (AltGr, swapped Alt and Super).
MODIFIER_CODES = (42, 54, 29, 97, 125, 126, 56, 100, 58)
KEY_DOWN, DEPRESSED = 1, 1
# Past the main block come phone, media and extra keys (a "#" of their own at
# 523) that no app expects and X11 cannot pass on.
LAST_CODE = 127


_KEY_NAME = re.compile(r"<(\w+)>\s*=\s*(\d+);")


class KeymapError(RuntimeError):
    pass


class _Names(ctypes.Structure):
    _fields_ = [(n, ctypes.c_char_p) for n in ("rules", "model", "layout", "variant", "options")]


@lru_cache(maxsize=1)
def _lib():
    name = ctypes.util.find_library("xkbcommon") or "libxkbcommon.so.0"
    try:
        lib = ctypes.CDLL(name)
    except OSError as exc:
        raise KeymapError(f"libxkbcommon is missing: {exc}") from None
    ptr, u32, size = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_size_t
    for func, result, args in (
        ("xkb_context_new", ptr, [ctypes.c_int]),
        ("xkb_context_unref", None, [ptr]),
        ("xkb_keymap_new_from_names", ptr, [ptr, ctypes.POINTER(_Names), ctypes.c_int]),
        ("xkb_keymap_new_from_string", ptr, [ptr, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]),
        ("xkb_keymap_unref", None, [ptr]),
        ("xkb_keymap_get_as_string", ptr, [ptr, ctypes.c_int]),
        ("xkb_keymap_min_keycode", u32, [ptr]),
        ("xkb_keymap_max_keycode", u32, [ptr]),
        ("xkb_keymap_num_levels_for_key", u32, [ptr, u32, u32]),
        ("xkb_keymap_key_get_syms_by_level", ctypes.c_int, [ptr, u32, u32, u32, ctypes.POINTER(ctypes.POINTER(u32))]),
        ("xkb_keymap_key_get_mods_for_level", size, [ptr, u32, u32, u32, ctypes.POINTER(u32), size]),
        ("xkb_keymap_mod_get_index", u32, [ptr, ctypes.c_char_p]),
        ("xkb_keysym_to_utf32", u32, [u32]),
        ("xkb_state_new", ptr, [ptr]),
        ("xkb_state_unref", None, [ptr]),
        ("xkb_state_update_key", ctypes.c_int, [ptr, u32, ctypes.c_int]),
        ("xkb_state_serialize_mods", u32, [ptr, ctypes.c_int]),
    ):
        f = getattr(lib, func)
        f.restype, f.argtypes = result, args
    lib.free = ctypes.CDLL(None).free
    lib.free.argtypes = [ptr]
    return lib


@dataclass(frozen=True)
class Stroke:
    code: int  # the kernel's key code
    mods: frozenset[str]  # of MODIFIERS, held while the key is pressed


class Keymap:
    """One layout, compiled: its text for the compositor and its characters."""

    def __init__(self, layout: str = "us", variant: str = "", options: str = "", model: str = "", rules: str = ""):
        lib = _lib()
        ctx = lib.xkb_context_new(0)
        if not ctx:
            raise KeymapError("libxkbcommon could not start")
        keymap = None
        try:
            names = _Names(
                rules.encode() or None, model.encode() or None, layout.encode(), variant.encode(), options.encode()
            )
            keymap = lib.xkb_keymap_new_from_names(ctx, ctypes.byref(names), 0)
            if not keymap:
                raise KeymapError(f"unknown keyboard layout {layout!r} {variant!r}")
            text = lib.xkb_keymap_get_as_string(keymap, TEXT_V1)
            self.text = ctypes.string_at(text).decode()
            lib.free(text)
            self.masks = {m: 1 << lib.xkb_keymap_mod_get_index(keymap, m.encode()) for m in MODIFIERS}
            self.modifier_codes = self._modifier_keys(lib, keymap)
            self._strokes = self._characters(lib, keymap)
        finally:
            if keymap:
                lib.xkb_keymap_unref(keymap)
            lib.xkb_context_unref(ctx)

    def stroke(self, ch: str) -> Stroke | None:
        """The key for this character, or None when the layout has none."""
        return self._strokes.get(ch)

    def mask(self, mods) -> int:
        out = 0
        for m in mods:
            out |= self.masks[m]
        return out

    def with_glyphs(self, chars: str) -> tuple[str, dict[str, int]]:
        """This layout with these characters on letter keys, and the key code
        of each. The rest of the layout stays in: the X server refuses a
        keymap that lacks the usual key types and falls back to a US one."""
        glyphs = list(dict.fromkeys(chars))
        if not 0 < len(glyphs) <= len(LETTER_CODES):
            raise KeymapError(f"room for 1 to {len(LETTER_CODES)} characters, not {len(glyphs)}")
        codes = dict(zip(glyphs, LETTER_CODES))
        names = {int(code) - EVDEV_OFFSET: name for name, code in _KEY_NAME.findall(self.text)}
        keys = "".join(
            f'replace key <{names[code]}> {{ type[1]="ONE_LEVEL", symbols[1]=[ U{ord(ch):04X} ] }};\n'
            for ch, code in codes.items()
        )
        start = self.text.index("xkb_symbols")
        end = self.text.index("\n};", start) + 1
        return self.text[:end] + keys + self.text[end:], codes

    def _modifier_keys(self, lib, keymap) -> dict[str, int]:
        """The key that holds down each modifier, tried out key by key."""
        real = sum(self.masks.values())
        found: dict[str, int] = {}
        for code in MODIFIER_CODES:
            state = lib.xkb_state_new(keymap)
            lib.xkb_state_update_key(state, code + EVDEV_OFFSET, KEY_DOWN)
            mask = lib.xkb_state_serialize_mods(state, DEPRESSED) & real
            lib.xkb_state_unref(state)
            for name, bit in self.masks.items():
                if mask == bit:
                    found.setdefault(name, code)
        return found

    def _characters(self, lib, keymap) -> dict[str, Stroke]:
        shift, altgr = self.masks[SHIFT], self.masks[ALTGR]
        syms, masks = ctypes.POINTER(ctypes.c_uint32)(), (ctypes.c_uint32 * 16)()
        found: dict[str, tuple[int, int, Stroke]] = {}
        last = min(lib.xkb_keymap_max_keycode(keymap), LAST_CODE + EVDEV_OFFSET)
        for code in range(lib.xkb_keymap_min_keycode(keymap), last + 1):
            for level in range(lib.xkb_keymap_num_levels_for_key(keymap, code, 0)):
                if lib.xkb_keymap_key_get_syms_by_level(keymap, code, 0, level, ctypes.byref(syms)) != 1:
                    continue
                sym = syms[0]
                if 0xFD00 <= sym <= 0xFFFF:
                    continue  # dead keys, function keys and the keypad
                point = lib.xkb_keysym_to_utf32(sym)
                if point < 0x20 or 0x7F <= point < 0xA0:
                    continue
                n = lib.xkb_keymap_key_get_mods_for_level(keymap, code, 0, level, masks, len(masks))
                plain = [m for m in masks[:n] if not m & ~(shift | altgr)]
                if not plain:
                    continue
                mask = min(plain, key=int.bit_count)
                mods = frozenset(name for name, bit in ((SHIFT, shift), (ALTGR, altgr)) if mask & bit)
                rank = (len(mods), code, Stroke(code - EVDEV_OFFSET, mods))
                ch = chr(point)
                if ch not in found or rank[:2] < found[ch][:2]:
                    found[ch] = rank
        return {ch: rank[2] for ch, rank in found.items()}


def compiles(text: str) -> bool:
    """Whether libxkbcommon accepts this keymap, as the compositor will."""
    lib = _lib()
    ctx = lib.xkb_context_new(0)
    keymap = lib.xkb_keymap_new_from_string(ctx, text.encode(), TEXT_V1, 0)
    if keymap:
        lib.xkb_keymap_unref(keymap)
    lib.xkb_context_unref(ctx)
    return bool(keymap)
