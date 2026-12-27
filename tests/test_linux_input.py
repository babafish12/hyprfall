"""Mouse and keyboard on Linux, against a stand-in for the compositor that
speaks the real wire format: what a click, a shortcut and a text send."""

from __future__ import annotations

import os
import socket
import struct
import sys
import threading
from itertools import pairwise
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall import _hyprland as hypr
    from freefall import _wayland as wl
    from freefall.act import linux as backend
    from freefall.act import xkb
    from freefall.act.events import OSEvent

GLOBALS = [("wl_seat", 9), ("zwlr_virtual_pointer_manager_v1", 2), ("zwp_virtual_keyboard_manager_v1", 1)]


class Compositor:
    """Answers wl_display.sync and the registry, and writes down the rest."""

    def __init__(self, path: str, offered=GLOBALS, refuse: str = ""):
        self.names = {n + 1: (i, v) for n, (i, v) in enumerate(offered)}
        self.refuse = refuse
        self.kinds: dict[int, str] = {1: "display"}
        self.got: list[tuple] = []
        self.keymaps: list[str] = []
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(path)
        self._server.listen(1)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        client, _ = self._server.accept()
        buf, fds = b"", []
        with client:
            while True:
                try:
                    data, new, _, _ = socket.recv_fds(client, 65536, 8)
                except OSError:
                    return
                if not data:
                    return
                buf += data
                fds += new
                while len(buf) >= 8:
                    obj, op, size = struct.unpack_from("=IHH", buf)
                    if len(buf) < size:
                        break
                    body, buf = buf[8:size], buf[size:]
                    self._handle(client, obj, op, body, fds)

    def _send(self, client, obj: int, op: int, body: bytes) -> None:
        client.sendall(struct.pack("=IHH", obj, op, 8 + len(body)) + body)

    def _handle(self, client, obj: int, op: int, body: bytes, fds: list[int]) -> None:
        args = struct.unpack(f"={len(body) // 4}I", body)
        kind = self.kinds.get(obj, "?")
        if kind == "display" and op == 0:
            if self.refuse and len(self.kinds) > 3:
                text = self.refuse.encode() + b"\0"
                text += b"\0" * (-len(text) % 4)
                self._send(client, 1, 0, struct.pack("=III", obj, 1, len(self.refuse) + 1) + text)
                return
            self._send(client, args[0], 0, struct.pack("=I", 0))
        elif kind == "display":
            self.kinds[args[0]] = "registry"
            for name, (interface, version) in self.names.items():
                raw = interface.encode() + b"\0"
                raw += b"\0" * (-len(raw) % 4)
                head = struct.pack("=II", name, len(interface) + 1)
                self._send(client, args[0], 0, head + raw + struct.pack("=I", version))
        elif kind == "registry":
            self.kinds[args[-1]] = self.names[args[0]][0]
        elif kind.startswith("zwlr_virtual_pointer_manager"):
            self.kinds[args[1]] = "pointer"
        elif kind.startswith("zwp_virtual_keyboard_manager"):
            self.kinds[args[1]] = "keyboard"
        elif kind == "pointer":
            name = {1: "move", 2: "button", 5: "source", 7: "wheel", 8: "gone"}.get(op)
            if name == "wheel":
                self.got.append(("wheel", args[1], struct.unpack("=i", body[-4:])[0]))
            elif name in ("move", "button"):
                self.got.append((name, *args[1:]))
            elif name == "gone":
                self.got.append(("pointer gone",))
        elif kind == "keyboard":
            if op == 0:
                fd = fds.pop(0)
                self.keymaps.append(os.pread(fd, args[1], 0).rstrip(b"\0").decode())
                os.close(fd)
            elif op == 1:
                self.got.append(("key", args[1], args[2]))
            elif op == 2:
                self.got.append(("mods", args[0]))


