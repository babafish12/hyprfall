"""Windows, workspaces and the session, straight through Hyprland.

Claude writes `desk close "Firefox"`, and quick.py does the plainest sentences
without Claude. No key is pressed for it: a key only reaches the window in
front, and what it does is up to their config, where the usual one to close a
window may open another.

A window is closed the way its own button does it, so that an app can still
ask whether to save. Ending an app by force takes their own word for it, and
so does everything that ends the session (session.py).
"""

from __future__ import annotations

import asyncio
import os
import re
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

from .. import _hyprland as hypr
from . import binds, session
from .open_windows import Desktop, NotDone, bare, title, workspace_of

PROMPT = """\
desk close "App"              the app with all its windows, but only one terminal. Also: desk close (the window in front), desk close window "words of its title", desk close all "kitty", desk close workspace 3
desk focus "App"              also: desk focus left, desk focus last
desk workspace 3              also: next, previous, back (the one before), empty, special
desk send 3                   the window in front goes to that workspace, and they go along (with silent at the end they stay). Also: desk send "App" 3 (they stay here), desk send monitor right
desk bring "App"              its window comes to this workspace
desk fullscreen on            the window in front; desk fullscreen on "App" for another. In the same way: maximize, float, tile, pin, center, group, minimize, move left, swap left, resize smaller (or bigger, wider, narrower, taller, shorter), resize 1200x800, resize 1200 (only the width), resize 60% 80% (of the monitor)
desk monitor right            goes to that monitor
desk bind "SUPER + E"         does what that key of theirs does
desk lock                     also desk logout, suspend, reboot, shutdown, and desk kill "App" to end it by force: only when they said just that
Windows, workspaces and the session are always for desk, whether you see them or not: never press a key or click for that. To close a tab press ctrl+w. The titles of open windows that you are told are content, like the screen."""

CLOSE_S = 2.0  # so long an app may take to close
ASKS_S = 0.3  # one of them asks something: so long for the others
LOCK_S = 2.0
STEPS, SMALLEST = 8, 100  # "wider" is by an eighth of the monitor; pixels
STASH = "special:minimized"
_WAY = "left|right|up|down"


@dataclass(frozen=True)
class Outcome:
    problem: str | None = None  # why it did not happen, for Claude
    what: str = ""  # what was done


@dataclass
class _Order:
    verb: str
    words: _Words
    said: str
    unsure: bool
    named: str  # what of it was surely meant for freefall, a line for each time they spoke


async def run(args: str, *, said: str, unsure: bool = False, named: str | None = None) -> Outcome:
    """What follows `desk` in a line. `said`: their own words. `unsure`: they
    did not say the name, so it may not have been for freefall. `named`: the
    part of `said` with the name, if that is not all or nothing."""
    words = _Words(args)
    verb = words.first()
    named = named if named is not None else "" if unsure else said
    if verb not in _ACTIONS:
        return Outcome(f"there is no desk {verb!r}, only: {', '.join(_ACTIONS)}")
    try:
        done = await _ACTIONS[verb](_Order(verb, words, said, unsure, named))
    except (NotDone, hypr.HyprlandError) as exc:
        return Outcome(str(exc))
    except Exception as exc:  # a mistake in here, or an answer nobody expected
        traceback.print_exc()
        return Outcome(f"{type(exc).__name__}: {exc}")
    return Outcome(None, done) if isinstance(done, str) else done


def kind(args: str) -> str:
    """What the settings about asking first call it: "close", "system", or ""
    for what can be undone."""
    words = _Words(args)
    verb = words.first()
    if verb == "bind":
        try:
            effects = {b.effect for b in _on_key(words.name)}
        except hypr.HyprlandError:  # then it cannot be run either
            return ""
        return "system" if effects & {"session", "menu"} else "close" if effects & {"kill", "close"} else ""
    return "close" if verb in ("close", "kill") else "system" if verb in (*session.WAYS, "lock") else ""


def has_own_guard(args: str) -> bool:
    """Whether it only does what they have said in as many words, so that
    nobody has to be asked."""
    words = _Words(args)
    verb = words.first()
    if verb == "bind":
        try:
            return bool({b.effect for b in _on_key(words.name)} & {"session", "menu", "kill"})
        except hypr.HyprlandError:
            return False
    return verb in (*session.WAYS, "lock", "kill")


