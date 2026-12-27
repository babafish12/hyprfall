"""The Linux desktop around the input: screenshots without password managers,
the user's own keyboard and mouse, and opening apps."""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time

import pytest
from PIL import Image

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall import _hyprland as hypr
    from freefall.act import interrupt_linux as ev
    from freefall.act import open_linux as opening
    from freefall.act.interrupt import UserInputMonitor
    from freefall.capture import linux as capture
    from freefall.capture.backends import CaptureError, make_backend
    from freefall.safety.killswitch import KillSwitch
    from freefall.types import DisplayGeometry

DISPLAY = DisplayGeometry(display_id=0, x=0, y=0, width_pt=200, height_pt=100, scale=2.0, is_main=True)


def window(cls: str, x: int, y: int, w: int, h: int, address: str = "0x1", ws: int = 1, **more) -> dict:
    place = {"at": [x, y], "size": [w, h], "workspace": {"id": ws}, "mapped": True, "hidden": False}
    return {"address": address, "class": cls, "initialClass": cls, **place, **more}


# --- the compositor


@pytest.fixture
def compositor(tmp_path, monkeypatch):
    """A socket that answers like Hyprland's: replies by request."""
    import socket

    # A relative path: the kernel allows 108 characters for a socket's.
    monkeypatch.chdir(tmp_path)
    folder = opening.Path("hypr") / "sig"
    folder.mkdir(parents=True)
    replies: dict[str, str] = {}
    asked: list[str] = []
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(folder / ".socket.sock"))
    server.listen(8)

    def serve():
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                return
            with client:
                text = client.recv(65536).decode()
                asked.append(text)
                client.sendall(replies.get(text, "ok").encode())

    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setenv("XDG_RUNTIME_DIR", ".")
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "sig")
    yield replies, asked
    server.close()


def test_what_goes_into_lua_stays_one_string(compositor):
    _, asked = compositor
    text = hypr.lua_string('a" .. os.exit() .. "\\n ü')
    hypr.lua(f"print({text})")
    assert asked == ['eval print("a\\034 .. os.exit() .. \\034\\092n \\195\\188")']


def test_a_refused_command_and_a_strange_address_are_errors(compositor):
    replies, asked = compositor
    replies["eval nope()"] = "error: nope is nil"
    with pytest.raises(hypr.HyprlandError, match="nope is nil"):
        hypr.lua("nope()")
    with pytest.raises(hypr.HyprlandError, match="not a window address"):
        hypr.focus_window('0x1" }) os.exit() --')
    assert len(asked) == 1


def test_a_turned_and_scaled_monitor_has_its_size_on_the_desktop(compositor):
    replies, _ = compositor
    replies["j/monitors"] = '[{"id":0,"width":3840,"height":2160,"scale":1.5,"transform":1,"x":0,"y":0}]'
    m = hypr.monitors()[0]
    assert (m["logical_width"], m["logical_height"]) == (1440, 2560)


def test_an_unreadable_lock_state_counts_as_locked(compositor, monkeypatch):
    replies, _ = compositor
    replies["j/locked"] = '{"locked": false}'
    assert hypr.locked() is False
    replies["j/locked"] = "unknown request"
    assert hypr.locked() is True
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE")
    assert hypr.locked() is True and not hypr.available()


# --- screenshots


@pytest.fixture
def grim(tmp_path, monkeypatch):
    """A `grim` that always takes a white picture of 400x200 pixels."""
    exe = tmp_path / "grim"
    picture = tmp_path / "white.ppm"
    Image.new("RGB", (400, 200), "white").save(picture)
    exe.write_text(f'#!/bin/sh\nexec cat "{picture}"\n')
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(hypr, "available", lambda: True)
    monkeypatch.setattr(hypr, "locked", lambda: False)
    monkeypatch.setattr(hypr, "monitors", lambda: [{"id": 0, "name": "X", "activeWorkspace": {"id": 1, "name": "1"}}])
    return exe


