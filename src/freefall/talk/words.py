"""The words for what freefall shows the user, in their language (texts.py)."""

from __future__ import annotations

import locale
import os

from ..commands import Command
from .texts import TEXTS

_KEY_NAMES = {
    "control": "Ctrl",
    "option": "Alt",
    "cmd": "Super",
    "shift": "Shift",
    "return": "Return",
    "delete": "Backspace",
    "forwarddelete": "Delete",
}
# The hotkey as it is written on the keyboard, not as Hyprland spells it.
_COMBO_NAMES = {"SUPER": "Super", "CTRL": "Ctrl", "ALT": "Alt", "SHIFT": "Shift"}
_SPACE = {"en": "Space", "de": "Leertaste"}


def pick_language(code: str = "") -> str:
    """`code` (the config's stt_language), else the desktop's language."""
    for c in (code, os.environ.get("LANGUAGE", ""), locale.getlocale()[0] or "", os.environ.get("LANG", "")):
        if c[:2].lower() in TEXTS:
            return c[:2].lower()
    return "en"


class Words:
    def __init__(self, language: str = "en"):
        self.language = language if language in TEXTS else "en"

    def __call__(self, name: str, /, **values) -> str:
        return TEXTS[self.language][name].format(**values)

    def combo(self, keys: str) -> str:
        names = {**_COMBO_NAMES, "SPACE": _SPACE[self.language]}
        return " + ".join(names.get(k, k) for k in keys.split(" + "))

    def question(self, cmd: Command, on: str, secret: bool = False) -> str:
        """What the yes/no window asks before `cmd`. `secret`: the text goes
        into a password or card field, so it is not shown."""
        on = on or self("here")
        if cmd.verb in ("click", "double"):
            return self("ask_click", on=on)
        if cmd.verb == "type":
            text = str(cmd.args.get("text", ""))
            shown = self("hidden") if secret else text[:300] + (" …" if len(text) > 300 else "")
            return self("ask_type", on=on, text=shown)
        if cmd.verb == "press":
            keys = cmd.args["keys"]
            if keys[-1] == "return":
                return self("ask_return", on=on)
            if keys[-1] == "forwarddelete":
                return self("ask_delete", on=on)
            named = "+".join(_KEY_NAMES.get(k, k.upper() if len(k) == 1 else k.capitalize()) for k in keys)
            return self("ask_press", keys=named) if on == self("here") else self("ask_press_on", keys=named, on=on)
        return self("ask_other", line=cmd.raw[:200])
