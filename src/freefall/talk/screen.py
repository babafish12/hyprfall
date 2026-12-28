"""What hyprfall itself puts on the screen: short notes, messages, questions.

Notes are drawn by the compositor over everything, take no clicks and no
focus. A message that should stay readable goes to the desktop's own
notifications.
"""

from __future__ import annotations

import asyncio
import html
import shutil

from .. import _hyprland as hypr

GREEN, BLUE, GREY, RED = "rgb(3fb950)", "rgb(58a6ff)", "rgb(8b949e)", "rgb(f85149)"
ASK_TIMEOUT_S = 60
DIALOG_CLASS = "zenity"
TOOLS = ("zenity", "notify-send")


def missing_tools() -> list[str]:
    return [t for t in TOOLS if shutil.which(t) is None]


class Screen:
    def note(self, text: str, color: str = GREY, seconds: float = 3.0) -> None:
        """Replace the note that is up. Never an error: a note is a nicety."""
        shown = text if len(text) <= 110 else text[:109] + "…"
        self._lua(
            "if hyprfall_note then pcall(function() hyprfall_note:dismiss() end) end "
            f"hyprfall_note = hl.notification.create({{ text = {hypr.lua_string(shown)}, "
            f"timeout = {round(seconds * 1000)}, color = {hypr.lua_string(color)}, font_size = 14 }})"
        )

    def clear(self) -> None:
        self._lua("if hyprfall_note then pcall(function() hyprfall_note:dismiss() end) hyprfall_note = nil end")

    @staticmethod
    def _lua(code: str) -> None:
        try:
            hypr.lua(code)
        except hypr.HyprlandError:
            pass

    async def message(self, text: str, *, urgent: bool = False) -> None:
        """It goes by itself. That is why an urgent one is not sent as critical:
        such messages may stay until they are clicked away, whatever time they
        are given."""
        try:
            process = await asyncio.create_subprocess_exec(
                "notify-send",
                "--app-name=hyprfall",
                "--icon=audio-input-microphone",
                "--hint=string:x-dunst-stack-tag:hyprfall",
                f"--expire-time={15000 if urgent else 8000}",
                "--",
                "hyprfall",
                html.escape(text),
                stderr=asyncio.subprocess.DEVNULL,
            )
            async with asyncio.timeout(3):
                await process.wait()
        except (OSError, TimeoutError):
            self.note(text, RED if urgent else GREEN, 8)

    async def ask(self, title: str, question: str, yes: str, no: str) -> bool:
        """A yes/no window. No is chosen beforehand, and closing it, no answer
        within a minute or any failure is a no."""
        try:
            process = await asyncio.create_subprocess_exec(
                "zenity",
                "--question",
                f"--title={title}",
                f"--text={question}",
                "--no-markup",
                f"--ok-label={yes}",
                f"--cancel-label={no}",
                "--default-cancel",
                f"--timeout={ASK_TIMEOUT_S}",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            return False
        try:
            async with asyncio.timeout(ASK_TIMEOUT_S + 5):
                return await process.wait() == 0
        except TimeoutError:
            return False
        finally:
            if process.returncode is None:  # stopped while the question was open
                process.kill()
                await process.wait()
