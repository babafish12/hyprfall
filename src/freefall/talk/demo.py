"""What it looks like, for somebody who has not used it yet: the states of the
symbol in the bar, an answer that is being written, a circle and an arrow.

All of it is made up. Nothing is looked at, listened to, clicked or sent.
"""

from __future__ import annotations

import asyncio
from typing import Callable

from .. import _hyprland as hypr

CIRCLE = (140, 54)  # around a button: their mouse is still on the one that started this
UNKNOWN = {"name": "", "x": 0, "y": 0, "logical_width": 1920, "logical_height": 1080}


async def demo(overlay, shows: Callable[[str], None], words: Callable[[str], str]) -> None:
    """About 25 seconds. `shows(indicator)` sets what the bar shows, "" gives
    it back. It ends early when they close the card, and leaves nothing behind,
    also when it is cancelled."""
    monitor = _monitor()
    try:
        shows("listening")
        overlay.toast(words("demo_hears"), "plain", 3.5)
        await asyncio.sleep(3.5)
        shows("thinking")
        await asyncio.sleep(1)
        overlay.begin(words("demo_asked"), monitor["name"])
        for indicator, text, seconds in (
            ("working", "demo_answer", 5),
            ("working", "demo_circle", 4.5),
            ("working", "demo_arrow", 4.5),
            ("asking", "demo_asks", 4),
        ):
            shows(indicator)
            if text == "demo_circle":
                circle, arrow = _marks(monitor)
                overlay.mark("circle", *circle, text=words("demo_circle_note"))
            elif text == "demo_arrow":
                overlay.mark("arrow", *arrow, text=words("demo_arrow_note"))
            overlay.say(words(text))
            if await _closed_within(overlay, seconds):
                return
        overlay.finish()
        overlay.clear()
        shows("ready")
        overlay.toast(words("demo_over"), "ok", 2.5)
        await asyncio.sleep(2.5)
    finally:
        overlay.finish()
        overlay.clear()
        shows("")


async def _closed_within(overlay, seconds: float) -> bool:
    """Leave it up that long. Whether they have closed it before."""
    try:
        async with asyncio.timeout(seconds):
            await overlay.until(False)
    except TimeoutError:
        return False
    return True


def _monitor() -> dict:
    """The one they are at."""
    try:
        monitors = hypr.monitors()
    except hypr.HyprlandError:
        return UNKNOWN
    return next((m for m in monitors if m.get("focused")), monitors[0] if monitors else UNKNOWN)


def _marks(monitor: dict) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """A circle around their mouse and an arrow to it, which comes from where
    there is more room. In the lower half if the mouse is on another monitor."""
    width, height = monitor["logical_width"], monitor["logical_height"]
    try:
        x, y = hypr.cursor()
    except hypr.HyprlandError:
        x, y = -1.0, -1.0
    x, y = x - monitor["x"], y - monitor["y"]
    if not (0 <= x < width and 0 <= y < height):
        x, y = width / 2, height * 0.62
    w, h = CIRCLE
    x, y = min(max(x, w / 2), width - w / 2), min(max(y, h / 2), height - h / 2)
    across, down = (1 if x < width / 2 else -1), (1 if y < height / 2 else -1)
    return (x - w / 2, y - h / 2, w, h), (x + 290 * across, y + 190 * down, x + 72 * across, y + 50 * down)
