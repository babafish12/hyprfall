"""`freefall talk` and their Hyprland config: what a key does, what is open,
and what of it nobody else gets to see."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import time
from contextlib import asynccontextmanager

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall import _hyprland as hypr
    from freefall.talk import binds, open_windows, recording
    from freefall.talk import knowledge as k

    needs_lua = pytest.mark.skipif(not any(map(shutil.which, recording.INTERPRETERS)), reason="needs lua")
else:
    needs_lua = pytest.mark.skip

MAIN = """
local more = require("keys/apps")
require("rules")
require("not.there")
local mod = "SUPER"
hl.monitor({ output = "", mode = "preferred" })
hl.env("SHOP_TOKEN", "sk-live-4242424242")
for i = 1, 9 do
  hl.bind(mod .. " + " .. i, hl.dsp.focus({ workspace = i }))
  hl.bind(mod .. " + SHIFT + " .. i, hl.dsp.window.move({ workspace = i, follow = false }))
end
for _, way in ipairs({ "left", "right", "up", "down" }) do
  hl.bind(mod .. " + " .. way, hl.dsp.focus({ direction = way }))
end
hl.bind(mod .. " + C", hl.dsp.window.close())
hl.bind(mod .. " + X", hl.dsp.window.kill())
hl.unbind("SUPER+X")
hl.bind(mod .. " + F", function()
  local w = hl.get_active_window()
  if w and not w.floating then hl.dispatch(hl.dsp.window.float({ action = "toggle" })) end
  hl.timer(function() hl.dispatch(hl.dsp.window.center()) end, { timeout = 50 })
end)
hl.define_submap("resize", function()
  hl.bind("l", hl.dsp.window.resize({ x = 40, y = 0, relative = true }))
  hl.bind("escape", hl.dsp.submap("reset"))
end)
hl.on("hyprland.start", function() hl.exec_cmd("uwsm app -- barthing --token abc123") hl.exec_cmd("syncthing") end)
hl.config({ general = { layout = "dwindle" } })
hl.gesture({ fingers = 3, direction = "horizontal", action = "workspace" })
"""
APPS_LUA = """
hl.bind("SUPER + Q", hl.dsp.exec_cmd("kitty --title work"))
hl.bind("SUPER + W", hl.dsp.exec_cmd("firefox https://steve:hunter2@example.org/?key=1"))
hl.bind("SUPER + SPACE", hl.dsp.exec_cmd("pkill fuzzel || fuzzel"))
hl.bind("SUPER + T", hl.dsp.exec_cmd("wtype 'my secret phrase'"))
hl.bind("SUPER + H", hl.dsp.exec_cmd("curl -H 'Authorization: Bearer eyJhbGciOiJ' https://home.example.org/light"))
hl.bind("SUPER + B", hl.dsp.exec_cmd("API_KEY=topsecretvalue backup --password letmein --to nas"))
return {}
"""
RULES_LUA = """
hl.window_rule({ match = { class = "^(pavucontrol|calc)$" }, float = true })
hl.window_rule({ match = { class = "^(discord)$" }, workspace = "4 silent" })
hl.window_rule({ match = { class = ".*", floating = true }, opacity = 0.9 })
hl.workspace_rule({ workspace = "special:magic", on_created_empty = "kitty" })
"""


@pytest.fixture
def config(tmp_path):
    """A config of three files, all of it made up."""
    folder = tmp_path / "hypr"
    (folder / "keys").mkdir(parents=True)
    (folder / "hyprland.lua").write_text(MAIN)
    (folder / "keys/apps.lua").write_text(APPS_LUA)
    (folder / "rules.lua").write_text(RULES_LUA)
    return folder / "hyprland.lua"


def record(config, text=None):
    if text is not None:
        config.write_text(text)
    return asyncio.run(recording.record(config))


def live(recorded, forgets=False):
    """The binds as the running Hyprland tells them after reading that config,
    and what it still knows of their arguments."""
    told, details = [], []
    for item in recorded["binds"]:
        if item.get("off"):
            continue
        mask, key = binds.combo(item["keys"])[0], item["keys"].split(" + ")[-1]
        name = str(item["does"]).rsplit(".", 1)[-1]
        told.append(
            {
                "modmask": mask,
                "key": key,
                "submap": item["submap"],
                "dispatcher": "function: 0x5" if name == "function" else f"HL.Dispatcher({name})",
                "arg": str(len(told) + 10),
                "description": "",
            }
        )
        first = (item.get("args") or [""])[0]
        details.append([str(first) if name == "exec_cmd" and not forgets else ""])
    return told, details


@pytest.fixture
def hyprland(monkeypatch):
    """What the running one says: a dict to change."""
    says = {
        "monitors": [dict(id=0, name="eDP-1", width=2880, height=1800, scale=1.5, x=0, y=0, focused=True)],
        "clients": [],
        "binds": [],
    }
    says["monitors"][0]["activeWorkspace"] = {"id": 1, "name": "1"}
    details: list[list[str]] = []

    def request(text):
        if text.startswith("repl"):
            return "dwindle\x1f4.0\x1f8.0\x1fch\x1f1\n"
        return json.dumps(says[text.removeprefix("j/")])

    monkeypatch.setattr(hypr, "request", request)
    monkeypatch.setattr(binds, "_details", lambda refs: details or [[""] for _ in refs])
    monkeypatch.setattr(binds, "_recorded", [])
    monkeypatch.setattr(open_windows, "_hidden", ())

    def with_config(recorded, **more):
        says["binds"], details[:] = live(recorded, **more)
        binds.remember(recorded["binds"])

    says["with_config"] = with_config
    return says


def window(cls, title="", ws=1, order=1, **more):
    place = {"id": ws, "name": str(ws)} if isinstance(ws, int) else {"name": ws}
    looks = {"class": cls, "initialClass": cls, "title": title, "workspace": place, "focusHistoryID": order}
    return {**looks, "mapped": True, "hidden": False, "address": "0x1", **more}


# --- reading the config


@needs_lua
def test_the_config_in_short(config, hyprland):
    recorded = record(config)
    assert recorded["ok"] is True and recorded["files"] == 3
    hyprland["with_config"](recorded)
    lines = k.describe(recorded, binds.bound(), "Firefox").splitlines()
    text = "\n".join(lines)
    assert "Monitors: eDP-1 1920x1200 at 0,0. Layout dwindle, gaps 4 and 8, keyboard ch." in text
    assert "The focus follows the pointer." in text
    assert "Main apps: browser Firefox, terminal kitty, launcher fuzzel (SUPER + SPACE)." in text
    keys = next(line for line in lines if line.startswith("SUPER: "))
    for told in (
        "Q kitty",
        "SPACE fuzzel",
        "1-9 workspace 1-9",
        "arrows focus that way",
        "C close window",
        "F float window on/off, center window",
        "W firefox example.org",
    ):
        assert told in keys, told
    assert " X " not in keys  # taken back with unbind
    assert "SUPER + SHIFT: 1-9 send window to workspace 1-9 and stay" in lines
    assert "in mode resize, without a modifier: L resize window 40,0; escape leave this mode" in lines
    assert "float: pavucontrol/calc; on workspace 4: discord; workspace special:magic starts kitty." in text
    assert "Touchpad: 3 fingers horizontal workspace." in text
    assert "Started with the session: barthing, syncthing." in text


@needs_lua
def test_nothing_secret_is_told(config, hyprland):
    recorded = record(config)
    hyprland["clients"] = [
        window("firefox", "Reset ?token=abcdef123456 - Shop", order=0),
        window("kitty", "ssh root@10.0.0.7 -p hunter2"),
        window("org.keepassxc.KeePassXC", "Passwords.kdbx"),
        window("firefox", "Konto - Mozilla Firefox Private Browsing"),
    ]
    for forgets in (False, True):  # also with what only the recording knows
        hyprland["with_config"](recorded, forgets=forgets)
        told = k.describe(recorded, binds.bound(), "") + k.now()
        for (
            secret
        ) in "sk-live hunter2 steve phrase eyJ topsecret letmein abc123 abcdef 10.0.0.7 Passwords. Konto".split():
            assert secret not in told, secret
        assert "wtype" in told and "backup" in told and "KeePassXC" in told  # that they are there may be known


@pytest.mark.parametrize(
    "line, told",
    [
        ("kitty", "kitty"),
        ("uwsm app -- kitty -e btop", "kitty btop"),
        ("~/bin/volume.sh up 5%", "volume.sh up 5%"),
        ("sh -c 'grim -g \"$(slurp)\" - | wl-copy'", "grim, wl-copy"),
        ("wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%+", "wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%+"),
        ("mysql -u root -phunter2 shop", "mysql"),
        ("notify-send 'Door code' 4711", "notify-send"),
        ("app --api-key=abc123 --verbose", "app --verbose"),
        ("app --password abc123 run", "app run"),
        ("TOKEN=abc123 app", "app"),
        ("sudo -u steve -p abc123 app", "app"),
        ("uwsm app -s abc123 -- app", "app"),
        ("env -u X TOKEN=abc123 setsid -f app", "app"),
        ("firefox 'https://a:b@example.org/x?session=1'", "firefox example.org"),
        ("python ~/scripts/lamp.py on", "lamp.py"),
        ("", ""),
        ("'", ""),
    ],
)
def test_of_a_command_only_the_harmless_part_is_told(line, told):
    assert binds.command(line) == told


@needs_lua
def test_the_config_cannot_do_anything_while_it_is_read(config, tmp_path, monkeypatch):
    monkeypatch.setenv("SHOP_PASSWORD", "hunter2")
    outside, inside = tmp_path / "outside.txt", config.parent / "inside.txt"
    outside.write_text("not for it")
    recorded = record(
        config,
        f"""
        local function say(what) hl.bind("SUPER + A", hl.dsp.exec_cmd(tostring(what))) end
        os.execute("touch {tmp_path}/ran")
        io.popen("touch {tmp_path}/ran"):read("*a")
        say(io.open("{outside}", "r"))
        say(io.open("{config.parent}/../outside.txt"))
        say(io.open("{inside}", "w"))
        say(os.remove("{outside}"))
        say(os.getenv("SHOP_PASSWORD"))
        say(os.getenv("NOT_SET"))
        say(package.loadlib and package.loadlib("libc.so.6", "system"))
        say(debug.getregistry)
        say(getmetatable("").__index.dump == nil or load(string.dump(function() end), "x", "b"))
        say(#(io.open("{config}"):read("*a")) > 100)
        """,
    )
    said = [item["args"][0] for item in recorded["binds"]]
    assert recorded["ok"] is True
    assert said == ["nil", "nil", "nil", "nil", "$SHOP_PASSWORD", "nil", "nil", "nil", "nil", "true"]
    assert not (tmp_path / "ran").exists() and not inside.exists() and outside.read_text() == "not for it"


@needs_lua
@pytest.mark.parametrize(
    "ending",
    [
        "while true do end",
        "local function f() return f() end f()",
        "pcall(function() while true do end end) while true do pcall(error) end",
        "local t = {} for i = 1, 1e12 do t[i] = ('x'):rep(1e6) .. i end",
        "error('broken')",
        "this is no lua",
    ],
)
def test_a_config_that_never_ends_or_is_broken(config, ending, monkeypatch):
    monkeypatch.setattr(recording, "RECORD_S", 1.0)
    before = time.monotonic()
    recorded = record(config, f'hl.bind("SUPER + Q", hl.dsp.exec_cmd("kitty"))\n{ending}')
    assert time.monotonic() - before < 2.5
    assert not recorded or not recorded.get("ok")
    if recorded.get("binds"):  # what stands before the mistake counts, as it does in Hyprland
        assert recorded["binds"][0]["args"] == ["kitty"]


@needs_lua
def test_a_key_that_never_comes_back_costs_only_itself(config):
    recorded = record(
        config,
        """
        hl.bind("SUPER + X", function() hl.dispatch(hl.dsp.window.close()) while true do end end)
        hl.bind("SUPER + Q", function() hl.exec_cmd("kitty") end)
        """,
    )
    assert [[e["does"] for e in item["effects"]] for item in recorded["binds"]] == [["window.close"], ["exec_cmd"]]


def test_without_lua_the_running_hyprland_still_knows_most(config, hyprland, monkeypatch):
    monkeypatch.setattr(recording.shutil, "which", lambda name: None)
    assert record(config) == {}
    hyprland["binds"] = [
        {"modmask": 64, "key": "Q", "dispatcher": "HL.Dispatcher(exec_cmd)", "arg": "7"},
        {"modmask": 64, "key": "C", "dispatcher": "HL.Dispatcher(close)", "arg": "8"},
        {"modmask": 64, "key": "G", "dispatcher": "function: 0x55", "arg": "9"},
        {"modmask": 64, "key": "V", "dispatcher": "HL.Dispatcher(float)", "arg": "10", "description": "Float it"},
        {"modmask": 0, "key": "", "keycode": 121, "dispatcher": "HL.Dispatcher(exec_cmd)", "arg": "11"},
    ]
    monkeypatch.setattr(binds, "_details", lambda refs: [["kitty --hold"], ["nil"], [""], [""], ["pamixer -t"]])
    text = k.describe({}, binds.bound(), "")
    assert "SUPER: Q kitty --hold; C close; G a function of their own; V Float it" in text
    assert "without a modifier: code:121 pamixer" in text


def test_a_very_long_config_is_cut(hyprland, monkeypatch):
    hyprland["binds"] = [
        {"modmask": n % 128, "key": f"F{n}", "dispatcher": "HL.Dispatcher(exec_cmd)", "arg": "7"} for n in range(900)
    ]
    monkeypatch.setattr(binds, "_details", lambda refs: [[f"program-{n} with some words"] for n in range(900)])
    text = k.describe({}, binds.bound(), "")
    assert 4000 < len(text) <= k.MAX_TEXT + 2 and text.endswith(" …")


def test_a_key_is_known_however_it_is_written():
    same = {binds.combo(text) for text in ("SUPER + SHIFT + Q", "super+shift+q", "Shift + Super + Q", "SHIFT SUPER Q")}
    assert same == {(65, "q")}
    assert binds.combo("SUPER + Enter") == binds.combo("SUPER + Return") == (64, "return")
    assert binds.combo("code:12") == (0, "3") and binds.combo("SUPER + Leertaste") == (64, "space")
    assert binds.combo("SUPER + plus") == binds.combo("SUPER + +") == (64, "plus") and binds.combo("") == (0, "")


# --- what is open


def test_what_is_open_right_now(hyprland):
    hyprland["clients"] = [
        window("firefox", "Wetter in Bern und in allen anderen Orten der Schweiz", order=0, fullscreen=1),
        window("org.gnome.Nautilus", "Downloads", ws=3, order=2, floating=True),
        window("kitty", "nvim notes.txt", order=1),
        window("Spotify", "", ws="special:music", order=3),
    ]
    assert k.now() == (
        'Open now, by workspace: 1 (on screen): firefox "Wetter in Bern und in allen anderen Ort…" (maximized, in front), '
        'kitty "nvim notes.txt"; 3: Nautilus "Downloads" (floating); scratchpad music: Spotify.'
    )
    hyprland["clients"] = []
    assert k.now() == "Open now, by workspace: 1 (on screen): empty."
    hyprland["clients"] = [window(f"app{n}", "x" * 90, ws=1 + n % 5, order=n) for n in range(60)]
    assert len(k.now()) < 1500 and "and 36 windows more" in k.now()


def test_nothing_is_open_when_hyprland_does_not_say(monkeypatch):
    def gone(text):
        raise hypr.HyprlandError("Hyprland did not answer")

    monkeypatch.setattr(hypr, "request", gone)
    assert k.Knowledge().live() == ""
    monkeypatch.setattr(hypr, "request", lambda text: '[{"class": 3}, 4]')
    assert k.Knowledge().live() == ""
    monkeypatch.setattr(k, "now", lambda: 1 / 0)  # whatever else it may be
    assert k.Knowledge().live() == ""


# --- kept up to date


def test_it_is_built_again_when_the_config_was_read_again(monkeypatch):
    events: asyncio.Queue = asyncio.Queue()
    texts = iter(["one", "one", "two", "two", "two"])
    built = []

    @asynccontextmanager
    async def reported():
        async def read():
            while (event := await events.get()) is not None:
                yield event

        yield read()

    async def whole():
        built.append(next(texts))
        return built[-1]

    monkeypatch.setattr(hypr, "events", reported)
    monkeypatch.setattr(k, "_whole", whole)
    monkeypatch.setattr(k, "SETTLE_S", 0.02)

    async def go():
        known, changes = k.Knowledge(), []
        known.on_change = lambda: changes.append(known.text)
        assert await known.ready(0.01) is False and known.text == ""
        part = asyncio.create_task(known.run())
        assert await known.ready(1) is True and known.text == "one"
        for event in ("activewindow", "configreloaded", "workspace"):
            events.put_nowait((event, ""))
        await asyncio.sleep(0.06)
        assert built == ["one", "one"] and changes == []  # the same as before
        for event in ("monitorremovedv2", "monitoraddedv2", "configreloaded"):  # all of it one change
            events.put_nowait((event, ""))
        await asyncio.sleep(0.06)
        assert built == ["one", "one", "two"] and changes == ["two"]
        events.put_nowait(None)  # Hyprland ends
        await asyncio.wait_for(part, 1)

    asyncio.run(go())


@needs_lua
def test_all_of_it_from_the_config_that_hyprland_has_read(config, hyprland, monkeypatch):
    async def browser():
        return None

    monkeypatch.setattr(hypr, "config_file", lambda: config)
    monkeypatch.setattr(k, "default_browser", browser)
    hyprland["binds"], _ = live(record(config))
    text = asyncio.run(k._whole())
    assert "SUPER: Q kitty" in text and "; 1-9 workspace 1-9" in text
