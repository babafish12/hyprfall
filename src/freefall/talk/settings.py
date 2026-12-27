"""The settings of `freefall talk`: what there is, what is allowed, and
writing one into the user's config file.

The config file stays the one place for them. A change in the window replaces
that one line; comments, order and everything else stay as the user has them.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .. import config
from .consent import CHOICES, KINDS

MODELS = ("claude-sonnet-5-6", "claude-haiku-5-5", "claude-opus-5-6")
SPEECH = ("parakeet:v3", "canary:180m-flash", "whisper:turbo", "whisper:small")
LANGUAGES = ("", "de", "en", "fr", "it", "es")
MOUSE_SPEEDS = ("instant", "fast", "natural")
ANSWERS_STAY = ("reading", "longer", "until_closed")
COLOR = re.compile(r"#[0-9a-fA-F]{6}\Z")


@dataclass(frozen=True)
class Setting:
    key: str
    kind: str  # switch | choice | text | long_text | number | words | keys | color | microphone | monitor
    page: str  # voice | behaviour | claude | screen
    group: str
    options: tuple[str, ...] = ()
    low: float = 0
    high: float = 0
    step: float = 1


ALL = (
    Setting("talk_always_listen", "switch", "voice", "name"),
    Setting("talk_name", "text", "voice", "name"),
    Setting("talk_name_variants", "words", "voice", "name"),
    Setting("talk_followup_s", "number", "voice", "name", low=0, high=60),
    Setting("talk_interject", "switch", "voice", "name"),
    Setting("talk_pause_ms", "number", "voice", "name", low=300, high=2500, step=50),
    Setting("talk_in_calls", "switch", "voice", "name"),
    Setting("talk_hotkey", "keys", "voice", "key"),
    Setting("talk_microphone", "microphone", "voice", "microphone"),
    Setting("stt_language", "choice", "voice", "speech", LANGUAGES),
    Setting("stt", "choice", "voice", "speech", SPEECH),
    *(Setting(f"talk_ask_{kind}", "choice", "behaviour", "ask", CHOICES) for kind in KINDS),
    Setting("talk_review_s", "number", "behaviour", "ask", low=0, high=10),
    Setting("talk_takeover", "choice", "behaviour", "work", ("pause", "stop")),
    Setting("talk_quick", "switch", "behaviour", "work"),
    Setting("talk_early", "switch", "behaviour", "work"),
    Setting("talk_max_seconds", "number", "behaviour", "work", low=0, high=3600, step=30),
    Setting("talk_model", "choice", "claude", "model", MODELS),
    Setting("talk_effort", "choice", "claude", "model", ("low", "medium", "high")),
    Setting("talk_desk_knowledge", "switch", "claude", "knows"),
    Setting("talk_memory_minutes", "number", "claude", "knows", low=0, high=240, step=5),
    Setting("talk_instructions", "long_text", "claude", "about"),
    Setting("talk_overlay", "switch", "screen", "answers"),
    Setting("talk_answers_stay", "choice", "screen", "answers", ANSWERS_STAY),
    Setting("talk_text_color", "color", "screen", "answers"),
    Setting("talk_text_background", "color", "screen", "answers"),
    Setting("talk_mouse_speed", "choice", "screen", "mouse", MOUSE_SPEEDS),
    Setting("display", "monitor", "screen", "picture"),
    Setting("max_edge", "number", "screen", "picture", low=800, high=2576, step=32),
    Setting("exclude_bundle_ids", "words", "screen", "picture"),
    Setting("talk_notes", "switch", "screen", "notes"),
    Setting("talk_messages", "choice", "screen", "notes", ("all", "problems", "none")),
)
BY_KEY = {s.key: s for s in ALL}


def check(key: str, value):
    """`value` as this setting takes it. ValueError says what is wrong."""
    setting = BY_KEY.get(key)
    if setting is None:
        raise ValueError(f"there is no setting {key!r}")
    kind, default = setting.kind, getattr(config.Config(), key)
    if kind == "switch":
        if not isinstance(value, bool):
            raise ValueError("on or off")
        return value
    if kind in ("number", "monitor"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("a number")
        if kind == "number" and not setting.low <= value <= setting.high:
            raise ValueError(f"{setting.low:g} to {setting.high:g}")
        return type(default)(value)
    if kind == "words":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError("a list of words")
        return list(dict.fromkeys(" ".join(v.split())[:60] for v in value if v.strip()))[:30]
    if not isinstance(value, str) or len(value) > 4000:
        raise ValueError("text")
    value = value.strip()
    if kind == "color":
        if value and not COLOR.match(value):
            raise ValueError('a colour such as "#1e66f5", or nothing for the theme\'s')
        return value.lower()
    if key == "talk_name" and not 2 < len(re.sub(r"\W", "", value)) <= 30:
        raise ValueError("a name of 3 to 30 letters")
    # A model of their own is fine, a word that is no choice at all is not.
    if kind == "choice" and value not in setting.options and key not in ("talk_model", "stt", "stt_language"):
        raise ValueError(f"one of {', '.join(setting.options)}")
    return value


def style(cfg: config.Config) -> tuple[str, str]:
    """The colours of the text on the screen and of what is behind it; "" is
    the theme's. Something in the file that is no colour counts as that too."""
    text, background = (
        color.strip().lower() if COLOR.match(color.strip()) else ""
        for color in (cfg.talk_text_color, cfg.talk_text_background)
    )
    return text, background


def write(path: Path, key: str, value) -> None:
    """Set `key` in the TOML file at `path`, and nothing else in it."""
    try:
        old = path.read_text("utf-8")
    except FileNotFoundError:
        old = ""
    new = with_value(old, key, value)
    before, after = tomllib.loads(old), tomllib.loads(new)
    if {**before, key: value} != after:
        raise ValueError(f"{path} could not be changed safely; set {key} there by hand")
    path.parent.mkdir(parents=True, exist_ok=True)
    target = path.resolve()  # a dotfiles repo keeps its link
    fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=".freefall-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new)
        os.chmod(temporary, target.stat().st_mode & 0o777 if target.exists() else 0o600)
        os.replace(temporary, target)
    except BaseException:
        os.unlink(temporary)
        raise


def with_value(text: str, key: str, value) -> str:
    line = f"{key} = {toml(value)}"
    table = re.search(r"(?m)^\s*\[", text)
    top, rest = (text[: table.start()], text[table.start() :]) if table else (text, "")
    if (found := re.search(rf"(?m)^[ \t]*{re.escape(key)}[ \t]*=[ \t]*", top)) is not None:
        end = _value_end(top, found.end())
        return top[: found.start()] + line + top[end:] + rest
    if top and not top.endswith("\n"):
        top += "\n"
    return f"{top}{line}\n" + (f"\n{rest}" if rest else "")


def _value_end(text: str, start: int) -> int:
    """Where the value that begins at `start` ends: the shortest piece that
    is a whole TOML value. What comes after it, such as a comment, stays."""
    for end in range(start + 1, len(text) + 1):
        if end < len(text) and text[end] not in "\n \t#":
            continue
        try:
            tomllib.loads(f"x = {text[start:end]}")
        except tomllib.TOMLDecodeError:
            continue
        return end
    raise ValueError("the config file has a value that cannot be read")


def toml(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml(v) for v in value) + "]"
    # JSON strings are TOML strings, apart from DEL and the odd surrogate.
    return json.dumps(str(value).replace("\x7f", ""), ensure_ascii=False)
