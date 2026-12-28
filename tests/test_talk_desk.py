"""`hyprfall talk` and their desktop: which window they mean, what happens to
it, and what takes their own word."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall import _hyprland as hypr
    from freefall.act.open_linux import App
    from freefall.talk import binds, desk, open_windows, session
    from freefall.talk import quick as q

NOBODY = 99_999_999  # no process has this number


def workspace(name) -> dict:
    """Only those with a number have an id."""
    return {"id": int(name), "name": str(name)} if str(name).isdigit() else {"name": name}


def window(cls, title="", ws=1, **more):
    """`closes`: "at once", "never", or the title of the window that asks first."""
    place = workspace(ws)
    looks = {"at": [0, 0], "size": [800, 600], "floating": False, "pinned": False, "fullscreen": 0, "grouped": []}
    known = {"class": cls, "initialClass": cls, "title": title, "workspace": place, "mapped": True, "hidden": False}
    return {**looks, **known, "monitor": 0, "pid": None, "closes": "at once", **more}


class Hyprland:
    """As much of it as `desk` needs. `done` is what it was told to do."""

    def __init__(self, *windows, front: int | None = 0, on: str = "1"):
        self.windows = [
            {**w, "address": f"0x{i:x}", "pid": w["pid"] or NOBODY + i, "focusHistoryID": i}
            for i, w in enumerate(windows, 1)
        ]
        self.front = self.windows[front]["address"] if front is not None and self.windows else None
        self.on, self.scratchpad = on, ""
        self.binds: list[dict] = []
        self.layers: list[dict] = []
        self.locked = False
        self.done: list[str] = []
        self.sizes: list[list[int]] = []
        self.refuses = ""
        self._events: asyncio.Queue = asyncio.Queue()

    def request(self, text: str) -> str:
        what, _, code = text.partition(" ")
        if what == "eval":
            if self.refuses:
                return f"error: =[C]:-1: {self.refuses}"
            for action in re.findall(r"hl\.dispatch\((.*?)\)(?= hl\.dispatch\(|$)", code) or [code]:
                self._act(action.removeprefix("hl.dsp."))
            return "ok"
        if what == "repl":
            return "\n"
        name = text.removeprefix("j/")
        answer = {
            "clients": lambda: self.windows,
            "activewindow": lambda: next((w for w in self.windows if w["address"] == self.front), {}),
            "monitors": self._monitors,
            "workspaces": lambda: list({w["workspace"]["name"]: w["workspace"] for w in self.windows}.values()),
            "binds": lambda: self.binds,
            "layers": lambda: {"A-1": {"levels": {"2": self.layers}}},
            "locked": lambda: {"locked": self.locked},
        }
        return json.dumps(answer[name]())

    def _monitors(self) -> list[dict]:
        shown = {"activeWorkspace": workspace(self.on), "specialWorkspace": {"name": self.scratchpad}}
        return [dict(id=0, name="A-1", width=1920, height=1080, scale=1, x=0, y=0, focused=True, **shown)]

    def _act(self, action: str) -> None:
        self.done.append(action)
        found = re.search(r'"address:(0x[0-9a-f]+)"', action)
        there = next((w for w in self.windows if found and w["address"] == found[1]), None)
        if action.startswith("window.kill"):
            for w in [w for w in self.windows if w["pid"] == there["pid"]]:
                self._gone(w)
        elif action.startswith("window.close"):
            if there["closes"] == "at once":
                self._gone(there)
            elif there["closes"] != "never":
                asks = {**window(there["class"], there["closes"]), "address": "0xa5c", "pid": there["pid"]}
                self.windows.append(asks)
                self._events.put_nowait(("openwindow", f"a5c,1,{there['class']},{there['closes']}"))
        elif action.startswith("focus(") and there:
            self.front = there["address"]
        elif to := re.match(r'focus\(\{ workspace = "(\d+)"', action):
            self.on = to[1]
        elif to := re.match(r'window\.move\(\{ workspace = "([^"]+)"', action):
            there["workspace"] = workspace(to[1])
        elif by := re.match(r"window\.resize\(\{ x = (-?\d+), y = (-?\d+), relative = true", action):
            if there["fullscreen"]:
                raise AssertionError("such a window has no size of its own")
            there["size"] = [old + int(d) for old, d in zip(there["size"], by.groups())]
            self.sizes.append(there["size"])
        elif to := re.match(r'window\.(float|pin)\(\{ action = "(\w+)"', action):  # an unknown word switches
            what = {"float": "floating", "pin": "pinned"}[to[1]]
            there[what] = {"on": True, "off": False}.get(to[2], not there[what])
        elif action.startswith("window.fullscreen"):
            there["fullscreen"] = 0 if '"unset"' in action else 2 if '"fullscreen"' in action else 1

    def _gone(self, there: dict) -> None:
        self.windows.remove(there)
        self._events.put_nowait(("closewindow", there["address"][2:]))

    @asynccontextmanager
    async def events(self):
        async def read():
            while True:
                yield await self._events.get()

        yield read()


APPS = {
    app.id: app
    for app in (
        App("firefox", "Firefox", ("firefox", "webbrowser"), "firefox", "firefox"),
        App("helium", "Helium", ("helium",), "helium", "helium"),
        App("spotify", "Spotify", ("spotify",), "Spotify", "spotify"),
        App("org.gnome.Nautilus", "Files", ("files", "dateien", "nautilus"), "", "nautilus"),
        App("code", "Visual Studio Code", ("visual studio code", "text editor", "code"), "Code", "code"),
        App("kitty", "kitty", ("kitty",), "", "kitty"),
    )
} if sys.platform.startswith("linux") else {}  # fmt: skip


@pytest.fixture
def desktop(monkeypatch):
    """Puts up a Hyprland with these windows."""

    def put_up(*windows, **more) -> Hyprland:
        there = Hyprland(*windows, **more)
        monkeypatch.setattr(hypr, "request", there.request)
        monkeypatch.setattr(hypr, "events", there.events)
        return there

    ran: list[tuple[str, ...]] = []

    async def program(*argv):
        ran.append(argv)
        return None

    put_up.ran = ran
    for module in (open_windows, q):
        monkeypatch.setattr(module, "installed_apps", lambda: APPS)
    monkeypatch.setattr(session, "program", program)  # not even by mistake
    monkeypatch.setattr(session.shutil, "which", lambda name: None)
    monkeypatch.setattr(desk, "CLOSE_S", 0.05)
    monkeypatch.setattr(desk, "LOCK_S", 0.05)
    monkeypatch.setattr(binds, "_recorded", [])
    monkeypatch.setattr(open_windows, "_hidden", ())
    yield put_up


def run(args, said="", **more):
    return asyncio.run(desk.run(args, said=said, **more))


def open_now(there):
    return [f"{w['class']}@{w['workspace']['name']}" for w in there.windows]


# --- closing


def test_an_app_is_closed_with_all_its_windows_and_without_a_key(desktop):
    there = desktop(window("kitty"), window("firefox", ws=2), window("firefox", ws=3))
    assert run('close "Firefox"') == desk.Outcome(None, "closed Firefox (2 windows)")
    assert open_now(there) == ["kitty@1"]
    assert there.done == [f'window.close({{ window = "address:0x{n}" }})' for n in (2, 3)]


def test_without_a_name_the_window_in_front_is_closed(desktop):
    there = desktop(window("kitty"), window("firefox"), front=1)
    assert run("close").what == "closed Firefox"
    assert open_now(there) == ["kitty@1"]
    desktop(window("kitty"), front=None)
    assert "no window is in front" in run("close").problem


@pytest.mark.parametrize(
    "name",
    ["firefox", "FIREFOX", "Firefox | den Browser schliessen", "den Browser", "das Firefox-Fenster", "Feierfox"],
)
def test_a_window_is_known_however_they_call_it(desktop, name):
    there = desktop(window("kitty"), window("firefox"), window("org.gnome.Nautilus"))
    assert run(f"close {name}").what == "closed Firefox"
    assert open_now(there) == ["kitty@1", "org.gnome.Nautilus@1"]


def test_kinds_of_apps_and_apps_under_another_name(desktop):
    desktop(window("org.gnome.Nautilus"), window("Code"), window("Spotify"))
    assert run('close "Dateimanager"').what == "closed Files"
    assert run('close "Studio Code"').what == "closed Visual Studio Code"
    assert run('close "Musikplayer"').what == "closed Spotify"


def test_several_apps_that_fit_are_named_and_not_closed(desktop):
    browsers = window("firefox", ws=2), window("helium", ws=3)
    there = desktop(window("kitty"), *browsers)
    problem = run('close "Browser"').problem
    assert "Firefox" in problem and "Helium" in problem and not there.done
    desktop(window("kitty"), *browsers, front=2)
    assert run('close "Browser"').what == "closed Helium"  # it is the one in front of them
    desktop(window("kitty"), *browsers, on="2")
    assert run('close "Browser"').what == "closed Firefox"  # the only one they can see


def test_of_several_terminals_one_is_closed_only_if_it_is_clear_which(desktop):
    terminals = window("kitty", "nvim notes.txt"), window("kitty", "htop")
    there = desktop(window("firefox"), *terminals)
    problem = run('close "Terminal"').problem
    assert "nvim" in problem and "htop" in problem and not there.done
    assert run('close window "htop"').what == "closed kitty"
    assert [w["title"] for w in there.windows] == ["", "nvim notes.txt"]
    there = desktop(window("firefox"), *terminals)
    assert run("close all terminals").what == "closed kitty (2 windows)" and open_now(there) == ["firefox@1"]
    there = desktop(*terminals)
    assert run('close "kitty"').what == "closed one of 2 kitty windows" and there.windows[0]["title"] == "htop"


def test_nothing_is_closed_for_a_name_that_no_window_has(desktop):
    there = desktop(window("firefox", "Thunderbird - Hilfe"), window("kitty"))
    problem = run('close "Thunderbird"').problem
    assert "Firefox" in problem and "kitty" in problem and "In a title there is: Firefox" in problem
    assert run('close "x"').problem and run('close "the"').what  # that names nothing: the one in front
    assert open_now(there) == ["kitty@1"]


def test_everything_is_closed_only_when_they_said_everything(desktop):
    there = desktop(window("firefox"), window("kitty", ws=2))
    for args in ("close all", "close everything", "close all windows", 'close all "das Fenster"'):
        assert "did not say" in run(args, "schliess das").problem
    assert len(there.windows) == 2
    assert run("close all", "schliess alles").what == "closed all windows (2 windows)" and not there.windows


def test_everything_on_a_workspace(desktop):
    there = desktop(window("kitty"), window("firefox"), window("Spotify", ws=2), window("Code", ws=2, pinned=True))
    assert (
        run("close workspace 2", "Räum Arbeitsfläche 2 auf").what == "closed everything on workspace 2"
    )  # a pinned one is on all of them
    assert run("close workspace 7", "Schliess alles auf 7").problem and open_now(there) == [
        "kitty@1",
        "firefox@1",
        "Code@2",
    ]
    assert "whole workspace" in run("close workspace", "Schliess das").problem
    assert run("close workspace", "Schliess hier alles").problem is None and open_now(there) == ["Code@2"]


def test_an_app_that_asks_first_stays_and_that_is_told(desktop):
    there = desktop(window("kitty"), window("Code", closes="Save changes?"), window("Code", "notes.txt"))
    done = run('close "Code"')
    assert 'asks "Save changes?"' in done.problem and "1 closed" in done.problem
    assert there.front == "0xa5c"  # where it asks
    desktop(window("Code", "main.py", closes="never"))
    done = run("close")
    assert 'Visual Studio Code "main.py" on workspace 1 is still open' in done.problem and done.what == ""


def test_hyprfall_closes_neither_itself_nor_its_window_by_a_loose_name(desktop):
    there = desktop(window("kitty", pid=os.getppid()), window("io.github.babafish12.Hyprfall", "Hyprfall", ws=2))
    assert "hyprfall itself" in run("close").problem
    for name in ("Talk", "Terminal", "ai", "Frefall"):
        assert run(f'close "{name}"').problem
    assert len(there.windows) == 2
    assert run('close "Hyprfall"').what == "closed Hyprfall"


def test_a_tab_is_no_window(desktop):
    there = desktop(window("firefox"))
    assert "ctrl+w" in run("close tab").problem and "ctrl+w" in run('close "den Tab"').problem and there.windows


# --- by force


def test_force_takes_their_own_word(desktop):
    there = desktop(window("Code", closes="never"), window("kitty"))
    for said in ("schliess Code", "schliess Code, aber nicht mit Gewalt", "close it without force"):
        assert "their own word" in run('kill "Code"', said).problem
    assert session.asks_for_force("Schieß Code einfach ab") and session.asks_for_force("force quit Code")
    assert run('kill "Code"', "Schliess Code, erzwing es").what == "killed Visual Studio Code"
    assert open_now(there) == ["kitty@1"]


def test_force_takes_nothing_else_with_it(desktop):
    there = desktop(window("Code", "main.py", pid=77), window("Code", "tax.txt", pid=77), window("shell", pid=78))
    assert "tax.txt" in run("kill window main.py", "kill es").problem
    there.layers = [{"pid": 78}]
    assert "the bar" in run("kill shell", "kill die Shell").problem
    assert len(there.windows) == 3
    assert run('kill "Code"', "kill Code").what == "killed Visual Studio Code (2 windows)"


# --- a no


@pytest.mark.parametrize(
    "said, no",
    [
        ("Nein.", True),
        ("nein, nein, nicht", True),
        ("Lass das!", True),
        ("Auf keinen Fall", True),
        ("Don't do that", True),
        ("Bitte noch nicht", True),
        ("Nein, die andere", False),
        ("Kein Problem, bis später", False),
        ("Ich komme heute nicht", False),
        ("Mach das mal jetzt", False),
        ("no problem", False),
        ("", False),
    ],
)
def test_nothing_but_a_no(said, no):
    assert session.only_no(said) == no


# --- ending the session


@pytest.mark.parametrize(
    "said, way",
    [
        ("Fahr den Computer herunter.", "shutdown"),
        ("Fahr mir bitte den Rechner runter", "shutdown"),
        ("Kannst du den PC ausschalten?", "shutdown"),
        ("Schalt den Laptop aus", "shutdown"),
        ("Shut down the computer", "shutdown"),
        ("Speichere alles und fahr dann den Computer herunter", "shutdown"),
        ("Starte den PC neu", "reboot"),
        ("Den Computer neu starten", "reboot"),
        ("restart the computer", "reboot"),
        ("Versetz den Laptop in den Ruhezustand", "suspend"),
        ("put the computer to sleep", "suspend"),
        ("Melde mich ab", "logout"),
        ("Bitte die Sitzung beenden", "logout"),
        ("log me out", "logout"),
    ],
)
def test_the_session_ends_when_they_say_so_in_full(said, way):
    assert [w for w in session.WAYS if session.asks_for(w, said)] == [way]


@pytest.mark.parametrize(
    "said",
    [
        "Fahr herunter",
        "Runterfahren",
        "Neu starten",
        "Starte Firefox neu",
        "Starte den Server neu",
        "Wie fahre ich den Computer herunter?",
        "Fahr den Computer nicht herunter",
        "Fahr den Computer herunter, wenn der Download fertig ist",
        "Fahr den Computer in 10 Minuten herunter",
        "Schreib: fahr den Computer herunter",
        "Was heisst fahr den Computer herunter auf Englisch",
        "Melde mich bei der Seite ab",
        "Melde mich ab und geh auf Google",
        "Schliess alles",
        "Schalt den Fernseher aus",
        "Mach den Computer lauter",
        "Don't shut down the computer",
        "In vier Minuten, fahr den Computer herunter",
        "As soon as the download is finished, shut down the computer",
        "Er hat gesagt, fahr den Computer herunter",
        "Lies vor: Fahr den Computer herunter",
        "Google, PC neu starten",
        "Shut down the computer, just kidding",
        "Warte auf den Download und fahr dann den Computer herunter",
        "Geh zu Zoom und beende die Sitzung",
        "Fahr den Computer herunter\nnein, doch nicht",
        "ja",
        "",
    ],
)
def test_anything_less_does_not_end_it(desktop, said):
    there = desktop(window("kitty"))
    for way in session.WAYS:
        assert "in full" in run(way, said).problem
    assert not there.done and not desktop.ran


def test_ending_the_session(desktop, monkeypatch):
    there = desktop(window("kitty"))
    assert run("reboot", "Starte den PC neu").what == "restarted the computer"
    assert run("suspend", "Leg den Laptop schlafen").problem is None
    assert "your name" in run("shutdown", "Fahr den PC herunter", unsure=True).problem
    assert desktop.ran == [("systemctl", "reboot"), ("systemctl", "suspend")]
    assert run("logout", "Melde mich ab").problem is None and there.done == ["exit()"]
    monkeypatch.setattr(session.shutil, "which", lambda name: name if name == "uwsm" else None)
    run("logout", "Melde mich ab")
    assert there.done[-1] == 'hl.exec_cmd("uwsm stop")'  # lets the programs end


# --- their keys


def bind(key, does="exec_cmd", arg="7", mask=64, **more):
    name = does if does.startswith("function") else f"HL.Dispatcher({does})"
    return {"modmask": mask, "key": key, "dispatcher": name, "arg": arg, "description": "", "submap": "", **more}


def test_what_a_key_of_theirs_does_is_done_without_the_key(desktop, monkeypatch):
    there = desktop(window("kitty"))
    there.binds = [bind("Q", arg="7"), bind("Q", arg="8", mask=65), bind("code:12", "focus", arg="9")]
    there.binds += [bind("R", "resize", arg="10", submap="resize"), bind("mouse:272", "drag", arg="11", mouse=True)]
    monkeypatch.setattr(binds, "_details", lambda refs: [["kitty"], ["kitty --hold"], [""], [""], [""]])
    assert run('bind "SUPER + Q"').what == "did what SUPER + Q does: kitty"
    assert run('bind "Shift+Super+q"').problem is None and run('bind "SUPER + 3"').problem is None
    assert there.done == [f"debug.getregistry()[{n}]" for n in (7, 8, 9)]
    assert "nothing is bound" in run('bind "SUPER + X"').problem
    assert "mode of its own" in run('bind "SUPER + R"').problem and "mouse" in run('bind "SUPER + mouse:272"').problem


def test_a_key_that_ends_the_session_takes_what_that_takes(desktop, monkeypatch):
    there = desktop(window("kitty"))
    lines = {"M": "", "P": "sh -c 'systemctl poweroff'", "L": "wlogout", "F": "", "K": "hyprctl kill"}
    there.binds = [bind("M", "exit"), bind("P"), bind("L"), bind("F", "function: 0x1"), bind("K")]
    monkeypatch.setattr(binds, "_details", lambda refs: [[line] for line in lines.values()])
    for key in lines:
        assert run(f'bind "SUPER + {key}"', "drück Super und den Buchstaben").problem, key
    assert not there.done
    assert run('bind "SUPER + L"', "Öffne das Power-Menü").problem is None  # it only offers it
    assert run('bind "SUPER + P"', "Öffne das Power-Menü").problem
    assert run('bind "SUPER + P"', "Fahr den Computer herunter", unsure=True).problem
    assert run('bind "SUPER + P"', "Fahr den Computer herunter").problem is None
    assert run('bind "SUPER + K"', "erzwing das").problem is None


def test_the_screen_is_locked_by_their_own_key(desktop, monkeypatch):
    there = desktop(window("kitty"))
    there.binds = [bind("L", "exec_cmd")]
    monkeypatch.setattr(binds, "_details", lambda refs: [["hyprlock"]])
    assert "no lock screen" in run("lock", "Sperr den Bildschirm").problem and there.done == ["debug.getregistry()[7]"]
    there.locked = True
    assert run("lock", "Sperr den PC und mach die Musik aus").what == "locked the screen"
    there.binds = []
    assert run("lock", "lock the screen").problem is None and desktop.ran == [("loginctl", "lock-session")]
    for said in ("Lies mir die Seite vor", "Sperr den Bildschirm nicht"):
        assert "locked" in run("lock", said).problem
    assert "locked" in run("lock", "Sperr den Bildschirm", unsure=True).problem
    assert len(desktop.ran) == 1


# --- everything else


def test_windows_and_workspaces(desktop):
    there = desktop(window("kitty"), window("firefox", ws=2), window("Spotify", ws=3))
    assert run("workspace 3").what == "went to workspace 3" and there.on == "3"
    assert run("workspace 3").what == "was on workspace 3 already"
    assert run('focus "Spotify"').what == "went to Spotify" and there.front == "0x3"
    there.windows[1]["title"] = "Rechnung 2031 - Mozilla Firefox"
    assert run('focus "rechnung 20…"').what == "went to Firefox" and run("focus spotify").problem is None
    assert run("send 5").what == "moved Spotify to workspace 5" and "follow = true" in there.done[-1]
    assert run("send 4 silent").problem is None and "follow = false" in there.done[-1]
    assert run('send "Spotify" 6').problem is None and "follow = false" in there.done[-1]
    assert run('minimize "kitty"').problem is None and open_now(there)[0] == "kitty@special:minimized"
    assert run("bring").what == "brought kitty here" and open_now(there)[0] == "kitty@3"
    assert run("fullscreen on").what == "fullscreen for kitty"
    assert run("maximize").what == "maximized for kitty"
    assert run("maximize off").what == "normal size for kitty"
    assert "only one monitor" in run("send monitor right").problem
    assert "no workspace 'garden'" in run("workspace garden").problem


def test_floating_and_pinned_stay_so_when_asked_twice(desktop):
    there = desktop(window("kitty", fullscreen=2))
    for args, floating, pinned in (
        ("float", True, False),
        ("float", True, False),
        ("float off", False, False),
        ("tile", False, False),
        ("pin", True, True),  # only what floats can be
        ("pin", True, True),
        ("unpin", True, False),
        ("pin off", True, False),
    ):
        assert run(args).problem is None
        now = there.windows[0]
        assert (now["floating"], now["pinned"], now["fullscreen"]) == (floating, pinned, 0), args


@pytest.mark.parametrize(
    "args, sizes",
    [
        ("resize wider", ["1040x600"]),  # by an eighth of the monitor
        ("resize smaller", ["560x465"]),
        ("resize narrower 50", ["750x600"]),
        ("resize 1200x800", ["1200x800"]),
        ("resize 50% 100%", ["960x1080"]),
        ("resize +100 -50", ["900x550"]),
        ("resize 9000", ["1920x600"]),  # no more than there is
        ("resize", []),
        ("resize a lot", []),
    ],
)
def test_sizes(desktop, args, sizes):
    there = desktop(window("kitty", floating=True, fullscreen=1))
    problem = run(args).problem
    assert [f"{w}x{h}" for w, h in there.sizes] == sizes and bool(problem) != bool(sizes)


def test_whatever_goes_wrong_becomes_a_problem(desktop, monkeypatch, capsys):
    there = desktop(window("kitty"))
    assert "there is no desk 'dance'" in run("dance").problem and run("").problem and run('"').problem
    there.refuses = "No floating window found"
    assert run("float").problem == "Hyprland refused the command: No floating window found"
    monkeypatch.setattr(hypr, "request", lambda text: "[{}]")
    assert "KeyError" in run("close").problem and "Traceback" in capsys.readouterr().err

    def gone(text):
        raise hypr.HyprlandError("Hyprland did not answer")

    monkeypatch.setattr(hypr, "request", gone)
    assert run("close").problem == "Hyprland did not answer"


def test_names_cannot_break_out_into_lua(desktop):
    there = desktop(window("kitty", ws='x") os.exit() --'))
    for args in ('workspace "3\\") os.exit() --"', 'send "a\\" }) os.exit()"', 'workspace "x\\") os.exit() --"'):
        run(args)
    run("""workspace x') os.exit() --""")
    assert not any("os.exit" in re.sub(r'"(?:[^"\\]|\\.)*"', "", action) for action in there.done)


