"""The key to hold while speaking, bound in the running Hyprland.

The binding is made while hyprfall runs and never written into the user's
config. Pressing it makes the compositor send an event on its own event
socket, so nothing has to be started before the recording can begin.

A compositor binding does not reliably say when the key is let go (Super may
come up first). That is read from the keyboard itself, only from the press to
the release, and only this one key.
"""

from __future__ import annotations

import asyncio
from typing import AsyncIterator

from .. import _hyprland as hypr
from ..act import interrupt_linux as evdev
from ..act.linux import KEYS, user_keymap

EVENT = "hyprfall-talk"
POLL_S = 0.01
MODIFIERS = {
    "SHIFT": 1,
    "CTRL": 4,
    "CONTROL": 4,
    "ALT": 8,
    "SUPER": 64,
    "WIN": 64,
    "LOGO": 64,
    "MOD4": 64,
}


class HotkeyError(RuntimeError):
    """The key cannot be used. `kind`: unknown | taken | unreadable"""

    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind


def parse(combo: str) -> tuple[int, str]:
    """("SUPER + SPACE") -> (64, "SPACE"): Hyprland's modifier mask and key."""
    parts = [p.strip().upper() for p in combo.split("+")]
    if not parts or not parts[-1] or any(p not in MODIFIERS for p in parts[:-1]):
        raise HotkeyError(combo, "unknown")
    mask = 0
    for p in parts[:-1]:
        mask |= MODIFIERS[p]
    return mask, parts[-1]


def key_code(key: str) -> int:
    """The kernel's code for the key Hyprland calls `key`."""
    name = key.lower()
    code = KEYS.get({"backspace": "delete", "delete": "forwarddelete"}.get(name, name))
    if code is None and len(name) == 1 and (stroke := user_keymap().stroke(name)) is not None:
        code = stroke.code
    if code is None:
        raise HotkeyError(key, "unknown")
    return code


async def until_hyprland_ends() -> None:
    folder = hypr.instance_dir()
    if folder is None:
        raise hypr.HyprlandError("no running Hyprland session found")
    reader, writer = await asyncio.open_unix_connection(str(folder / ".socket2.sock"))
    try:
        while await reader.read(65536):
            pass
    finally:
        writer.close()


class Hotkey:
    def __init__(self, combo: str):
        self.combo = " + ".join(p.strip().upper() for p in combo.split("+"))
        self._mask, self._key = parse(combo)
        self._code = key_code(self._key)

    def bind(self) -> None:
        for b in hypr.query("binds"):
            same = b.get("modmask") == self._mask and str(b.get("key", "")).upper() == self._key
            if same and not b.get("submap") and b.get("description") != EVENT:
                raise HotkeyError(self.combo, "taken")
        self.unbind()
        combo, event = hypr.lua_string(self.combo), hypr.lua_string(EVENT)
        hypr.lua(f"hl.bind({combo}, hl.dsp.event({event}), {{ description = {event} }})")

    def unbind(self) -> None:
        ours = [b for b in hypr.query("binds") if b.get("description") == EVENT]
        if ours:
            hypr.lua(f"hl.unbind({hypr.lua_string(self.combo)})")

    async def presses(self) -> AsyncIterator[bool]:
        """False once the key is bound, then True at every press. Binds it
        again when the user's config is reloaded, which drops it. Ends when
        Hyprland does."""
        folder = hypr.instance_dir()
        if folder is None:
            raise hypr.HyprlandError("no running Hyprland session found")
        reader, writer = await asyncio.open_unix_connection(str(folder / ".socket2.sock"))
        bound = False
        try:
            await asyncio.to_thread(self.bind)
            bound = True
            yield False
            while line := await reader.readline():
                name, _, data = line.decode("utf-8", "replace").rstrip("\n").partition(">>")
                if name == "configreloaded":
                    bound = False
                    await asyncio.to_thread(self.bind)
                    bound = True
                elif name == "custom" and data == EVENT:
                    yield True
        finally:
            writer.close()
            try:
                if bound:
                    self.unbind()
            except hypr.HyprlandError:
                pass

    async def released(self, limit_s: float) -> float:
        """Wait until the key is up. How long it was down from here on."""
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        keyboards = list(evdev.open_devices(keyboards_only=True).values())
        try:
            if not keyboards:
                raise HotkeyError(evdev.NO_ACCESS, "unreadable")
            while loop.time() - t0 < limit_s and any(_down(d, self._code) for d in keyboards):
                await asyncio.sleep(POLL_S)
            return loop.time() - t0
        finally:
            for device in keyboards:  # takes the kernel some 10 ms each
                loop.run_in_executor(None, device.close)


def _down(device: evdev.Device, code: int) -> bool:
    try:
        return bool(evdev.keys_down(device.fd) >> code & 1)
    except OSError:  # unplugged
        return False
