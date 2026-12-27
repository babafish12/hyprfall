"""A small Wayland client that owns one virtual pointer and virtual keyboards.

Wayland has no call for moving the pointer or pressing a key. Compositors that
speak the wlroots protocols (Hyprland, Sway) let a client create input devices
of its own instead: `zwlr_virtual_pointer_v1` and `zwp_virtual_keyboard_v1`.
What goes through them arrives like input from a real device, and it needs
neither root nor /dev/uinput.

Only the few messages those two protocols need are written here, so there is
no dependency on libwayland. Wire format: object id, then size and opcode in
one word, then the arguments in 32-bit steps, all in the machine's byte order.
"""

from __future__ import annotations

import os
import socket
import struct
import time
from typing import Mapping, Sequence

DISPLAY_ID = 1
SEAT, POINTERS, KEYBOARDS = "wl_seat", "zwlr_virtual_pointer_manager_v1", "zwp_virtual_keyboard_manager_v1"
KEYMAP_TEXT_V1 = 1
VERTICAL, HORIZONTAL = 0, 1
SOURCE_WHEEL = 0
WHEEL_CLICK = 15  # what one click of a real wheel reports, in degrees


class WaylandError(RuntimeError):
    """The compositor is unreachable, lacks a protocol or refused a request."""


def socket_path(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    name = env.get("WAYLAND_DISPLAY") or ""
    if os.path.isabs(name):
        return name
    runtime = env.get("XDG_RUNTIME_DIR")
    if not name or not runtime:
        raise WaylandError("no Wayland session found (WAYLAND_DISPLAY)")
    return os.path.join(runtime, name)


def _uints(*values: int) -> bytes:
    return struct.pack(f"={len(values)}I", *(v & 0xFFFFFFFF for v in values))


def _string(text: str) -> bytes:
    raw = text.encode() + b"\0"
    return _uints(len(raw)) + raw + b"\0" * (-len(raw) % 4)


def _fixed(value: float) -> int:
    """Wayland's 24.8 fixed-point number."""
    return round(value * 256)


def _now_ms() -> int:
    return int(time.monotonic() * 1000)


class Connection:
    def __init__(self, path: str | None = None, timeout: float = 2.0):
        path = path or socket_path()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        self._sock.settimeout(timeout)
        self._buf = b""
        self._last_id = DISPLAY_ID
        self._done: set[int] = set()
        self.globals: dict[str, tuple[int, int]] = {}  # interface -> (name, version)
        try:
            self._sock.connect(path)
        except OSError as exc:
            self._sock.close()
            raise WaylandError(f"cannot reach the Wayland compositor: {exc}") from None
        self._registry = self.new_id()
        self.send(DISPLAY_ID, 1, _uints(self._registry))
        self.roundtrip()

    def new_id(self) -> int:
        self._last_id += 1
        return self._last_id

    def send(self, obj: int, opcode: int, payload: bytes = b"", fds: Sequence[int] = ()) -> None:
        message = struct.pack("=IHH", obj, opcode, 8 + len(payload)) + payload
        try:
            if fds:
                socket.send_fds(self._sock, [message], list(fds))
            else:
                self._sock.sendall(message)
        except OSError as exc:
            raise self._why(exc) from None

    def bind(self, interface: str, version: int = 1) -> int:
        if interface not in self.globals:
            raise WaylandError(f"this compositor does not offer {interface}")
        name, offered = self.globals[interface]
        obj = self.new_id()
        self.send(self._registry, 0, _uints(name) + _string(interface) + _uints(min(version, offered), obj))
        return obj

    def roundtrip(self) -> None:
        """Wait until the compositor has handled everything sent so far. A
        refused request surfaces here as a WaylandError."""
        callback = self.new_id()
        self.send(DISPLAY_ID, 0, _uints(callback))
        while callback not in self._done:
            self._read()
        self._done.discard(callback)

    def close(self) -> None:
        self._sock.close()

    def _why(self, exc: OSError) -> WaylandError:
        """A broken connection usually has the reason waiting in the socket."""
        try:
            while True:
                self._read()
        except WaylandError as reason:
            return reason
        except OSError:
            return WaylandError(f"the connection to the compositor broke: {exc}")

    def _read(self) -> None:
        try:
            chunk = self._sock.recv(65536)
        except TimeoutError:
            raise WaylandError("the compositor did not answer in time") from None
        except OSError as exc:
            raise WaylandError(f"the connection to the compositor broke: {exc}") from None
        if not chunk:
            raise WaylandError("the compositor closed the connection")
        self._buf += chunk
        while len(self._buf) >= 8:
            obj, opcode, size = struct.unpack_from("=IHH", self._buf)
            if size < 8:
                raise WaylandError("the compositor sent a malformed message")
            if len(self._buf) < size:
                break
            body, self._buf = self._buf[8:size], self._buf[size:]
            self._event(obj, opcode, body)

    def _event(self, obj: int, opcode: int, body: bytes) -> None:
        if obj == DISPLAY_ID and opcode == 0:  # error(object, code, message)
            text = body[12:].split(b"\0")[0].decode("utf-8", "replace")
            raise WaylandError(f"the compositor refused a request: {text}")
        if obj == DISPLAY_ID:
            return  # delete_id: ids are never reused here
        if obj == self._registry:
            if opcode == 0:  # global(name, interface, version)
                name, length = struct.unpack_from("=II", body)
                interface = body[8 : 8 + length - 1].decode("utf-8", "replace")
                version = struct.unpack_from("=I", body, 8 + length + (-length % 4))[0]
                self.globals[interface] = (name, version)
            return
        if opcode == 0 and len(body) == 4:
            self._done.add(obj)  # wl_callback.done; nothing else bound here sends events that matter


class VirtualPointer:
    def __init__(self, conn: Connection, manager: int, seat: int):
        self._conn = conn
        self._id = conn.new_id()
        conn.send(manager, 0, _uints(seat, self._id))

    def move(self, x: int, y: int, width: int, height: int) -> None:
        """To (x, y) on a desktop that is width by height in the same unit."""
        self._conn.send(self._id, 1, _uints(_now_ms(), x, y, width, height))
        self._frame()

    def button(self, code: int, down: bool) -> None:
        self._conn.send(self._id, 2, _uints(_now_ms(), code, int(down)))
        self._frame()

    def wheel(self, axis: int, direction: int) -> None:
        """One click of the wheel: 1 is down or right, -1 up or left."""
        self._conn.send(self._id, 5, _uints(SOURCE_WHEEL))
        self._conn.send(self._id, 7, _uints(_now_ms(), axis, _fixed(WHEEL_CLICK * direction), direction))
        self._frame()

    def _frame(self) -> None:
        self._conn.send(self._id, 4)

    def close(self) -> None:
        self._conn.send(self._id, 8)


class VirtualKeyboard:
    def __init__(self, conn: Connection, manager: int, seat: int):
        self._conn = conn
        self._id = conn.new_id()
        conn.send(manager, 0, _uints(seat, self._id))

    def keymap(self, text: str) -> None:
        data = text.encode() + b"\0"
        fd = os.memfd_create("freefall-keymap", os.MFD_CLOEXEC)
        try:
            with os.fdopen(os.dup(fd), "wb") as f:
                f.write(data)
            self._conn.send(self._id, 0, _uints(KEYMAP_TEXT_V1, len(data)), [fd])
        finally:
            os.close(fd)
        self.modifiers(0)

    def key(self, code: int, down: bool) -> None:
        """`code`: the kernel's key code (linux/input-event-codes.h)."""
        self._conn.send(self._id, 1, _uints(_now_ms(), code, int(down)))

    def modifiers(self, mask: int) -> None:
        self._conn.send(self._id, 2, _uints(mask, 0, 0, 0))

    def close(self) -> None:
        self._conn.send(self._id, 3)