def test_what_the_settings_about_asking_call_it(desktop, monkeypatch):
    there = desktop(window("kitty"))
    there.binds = [bind("M", "exit"), bind("C", "close"), bind("X", "kill"), bind("Q")]
    kinds = {"close": "close", 'kill "Code"': "close", "shutdown": "system", "logout": "system"}
    kinds |= {"focus x": "", "lock": "system", "workspace 3": "", "": "", "bind": ""}
    kinds |= {
        'bind "SUPER + M"': "system",
        'bind "SUPER + C"': "close",
        'bind "SUPER + X"': "close",
        "bind SUPER+Q": "",
    }
    assert {args: desk.kind(args) for args in kinds} == kinds
    there.refuses = "no"
    assert desk.kind('bind "SUPER + C"') == "close" and run('bind "SUPER + C"').problem


def test_titles_give_away_nothing(desktop):
    title = open_windows.title
    for name in ("Mozilla Firefox Private Browsing", "Firefox Privater Modus", "Brave (Privat)", "Edge [InPrivate]"):
        assert title(window("firefox", f"Bank - {name}")) == ""
    assert title(window("org.keepassxc.KeePassXC", "Passwords")) == ""
    assert title(window("kitty", "mysql -u root -phunter2 shop")) == "mysql"
    assert "abc123def456" not in title(window("firefox", "Reset token=abc123def456 - Shop"))
    assert title(window("firefox", "Wetter")) == "Wetter"
    assert title(window("kitty", "✳ Türen streichen")) == "Türen streichen"  # some programs write what they are at
    open_windows.hide(["Firefox"])
    assert title(window("firefox", "Wetter")) == ""


