"""What Claude is told about their desktop.

`Knowledge.text` is their Hyprland config in short: the keys and what they do,
rules, monitors, main apps. It goes with the first message of a conversation.
`Knowledge.live()` is what is open right now and goes with every one, so that
nobody has to look for a window first.
"""

from __future__ import annotations

import asyncio
import re
import traceback
from typing import Any, Callable, Iterable

from .. import _hyprland as hypr
from ..act.open_linux import default_browser
from . import binds
from .binds import Bind, clean
from .open_windows import KINDS, short_name, title
from .recording import record

MAX_TEXT = 5200  # characters, some 1500 tokens
MAX_WINDOWS = 24
SETTLE_S = 0.3  # monitors come and go in several steps
CHANGES = {"configreloaded", "monitoraddedv2", "monitorremovedv2"}
_LAUNCHER = re.compile(r"(?i)rofi|wofi|fuzzel|tofi|walker|anyrun|bemenu|dmenu|albert|launcher|spotlight")
_SETTINGS = ("general.layout", "general.gaps_in", "general.gaps_out", "input.kb_layout", "input.follow_mouse")
_ASK = r"""(function()
  local out = {}
  for i, name in ipairs({ %s }) do
    local ok, value = pcall(hl.get_config, name)
    if ok and type(value) == "table" then value = value.top or value[1] end
    out[i] = ok and value ~= nil and tostring(value) or ""
  end
  return table.concat(out, "\x1f")
end)()"""


# --- the config in short


def describe(recorded: dict, bound: list[Bind], browser: str) -> str:
    """The most useful first: of a very long config the end is left out."""
    screens = [f"{m['name']} {m['logical_width']}x{m['logical_height']} at {m['x']},{m['y']}" for m in hypr.monitors()]
    lines = ["Their desktop is Hyprland. From their own config:", f"Monitors: {', '.join(screens)}. {_settings()}"]
    if apps := _main_apps(bound, browser):
        lines.append(f"Main apps: {', '.join(f'{kind} {name}' for kind, name in apps.items())}.")
    if bound:
        lines += ["Their keys:", *_keys(bound)]
    if rules := [*_window_rules(_specs(recorded, "windows")), *_workspace_rules(_specs(recorded, "workspaces"))]:
        lines.append(f"What new windows do and other rules: {'; '.join(rules)}.")
    if swipes := [
        f"{s.get('fingers')} fingers {s.get('direction')} {s.get('action') or 'something of their own'}"
        for s in _specs(recorded, "gestures")
    ]:
        lines.append(f"Touchpad: {', '.join(swipes)}.")
    started = (binds.program(str((e.get("args") or [""])[0])) for e in recorded.get("starts") or ())
    if names := [name for name in dict.fromkeys(started) if name]:
        lines.append(f"Started with the session: {', '.join(names)}.")
    text = clean("\n".join(lines))
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT].rsplit("; ", 1)[0] + " …"


def _specs(recorded: dict, what: str) -> list[dict]:
    found = (item.get("spec") for item in recorded.get(what) or () if not item.get("off"))
    return [spec for spec in found if isinstance(spec, dict)]


def _settings() -> str:
    try:
        reply = hypr.value(_ASK % ", ".join(hypr.lua_string(name) for name in _SETTINGS))
        layout, gaps_in, gaps_out, keyboard, follows = (one.removesuffix(".0") for one in reply.split("\x1f"))
    except (hypr.HyprlandError, ValueError):
        return ""
    focus = " The focus follows the pointer." if follows == "1" else ""
    return f"Layout {layout}, gaps {gaps_in} and {gaps_out}, keyboard {keyboard or 'us'}.{focus}"


def _main_apps(bound: list[Bind], browser: str) -> dict[str, str]:
    """What stands behind "the terminal" or "the browser", as far as they have
    a key for it."""
    apps = {"browser": browser} if browser else {}
    for b in bound:
        for kind, names in KINDS.items():
            if b.program and names.search(b.program):
                apps.setdefault(kind, b.program)
        if _LAUNCHER.search(b.does):
            apps.setdefault("launcher", f"{b.does} ({b.keys})")
    return apps


_ARROWS = {"left": "left", "right": "right", "up": "up", "down": "down"}
_WAYS = {**_ARROWS, "h": "left", "j": "down", "k": "up", "l": "right"}


def _keys(bound: Iterable[Bind]) -> list[str]:
    """One line for each set of modifiers. Keys that do the same are told as
    one, also if each has a number or a direction of its own."""
    lines: dict[tuple[str, int], dict[str, list[Bind]]] = {}
    for b in bound:
        if b.key.startswith("switch:"):
            continue  # the lid
        does, own = b.does, str(int(b.key) or 10) if b.key.isdigit() else _WAYS.get(b.key, "")
        if own:
            does = re.sub(rf"\b{own}\b", "\0" if own.isdigit() else "\1", does, count=1)
        lines.setdefault((b.submap, b.mask), {}).setdefault(does, []).append(b)
    out = []
    for (submap, mask), told in sorted(lines.items(), key=lambda line: line[0][0]):
        parts = []
        for does, same in told.items():
            keys = [b.shown for b in same]
            if "\0" in does:
                numbers = sorted(int(b.key) or 10 for b in same)
                few = [str(n) for n in dict.fromkeys((numbers[0], numbers[-1]))]
                keys, does = ["-".join(few).replace("10", "0")], does.replace("\0", "-".join(few))
            elif _ARROWS.keys() <= {b.key for b in same}:
                keys = ["arrows", *(b.shown for b in same if b.key not in _ARROWS)]
            does = does.replace("\1", "that way" if len(same) > 1 else _WAYS.get(same[0].key, ""))
            parts.append(f"{'/'.join(keys)} {does}")
        where = f"in mode {clean(submap)}, " if submap else ""
        out.append(f"{where}{' + '.join(binds.modifiers(mask)) or 'without a modifier'}: {'; '.join(parts)}")
    return out


