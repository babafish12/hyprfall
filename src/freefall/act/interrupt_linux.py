"""The user's own keyboard and mouse on Linux, read from /dev/input.

Listen-only: nothing is grabbed, held back or changed. Freefall's own input
never shows up here. It goes through the compositor (linux.py) and not through
a kernel device, so whatever is read here is the user.

Which key it was stays in here: only Escape and Return are passed on by name,
every other key just as "a key". Reading needs access to /dev/input/event*,
usually through the `input` group.
"""

from __future__ import annotations

import fcntl
import os
import selectors
import struct
import time
from dataclasses import dataclass, field
from typing import Iterable

DEVICES = "/dev/input"
SYSFS = "/sys/class/input"
NO_ACCESS = (
    "cannot read the keyboard and mouse in /dev/input, so pressing Esc twice could not stop a task: "
    "add your user to the `input` group and log in again"
)
EVENT = struct.Struct("llHHi")  # struct input_event: time, type, code, value
RESCAN_S = 2.0  # a mouse that wakes up over Bluetooth gets a new device

# linux/input-event-codes.h
EV_KEY, EV_REL, EV_ABS = 0x01, 0x02, 0x03
KEY_ESC, KEY_ENTER, KEY_A, KEY_SPACE, KEY_KPENTER = 1, 28, 30, 57, 96
BTN_MOUSE, BTN_TASK, BTN_TOOL_FINGER, BTN_TOUCH, BTN_LAST = 0x110, 0x117, 0x145, 0x14A, 0x15F
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0x00, 0x01, 0x06, 0x08
ABS_X, ABS_Y = 0x00, 0x01
# The two the rest of freefall knows, by their macOS key codes.
KEYCODES = {KEY_ESC: 53, KEY_ENTER: 36, KEY_KPENTER: 76}
# Left and right Control, Shift, Alt and Super.
MODIFIERS = sum(1 << code for code in (29, 97, 42, 54, 56, 100, 125, 126))

# A mouse on an uneven desk and a palm on the touchpad move a little on their
# own. The user has taken over once it is more than that within this time.
MOVE_WINDOW_S = 0.5
MOVE_COUNTS = 40
TOUCH_SHARE = 0.04  # of the touchpad's width


def _ioctl_read(number: int, size: int) -> int:
    return (2 << 30) | (size << 16) | (ord("E") << 8) | number