# --- without Claude


@pytest.fixture
def quick(desktop, monkeypatch):
    monkeypatch.setattr(q, "folder_of", lambda name: None)
    there = desktop(
        window("discord"), window("firefox"), window("firefox", ws=2), window("kitty", ws=3), window("Spotify", ws=4)
    )

    def ask(said, front=None):
        there.windows[0]["class"] = front or "discord"
        found = q.quick(said)
        return found.what if found else None

    return ask


@pytest.mark.parametrize(
    "said, runs",
    [
        ("Schliess Firefox.", 'close "firefox"'),
        ("Schließe bitte Firefox", 'close "firefox"'),
        ("Kannst du Firefox schliessen?", 'close "firefox"'),
        ("Mach Spotify wieder zu", 'close "spotify"'),
        ("Schliess den Browser", 'close "browser"'),
        ("Schliess das Firefox-Fenster", 'close window "firefox"'),
        ("Schliesse das Fenster.", "close"),
        ("Also schliess mir mal das Fenster", "close"),
        ("Fenster schliessen", "close"),
        ("Mach das zu", "close"),
        ("close the window", "close"),
        ("Schliess alle Terminals", 'close all "terminals"'),
        ("close all Firefox windows", 'close all "firefox"'),
        ("Wechsle auf Arbeitsfläche 3.", "workspace 3"),
        ("Wechsel zur Arbeitsfläche drei", "workspace 3"),
        ("Workspace drei", "workspace 3"),
        ("auf die 3. Arbeitsfläche", "workspace 3"),
        ("Zur zweiten Arbeitsfläche", "workspace 2"),
        ("switch to workspace three", "workspace 3"),
        ("Zurück zu Arbeitsfläche 2", "workspace 2"),
        ("Nächste Arbeitsfläche", "workspace next"),
        ("eine Arbeitsfläche zurück", "workspace previous"),
        ("Öffne eine neue Arbeitsfläche", "workspace empty"),
        ("Verschieb das Fenster auf 2", "send 2"),
        ("Schieb Spotify auf Arbeitsfläche 4", 'send "spotify" 4'),
        ("move this window to workspace two", "send 2"),
        ("Schieb das Fenster nach links", "move left"),
        ("Hol Spotify her", 'bring "spotify"'),
        ("Vollbild", "fullscreen"),
        ("Vollbild aus", "fullscreen off"),
        ("Mach das Fenster im Vollbild", "fullscreen on"),
        ("Mach das Fenster größer", "resize bigger"),
        ("Fenster schweben lassen", "float"),
        ("Minimier das Fenster", "minimize"),
        ("Wechsle zu Spotify", 'focus "spotify"'),
        ("Wechsle zum Terminal", 'focus "terminal"'),
        ("Nächstes Fenster", "focus next"),
        ("Wechsle zum anderen Fenster", "focus last"),
        ("Sperr den Bildschirm", "lock"),
    ],
)
def test_plain_sentences_about_windows_run_at_once(quick, said, runs):
    assert quick(said) == f"desk {runs}"