def test_a_password_manager_is_black_in_the_picture(grim, monkeypatch):
    shown = [window("org.keepassxc.KeePassXC", 0, 0, 100, 100), window("firefox", 100, 0, 100, 100, "0x2")]
    monkeypatch.setattr(hypr, "windows", lambda: shown)
    image = capture.GrimBackend().grab(DISPLAY, 1280)
    assert image.getpixel((100, 100)) == (0, 0, 0) and image.getpixel((300, 100)) == (255, 255, 255)
    image = capture.GrimBackend(["Firefox"]).grab(DISPLAY, 1280)  # --exclude-app
    assert image.getpixel((300, 100)) == (0, 0, 0)


def test_a_password_manager_on_another_workspace_covers_nothing(grim, monkeypatch):
    monkeypatch.setattr(hypr, "windows", lambda: [window("bitwarden", 0, 0, 200, 100, ws=2)])
    assert capture.GrimBackend().grab(DISPLAY, 1280).getpixel((100, 100)) == (255, 255, 255)


def test_a_window_that_moves_during_the_shot_is_covered_at_both_places(grim, monkeypatch):
    places = iter([[window("1password", 0, 0, 50, 100)], [window("1password", 150, 0, 50, 100)]])
    monkeypatch.setattr(hypr, "windows", lambda: next(places))
    image = capture.GrimBackend().grab(DISPLAY, 1280)
    assert [image.getpixel((x, 100))[0] for x in (50, 200, 350)] == [0, 255, 0]


def test_a_locked_screen_is_not_captured(grim, monkeypatch):
    monkeypatch.setattr(hypr, "locked", lambda: True)
    with pytest.raises(CaptureError, match="locked"):
        capture.GrimBackend().grab(DISPLAY, 1280)


def test_only_hyprland_uses_grim_by_itself(grim, monkeypatch):
    assert make_backend().name == "grim"
    monkeypatch.setattr(hypr, "available", lambda: False)
    pytest.importorskip("mss")
    try:
        assert make_backend().name != "grim"
    except CaptureError:
        pass  # no X11 display here either


# --- the user's own input


def device(**kind) -> tuple[ev.Device, int]:
    read, write = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
    return ev.Device(read, "/dev/input/test", **kind), write


def test_only_escape_and_return_are_passed_on_by_name():
    d, write = device()
    for code in (ev.KEY_ESC, ev.KEY_ENTER, ev.KEY_A):
        os.write(write, ev.EVENT.pack(0, 0, ev.EV_KEY, code, 1))
    assert [d.meaning(*e, 0.0) for e in d.read()] == [("key_down", 53), ("key_down", 36), ("key_down", None)]
    assert d.meaning(ev.EV_KEY, ev.KEY_A, 0, 0.0) is None  # let go
    assert d.meaning(ev.EV_KEY, ev.KEY_A, 2, 0.0) is None  # repeating
    os.close(write)
    d.close()


def test_a_mouse_that_trembles_is_not_a_takeover():
    d, write = device(keyboard=False)
    assert not any(d.meaning(ev.EV_REL, ev.REL_X, 1, t * 0.1) for t in range(100))
    moved = [d.meaning(ev.EV_REL, ev.REL_X, 15, 20 + t * 0.01) for t in range(3)]
    assert moved == [None, None, ("mouse_move", None)]
    assert d.meaning(ev.EV_KEY, ev.BTN_MOUSE, 1, 30.0) == ("mouse_down", None)
    assert d.meaning(ev.EV_REL, ev.REL_WHEEL, -1, 30.0) == ("scroll", None)
    os.close(write)
    d.close()


def test_a_finger_put_down_elsewhere_is_no_movement():
    d, write = device(keyboard=False, touch=True, touch_width=1000)
    assert d.meaning(ev.EV_ABS, ev.ABS_X, 100, 0.0) is None
    d.meaning(ev.EV_KEY, ev.BTN_TOUCH, 0, 0.1)
    d.meaning(ev.EV_KEY, ev.BTN_TOUCH, 1, 0.2)
    assert d.meaning(ev.EV_ABS, ev.ABS_X, 900, 0.2) is None
    assert d.meaning(ev.EV_ABS, ev.ABS_X, 850, 0.25) == ("mouse_move", None)
    os.close(write)
    d.close()