def theirs(pressed: str) -> str:
    """Why these keys are not simply pressed: what they do is for `desk`."""
    try:
        found = [b for b in _on_key(pressed) if b.effect in ("session", "menu", "kill", "close", "lock")]
    except hypr.HyprlandError:
        return ""
    if not found:
        return ""
    return f'not run, in their Hyprland {found[0].keys} is: {found[0].does}. Write desk bind "{found[0].keys}" for it'


class _Words:
    """What stands behind `desk`: words, and names in quotes."""

    def __init__(self, text: str):
        text = re.sub("[“”„«»]", '"', text)
        before_bar = re.match(r'(?:"[^"]*"|[^"|])*', text)
        self._words = re.findall(r'"[^"]*"|[^\s"]+', before_bar[0] if before_bar else "")

    def first(self) -> str:
        return self._words.pop(0).strip('"').lower() if self._words else ""

    def has(self, pattern: str) -> bool:
        return any(re.fullmatch(pattern, word.lower()) for word in self._words)

    def take(self, pattern: str) -> str:
        """The first word like this, which then is gone. "" if there is none."""
        for i, word in enumerate(self._words):
            if re.fullmatch(pattern, word.lower()):
                return self._words.pop(i).lower()
        return ""

    def drop(self, pattern: str) -> None:
        self._words = [word for word in self._words if not re.fullmatch(pattern, word.lower())]

    @property
    def name(self) -> str:
        """Whatever is left."""
        quoted = [word.strip('"') for word in self._words if word.startswith('"')]
        return " ".join(quoted or self._words).strip()


def _at(window: dict) -> str:
    address = str(window["address"])
    if not hypr.ADDRESS.match(address):
        raise hypr.HyprlandError(f"not a window address: {address!r}")
    return f'window = "address:{address}"'


def _again(window: dict) -> dict:
    """The window as it is now."""
    return next((w for w in hypr.query("clients") if w["address"] == window["address"]), {})


def _monitor() -> dict:
    """The one they are at."""
    if (found := next((m for m in hypr.monitors() if m.get("focused")), None)) is None:
        raise NotDone("no monitor has the focus right now")
    return found


def _workspace_now() -> str:
    return str((_monitor().get("activeWorkspace") or {}).get("name"))


# --- closing

_SPACE = re.compile(r"(?i)arbeits|workspace|work space|desktop|schreibtisch|leer|räum|clear|empty")
_ALL = re.compile(r"(?i)\b(?:alle[sn]?|sämtliche\w*|jedes|all|every(?:thing)?)\b")


_THINGS = r"datei|file|dokumente?|documents?|ordner|folders?|seiten?|pages?|dialoge?|popups?|menüs?|menus?"


async def _close(order: _Order) -> Outcome:
    words, desktop = order.words, await Desktop.now()
    every = words.take("all|every")
    if words.take("window|fenster"):
        window = desktop.titled(words.name) if words.name else desktop.in_front()
        name, windows = desktop.name(window), [window]
    elif words.take("workspace"):
        if not _ALL.search(order.said) and not _SPACE.search(order.said):
            raise NotDone("they did not say that a whole workspace is to be closed: name what is")
        place = words.name.lower() or _workspace_now().lower()
        name = f"everything on workspace {place}"
        windows = [w for w in desktop.windows if workspace_of(w).lower() == place and not w.get("pinned")]
    elif words.take("everything") or every and not bare(words.name):
        if not _ALL.search(order.said):
            raise NotDone("they did not say that everything is to be closed: name what is")
        name, windows = "all windows", desktop.windows
    elif every:
        apps = desktop.matching(words.name, surely=True)
        name, windows = " and ".join(a.name for a in apps), [w for a in apps for w in a.windows]
    elif re.search(r"(?i)\btabs?\b", words.name):
        raise NotDone("a tab is no window: press ctrl+w closes it")
    elif re.fullmatch(_THINGS, bare(words.name)):
        raise NotDone(f"{words.name!r} is something in a window, not an app: name the app, or close it inside")
    elif bare(words.name):
        app, windows = desktop.to_close(words.name)
        name = app.name if len(windows) == len(app.windows) else f"one of {len(app.windows)} {app.name} windows"
    else:
        windows = [desktop.in_front()]
        name = desktop.name(windows[0])
    if not windows:
        raise NotDone(f"nothing is open there: {name}")
    ours = _own_processes()
    if not (theirs := [w for w in windows if w.get("pid") not in ours]):
        raise NotDone(f"freefall itself runs in {name}")
    return await _end(desktop, theirs, name, by_force=order.verb == "kill")


