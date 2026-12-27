"""`open "name"` on Linux: an app, a folder or a web link.

An app that already has a window comes to the front; otherwise it is started.
Everything is started by the compositor, not by freefall: a program that hung
off freefall's own service would be killed with it.
"""

from __future__ import annotations

import asyncio
import configparser
import difflib
import os
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from .. import _hyprland as hypr

WINDOW_TIMEOUT_S = 8.0
TAB_TIMEOUT_S = 1.5
APPS_FOR_S = 600.0  # the menu entries are read again after that, or when a folder of theirs changes
LINK = re.compile(r"https?://\S+\Z", re.I)
DOMAIN = re.compile(r"(?:[a-z0-9-]+\.)+[a-z]{2,24}(?:/\S*)?\Z", re.I)
# What people call the folders xdg-user-dirs keeps under other names.
FOLDERS = {
    "desktop": "DESKTOP",
    "schreibtisch": "DESKTOP",
    "documents": "DOCUMENTS",
    "dokumente": "DOCUMENTS",
    "downloads": "DOWNLOAD",
    "music": "MUSIC",
    "musik": "MUSIC",
    "pictures": "PICTURES",
    "bilder": "PICTURES",
    "videos": "VIDEOS",
}


class OpenError(RuntimeError):
    """Nothing was opened; the message says why."""


@dataclass(frozen=True)
class App:
    id: str  # the .desktop file's name without the ending
    name: str
    names: tuple[str, ...] = ()  # every way to say it, in lower case
    wm_class: str = ""
    program: str = ""


@dataclass
class Opened:
    kind: str  # app | folder | url
    name: str
    how: str  # focused | started
    window: dict | None = field(default=None, repr=False)


def _data_dirs() -> list[Path]:
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    system = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    flatpak = [str(Path.home() / ".local/share/flatpak/exports/share"), "/var/lib/flatpak/exports/share"]
    return [Path(d) for d in dict.fromkeys([home, *system.split(":"), *flatpak]) if d]


def _read(path: Path, app_id: str) -> App | None:
    parser = configparser.RawConfigParser(strict=False, delimiters=("=",), comment_prefixes=("#",), interpolation=None)
    parser.optionxform = str
    try:
        parser.read_string(path.read_text("utf-8", "replace"))
        entry = parser["Desktop Entry"]
    except (OSError, configparser.Error, KeyError):
        return None
    if entry.get("Type", "Application") != "Application" or not entry.get("Name"):
        return None
    if any(entry.get(k, "").lower() == "true" for k in ("NoDisplay", "Hidden")):
        return None
    desktops = {d for d in entry.get("OnlyShowIn", "").split(";") if d}
    if desktops and not desktops & set(os.environ.get("XDG_CURRENT_DESKTOP", "Hyprland").split(":")):
        return None
    try:
        words = [w for w in shlex.split(entry.get("Exec", "")) if not re.match(r"env\Z|[A-Z_]+=", w)]
    except ValueError:
        words = []
    program = os.path.basename(words[0]) if words else ""
    said = [v for k, v in entry.items() if k == "Name" or k.startswith("Name[") or k.startswith("GenericName")]
    names = dict.fromkeys(s.strip().lower() for s in [*said, app_id, app_id.rsplit(".", 1)[-1], program] if s.strip())
    return App(app_id, entry["Name"].strip(), tuple(names), entry.get("StartupWMClass", "").strip(), program)


_apps: tuple[tuple, float, dict[str, App]] = ((), 0.0, {})


def installed_apps() -> dict[str, App]:
    """Apps with a menu entry, by id. An entry in the user's own folder hides
    the system's one of the same id. Reading them all takes a quarter of a
    second, so that is only done when there is something new."""
    global _apps
    state: list[tuple[str, int]] = []
    for base in _data_dirs():
        for folder, _, _ in os.walk(base / "applications"):
            try:
                state.append((folder, os.stat(folder).st_mtime_ns))
            except OSError:
                pass
    seen, at, apps = _apps
    if seen != tuple(state) or time.monotonic() - at > APPS_FOR_S:
        apps = _read_apps()
        _apps = tuple(state), time.monotonic(), apps
    return apps


def _read_apps() -> dict[str, App]:
    out: dict[str, App] = {}
    seen: set[str] = set()
    for base in _data_dirs():
        folder = base / "applications"
        for path in sorted(folder.rglob("*.desktop")) if folder.is_dir() else ():
            app_id = str(path.relative_to(folder)).replace("/", "-").removesuffix(".desktop")
            if app_id in seen:
                continue
            seen.add(app_id)
            app = _read(path, app_id)
            if app is not None:
                out[app_id] = app
    return out


def find_app(text: str, apps: dict[str, App]) -> App | None:
    """The app `text` names: exactly, else as the only one it can mean."""
    said = " ".join(text.lower().split())
    exact = [a for a in apps.values() if said == a.name.lower()] or [a for a in apps.values() if said in a.names]
    if exact:
        return exact[0]
    words = re.compile(rf"(?<!\w){re.escape(said)}(?!\w)")
    partial = [a for a in apps.values() if any(words.search(n) for n in a.names)]
    return partial[0] if len(partial) == 1 else None