def test_the_monitor_stops_the_task_on_escape_twice_and_ends(monkeypatch):
    d, write = device()
    monkeypatch.setattr(ev, "open_devices", lambda known=(), **k: {} if known else {d.path: d})
    kill, seen = KillSwitch(), []
    monitor = UserInputMonitor(kill, on_user_input=lambda kind, code, at: seen.append(kind)).start()
    assert monitor.error is None
    os.write(write, ev.EVENT.pack(0, 0, ev.EV_KEY, ev.KEY_ESC, 1) * 2)
    deadline = time.monotonic() + 2
    while not kill.stopped and time.monotonic() < deadline:
        time.sleep(0.01)
    assert kill.reason == "Esc pressed twice" and set(seen) == {"key_down"}
    monitor.stop()
    assert not monitor._thread.is_alive()
    os.close(write)


def test_without_access_to_the_keyboard_the_monitor_says_so(monkeypatch):
    monkeypatch.setattr(ev, "open_devices", lambda known=(), **k: {})
    monitor = UserInputMonitor(KillSwitch()).start()
    assert "`input` group" in monitor.error


def test_lid_switches_are_not_even_opened(tmp_path, monkeypatch):
    caps = {
        "event0": "0",
        "event1": "402000000 3803078f800d001 feffffdfffefffff fffffffffffffffe",
        "event2": "10000 0 0 0 0",
    }
    for name, keys in caps.items():
        (tmp_path / "sys" / name / "device" / "capabilities").mkdir(parents=True)
        (tmp_path / "sys" / name / "device" / "capabilities" / "key").write_text(keys + "\n")
        (tmp_path / name).write_text("")
    opened = []
    monkeypatch.setattr(ev, "DEVICES", str(tmp_path))
    monkeypatch.setattr(ev, "SYSFS", str(tmp_path / "sys"))
    monkeypatch.setattr(ev.Device, "open", classmethod(lambda cls, path: opened.append(os.path.basename(path))))
    ev.open_devices()
    ev.open_devices(keyboards_only=True)
    assert opened == ["event1", "event2", "event1"]


# --- open


@pytest.fixture
def apps(tmp_path, monkeypatch):
    folder = tmp_path / "share" / "applications"
    folder.mkdir(parents=True)
    entries = {
        "firefox": "Name=Firefox\nGenericName[de]=Webbrowser\nExec=/usr/lib/firefox/firefox %u",
        "org.gnome.Nautilus": "Name=Files\nName[de]=Dateien\nExec=nautilus --new-window %U",
        "code": "Name=Visual Studio Code\nExec=env A=1 code %F\nStartupWMClass=Code",
        "code-url": "Name=Visual Studio Code - URL Handler\nExec=code --open-url %U\nNoDisplay=true",
        "broken": "Name",
    }
    for name, text in entries.items():
        (folder / f"{name}.desktop").write_text(f"[Desktop Entry]\nType=Application\n{text}\n")
    monkeypatch.setattr(opening, "_data_dirs", lambda: [tmp_path / "share", tmp_path / "none"])
    return opening.installed_apps()


def test_apps_are_found_by_every_name_they_have(apps):
    assert set(apps) == {"firefox", "org.gnome.Nautilus", "code"}
    for said, app_id in {"firefox": "firefox", "webbrowser": "firefox", "Dateien": "org.gnome.Nautilus"}.items():
        assert opening.find_app(said, apps).id == app_id
    assert opening.find_app("studio code", apps).id == "code"  # the only one it can mean
    assert opening.find_app("fire", apps) is None
    assert opening.similar("Visual Code", apps) == ["Visual Studio Code"]


@pytest.fixture
def started(monkeypatch):
    calls: list[tuple] = []
    now = {"windows": [window("firefox", 0, 0, 10, 10, "0xf")], "front": "0xf"}

    def start(*argv):
        calls.append(argv)
        now["windows"] = [*now["windows"], window("new", 0, 0, 10, 10, "0xn", focusHistoryID=0)]

    monkeypatch.setattr(opening, "start", start)
    monkeypatch.setattr(hypr, "windows", lambda: now["windows"])
    monkeypatch.setattr(hypr, "active_window", lambda: {"address": now["front"]})
    monkeypatch.setattr(hypr, "focus_window", lambda a: now.update(front=a) or calls.append(("focus", a)))
    return calls