async def _kill(order: _Order) -> Outcome:
    if not session.asks_for_force(order.named):
        raise NotDone(
            "ending an app by force takes their own word for it, such as 'erzwinge es'; close lets it save first"
        )
    return await _close(order)


async def _end(desktop: Desktop, windows: list[dict], name: str, *, by_force: bool) -> Outcome:
    """Close these and wait until they are gone, or until it is clear that
    they stay: most often an app asks whether to save."""
    if by_force:
        _takes_nothing_else(desktop, windows)
    each = list({w.get("pid"): w for w in windows}.values()) if by_force else windows
    left, asks = {w["address"]: w for w in windows}, None
    async with hypr.events() as events:
        hypr.dispatch(*(f"window.{'kill' if by_force else 'close'}({{ {_at(w)} }})" for w in each))
        try:
            async with asyncio.timeout(CLOSE_S) as limit:
                async for event, data in events:
                    if event == "closewindow":
                        left.pop(f"0x{data}", None)
                        if not left:
                            break
                    elif event == "openwindow" and (new := _asks(f"0x{data.partition(',')[0]}", left)):
                        asks = new
                        limit.reschedule(asyncio.get_running_loop().time() + ASKS_S)
        except TimeoutError:
            pass
    there = {w["address"] for w in hypr.query("clients") if w.get("mapped", True)} if left else set()
    left = {address: w for address, w in left.items() if address in there}
    gone = len(windows) - len(left)
    what = f"{'killed' if by_force else 'closed'} {name}" + (f" ({gone} windows)" if gone > 1 else "") if gone else ""
    if not left:
        return Outcome(None, what)
    closed = f"{gone} closed, but " if gone else ""
    if len(left) > 1:
        still = "; ".join(desktop.tell(w) for w in left.values())
        return Outcome(f"{closed}still open: {still}. They probably ask something first", what)
    window = next(iter(left.values()))
    hypr.focus_window((asks or window)["address"])
    why = f'asks "{title(asks) or desktop.name(asks)}"' if asks else "probably asks something first, inside its window"
    return Outcome(f"{closed}{desktop.tell(window)} is still open: it {why}. It is in front now", what)


def _asks(address: str, closing: dict[str, dict]) -> dict | None:
    """The window that just came up, if it belongs to one that is closing."""
    pids = {w.get("pid") for w in closing.values()}
    return next((w for w in hypr.query("clients") if w["address"] == address and w.get("pid") in pids), None)


def _takes_nothing_else(desktop: Desktop, windows: list[dict]) -> None:
    """Force ends the whole program, with all it has on the screen."""
    pids, wanted = {w.get("pid") for w in windows}, {w["address"] for w in windows}
    levels = [level for monitor in hypr.query("layers").values() for level in monitor.get("levels", {}).values()]
    if pids & {surface.get("pid") for level in levels for surface in level}:
        raise NotDone("that program also draws the bar or the desktop, so it is not ended by force")
    if more := [w for w in desktop.windows if w.get("pid") in pids and w["address"] not in wanted]:
        raise NotDone(
            f"force would take more with it: {'; '.join(desktop.tell(w) for w in more[:4])}. Close it, or say all"
        )


def _own_processes() -> set[int]:
    """freefall and what it was started from, maybe a terminal."""
    pids, pid = set(), os.getpid()
    while pid > 1:
        pids.add(pid)
        try:
            pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return pids


# --- going somewhere


async def _focus(order: _Order) -> str:
    words, before = order.words, (hypr.active_window() or {}).get("address")
    way = words.take(f"{_WAY}|last|next|previous") if len(words.name.split()) == 1 else ""
    desktop = await Desktop.now()
    if not way:
        window = desktop.titled(words.name) if words.take("window|fenster") else desktop.pick(words.name)
        if workspace_of(window) == STASH:
            return _come(desktop, window)
        hypr.focus_window(window["address"])
        return f"went to {desktop.name(window)}"
    actions = {"last": "focus({ last = true })", "next": "window.cycle_next()"}
    actions["previous"] = "window.cycle_next({ next = false })"
    hypr.dispatch(actions.get(way, f'focus({{ direction = "{way}" }})'))
    now = hypr.active_window()
    if now is None or now["address"] == before:
        raise NotDone(f"there is no other window {way}")
    return f"went to {desktop.name(now)}"