@pytest.mark.parametrize(
    "said",
    [
        "schliess",  # they are still speaking
        "schliess das",
        "schliess alle",
        "schliess Fire",
        "wechsle auf Arbeitsfläche",
        "verschieb das Fenster",
        "verschieb das Fenster auf",
        "Schliess Firefox und öffne Discord",
        "Schliess die Datei",
        "Schliess den Dialog",
        "Schliess die Mail",
        "Beende die Musik",
        "Schliess alle Fenster",
        "Schliess alles",
        "Schliess Firefox nicht",
        "Schliess Thunderbird",  # it is not open
        "Setz die Lautstärke auf 5",
        "Fahr den Computer herunter",
        "Melde mich ab",
        "Schiess Firefox ab",
    ],
)
def test_all_other_sentences_go_to_claude(quick, said):
    assert quick(said) is None


def test_in_a_browser_that_could_be_the_tab(quick):
    assert quick("Schliess den Tab", "helium") == "press ctrl+w" and quick("Schliess den Tab") is None
    assert quick("Mach das zu", "helium") is None and quick("Mach das zu", "Code") is None
    assert quick("Schliess das Fenster", "helium") == "desk close"


def test_without_hyprland_nothing_of_it_is_plain(monkeypatch):
    def gone(text):
        raise hypr.HyprlandError("Hyprland did not answer")

    monkeypatch.setattr(hypr, "request", gone)
    monkeypatch.setattr(q, "installed_apps", dict)
    monkeypatch.setattr(q, "folder_of", lambda name: None)
    assert q.quick("Schliess Firefox") is None