_NAMED = ("class", "initial_class", "title", "initial_title")


def _window_rules(specs: list[dict]) -> list[str]:
    """Which new windows look or land differently."""
    told: dict[str, list[str]] = {}
    for spec in specs:
        match: Any = spec.get("match")
        if not isinstance(match, dict) or match.keys() - set(_NAMED):
            continue  # it depends on more than which window it is
        names = [str(match[key]) for key in _NAMED if key in match]
        plain = (re.sub(r"[\^$()\\]|\.\*|\[[^\]]*\]|\?[:i!]?", "", name).strip("|. ") for name in names)
        name = " ".join(name.replace("|", "/")[:40] for name in plain if name)
        does = [word for word in ("float", "fullscreen", "maximize", "pin") if spec.get(word) is True]
        does += [f"on {binds.place(spec)}"] if "workspace" in spec or "monitor" in spec else []
        for what in does if name else ():
            told.setdefault(what, []).append(name)
    return [f"{what}: {', '.join(dict.fromkeys(names))}" for what, names in told.items()]


def _workspace_rules(specs: list[dict]) -> list[str]:
    out = []
    for spec in specs:
        if not re.fullmatch(r"[\w: -]{1,24}", str(spec.get("workspace"))):
            continue  # "w[tv1]" and the like are about looks
        about = [f"on {spec['monitor']}"] if spec.get("monitor") else []
        about += [f"called {spec['default_name']}"] if spec.get("default_name") else []
        about += [f"starts {binds.command(str(spec['on_created_empty']))}"] if spec.get("on_created_empty") else []
        if about:
            out.append(f"workspace {spec['workspace']} {', '.join(about)}")
    return out


# --- what is open


def now() -> str:
    """The workspaces with their windows, those used last first."""
    screens, windows = hypr.monitors(), sorted(hypr.windows(), key=lambda w: w.get("focusHistoryID", 0))
    on = {hypr.workspace_key(m.get(k)): m["name"] for m in screens for k in ("activeWorkspace", "specialWorkspace")}
    spaces = [*(m.get("activeWorkspace") or {} for m in screens), *(w.get("workspace") or {} for w in windows)]
    told = []
    for key, space in sorted({hypr.workspace_key(s): s for s in spaces}.items(), key=lambda s: _order(s[1])):
        here = [w for w in windows[:MAX_WINDOWS] if hypr.workspace_key(w.get("workspace")) == key]
        name = str(space.get("name") or key)
        name = binds.place({"workspace": name}) if name.startswith("special") else clean(name)
        shown = f" (on {on[key]})" if key in on and len(screens) > 1 else " (on screen)" if key in on else ""
        texts = [_window(w, 40 if len(windows) <= 12 else 24) for w in here]
        told.append(f"{name}{shown}: {', '.join(texts) or 'empty'}")
    more = f"; and {len(windows) - MAX_WINDOWS} windows more" if len(windows) > MAX_WINDOWS else ""
    return f"Open now, by workspace: {'; '.join(told)}{more}."


def _order(space: dict) -> tuple[bool, int, str]:
    number = space.get("id")
    return (False, number, "") if isinstance(number, int) and number > 0 else (True, 0, str(space.get("name")))


def _window(window: dict, most: int) -> str:
    name, text = short_name(window), title(window, most)
    states = [{1: "maximized", 2: "fullscreen"}.get(int(window.get("fullscreen") or 0), "")]
    states += ["floating"] if window.get("floating") else []
    states += ["in front"] if window.get("focusHistoryID") == 0 else []
    about = ", ".join(s for s in states if s)
    return name + (f' "{text}"' if text else "") + (f" ({about})" if about else "")


# --- kept up to date


class Knowledge:
    def __init__(self) -> None:
        self.text = ""
        self.on_change: Callable[[], None] = lambda: None  # `text` is another one than before
        self._built = asyncio.Event()

    async def run(self) -> None:
        """Until Hyprland ends. When a file of the config is saved, Hyprland
        reads all of it again by itself and says so. A change that it has not
        read is not in force either, so nobody has to watch the files."""
        again: asyncio.Task | None = None
        async with hypr.events() as events:
            await self._build()
            try:
                async for name, _ in events:
                    if name in CHANGES:
                        if again is not None:
                            again.cancel()
                        again = asyncio.create_task(self._rebuild())
            finally:
                if again is not None:
                    again.cancel()

    async def ready(self, timeout: float) -> bool:
        """Whether there is a text. Waits for the first one, at most so long."""
        try:
            async with asyncio.timeout(timeout):
                await self._built.wait()
        except TimeoutError:
            pass
        return self._built.is_set()

    def live(self) -> str:
        """What is open right now. "" when Hyprland does not say: no request
        waits or fails because of this."""
        try:
            return now()
        except Exception:
            return ""

    async def _build(self) -> None:
        text = await _whole()
        changed = self._built.is_set() and text != self.text
        self.text = text
        self._built.set()
        if changed:
            self.on_change()

    async def _rebuild(self) -> None:
        await asyncio.sleep(SETTLE_S)
        try:
            await self._build()
        except hypr.HyprlandError:
            pass  # what was known before is still the best there is
        except Exception:
            traceback.print_exc()


async def _whole() -> str:
    config, browser = await asyncio.gather(asyncio.to_thread(hypr.config_file), default_browser())
    recorded = await record(config) if config is not None else {}
    binds.remember(recorded.get("binds") or [])

    def text() -> str:
        return describe(recorded, binds.bound(), browser.name if browser else "")

    return await asyncio.to_thread(text)