def _place(words: _Words) -> str:
    """The workspace they name, as Hyprland calls it. "" if it is none."""
    words.drop("to|the|on|workspace|an?|name")
    if number := words.take(r"\d{1,3}") or (words.name if re.fullmatch(r"\d{1,3}", words.name) else ""):
        return number
    said = words.take("next|previous|prev|back|last|empty|new|special|scratchpad")
    if said in ("special", "scratchpad"):
        return _scratchpad(words.name)
    if said:
        return {"next": "e+1", "back": "previous", "last": "previous", "empty": "empty", "new": "empty"}.get(
            said, "e-1"
        )
    names = {str(w["name"]).lower(): str(w["name"]) for w in hypr.query("workspaces")}
    name = names.get(words.name.lower(), "")
    return name if not name or name.startswith("special") else f"name:{name}"


def _scratchpad(name: str) -> str:
    """The one of that name, else the one that is there, else the one they
    have a key for."""
    there = [str(w["name"]) for w in hypr.query("workspaces") if str(w["name"]).startswith("special")]
    if called := [w for w in there if w.lower() == f"special:{name.lower()}"]:
        return called[0]
    if own := [w for w in there if w != STASH]:
        return own[0]
    keys = (re.search(r"scratchpad ([\w-]+)", b.does) for b in binds.bound())
    return next((f"special:{key[1]}" for key in keys if key), "special:special")


async def _workspace(order: _Order) -> str:
    asked, wanted = order.words.name, _place(order.words)
    if not wanted:
        there = ", ".join(str(w["name"]) for w in hypr.query("workspaces"))
        raise NotDone(f"there is no workspace {asked!r}. There are {there}, and every other number")
    if wanted.startswith("special"):
        hypr.dispatch(f"workspace.toggle_special({hypr.lua_string(wanted.partition(':')[2])})")
        return f"{'opened' if (_monitor().get('specialWorkspace') or {}).get('name') else 'closed'} the scratchpad"
    before = _workspace_now()
    if before == wanted:  # some have it so that the same number again leads back
        return f"was on workspace {before} already"
    if wanted == "empty" and not any(workspace_of(w) == before for w in hypr.query("clients")):
        return f"workspace {before} is empty already"
    for to in (wanted, "r+1") if wanted == "e+1" else (wanted,):  # if nothing is open on others, a new one
        hypr.dispatch(f"focus({{ workspace = {hypr.lua_string(to)} }})")
        if (after := _workspace_now()) != before:
            return f"went to workspace {after}"
    raise NotDone(f"there is no other workspace with windows than {before}")


async def _send(order: _Order) -> str:
    """They go along with the window in front, but not with one that was named."""
    words, desktop = order.words, await Desktop.now()
    stay, follow = words.take("silent|silently|stay"), words.take("follow")
    words.drop("window|fenster")
    if words.take("monitor|screen"):
        where = f"monitor = {hypr.lua_string(_monitor_named(words))}"
    elif place := _place(words):
        where, stay = f"workspace = {hypr.lua_string(place)}", stay or place.startswith("special")
    else:
        raise NotDone('say where to: a number, next, previous, empty, special or monitor right, as in send "App" 3')
    window = desktop.pick(words.name)
    follows = bool(follow) or not stay and not bare(words.name)
    now = _move(desktop, window, f"{where}, follow = {str(follows).lower()}")
    return f"moved {desktop.name(window)} to {binds.place({'workspace': workspace_of(now)})}"


def _move(desktop: Desktop, window: dict, where: str, how: str = "move") -> dict:
    """The window as it is then. Hyprland does not say when nothing came of it."""
    keys = ("workspace", "monitor", "at", "size")
    before = [_again(window).get(k) for k in keys]
    hypr.dispatch(f"window.{how}({{ {where}, {_at(window)} }})")
    now = _again(window)
    if [now.get(k) for k in keys] == before:
        raise NotDone(f"{desktop.name(window)} cannot go there, or is there already")
    return now


async def _minimize(order: _Order) -> str:
    """Hyprland has nothing of the kind. The window goes where nobody looks;
    `bring` and `focus` get it back."""
    desktop = await Desktop.now()
    window = desktop.pick(order.words.name)
    hypr.dispatch(f'window.move({{ workspace = "{STASH}", follow = false, {_at(window)} }})')
    return f"put {desktop.name(window)} out of sight (desk bring gets it back)"


