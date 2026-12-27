"""What it looks like, for somebody who has not used it yet: the states of the
symbol in the bar, an answer that is being written, a circle and an arrow.

All of it is made up. Nothing is looked at, listened to, clicked or sent.
"""

from __future__ import annotations

import asyncio
from typing import Callable

from .. import _hyprland as hypr

CIRCLE = (260, 150)
UNKNOWN = ("", 1920, 1080)  # Hyprland does not say what monitor this is


async def demo(overlay, shows: Callable[[str], None], words: Callable[[str], str]) -> None:
    """About 25 seconds. `shows(indicator)` sets what the bar shows, "" gives
    it back. It ends early when they close the card, and leaves nothing behind,
    also when it is cancelled."""
    screen, width, height = _monitor()
    x, y = round(0.3 * width), round(0.62 * height)
    w, h = CIRCLE
    try:
        shows("listening")
        overlay.toast(words("demo_hears"), "plain", 3.5)
        await asyncio.sleep(3.5)
        shows("thinking")
        await asyncio.sleep(1)
        overlay.begin(words("demo_asked"), screen)
        for indicator, text, seconds, mark in (
            ("working", "demo_answer", 5, None),
            ("working", "demo_circle", 4.5, ("circle", x - w / 2, y - h / 2, w, h)),
            ("working", "demo_arrow", 4.5, ("arrow", x + 330, y + 170, x + 118, y + 52)),  # at its lower right
            ("asking", "demo_asks", 4, None),
        ):
            shows(indicator)
            if mark is not None:
                overlay.mark(*mark, text=words(f"{text}_note"))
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
        await asyncio.wait_for(overlay.until(False), seconds)
    except TimeoutError:
        return False
    return True


def _monitor() -> tuple[str, int, int]:
    """The one they are at: its name and its size as laid out on the desktop."""
    try:
        monitors = hypr.monitors()
    except hypr.HyprlandError:
        return UNKNOWN
    here = next((m for m in monitors if m.get("focused")), monitors[0] if monitors else None)
    return (here["name"], here["logical_width"], here["logical_height"]) if here else UNKNOWN