def test_a_running_app_comes_to_the_front_and_others_are_started(apps, started):
    assert asyncio.run(opening.open_target("Firefox")).how == "focused"
    opened = asyncio.run(opening.open_target("Dateien"))
    assert opened.how == "started" and opened.window["address"] == "0xn"
    assert started == [("focus", "0xf"), ("gtk-launch", "org.gnome.Nautilus"), ("focus", "0xn")]


def test_only_web_links_and_folders_go_to_xdg_open(apps, started, tmp_path):
    asyncio.run(opening.open_target("example.org/a?b=c"))
    asyncio.run(opening.open_target(str(tmp_path)))
    assert [c for c in started if c[0] == "xdg-open"] == [
        ("xdg-open", "https://example.org/a?b=c"),
        ("xdg-open", str(tmp_path)),
    ]
    script = tmp_path / "run.sh"
    script.write_text("")
    for refused in ("file:///etc/passwd", "javascript:alert(1)", str(script), "rm -rf ~", "no such app"):
        with pytest.raises(opening.OpenError):
            asyncio.run(opening.open_target(refused))


@pytest.fixture
def browser(apps, monkeypatch, tmp_path):
    """Firefox is the default browser and runs on a workspace nobody sees."""
    tool = tmp_path / "xdg-mime"
    tool.write_text("#!/bin/sh\necho firefox.desktop\n")
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    state = {
        "windows": [
            window("firefox", 0, 0, 10, 10, "0xf", title="Old"),
            window("code", 0, 0, 10, 10, "0xc", title="x"),
        ],
        "front": "0xc",
        "started": [],
        "then": lambda: state["windows"][0].update(title="New"),
    }

    def start(*argv):
        state["started"].append(argv)
        state["windows"] = [dict(w) for w in state["windows"]]
        state["then"]()

    monkeypatch.setattr(opening, "start", start)
    monkeypatch.setattr(hypr, "windows", lambda: state["windows"])
    monkeypatch.setattr(hypr, "active_window", lambda: {"address": state["front"]})
    monkeypatch.setattr(hypr, "focus_window", lambda a: state.update(front=a))
    return state


def test_a_link_brings_the_running_browser_to_the_front(browser):
    t0 = time.monotonic()
    opened = asyncio.run(opening.open_target("example.org"))
    assert browser["started"] == [("xdg-open", "https://example.org")] and time.monotonic() - t0 < 1
    assert (opened.kind, opened.how, opened.window["address"]) == ("url", "focused", "0xf") and browser[
        "front"
    ] == "0xf"


def test_a_link_that_opens_in_another_window_of_the_browser(browser):
    new = window("firefox", 0, 0, 10, 10, "0xg", title="New", focusHistoryID=0)
    browser["then"] = lambda: browser["windows"].append(new)
    assert asyncio.run(opening.open_target("example.org")).window["address"] == "0xg" and browser["front"] == "0xg"


def test_a_link_whose_tab_has_the_same_title(browser, monkeypatch):
    monkeypatch.setattr(opening, "TAB_TIMEOUT_S", 0.1)
    browser["then"] = lambda: None
    assert asyncio.run(opening.open_target("example.org")).window["address"] == "0xf" and browser["front"] == "0xf"


def test_a_browser_that_does_not_run_is_waited_for(browser):
    new = window("firefox", 0, 0, 10, 10, "0xn", title="New", focusHistoryID=0)
    browser["windows"] = browser["windows"][1:]
    browser["then"] = lambda: browser["windows"].append(new)
    opened = asyncio.run(opening.open_target("example.org"))
    assert opened.how == "started" and browser["front"] == "0xn"


def test_the_menu_is_only_read_again_when_something_changed(apps, tmp_path, monkeypatch):
    read, reads = opening._read_apps, []
    monkeypatch.setattr(opening, "_read_apps", lambda: reads.append(1) or read())
    opening.installed_apps()
    opening.installed_apps()
    assert not reads
    (tmp_path / "share" / "applications" / "new.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=New\nExec=new\n"
    )
    assert "new" in opening.installed_apps() and reads == [1]