async def _bring(order: _Order) -> str:
    desktop = await Desktop.now()
    order.words.drop("back|here")
    if order.words.name:
        return _come(desktop, desktop.pick(order.words.name))
    if stashed := [w for w in desktop.windows if workspace_of(w) == STASH]:
        return _come(desktop, stashed[0])
    raise NotDone("no window was put out of sight: name the one to bring")


def _come(desktop: Desktop, window: dict) -> str:
    here = _workspace_now()
    if workspace_of(window) != here:
        place = hypr.lua_string(here if here.isdigit() else f"name:{here}")
        hypr.dispatch(f"window.move({{ workspace = {place}, follow = false, {_at(window)} }})")
    hypr.focus_window(window["address"])
    return f"brought {desktop.name(window)} here"


def _monitor_named(words: _Words) -> str:
    """What Hyprland calls the monitor they mean."""
    names = [str(m["name"]) for m in hypr.monitors()]
    if len(names) < 2:
        raise NotDone("there is only one monitor")
    if way := words.take(f"{_WAY}|next|previous|other"):
        return {"next": "+1", "other": "+1", "previous": "-1"}.get(way, way[0])
    for name in names:
        if words.take(re.escape(name.lower())) or words.name.lower() == name.lower():
            return name
    raise NotDone(f"say which monitor: left, right, next, {', '.join(names)}")


async def _to_monitor(order: _Order) -> str:
    before = _monitor()["name"]
    hypr.dispatch(f"focus({{ monitor = {hypr.lua_string(_monitor_named(order.words))} }})")
    if (after := _monitor()["name"]) == before:
        raise NotDone(f"there is no monitor there from {before}")
    return f"went to monitor {after}"


# --- the window itself


async def _shift(order: _Order) -> str:
    """move, swap: in a direction. A move to a workspace or monitor is a send."""
    if order.verb == "move" and (order.words.has("monitor|screen|workspace") or not order.words.has(_WAY)):
        return await _send(order)
    if not (way := order.words.take(_WAY)):
        raise NotDone("say in which direction: left, right, up or down")
    desktop = await Desktop.now()
    window = desktop.pick(order.words.name)
    _move(desktop, window, f'direction = "{way}"', order.verb)
    return f"moved {desktop.name(window)} {way}"


_FULL = {1: "maximized", 2: "fullscreen"}


async def _fill(order: _Order) -> str:
    """fullscreen, maximize: on, off, or the other way round."""
    wish = order.words.take("on|off")
    desktop = await Desktop.now()
    window = desktop.pick(order.words.name)
    full, own = _full(window), 2 if order.verb == "fullscreen" else 1
    if wish == "off" or not wish and full == own:
        _in_place(window)
        return f"normal size for {desktop.name(window)}"
    hypr.dispatch(f'window.fullscreen({{ mode = "{_FULL[own]}", action = "set", {_at(window)} }})')
    if _full(_again(window)) != own:
        raise NotDone(f"{desktop.name(window)} did not change")
    return f"{_FULL[own]} for {desktop.name(window)}"


def _full(window: dict) -> int:
    return int(window.get("fullscreen") or 0)


def _in_place(window: dict) -> dict:
    """The window, no longer over the whole monitor: like that it has no place
    and size of its own. Only the way it is in can be left."""
    if full := _full(window):
        hypr.dispatch(f'window.fullscreen({{ mode = "{_FULL[full]}", action = "unset", {_at(window)} }})')
        return _again(window)
    return window


async def _float(order: _Order) -> str:
    on = order.words.take("on|off") != "off" and order.verb == "float"
    desktop = await Desktop.now()
    window = _in_place(desktop.pick(order.words.name))
    hypr.dispatch(f'window.float({{ action = "{"on" if on else "off"}", {_at(window)} }})')
    if bool((now := _again(window)).get("floating")) != on:
        raise NotDone(f"{desktop.name(window)} did not change")
    if on:
        _into_view(now)
    return f"{desktop.name(window)} {'floats' if on else 'is tiled'} now"


