"""The windows that are open, and which of them somebody means.

People say "Firefox", "the browser" or "the window with the invoice", and
Claude or the speech recognition may spell it in a way of its own. Hyprland
knows window classes and titles. In between are the names from the app menu.

When a name fits several windows, nobody guesses: the text of NotDone lists
them, so that Claude can choose or ask.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Callable, Iterable

from .. import _hyprland as hypr
from ..act.open_linux import App, installed_apps
from ..capture.linux import is_private
from . import binds
from .launch import APP_ID
from .listen import alike

# What an app is for, by its window class or program, and how people say so.
KINDS = {
    "browser": re.compile(
        r"(?i)firefox|librewolf|waterfox|floorp|\bzen\b|chrom|brave|vivaldi|opera|edge|helium|epiphany|qutebrowser|falkon|"
        r"browser"
    ),
    "terminal": re.compile(r"(?i)term|kitty|alacritty|\bfoot(?:client)?\b|konsole|ghostty|\bst\b"),
    "files": re.compile(r"(?i)nautilus|thunar|dolphin|\bnemo|pcmanfm|\bcaja|krusader|spacefm|files\b"),
    "editor": re.compile(
        r"(?i)\bcode\b|codium|cursor|\bzed|sublime|\bkate\b|gedit|text-?editor|mousepad|pluma|neovide|emacs|jetbrains|"
        r"\bxed\b|geany"
    ),
    "music": re.compile(r"(?i)spotify|rhythmbox|strawberry|\belisa|amberol|\bcider|tidal|lollypop|clementine|feishin"),
    "mail": re.compile(r"(?i)thunderbird|geary|evolution|mailspring|kmail|betterbird"),
}
_KIND_WORDS = {
    "browser": "browser webbrowser internetbrowser",
    "terminal": "terminal terminals terminale konsole konsolen shell shells kommandozeile",
    "files": "dateimanager dateiverwaltung dateien explorer filemanager files",
    "editor": "editor editoren editors texteditor codeeditor",
    "music": "musikplayer musikprogramm musicplayer musik music",
    "mail": "mailprogramm emailprogramm mailclient mail mails email emails",
}
_KIND_SAID = {word: kind for kind, words in _KIND_WORDS.items() for word in words.split()}
_SOUNDS_LIKE = 0.8
_SURELY = 0.91  # to close it: "Feierfox" is Firefox, "Stream" (0.89) is not Steam
_CONTENT = set("musik music mail mails email emails dateien files".split())  # said of what is in the window, too
# Programs that run others, and what many window classes end with: no names of an app.
_NO_NAMES = set(
    "sh bash env python python3 flatpak snap java electron node wine xdg-open desktop app client main".split()
)
_UNSEEN = re.compile(
    r"(?i)private brows|\bprivate?[rs]? (?:fenster|surfen|browsen|modus|window|mode)|\(private?\)|"
    r"inkognito|incognito|inprivate|navigation privée|navigazione anonima|navegación privada|private with tor|tor browser"
)

_hidden: tuple[str, ...] = ()


class NotDone(RuntimeError):
    """Nothing happened. The text says why, and what would work."""


def hide(classes: Iterable[str]) -> None:
    """The window classes that Claude does not get to see. Nor is it told their titles."""
    global _hidden
    _hidden = tuple(c.lower() for c in classes)


def workspace_of(window: dict) -> str:
    return str((window.get("workspace") or {}).get("name"))


def short_name(window: dict) -> str:
    """ "org.gnome.Nautilus" -> "Nautilus" """
    parts = [p for p in str(window.get("class") or "").split(".") if p]
    return next((p for p in reversed(parts) if p.lower() not in _NO_NAMES), "a window")


def own_names(window: dict) -> set[str]:
    """What it calls itself, in lower case: "org.gnome.nautilus", "nautilus"."""
    classes = {str(window.get(k) or "").lower() for k in ("class", "initialClass")}
    return (classes | {c.rsplit(".", 1)[-1] for c in classes}) - _NO_NAMES - {""}


def title(window: dict, most: int = 40) -> str:
    """A window's title as far as it may be told: it can be a page nobody is
    to know of, or the whole command that runs in a terminal."""
    text = " ".join(str(window.get("title") or "").split()).replace('"', "'")
    if is_private(window, _hidden) or _UNSEEN.search(text):
        return ""
    if KINDS["terminal"].search(str(window.get("class"))):
        text = binds.command(re.sub(r"^\W+(?=\w)", "", text))
    text = binds.clean(text)
    return text if len(text) <= most else f"{text[: most - 1].rstrip()}…"


def bare(name: str) -> str:
    """ "das Firefox-Fenster" -> "firefox". "" for "das Fenster"."""
    text = " ".join(name.lower().split())
    text = re.sub(r"^(?:(?:den|die|das|der|dem|diese[nrsm]?|meine?[nrsm]?|the|this|that|my|it)(?: |$))+", "", text)
    return re.sub(r"(?:^|(?<=\w)[\s-]*)(?:fenster|windows?|apps?|programm|anwendung|application)$", "", text)


def kind_said(name: str) -> str:
    """ "der Datei-Manager" -> "files", "" if it is none of the kinds."""
    return _KIND_SAID.get(re.sub(r"[\s-]", "", bare(name)), "")


def _within(part: str, whole: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(part)}(?!\w)", whole))


@dataclass
class OpenApp:
    name: str
    windows: list[dict] = field(default_factory=list)  # the one used last first


class Desktop:
    """What is open at this moment."""

    def __init__(self, apps: dict[str, App]):
        self._apps = apps
        # One that is behind another in a group counts as hidden, and still is theirs.
        there = (
            w for w in hypr.query("clients") if w.get("mapped", True) and (not w.get("hidden") or w.get("grouped"))
        )
        self.windows = sorted(there, key=lambda w: w.get("focusHistoryID", 0))
        address = (hypr.active_window() or {}).get("address")
        self.front = next((w for w in self.windows if w["address"] == address), None)
        self._shown = hypr.shown_workspaces()

    @classmethod
    async def now(cls) -> Desktop:
        return cls(await asyncio.to_thread(installed_apps))

    def on_screen(self, window: dict) -> bool:
        return bool(window.get("pinned")) or hypr.workspace_key(window.get("workspace")) in self._shown

    def in_front(self) -> dict:
        if self.front is None:
            raise NotDone(f"no window is in front.{self._open()}")
        return self.front

    def name(self, window: dict) -> str:
        app = self._app(window)
        return app.name if app else short_name(window)

    def tell(self, window: dict) -> str:
        """Enough of it to know it by."""
        text, place = title(window), binds.place({"workspace": workspace_of(window)})
        return self.name(window) + (f' "{text}"' if text else "") + f" on {place}"

    def _open(self) -> str:
        names = dict.fromkeys(self.name(w) for w in self.windows)
        return f" Open are: {', '.join(names)}" if names else " No window is open"

    def _app(self, window: dict) -> App | None:
        ids = own_names(window)
        ways: tuple[Callable[[App], str], ...] = (
            lambda a: a.wm_class.lower(),
            lambda a: a.id.lower(),
            lambda a: a.id.rsplit(".", 1)[-1].lower(),
            lambda a: a.program.lower(),
        )
        return next((a for way in ways for a in self._apps.values() if way(a) in ids), None)

    # --- which one

    def matching(self, name: str, surely: bool = False) -> list[OpenApp]:
        """The apps `name` can mean: those called so, else those of that kind,
        else those that have it in their name, else the one that sounds most
        like it. `surely`: nothing that only resembles it."""
        said = bare(name)
        levels: dict[float, dict[str, OpenApp]] = {}
        for w in self.windows if said else ():
            if (level := self._level(said, w, surely)) is not None:
                label = self.name(w)
                levels.setdefault(level, {}).setdefault(label, OpenApp(label)).windows.append(w)
        if not levels:
            there = next((w for w in self.windows if said and said in title(w, 200).lower()), None)
            hint = f" In a title there is: {self.tell(there)}." if there else ""
            raise NotDone(f"nothing open is called {name!r}.{hint}{self._open()}")
        return list(levels[min(levels)].values())

    def _level(self, said: str, window: dict, surely: bool = False) -> float | None:
        names = own_names(window)
        if APP_ID.lower() in names:  # freefall's own settings: only by that name
            return 0 if "freefall" in said.split() else None
        app = self._app(window)
        if app is not None:
            names |= {app.name.lower(), app.id.lower(), app.program.lower()} - _NO_NAMES
        if said in names:
            return 0
        kind = kind_said(said)
        if kind and any(KINDS[kind].search(name) for name in own_names(window)):
            return 1
        names |= {*app.names} - _NO_NAMES if app else set()
        if said in names:
            return 1
        spoken = [n for n in names if len(n) > 2 and "." not in n]
        if any(_within(said, n) for n in spoken):
            return 2
        for n in (n for n in spoken if _within(n, said)):  # "code review" is not Code, "firefox browser" is Firefox
            if not surely or kind_said(re.sub(rf"(?<!\w){re.escape(n)}(?!\w)", " ", said)):
                return 2
        close = max((alike(said, n) for n in spoken), default=0.0)
        return 4 - close if close >= (_SURELY if surely else _SOUNDS_LIKE) and len(said) > 3 else None

    def pick(self, name: str) -> dict:
        """One window for something that can be undone: of several the one in
        front, else the one used last."""
        if not bare(name):
            return self.in_front()
        try:
            windows = [w for app in self.matching(name) for w in app.windows]
        except NotDone:
            if not (windows := self._with_title(name)):
                raise
        return next((w for w in windows if w is self.front), min(windows, key=lambda w: w.get("focusHistoryID", 0)))

    def knows(self, name: str) -> bool:
        """Whether an open app is called exactly so or is of that kind, and
        nothing else can be meant."""
        said = bare(name)
        levels = [level for w in self.windows if said and (level := self._level(said, w)) is not None]
        return bool(levels) and min(levels) <= 1 and said not in _CONTENT

    def titled(self, words: str) -> dict:
        """The one window of the app that is called so, else the one with
        these words in its title."""
        found = [] if self.knows(words) else self._with_title(words)
        return self._one(found or [w for app in self.matching(words) for w in app.windows], words)

    def _with_title(self, words: str) -> list[dict]:
        """Claude knows the titles as `title` tells them, maybe cut."""
        said = " ".join(words.lower().split()).rstrip("….")
        titles = [(w, " ".join(str(w.get("title")).split()), title(w, 200)) for w in self.windows]
        return [w for w, whole, told in titles if said and (said in whole.lower() or said in told.lower())]

    def _one(self, windows: list[dict], name: str) -> dict:
        """The one they must mean: the only one there is, else the one in
        front, else the only one they can see."""
        for test in (lambda w: True, lambda w: w is self.front, self.on_screen):
            if len(fits := [w for w in windows if test(w)]) == 1:
                return fits[0]
        raise NotDone(
            f"{name!r} can be {len(windows)} windows: {'; '.join(self.tell(w) for w in windows[:6])}. "
            'Take one with window "words of its title", or all'
        )

    def to_close(self, name: str) -> tuple[OpenApp, list[dict]]:
        """The one app they mean, and which windows of it: all, but of a
        terminal only one. Each of those has something else in it."""
        apps = self.matching(name, surely=True)
        if len(apps) > 1:
            seen = [a for a in apps if any(map(self.on_screen, a.windows))]
            likely = [a for a in apps if self.front in a.windows] or seen
            if len(likely) != 1:
                raise NotDone(f"{name!r} can be {', '.join(a.name for a in apps)}: say which one, or all")
            apps = likely
        app = apps[0]
        one = KINDS["terminal"].search(str(app.windows[0].get("class")))
        return app, [self._one(app.windows, app.name)] if one else app.windows