# --- Hyprland itself


def test_windows_on_workspaces_without_a_number_are_visible_too(desktop):
    there = desktop(window("kitty"), window("firefox", ws="special:notes"), window("Code", ws="mail"))
    assert [w["class"] for w in hypr.visible_windows()] == ["kitty"]
    there.scratchpad = "special:notes"
    assert [w["class"] for w in hypr.visible_windows()] == ["kitty", "firefox"]
    there.on, there.scratchpad = "mail", ""
    assert [w["class"] for w in hypr.visible_windows()] == ["Code"]


def test_what_it_reports_and_what_it_refuses(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the kernel allows 108 characters for a socket's path
    monkeypatch.setattr(hypr, "instance_dir", lambda: Path("."))

    async def reports(_, writer):
        writer.write("workspace>>2\nopenwindow>>a5c,1,kitty,a >> b\n".encode())
        writer.close()

    async def go():
        with pytest.raises(hypr.HyprlandError, match="did not answer"):
            async with hypr.events():
                pass
        async with await asyncio.start_unix_server(reports, ".socket2.sock"):
            async with hypr.events() as events:
                return [event async for event in events]

    assert asyncio.run(go()) == [("workspace", "2"), ("openwindow", "a5c,1,kitty,a >> b")]
    asked = []
    monkeypatch.setattr(hypr, "request", lambda text: asked.append(text) or "ok\n")
    hypr.dispatch("window.close()", "exit()")
    assert asked == ["eval hl.dispatch(hl.dsp.window.close()) hl.dispatch(hl.dsp.exit())"]
    assert hypr.value("1") == "ok"
    monkeypatch.setattr(hypr, "request", lambda text: "error: =[C]:-1: no such window\n")
    for ask in (hypr.value, hypr.dispatch):
        with pytest.raises(hypr.HyprlandError, match="refused the command: no such window$"):
            ask("x")


def test_the_config_that_was_read(tmp_path, monkeypatch):
    config = tmp_path / "hypr/hyprland.lua"
    config.parent.mkdir()
    config.write_text("")
    monkeypatch.setattr(hypr, "instance_dir", lambda: None)
    monkeypatch.setattr(hypr, "value", lambda expression: f"{config.parent}/?.lua;/usr/share/lua/?.lua")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "other"))
    assert hypr.config_file() == config  # not where it usually is

    def refuses(expression):
        raise hypr.HyprlandError("no")

    monkeypatch.setattr(hypr, "value", refuses)
    assert hypr.config_file() is None
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert hypr.config_file() == config