def similar(text: str, apps: dict[str, App], n: int = 5) -> list[str]:
    said = text.lower()
    by_name = {a.name.lower(): a.name for a in apps.values()}
    close = difflib.get_close_matches(said, by_name, n, 0.5)
    inside = [k for k in by_name if any(w in k for w in said.split() if len(w) > 2)]
    return [by_name[k] for k in dict.fromkeys([*close, *inside])][:n]


def window_of(app: App, windows: list[dict]) -> dict | None:
    """The app's window that was used last, if it has one."""
    ids = {app.wm_class.lower(), app.id.lower(), app.id.rsplit(".", 1)[-1].lower(), app.program.lower()} - {""}
    mine = [w for w in windows if {str(w.get(k) or "").lower() for k in ("class", "initialClass")} & ids]
    return min(mine, key=lambda w: w.get("focusHistoryID", 0), default=None)


async def default_browser() -> App | None:
    """What `xdg-open` opens a link with."""
    try:
        process = await asyncio.create_subprocess_exec(
            "xdg-mime",
            "query",
            "default",
            "x-scheme-handler/https",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        async with asyncio.timeout(2):
            out, _ = await process.communicate()
    except (OSError, TimeoutError):
        return None
    name = out.decode("utf-8", "replace").strip()
    for base in _data_dirs() if name.endswith(".desktop") and "/" not in name else ():
        if (app := _read(base / "applications" / name, name.removesuffix(".desktop"))) is not None:
            return app
    return None


def folder_of(text: str) -> Path | None:
    said = text.strip()
    if said.startswith(("~", "/")):
        path = Path(said).expanduser()
        return path if path.is_dir() else None
    key = FOLDERS.get(said.lower())
    if key is None:
        return None
    try:
        out = subprocess.run(["xdg-user-dir", key], capture_output=True, text=True, timeout=3, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    path = Path(out.strip() or "/nonexistent")
    return path if path.is_dir() else None


def start(*argv: str) -> None:
    hypr.lua(f"hl.exec_cmd({hypr.lua_string(shlex.join(argv))})")


async def open_target(text: str) -> Opened:
    """Open what `text` names and wait until its window is in front."""
    said = text.strip()
    before = {w["address"] for w in hypr.windows()}
    link = said if LINK.match(said) else f"https://{said}" if DOMAIN.match(said) else ""
    apps = installed_apps() if not link else {}
    app = find_app(said, apps) if apps else None
    if app is not None:
        window = window_of(app, hypr.windows())
        if window is not None:
            hypr.focus_window(window["address"])
            await asyncio.sleep(0.05)
            return Opened("app", app.name, "focused", window)
        start("gtk-launch", app.id)
        return Opened("app", app.name, "started", await _new_window(before))
    folder = folder_of(said) if not link else None
    if folder is not None:
        start("xdg-open", str(folder))
        return Opened("folder", str(folder), "started", await _new_window(before))
    if link:
        return await _open_link(link)
    near = similar(said, apps)
    hint = f" Similar: {', '.join(near)}." if near else ""
    raise OpenError(f"no app, folder or link called {said!r}.{hint}")


async def _open_link(link: str) -> Opened:
    """A browser that is running opens a new tab and, on most setups, stays
    where it is: maybe on a workspace nobody sees. So bring it to the front."""
    before = hypr.windows()
    start("xdg-open", link)
    browser = await default_browser()
    window = window_of(browser, before) if browser is not None else None
    if window is None:
        return Opened("url", link, "started", await _new_window({w["address"] for w in before}))
    titles = {w["address"]: w.get("title") for w in before}
    loop = asyncio.get_running_loop()
    deadline = loop.time() + TAB_TIMEOUT_S
    while loop.time() < deadline:
        now = [w for w in hypr.windows() if w.get("class") == window.get("class")]
        # A tab of its own shows in the title at once, another window anyway.
        if changed := [w for w in now if titles.get(w["address"]) != w.get("title")]:
            window = min(changed, key=lambda w: w.get("focusHistoryID", 0))
            break
        await asyncio.sleep(0.03)
    _to_front(window)
    return Opened("url", link, "focused", window)


def _to_front(window: dict) -> None:
    if (hypr.active_window() or {}).get("address") != window["address"]:
        hypr.focus_window(window["address"])


async def _new_window(before: set[str]) -> dict | None:
    """The window that appears next."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + WINDOW_TIMEOUT_S
    while loop.time() < deadline:
        await asyncio.sleep(0.05)
        if new := [w for w in hypr.windows() if w["address"] not in before]:
            window = min(new, key=lambda w: w.get("focusHistoryID", 0))
            _to_front(window)
            return window
    return None