@pytest.fixture(autouse=True)
def here(tmp_path, monkeypatch):
    """Sockets by a relative path: an absolute one may be over the 108
    characters the kernel allows, depending on the temporary folder."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_RUNTIME_DIR", ".")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wl")


@pytest.fixture
def desk(monkeypatch):
    """A backend on a Swiss keyboard and one 1920x1200 monitor."""
    compositor = Compositor("wl")
    state = {"locked": False, "cursor": None}
    board = {"main": True, "layout": "us,ch", "variant": ",", "active_layout_index": 1, "options": "", "model": ""}
    monkeypatch.setattr(hypr, "query", lambda what: {"devices": {"keyboards": [board]}}[what])
    monkeypatch.setattr(hypr, "locked", lambda: state["locked"])
    screen = {"id": 0, "x": 0, "y": 0, "logical_width": 1920, "logical_height": 1200}
    monkeypatch.setattr(hypr, "monitors", lambda: [screen])

    def cursor():
        if state["cursor"] is not None:
            return state["cursor"]
        x, y, w, h = next((g for g in reversed(compositor.got) if g[0] == "move"), (0, 0, 0, 1, 1))[1:]
        return x / w * 1920, y / h * 1200

    monkeypatch.setattr(hypr, "cursor", cursor)
    for name in ("KEYMAP_SETTLE_S", "CHAR_GAP_S", "WHEEL_GAP_S"):
        monkeypatch.setattr(backend, name, 0)
    b = backend.WaylandBackend()
    b.compositor, b.state = compositor, state
    yield b
    b.close()


def keys(desk) -> list[tuple]:
    return [g for g in desk.compositor.got if g[0] == "key"]


def test_a_click_moves_there_and_presses_the_button(desk):
    for kind in ("mouse_move", "mouse_down", "mouse_up"):
        desk.post(OSEvent(kind, 640.5, 400))
    moves = [g for g in desk.compositor.got if g[0] == "move"]
    assert moves[0] == ("move", 640.5 * 64, 400 * 64, 1920 * 64, 1200 * 64)
    assert [g for g in desk.compositor.got if g[0] == "button"] == [("button", 0x110, 1), ("button", 0x110, 0)]


def test_a_pointer_that_is_there_already_moves_a_pixel_before_it_clicks_or_scrolls(desk):
    def moves():
        got = [g[1] / 64 for g in desk.compositor.got if g[0] == "move"]
        desk.compositor.got.clear()
        return got

    desk.post(OSEvent("mouse_move", 640, 400))
    moves()
    desk.state["cursor"] = (640.0, 400.0)
    desk.post(OSEvent("scroll", 640, 400, dy=-1))
    assert moves() == [639, 640]
    desk.post(OSEvent("mouse_down", 640, 400))
    assert moves() == [639, 640]
    desk.post(OSEvent("mouse_up", 640, 400))
    desk.post(OSEvent("mouse_down", 640, 400))  # a double click stays where it is
    assert 639 not in moves()


def test_nothing_is_clicked_when_the_pointer_is_held_elsewhere(desk):
    desk.state["cursor"] = (10.0, 10.0)
    with pytest.raises(backend.InputError, match="did not reach"):
        desk.post(OSEvent("mouse_down", 640, 400))
    assert not [g for g in desk.compositor.got if g[0] == "button"]
    desk.post(OSEvent("mouse_up", 640, 400))  # letting go works from anywhere
    assert [g for g in desk.compositor.got if g[0] == "button"] == [("button", 0x110, 0)]


def test_a_locked_screen_gets_no_input_but_keys_come_up(desk):
    desk.post(OSEvent("key_down", key="cmd"))
    desk.state["locked"] = True
    for e in (OSEvent("unicode", text="a"), OSEvent("key_down", key="a"), OSEvent("mouse_move", 1, 1)):
        with pytest.raises(backend.InputError, match="locked"):
            desk.post(e)
    desk.post(OSEvent("key_up", key="cmd"))
    assert keys(desk) == [("key", 125, 1), ("key", 125, 0)]


class Way:
    """The pointer on its way, on a clock of its own."""

    def __init__(self, desk, monkeypatch, wake_late=0.0):
        self.desk, self.now, self.late = desk, 100.0, wake_late
        clock = SimpleNamespace(monotonic=lambda: self.now, sleep=self.sleep)
        monkeypatch.setattr(backend, "time", clock)

    def sleep(self, seconds):
        self.now += seconds + self.late

    def go(self, start, end, steps=10_000) -> tuple[float, list[tuple[float, float]]]:
        """How long it took and where the pointer was on the way."""
        self.desk.state["cursor"], began, before = start, self.now, len(self.desk.compositor.got)
        for n, wait in enumerate(self.desk.way(*end), 1):
            self.sleep(wait)
            if n == steps:
                break
        self.desk._conn.roundtrip()  # everything has arrived
        took, self.desk.state["cursor"] = self.now - began, None
        return took, [(g[1] / 64, g[2] / 64) for g in self.desk.compositor.got[before:] if g[0] == "move"]


@pytest.fixture
def way(desk, monkeypatch):
    return Way(desk, monkeypatch)


@pytest.mark.parametrize("glide", ["instant", "", "warp"])
def test_the_pointer_jumps_unless_it_is_to_glide(desk, monkeypatch, glide):
    def asked(*_):
        raise AssertionError("a jump asks for nothing")

    assert backend.WaylandBackend.glide == "instant"
    desk.glide = glide
    monkeypatch.setattr(hypr, "cursor", asked)
    monkeypatch.setattr(hypr, "monitors", asked)
    assert list(desk.way(640, 400)) == [] and not [g for g in desk.compositor.got if g[0] == "move"]


@pytest.mark.parametrize(
    "glide, far, seconds",
    [
        ("fast", 800, 0.12),
        ("natural", 800, 0.35),
        ("natural", 200, 0.175),  # a quarter of the way in half the time
        ("fast", 3, 0.0),  # already there
        ("natural", 1800, 0.525),  # as long as it ever takes
    ],
)
def test_a_glide_takes_its_time_by_how_far_it_is(desk, way, glide, far, seconds):
    desk.glide = glide
    took, points = way.go((50, 600), (50 + far, 600))
    assert took == pytest.approx(seconds, abs=0.009) and len(points) == pytest.approx(seconds / 0.008, abs=1.1)


def test_a_glide_goes_straight_there_slowly_at_first_and_in_the_end(desk, way):
    desk.glide = "natural"
    _, points = way.go((100, 1100), (1700, 300))
    assert all(y == pytest.approx(1100 - (x - 100) / 2, abs=0.05) for x, y in points)
    steps = [b[0] - a[0] for a, b in pairwise(points)]
    top = steps.index(max(steps))
    assert min(steps) >= 0 and 0.4 < top / len(steps) < 0.6
    assert steps[0] < max(steps) / 20 and steps[-1] < max(steps) / 20
    assert points[0] == (100, 1100) and 1690 < points[-1][0] <= 1700


def test_a_glide_is_there_in_time_on_a_busy_computer(desk, monkeypatch):
    desk.glide = "natural"
    took, points = Way(desk, monkeypatch, wake_late=0.03).go((100, 600), (900, 600))
    assert took < 0.4 and len(points) < 12


def test_a_glide_ends_where_nobody_asks_for_the_next_step(desk, way):
    desk.glide = "natural"
    _, points = way.go((100, 600), (900, 600), steps=20)
    assert len(points) == 20 and 200 < points[-1][0] < 700
    desk._conn.roundtrip()
    assert len([g for g in desk.compositor.got if g[0] == "move"]) == 20


def test_a_locked_screen_has_no_glide(desk, way):
    desk.glide, desk.state["locked"] = "natural", True
    assert way.go((100, 600), (900, 600)) == (0.0, [])


def test_a_glide_crosses_from_one_monitor_to_the_next(desk, way, monkeypatch):
    left = {"id": 0, "x": -1000, "y": 200, "logical_width": 1000, "logical_height": 600}
    right = {"id": 1, "x": 0, "y": 0, "logical_width": 1920, "logical_height": 1200}
    monkeypatch.setattr(hypr, "monitors", lambda: [left, right])
    desk.glide = "fast"
    _, points = way.go((-900, 700), (1500, 100))
    # What is sent counts from the corner of the box around both.
    assert points[0] == (100, 700) and points[-1][0] <= 2500 and points[-1][1] >= 100
    assert {g[3:] for g in desk.compositor.got if g[0] == "move"} == {(2920 * 64, 1200 * 64)}


@pytest.mark.parametrize("glide, moves", [("instant", 1), ("fast", 1), ("natural", 5)])
def test_a_drag_goes_at_the_pace_of_a_hand_only_if_the_pointer_does(desk, way, glide, moves):
    desk.glide = glide
    desk.post(OSEvent("mouse_down", 100, 100, button="left"))
    before = way.now
    desk.post(OSEvent("mouse_drag", 180, 100, button="left"))
    points = [g[1] / 64 for g in desk.compositor.got if g[0] == "move"]
    assert len(points) == 1 + moves and points == sorted(points) and points[-1] == 180
    assert way.now - before == pytest.approx(0.032 if glide == "natural" else 0)


def test_text_goes_out_as_the_keys_of_the_users_layout(desk):
    desk.post(OSEvent("unicode", text="zY@\n"))
    # On a Swiss keyboard Z is where a US one has Y, and @ is AltGr+2.
    assert keys(desk) == [
        ("key", 21, 1),
        ("key", 21, 0),
        ("key", 42, 1),
        ("key", 44, 1),
        ("key", 44, 0),
        ("key", 42, 0),
        ("key", 100, 1),
        ("key", 3, 1),
        ("key", 3, 0),
        ("key", 100, 0),
        ("key", 28, 1),
        ("key", 28, 0),
    ]
    assert len(desk.compositor.keymaps) == 1


def test_characters_without_a_key_borrow_letter_keys_for_a_moment(desk):
    desk.post(OSEvent("unicode", text="aÄ~b"))
    own, borrowed, again = desk.compositor.keymaps
    assert own == again and "U00C4" in borrowed and "U007E" in borrowed
    assert xkb.compiles(borrowed)
    assert [k for k in keys(desk) if k[2]] == [("key", 30, 1), ("key", 16, 1), ("key", 17, 1), ("key", 48, 1)]


def test_a_shortcut_uses_the_labelled_key(desk):
    for e in (("key_down", "control"), ("key_down", "z"), ("key_up", "z"), ("key_up", "control")):
        desk.post(OSEvent(e[0], key=e[1]))
    assert keys(desk) == [("key", 29, 1), ("key", 21, 1), ("key", 21, 0), ("key", 29, 0)]
    assert [g for g in desk.compositor.got if g[0] == "mods"][-2:] == [("mods", 4), ("mods", 0)]


def test_backspace_and_delete_keep_freefalls_names(desk):
    for key in ("delete", "forwarddelete"):
        desk.post(OSEvent("key_down", key=key))
        desk.post(OSEvent("key_up", key=key))
    assert [k[1] for k in keys(desk) if k[2]] == [14, 111]


@pytest.mark.parametrize("dy, dx, expected", [(-6, 0, (0, 1, 4)), (3, 0, (0, -1, 2)), (0, -1, (1, 1, 1))])
def test_scrolling_is_wheel_clicks(desk, dy, dx, expected):
    desk.post(OSEvent("scroll", 100, 100, dy=dy, dx=dx))
    axis, direction, count = expected
    assert [g for g in desk.compositor.got if g[0] == "wheel"] == [("wheel", axis, direction)] * count


def test_what_cannot_be_typed_is_refused_before_the_first_key(desk):
    assert "emoji" in desk.refuses_text("gut 👍")
    assert "U+001B" in desk.refuses_text("a\x1b[A")
    assert desk.refuses_text("Grüße – „ja“, 5 €\n\tÄÖÜ") is None
    with pytest.raises(backend.InputError):
        desk.post(OSEvent("unicode", text="gut 👍"))
    assert not keys(desk)


def test_a_compositor_without_the_protocols_says_which_one_is_missing():
    Compositor("wl", offered=GLOBALS[:1])
    conn = wl.Connection()
    with pytest.raises(wl.WaylandError, match="zwlr_virtual_pointer_manager_v1"):
        conn.bind(wl.POINTERS)
    conn.close()


def test_a_refused_request_surfaces_with_its_reason():
    Compositor("wl", refuse="not allowed")
    conn = wl.Connection()
    conn.bind(wl.SEAT)
    conn.bind(wl.POINTERS)
    with pytest.raises(wl.WaylandError, match="not allowed"):
        conn.roundtrip()
    conn.close()


@pytest.mark.parametrize("layout, variant", [("us", ""), ("de", ""), ("ch", "fr"), ("fr", ""), ("gb", "")])
def test_plain_text_has_a_key_on_common_layouts(layout, variant):
    k = xkb.Keymap(layout, variant)
    assert all(k.stroke(ch) for ch in "abcxyz0123456789 .,:;-_/()=?!\"'+*")
    assert {"Shift", "Control", "Mod1", "Mod4"} <= set(k.modifier_codes)
    assert all(k.stroke(ch).code <= xkb.LAST_CODE for ch in "#abc")


def test_an_unknown_layout_is_an_error():
    with pytest.raises(xkb.KeymapError):
        xkb.Keymap("no-such-layout")