def _bits(fd: int, number: int, count: int) -> int:
    buf = bytearray((count + 7) // 8)
    fcntl.ioctl(fd, _ioctl_read(number, len(buf)), buf)
    return int.from_bytes(buf, "little")


def keys_down(fd: int) -> int:
    """The keys this device has down right now, one bit per key code."""
    return _bits(fd, 0x18, 0x300)


@dataclass
class Device:
    fd: int
    path: str = ""
    keyboard: bool = True
    touch: bool = False
    touch_width: int = 0
    _moves: list[tuple[float, float]] = field(default_factory=list)
    _at: dict[int, int] = field(default_factory=dict)

    @classmethod
    def open(cls, path: str) -> "Device | None":
        """The device, or None if it is neither a keyboard nor a pointer.
        OSError if it cannot be read."""
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            types = _bits(fd, 0x20, 0x20)
            keys = _bits(fd, 0x20 + EV_KEY, 0x300) if types >> EV_KEY & 1 else 0
            keyboard = _is_keyboard(keys)
            touch = bool(types >> EV_ABS & keys >> BTN_TOUCH & 1)
            if not keyboard and not keys >> BTN_MOUSE & 1 and not touch:
                os.close(fd)
                return None
            width = 0
            if touch:
                info = bytearray(24)  # struct input_absinfo: value, min, max, ...
                fcntl.ioctl(fd, _ioctl_read(0x40 + ABS_X, len(info)), info)
                _, low, high, *_ = struct.unpack("6i", info)
                width = high - low
            return cls(fd, path, keyboard, touch, width)
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise

    def close(self) -> None:
        os.close(self.fd)

    def read(self) -> list[tuple[int, int, int]]:
        """The events waiting, as (type, code, value). OSError once it is gone."""
        try:
            data = os.read(self.fd, EVENT.size * 256)
        except BlockingIOError:
            return []
        return [ev[2:] for ev in EVENT.iter_unpack(data[: len(data) // EVENT.size * EVENT.size])]

    def meaning(self, kind: int, code: int, value: int, now: float) -> tuple[str, int | None] | None:
        """What the user did, as UserInputMonitor.handle takes it, or None for
        an event that says nothing on its own (a release, a tiny move)."""
        if kind == EV_KEY:
            if BTN_TOOL_FINGER <= code <= BTN_LAST or code == BTN_TOUCH:
                self._at.clear()  # a finger comes down or lifts: a new stroke
                self._moves.clear()
                return None
            if value != 1:  # let go, or repeating
                return None
            if BTN_MOUSE <= code <= BTN_TASK:
                return "mouse_down", None
            return ("key_down", KEYCODES.get(code)) if self.keyboard else None
        if kind == EV_REL:
            if code in (REL_WHEEL, REL_HWHEEL):
                return "scroll", None
            if code in (REL_X, REL_Y):
                return self._moved(abs(value), MOVE_COUNTS, now)
        if kind == EV_ABS and self.touch and code in (ABS_X, ABS_Y):
            last, self._at[code] = self._at.get(code), value
            if last is not None and self.touch_width > 0:
                return self._moved(abs(value - last), self.touch_width * TOUCH_SHARE, now)
        return None

    def _moved(self, distance: float, enough: float, now: float) -> tuple[str, None] | None:
        self._moves = [(t, d) for t, d in self._moves if now - t <= MOVE_WINDOW_S] + [(now, distance)]
        if sum(d for _, d in self._moves) < enough:
            return None
        self._moves.clear()
        return "mouse_move", None


def _is_keyboard(keys: int) -> bool:
    return bool(keys >> KEY_ESC & keys >> KEY_A & 1)


def _keys_of(name: str) -> int | None:
    """The keys a device has, from /sys. None if that cannot be read."""
    try:
        with open(f"{SYSFS}/{name}/device/capabilities/key") as f:
            words = f.read().split()
        return sum(int(w, 16) << (n * struct.calcsize("l") * 8) for n, w in enumerate(reversed(words)))
    except (OSError, ValueError):
        return None


def open_devices(known: Iterable[str] = (), *, keyboards_only: bool = False) -> dict[str, Device]:
    """The keyboards and pointers, by path, without those in `known`. Lid
    switches and headphone jacks are left out by what /sys says about them:
    opening and closing one takes about 10 ms, and there are a dozen."""
    found: dict[str, Device] = {}
    try:
        names = sorted(n for n in os.listdir(DEVICES) if n.startswith("event"))
    except OSError:
        names = []
    for name in names:
        path, keys = os.path.join(DEVICES, name), _keys_of(name)
        if path in known:
            continue
        if keys is not None and not _is_keyboard(keys):
            if keyboards_only or not (keys >> BTN_MOUSE | keys >> BTN_TOUCH) & 1:
                continue
        try:
            device = Device.open(path)
        except OSError:
            continue
        if device is not None:
            found[path] = device
    return found


def modifiers_down(monitor) -> bool:
    """Whether the user holds Control, Shift, Alt or Super: a key freefall
    presses now would become a shortcut."""
    for device in list(getattr(monitor, "_devices", {}).values()):
        try:
            if device.keyboard and keys_down(device.fd) & MODIFIERS:
                return True
        except OSError:  # unplugged
            continue
    return False


def run_hook(monitor) -> None:
    """Watch until stop_hook: what UserInputMonitor runs in its thread."""
    devices = open_devices()
    if not any(d.keyboard for d in devices.values()):
        for device in devices.values():
            device.close()
        monitor.error = NO_ACCESS
        monitor._ready.set()
        return
    stop_read, stop_write = os.pipe2(os.O_CLOEXEC | os.O_NONBLOCK)
    monitor._loop, monitor._devices = stop_write, devices
    with selectors.DefaultSelector() as selector:
        selector.register(stop_read, selectors.EVENT_READ, None)
        for device in devices.values():
            selector.register(device.fd, selectors.EVENT_READ, device)
        monitor._ready.set()
        scanned = time.monotonic()
        try:
            while True:
                for key, _ in selector.select(RESCAN_S):
                    device = key.data
                    if device is None:
                        return
                    try:
                        events = device.read()
                    except OSError:  # unplugged
                        selector.unregister(device.fd)
                        devices.pop(device.path).close()
                        continue
                    now = time.monotonic()
                    for event in events:
                        meaning = device.meaning(*event, now)
                        if meaning is not None:
                            monitor.handle(*meaning, False, now)
                if time.monotonic() - scanned >= RESCAN_S:
                    scanned = time.monotonic()
                    new = open_devices(devices)
                    for device in new.values():
                        selector.register(device.fd, selectors.EVENT_READ, device)
                    devices.update(new)
        finally:
            monitor._devices = {}
            for device in devices.values():
                device.close()
            os.close(stop_read)


def stop_hook(monitor) -> None:
    write, monitor._loop = monitor._loop, None
    if write is not None:
        os.write(write, b"x")
        if monitor._thread is not None:
            monitor._thread.join(2.0)
        os.close(write)
