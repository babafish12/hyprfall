"""What Claude writes, line by line: `command | what it lands on`.

The commands are hyprfall's own (commands.py), and `desk ...` for the window
manager (desk.py). `show`, `circle`, `box`, `arrow` and `note` put something on
the screen for the person to read, `clear` takes all of it away. `heard` comes
first when words said without the name were for hyprfall, `heard 2` when only
the second of them were. Three words end an answer: `look` (or `look 20`, in so
many seconds), `done "..."` and `ignore`. Models do not always keep to the
letter, so bullets, code fences and a sentence in between are no error.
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
# One number, in seconds or minutes. Several would be a place on the screen.
_WAIT = re.compile(r"(?i)(?:(?:in|after|for|wait)\s+)?(\d+(?:\.\d+)?)\s*(m(?:in(?:ute)?s?)?\b)?(?![\s,]*\d)")
LONGEST_LOOK_S = 60.0
# "2", "1 3", "1, 3 and 4", with nothing after them that makes it a sentence.
_NUMBERS = re.compile(r"[\s#(]*\d+(?:(?:[\s,;&+#]|and\b)+\d+)*(?!\s*\w)")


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
    """Show me the screen, now or in so many seconds."""

    seconds: float = 0.0


@dataclass(frozen=True)
class Heard:
    """What somebody said without the name was meant for me, or only what has
    these numbers."""

    which: tuple[int, ...] = ()


@dataclass(frozen=True)
class Clear:
    """What I have shown and drawn is not right any more: take it away."""


@dataclass(frozen=True)
class Done:
    text: str = ""


@dataclass(frozen=True)
class Ignore:
    """That was not meant for me."""


@dataclass(frozen=True)
class Prose:
    text: str


Line = Step | Show | Mark | Clear | Look | Heard | Done | Ignore | Prose


def read(raw: str) -> Line | None:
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
    if word == "look" and (look := _look(rest)) is not None:
        return look
    if word == "clear" and not re.match(r"\w", rest):  # "Clear, I will do that" is a sentence
        return Clear()
    alone = not re.match(r"\s*\w", text[match.end(1) :])  # else it may be a sentence that begins like that
    if word == "ignore" and alone:
        return Ignore()
    if word == "heard" and ((which := _NUMBERS.match(rest)) or alone or match[1] == word):
        return Heard(tuple(int(n) for n in re.findall(r"\d+", which[0])) if which else ())
    if word in VERBS | _ALSO and (match[1] == word or re.match(r"[\d\"“']", rest)):
        return Step(*_parted(text))
    return Prose(text)


def _look(rest: str) -> Look | None:
    """`look 20`, also as "look in 20 seconds" or "look again in 1 minute". None
    for a sentence, such as "look at the page"."""
    when = re.sub(r"(?i)^(?:again|once more)\b,?", "", rest.partition("|")[0]).strip(' .!()"')
    if not when:
        return Look()
    wait = _WAIT.match(when)
    return Look(min(float(wait[1]) * (60 if wait[2] else 1), LONGEST_LOOK_S)) if wait else None


def _mark(kind: str, rest: str) -> Mark | None:
    where, text = _parted(rest)
    if not text and _QUOTED.search(where):  # note 40 60 "like this"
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
        rest = rest[1 : quoted.end() - 1]  # an escaped quote at the end of it belongs to it
    else:
        rest = rest.strip('"“”„ ')
    text = _ESCAPE.sub(lambda m: {"n": "\n", "t": " "}.get(m[1], m[1]), rest)
    return text.strip()