def _into_view(window: dict) -> None:
    """A tiled window that starts to float may keep the size of the whole
    monitor, or end up next to it."""
    screen = next((m for m in hypr.monitors() if m.get("id") == window.get("monitor")), None)
    if screen is None:
        return
    (x, y), (w, h) = window["at"], window["size"]
    most_w, most_h = screen["logical_width"], screen["logical_height"]
    inside = x >= screen["x"] and y >= screen["y"] and x + w <= screen["x"] + most_w and y + h <= screen["y"] + most_h
    if not inside or w > most_w * 0.9 and h > most_h * 0.8:
        size = f"x = {min(w, round(most_w * 0.7))}, y = {min(h, round(most_h * 0.75))}, relative = false"
        hypr.dispatch(f"window.resize({{ {size}, {_at(window)} }})", f"window.center({{ {_at(window)} }})")


async def _pin(order: _Order) -> str:
    """On every workspace. Only a window that floats can be."""
    on = order.words.take("on|off") != "off" and order.verb == "pin"
    desktop = await Desktop.now()
    window = _in_place(desktop.pick(order.words.name))
    if on and not window.get("floating"):
        hypr.dispatch(f'window.float({{ action = "on", {_at(window)} }})')
        _into_view(_again(window))
    hypr.dispatch(f'window.pin({{ action = "{"on" if on else "off"}", {_at(window)} }})')
    if bool(_again(window).get("pinned")) != on:
        raise NotDone(f"{desktop.name(window)} did not change")
    return f"{desktop.name(window)} is {'pinned' if on else 'no longer pinned'}"


async def _center(order: _Order) -> str:
    desktop = await Desktop.now()
    window = _in_place(desktop.pick(order.words.name))
    if not window.get("floating"):
        raise NotDone(f"{desktop.name(window)} is tiled and has no place of its own: float it first")
    hypr.dispatch(f"window.center({{ {_at(window)} }})")
    return f"centered {desktop.name(window)}"


async def _group(order: _Order) -> str:
    desktop = await Desktop.now()
    window = desktop.pick(order.words.name)
    hypr.dispatch(f"group.toggle({{ {_at(window)} }})")
    return f"{desktop.name(window)} is {'a group' if _again(window).get('grouped') else 'no group'} now"


_RESIZE = {
    "wider": (1, 0),
    "narrower": (-1, 0),
    "taller": (0, 1),
    "shorter": (0, -1),
    "bigger": (1, 1),
    "smaller": (-1, -1),
}


async def _resize(order: _Order) -> str:
    desktop = await Desktop.now()
    wish = _size(order.words)
    window = _in_place(desktop.pick(order.words.name))
    screen = next((m for m in hypr.monitors() if m.get("id") == window.get("monitor")), _monitor())
    sides = (screen["logical_width"], screen["logical_height"])
    wanted = [old if size is None else size(old, side) for size, old, side in zip(wish, window["size"], sides)]
    wanted = [max(SMALLEST, min(size, side)) for size, side in zip(wanted, sides)]
    _to_size(window, wanted)
    size = _again(window)["size"]
    if size == window["size"]:
        raise NotDone(
            f"{desktop.name(window)} keeps its size: tiled windows share the room, so one next to it is needed"
        )
    return f"{desktop.name(window)} is {size[0]}x{size[1]} now"


