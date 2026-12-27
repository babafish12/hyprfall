"""Ask the running Hyprland compositor about monitors, windows and the pointer.

Hyprland answers on a socket in the user's runtime folder, the one `hyprctl`
uses. Talking to it directly costs well under a millisecond, where starting
`hyprctl` costs several, and the pointer is read back after every move.

Standard library only: capture, input and focus on Linux all start here.
"""

from __future__ import annotations

import json
import os
import re
import socket
from pathlib import Path
from typing import Any, Mapping

TIMEOUT_S = 2.0
ADDRESS = re.compile(r"0x[0-9a-fA-F]{1,16}\Z")


class HyprlandError(RuntimeError):
    """Hyprland is not running here, did not answer or refused a request."""


def instance_dir(env: Mapping[str, str] | None = None) -> Path | None:
    """The folder with this session's Hyprland sockets, or None."""
    env = os.environ if env is None else env
    signature, runtime = env.get("HYPRLAND_INSTANCE_SIGNATURE"), env.get("XDG_RUNTIME_DIR")
    if not signature or not runtime or "/" in signature:
        return None
    folder = Path(runtime) / "hypr" / signature
    return folder if (folder / ".socket.sock").exists() else None


def available() -> bool:
    return instance_dir() is not None


def request(text: str, timeout: float = TIMEOUT_S) -> str:
    """Send one request, return the whole reply."""
    folder = instance_dir()
    if folder is None:
        raise HyprlandError("no running Hyprland session found (HYPRLAND_INSTANCE_SIGNATURE)")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(folder / ".socket.sock"))
            s.sendall(text.encode())
            reply = bytearray()
            while chunk := s.recv(65536):
                reply += chunk
    except OSError as exc:
        raise HyprlandError(f"Hyprland did not answer: {exc}") from None
    return reply.decode("utf-8", "replace")


def query(what: str) -> Any:
    """A JSON request, such as `monitors`, `clients` or `cursorpos`."""
    reply = request(f"j/{what}")
    try:
        return json.loads(reply)
    except ValueError:
        raise HyprlandError(f"Hyprland sent no JSON for {what!r}: {reply.strip()[:120]}") from None


def lua(code: str) -> None:
    """Run Lua in the compositor's config state, as `hyprctl eval` does. It
    lasts until the config is reloaded and never touches the user's file."""
    reply = request(f"eval {code}").strip()
    if reply != "ok":
        raise HyprlandError(f"Hyprland refused the command: {reply[:300]}")


def lua_string(text: str) -> str:
    """`text` as one Lua string literal, whatever it contains."""
    out = []
    for byte in text.encode():
        ch = chr(byte)
        out.append(ch if 0x20 <= byte < 0x7F and ch not in '"\\' else f"\\{byte:03d}")
    return '"' + "".join(out) + '"'


def monitors() -> list[dict]:
    """Monitors that are on, with their size as laid out on the desktop
    (`logical_width`, `logical_height`: after scale and rotation)."""
    out = []
    for m in query("monitors"):
        if m.get("disabled") or not m.get("width") or not m.get("height"):
            continue
        scale = float(m.get("scale") or 1.0)
        w, h = m["width"] / scale, m["height"] / scale
        if int(m.get("transform") or 0) % 2:  # turned by 90 or 270 degrees
            w, h = h, w
        out.append({**m, "scale": scale, "logical_width": round(w), "logical_height": round(h)})
    return out


def cursor() -> tuple[float, float]:
    p = query("cursorpos")
    return float(p["x"]), float(p["y"])


def windows() -> list[dict]:
    return [w for w in query("clients") if w.get("mapped", True) and not w.get("hidden")]


def layers() -> set[str]:
    """The desktop's own surfaces, by address: bar, launcher, popups. Not
    freefall's text and drawings."""
    levels = [level for monitor in query("layers").values() for level in monitor.get("levels", {}).values()]
    surfaces = [surface for level in levels for surface in level]
    return {s["address"] for s in surfaces if not str(s.get("namespace") or "").startswith("freefall")}


def visible_windows(all_monitors: list[dict] | None = None) -> list[dict]:
    """Windows on a workspace that a monitor shows right now, special
    workspaces (scratchpads) included, and pinned windows."""
    shown: set[int] = set()
    for m in monitors() if all_monitors is None else all_monitors:
        for key in ("activeWorkspace", "specialWorkspace"):
            ws = m.get(key) or {}
            if ws.get("name"):
                shown.add(int(ws["id"]))
    return [w for w in windows() if w.get("pinned") or int((w.get("workspace") or {}).get("id", 0)) in shown]


def active_window() -> dict | None:
    w = query("activewindow")
    return w if isinstance(w, dict) and w.get("address") else None


def focus_window(address: str) -> None:
    """Bring this window to the front, switching workspace when needed."""
    if not ADDRESS.match(address):
        raise HyprlandError(f"not a window address: {address!r}")
    lua(f"hl.dispatch(hl.dsp.focus({{ window = {lua_string('address:' + address)} }}))")


def locked() -> bool:
    """Whether the lock screen is up. Unreadable counts as locked."""
    try:
        return bool(query("locked").get("locked", True))
    except (HyprlandError, AttributeError):
        return True
