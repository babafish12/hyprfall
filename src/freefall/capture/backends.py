"""Screen grab backends. Each returns a PIL image already at the target size.

- grim (Hyprland, linux.py): paints password managers black.
- mss: fallback for X11. It cannot leave a window out.
"""

from __future__ import annotations

from PIL import Image

from ..types import DisplayGeometry
from .gate import downscale


class CaptureError(RuntimeError):
    pass


class MSSBackend:
    name = "mss"

    def __init__(self) -> None:
        import mss

        # One per grab instead of a shared one: capture runs on the Capturer thread.
        self._mss = mss.MSS

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        region = {
            "left": int(display.x),
            "top": int(display.y),
            "width": int(display.width_pt),
            "height": int(display.height_pt),
        }
        with self._mss() as sct:
            shot = sct.grab(region)
        # ScreenShot.bgra copies the whole buffer. Pillow can read raw directly
        # and still give us an independent RGB image.
        pixels = getattr(shot, "raw", None)
        if pixels is None:
            pixels = shot.bgra
        img = Image.frombytes("RGB", shot.size, pixels, "raw", "BGRX")
        return downscale(img, max_edge)


def make_backend(prefer: str = "auto", exclude_bundle_ids: list[str] | None = None):
    if prefer in ("auto", "grim"):
        from .. import _hyprland
        from .linux import GrimBackend

        if prefer == "grim" or _hyprland.available():
            return GrimBackend(exclude_bundle_ids)
    if prefer in ("auto", "mss"):
        try:
            return MSSBackend()
        except Exception as exc:
            raise CaptureError(f"mss: {exc}") from exc
    raise CaptureError(f"unknown capture backend {prefer}")