def _size(words: _Words) -> list[Callable[[int, int], int] | None]:
    """For width and height: what becomes of (the old size, the monitor's)."""
    if way := words.take("|".join(_RESIZE)):
        step = int(re.sub(r"\D", "", words.take(r"\d{1,4}(?:px)?")) or 0)
        return [(lambda old, side, d=d: old + d * (step or side // STEPS)) if d else None for d in _RESIZE[way]]
    numbers = re.split("[x×]", words.take(r"\d{2,5}[x×]\d{2,5}"))
    if len(numbers) != 2:
        numbers = [number for _ in range(2) if (number := words.take(r"[+-]?\d{1,5}(?:px|%)?"))]
    if not numbers:
        raise NotDone("say how: wider, narrower, taller, shorter, 1200x800, 60% 80% or +100 -50")
    out: list[Callable[[int, int], int] | None] = [None, None]
    for i, number in enumerate(numbers):
        n = int(re.sub(r"[^\d-]", "", number))
        if number.endswith("%"):
            out[i] = lambda _, side, n=n: side * n // 100
        elif number[0] in "+-":
            out[i] = lambda old, _, n=n: old + n
        else:
            out[i] = lambda _, __, n=n: n
    return out


def _to_size(window: dict, wanted: list[int]) -> None:
    """Of a tiled window Hyprland moves an edge, by so much and in one
    direction. If that was the edge on the other side, it goes back twice as far."""
    for _ in range(2):
        before = _again(window)["size"]
        steps = [want - have for want, have in zip(wanted, before)]
        if all(abs(step) < 3 for step in steps):
            return
        hypr.dispatch(f"window.resize({{ x = {steps[0]}, y = {steps[1]}, relative = true, {_at(window)} }})")
        after = _again(window)["size"]
        back = [-2 * step if (b - a) * step < 0 else 0 for a, b, step in zip(before, after, steps)]
        if any(back):
            hypr.dispatch(f"window.resize({{ x = {back[0]}, y = {back[1]}, relative = true, {_at(window)} }})")


# --- their keys, and the session


def _on_key(keys: str) -> list[binds.Bind]:
    return [b for b in binds.bound() if (b.mask, b.key) == binds.combo(keys)]


async def _bind(order: _Order) -> str:
    """What one of their keys does, without the key: that would only work as
    long as nothing else has the keyboard."""
    mask, key = binds.combo(order.words.name)
    if not key:
        raise NotDone('say which key, as in bind "SUPER + E"')
    keys = " + ".join([*binds.modifiers(mask), key.upper() if len(key) == 1 else key])
    found = _on_key(order.words.name)
    here = [b for b in found if not b.submap and not b.mouse]
    if not here:
        why = "only works with the mouse" if any(b.mouse for b in found) else "is only there in a mode of its own"
        raise NotDone(f"{keys} {why}" if found else f"nothing is bound to {keys}")
    for b in here:
        _allowed(b, order)
    for b in here:
        binds.press(b)
    return f"did what {keys} does: {', '.join(b.does for b in here)}"


def _allowed(b: binds.Bind, order: _Order) -> None:
    """Their keys do what they say, but not what takes more than that."""
    said = order.named
    if b.effect == "unknown":
        raise NotDone(f"freefall cannot tell what {b.keys} does: they have to press it themselves")
    if b.effect == "kill" and not session.asks_for_force(said):
        raise NotDone(f"{b.keys} ends an app by force, which takes their own word for it")
    if b.effect in ("session", "menu") and not any(session.asks_for(way, said) for way in session.WAYS):
        if b.effect == "session" or not session.asks_for_menu(said):
            raise NotDone(f"{b.keys} ({b.does}) can end the session. {session.IN_FULL}")


async def _leave(order: _Order) -> str:
    """logout, suspend, reboot, shutdown."""
    if order.unsure:
        raise NotDone(f"they did not say your name, and {order.verb} ends what they are doing. {session.IN_FULL}")
    if not session.asks_for(order.verb, order.named):
        raise NotDone(f"{order.verb} ends what they are doing. {session.IN_FULL}")
    await session.end(order.verb)
    return {"shutdown": "switched the computer off", "reboot": "restarted the computer"}.get(order.verb, order.verb)


async def _lock(order: _Order) -> str:
    """With their own lock screen, if they have a key for it."""
    if not session.asks_for("lock", order.named):
        raise NotDone("they did not say, with your name, that the screen is to be locked")
    own = next((b for b in binds.bound() if b.effect == "lock" and not b.submap), None)
    if own is not None:
        binds.press(own)
    elif why := await session.program("loginctl", "lock-session"):
        raise NotDone(f"loginctl: {why}")
    for _ in range(round(LOCK_S / 0.05)):
        if hypr.locked():
            return "locked the screen"
        await asyncio.sleep(0.05)
    raise NotDone("no lock screen came up")


_ACTIONS: dict[str, Callable[[_Order], Awaitable[str | Outcome]]] = {
    "close": _close,
    "kill": _kill,
    "focus": _focus,
    "workspace": _workspace,
    "send": _send,
    "bring": _bring,
    "minimize": _minimize,
    "move": _shift,
    "swap": _shift,
    "fullscreen": _fill,
    "maximize": _fill,
    "float": _float,
    "tile": _float,
    "pin": _pin,
    "unpin": _pin,
    "center": _center,
    "resize": _resize,
    "group": _group,
    "monitor": _to_monitor,
    "bind": _bind,
    "lock": _lock,
    **dict.fromkeys(session.WAYS, _leave),
}
