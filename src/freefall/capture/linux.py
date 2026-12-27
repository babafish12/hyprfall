"""Displays and screen capture on Linux (Hyprland, with `grim`).

`grim` reads a monitor through the compositor's screencopy protocol, in about
30 ms for a full HD screen. Windows of password managers and password prompts
are painted black before the picture goes anywhere: the compositor cannot
leave a window out, but it knows where each one is.
"""

from __future__ import annotations

import io
import shutil
import subprocess

from PIL import Image, ImageDraw

from .. import _hyprland as hypr
from ..types import DisplayGeometry
from .backends import CaptureError
from .gate import downscale

GRIM_TIMEOUT_S = 5.0
# Window classes, compared in lower case; a class that starts with one counts.
PRIVATE_CLASSES = (
    "1password",
    "bitwarden",
    "com.bitwarden",
    "dashlane",
    "enpass",
    "gcr-prompter",
    "hyprpolkitagent",
    "io.ente.auth",
    "keepass",
    "keeperpassword",
    "kwalletmanager",
    "lastpass",
    "lxqt-policykit",
    "me.proton.pass",
    "nordpass",
    "org.gnome.seahorse",
    "org.gnome.world.secrets",
    "org.keepass",
    "org.kde.ksecretd",
    "org.kde.kwalletd",
    "org.kde.kwalletmanager",
    "org.kde.polkit",
    "org.freedesktop.impl.portal.desktop.hyprpolkit",
    "pinentry",
    "polkit",
    "proton-pass",
    "proton pass",
    "seahorse",
)


def list_displays() -> list[DisplayGeometry]:
    screens = hypr.monitors()
    main = next((m["id"] for m in screens if m["x"] == 0 and m["y"] == 0), screens[0]["id"] if screens else None)
    out = [
        DisplayGeometry(
            display_id=int(m["id"]),
            x=float(m["x"]),
            y=float(m["y"]),
            width_pt=float(m["logical_width"]),
            height_pt=float(m["logical_height"]),
            scale=float(m["scale"]),
            is_main=m["id"] == main,
        )
        for m in screens
    ]
    out.sort(key=lambda d: (not d.is_main, d.x, d.y))
    return out


def cursor_position() -> tuple[float, float]:
    return hypr.cursor()


def is_private(window: dict, more: tuple[str, ...] = ()) -> bool:
    """A password manager or password prompt, by its class; `more`: classes
    the user left out with --exclude-app."""
    names = {str(window.get(k) or "").lower() for k in ("class", "initialClass")} - {""}
    return any(n.startswith(p) for n in names for p in (*PRIVATE_CLASSES, *more))


class GrimBackend:
    name = "grim"

    def __init__(self, exclude_classes: list[str] | None = None, shows_cursor: bool = True):
        self._grim = shutil.which("grim")
        if self._grim is None:
            raise CaptureError("grim is not installed (it takes the screenshots on Hyprland)")
        if not hypr.available():
            raise CaptureError("screen capture on Linux needs a running Hyprland session")
        self._exclude = tuple(c.lower() for c in exclude_classes or ())
        self._shows_cursor = shows_cursor

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        try:
            if hypr.locked():
                raise CaptureError("the screen is locked")
            screens = hypr.monitors()
            screen = next((m for m in screens if m["id"] == display.display_id), None)
            if screen is None:
                raise CaptureError(f"display {display.display_id} is not connected any more")
            before = self._private_boxes(screens)
            image = self._shot(screen["name"])
            # A window that moved or opened while grim ran is covered at both places.
            boxes = before | self._private_boxes(hypr.monitors())
        except hypr.HyprlandError as exc:
            raise CaptureError(str(exc)) from None
        return downscale(cover(image, boxes, display), max_edge)

    def _private_boxes(self, screens: list[dict]) -> set[tuple[int, int, int, int]]:
        return {
            (*w["at"], w["at"][0] + w["size"][0], w["at"][1] + w["size"][1])
            for w in hypr.visible_windows(screens)
            if is_private(w, self._exclude)
        }

    def _shot(self, output: str) -> Image.Image:
        argv = [self._grim, "-t", "ppm", *(["-c"] if self._shows_cursor else []), "-o", output, "-"]
        try:
            done = subprocess.run(argv, capture_output=True, timeout=GRIM_TIMEOUT_S, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CaptureError(f"grim failed: {exc}") from None
        if done.returncode != 0 or not done.stdout:
            why = done.stderr.decode("utf-8", "replace").strip()[:200]
            raise CaptureError(f"grim failed: {why or done.returncode}")
        with Image.open(io.BytesIO(done.stdout)) as image:
            return image.convert("RGB")


def cover(image: Image.Image, boxes: set[tuple[int, int, int, int]], display: DisplayGeometry) -> Image.Image:
    """`image` of `display` with these desktop areas painted black."""
    if boxes:
        sx, sy = image.width / display.width_pt, image.height / display.height_pt
        draw = ImageDraw.Draw(image)
        for x1, y1, x2, y2 in boxes:
            left, top = (x1 - display.x) * sx, (y1 - display.y) * sy
            right, bottom = (x2 - display.x) * sx, (y2 - display.y) * sy
            if right > 0 and bottom > 0 and left < image.width and top < image.height and right > left and bottom > top:
                draw.rectangle((left - 1, top - 1, right + 1, bottom + 1), fill="black")
    return image