@pytest.mark.parametrize(
    "said",
    ["Kill Code nicht", "Never kill Code", "Schiess Code nicht ab", "Schliess Code nie mit Gewalt", "Kill Code\nstopp"],
)
def test_force_is_not_what_they_ruled_out(said):
    assert not session.asks_for_force(said) and session.asks_for_force("Er reagiert nicht, kill Code")


@pytest.mark.parametrize("name", ["Firefox tab", "the tab in Firefox", "Datei", "Kalender", "Stream", "Code Review"])
def test_what_only_sounds_like_an_app_is_not_closed(desktop, name):
    there = desktop(*map(window, ("firefox", "org.gnome.Nautilus", "blender", "steam", "Code")))
    assert run(f'close "{name}"').problem and len(there.windows) == 5


def test_keys_of_their_own_that_end_something_go_through_desk(desktop):
    there = desktop(window("kitty"))
    there.binds = [bind("M", "exit"), bind("C", "close"), bind("T", "exec_cmd")]
    assert 'desk bind "SUPER + M"' in desk.theirs("cmd + m") and "desk bind" in desk.theirs("super + c")
    assert not desk.theirs("super + z")


def test_only_what_can_be_undone_cuts_a_sentence_short():
    assert q.Quick(desk="workspace 3").harmless and q.Quick(program=("wpctl",)).harmless
    assert not q.Quick(desk='close "Firefox"').harmless and not q.Quick(desk="lock").harmless
