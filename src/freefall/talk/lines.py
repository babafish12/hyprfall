"""What Claude writes, line by line: `command | what it lands on`.

The commands are freefall's own (commands.py), and `desk ...` for the window
manager (desk.py). `show`, `circle`, `box`, `arrow` and `note` put something on
the screen for the person to read. Three words end an answer: `look`,
`done "..."` and `ignore`. Models do not always keep to the letter, so
bullets, code fences and a sentence in between are no error.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

VERBS = {"move", "click", "double", "drag", "scroll", "type", "press", "hold", "release", "wait", "open", "inspect"}
# Other words for them that commands.py takes too.
_ALSO = {"doubleclick", "double_click", "dblclick", "rightclick", "right_click", "mouse_move", "hover", "key"}
_ALSO |= {"hotkey", "keypress", "sleep", "write"}
# What is drawn, and how many numbers say where.
MARKS = {"circle": 4, "box": 4, "arrow": 4, "note": 2}
_TRIM = re.compile(r"^(?:[-*•]\s+|\d+[.)]\s+)+")
_WORD = re.compile(r"([A-Za-z_]+)\b[\s:.]*(.*)$", re.S)
_QUOTED = re.compile(r'[^"]*"(?:\\.|[^"\\])*"')
_ESCAPE = re.compile(r"\\(.)")


@dataclass(frozen=True)
class Step:
    line: str
    on: str = ""


@dataclass(frozen=True)
class Show:
    """A paragraph of an answer, for them to read."""

    text: str


@dataclass(frozen=True)
class Mark:
    """Something drawn over the screen, in pixels of the screenshot."""

    kind: str
    at: tuple[float, ...]
    text: str = ""


@dataclass(frozen=True)
class Look:
    """Show me the screen now."""


@dataclass(frozen=True)
class Done:
    text: str = ""


@dataclass(frozen=True)
class Ignore:
    """That was not meant for me."""


@dataclass(frozen=True)
class Prose:
    text: str


def read(raw: str) -> Step | Show | Mark | Look | Done | Ignore | Prose | None:
    """One line of an answer. None for one that says nothing."""
    text = _TRIM.sub("", raw.strip()).strip("`").strip()
    if not text or not (match := _WORD.match(text)):
        return Prose(text) if re.search(r"\w", text) else None
    word, rest = match[1].lower(), match[2].strip()
    if word == "done":
        return Done(_said(rest))
    if word == "show" and rest:
        return Show(_said(rest)) if _said(rest) else None
    if word in MARKS and (mark := _mark(word, rest)) is not None:
        return mark
    if word == "desk" and rest:
        return Step(*_parted(text))
    if word in ("look", "ignore") and (not rest or rest.startswith("|")):
        return Look() if word == "look" else Ignore()
    if word in VERBS | _ALSO and (match[1] == word or re.match(r"[\d\"“']", rest)):
        return Step(*_parted(text))
    return Prose(text)


def _mark(kind: str, rest: str) -> Mark | None:
    where, text = _parted(rest)
    if (quoted := _QUOTED.search(where)) and not text:  # note 40 60 "like this"
        where, text = where[: where.index('"')], _said(where[where.index('"') :])
    numbers = re.findall(r"-?\d+(?:\.\d+)?", where)
    if len(numbers) != MARKS[kind] or re.search(r"[A-Za-z]", where):
        return None
    return Mark(kind, tuple(float(n) for n in numbers), text)


def _parted(text: str) -> tuple[str, str]:
    """("click 4 5 | Send") -> ("click 4 5", "Send"). A bar inside quotes is text."""
    quoted = _QUOTED.match(text)
    start = quoted.end() if quoted else 0
    before, bar, after = text[start:].partition("|")
    return text[:start] + before.rstrip(), " ".join(after.split()).strip("\"'“”") if bar else ""


def _said(rest: str) -> str:
    """The sentence after `done`, with or without its quotes."""
    if (quoted := _QUOTED.match(rest)) and rest.startswith('"'):
        rest = rest[1 : quoted.end() - 1]
    text = _ESCAPE.sub(lambda m: {"n": "\n", "t": " "}.get(m[1], m[1]), rest.strip('"“”„ '))
    return text.strip()
