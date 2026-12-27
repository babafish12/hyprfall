"""Hearing the microphone all the time, for the name.

Everything here happens on this computer and in memory. Nothing is stored, and
nothing but what follows the name (or comes within a few seconds after an
answer) leaves this module.

Speech (voice.py) is cut at its pauses. The beginning of every part is turned into text,
at most PROBE_S of it, and if it does not start with the name the rest of that
part is not even transcribed. That keeps a film in the background from costing
a processor core. After the name everything counts until they are silent for
`pause_ms`.
"""

from __future__ import annotations

import asyncio
import difflib
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Callable

from ..audio.utterance import clean_transcript, is_stop
from .voice import FRAME_MS, SOUNDS_DB, SPEAKS_DB, Voice, for_text

PROBE_S = 1.6
START_MS = 90  # that much speech, and somebody says something
BEFORE_MS = 300  # what came before that belongs to it: it began softly
PART_PAUSE_MS = 240  # people pause for a moment before they call a name
MIN_PART_MS = 180
SHORT_PAUSE_MS = 330  # enough when the words are a whole command, such as "stopp"
AFTER_NAME_S = 7.0  # "Freefall?" and then nothing: how long it stays all ears
ALIKE = 0.76  # how close to the name a word must sound
MAX_SPEECH_S = 60.0
# What Parakeet makes of a bang or of plain noise. It must not answer a question.
_NO_WORDS = re.compile(r"(?i)(?:\W*\b(?:yeah|uh|huh|um|h?m+|mhm|ähm?|eh)\b)+\W*\Z")


# --- the name


def _sound(text: str) -> str:
    """How it is spoken, roughly, across German and English spelling:
    "Free Fall", "Friefall" and "Freifall" come out nearly the same."""
    s = unicodedata.normalize("NFKD", text.lower().replace("ß", "ss"))
    s = re.sub(r"[^a-z0-9]", "", s)
    for old, new in (("ph", "f"), ("th", "t"), ("ck", "k"), ("dt", "t"), ("ee", "i"), ("ea", "i"), ("ie", "i")):
        s = s.replace(old, new)
    s = s.replace("ei", "i").replace("ai", "i").replace("y", "i").replace("v", "f").replace("w", "f").replace("c", "k")
    s = s.replace("z", "s").replace("aw", "a").replace("al", "ol").replace("d", "t").replace("b", "p").replace("g", "k")
    return re.sub(r"(.)\1+", r"\1", s)


def alike(said: str, name: str) -> float:
    a, b = _sound(said), _sound(name)
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


_CALLS = re.compile(r"(?i)^(?:(?:hey|hi|hallo|hello|ok|okay|he|ey|also|so|ja|du|äh|ähm|und|bitte)[\s,.!?]+)+")


def after_name(text: str, names: list[str]) -> str | None:
    """What follows the name at the beginning of `text`, "" if it is all they
    said. None if it does not begin with the name."""
    text = text.strip()
    for start in dict.fromkeys([text, _CALLS.sub("", text)]):
        words = list(re.finditer(r"\S+", start))
        best, end = 0.0, 0
        for name in names:
            most = len(name.split()) + 1  # "Freefall" may be written "free fall"
            for n in range(1, min(most, len(words)) + 1):
                score = alike(start[: words[n - 1].end()], name)
                if score > best:
                    best, end = score, words[n - 1].end()
        if best >= ALIKE:
            return start[end:].lstrip(" ,.!?;:-–…").strip()
    return None


# --- the ear


@dataclass
class _Speech:
    """One stretch of talk, from the first sound until they are silent."""

    sound: bytearray  # all of it
    part: int = 0  # the byte where the part begins that may start with the name
    quiet: int = 0  # ms without a sound at the end of it
    mute: int = 0  # ms without speech at the end of it; the last word may still fade away
    loud: int = 0  # ms of speech in this part
    enough_ms: int = 0  # so long a silence ends it, if not the usual one
    state: str = "open"  # open | called | passed (not for us, until the next pause)
    named: bool = False
    text: str | None = None  # what was said in this part, as long as nothing was added
    writing: asyncio.Task | None = None  # turns it into text
    stale: bool = False  # they went on while that ran


class Ear:
    """`feed()` it the microphone; it calls back with what was said to us.

    on_called()             the name was said, or something in the time after an answer
    on_pause()              they pause; what they said so far comes in a moment, if it is for us
    on_early(words, named)  so far, in a pause: they may go on
    on_said(words, named)   all of it. "" for the name alone
    on_nothing()            called, but nothing came

    While the key is held (`record()`) all of it is for us, name or not, and
    `recorded()` has the words.
    """

    def __init__(
        self,
        speech,  # .transcribe(pcm, rate)
        *,
        names: list[str],
        rate: int,
        pause_ms: int = 700,
        on_called: Callable[[], None],
        on_early: Callable[[str, bool], None],
        on_said: Callable[[str, bool], None],
        on_nothing: Callable[[], None],
        quick: Callable[[str], bool] = lambda words: False,  # complete as it is, no need to wait for more
        bare: Callable[[str], bool] = lambda words: False,  # counts without the name, such as "stopp"
        on_pause: Callable[[], None] = lambda: None,
    ):
        self.names, self.pause_ms = names, pause_ms
        self._speech, self._rate = speech, rate
        self._on_called, self._on_early, self._on_said, self._on_nothing = on_called, on_early, on_said, on_nothing
        self._quick, self._bare, self._on_pause = quick, bare, on_pause
        self.fed_at = time.monotonic()
        self.level = 0.0  # how well a voice stands out, up to 1
        self.last_text = ""  # the last thing that was for us, as it was understood
        self._voice: Voice | None = None
        self._speaking = 0  # ms of speech in a row
        self._rest = b""  # less than a frame
        self._before = b""  # the last moment, for a soft beginning and a key pressed a little late
        self._now: _Speech | None = None
        self._recording = False
        self._open_until = float("-inf")
        self._tasks: set[asyncio.Task] = set()

    def _bytes(self, ms: float) -> int:
        return int(self._rate * ms / 1000) * 2

    # --- from outside

    def open_for(self, seconds: float) -> None:
        """What comes next counts without the name."""
        self._open_until = time.monotonic() + seconds

    def close(self) -> None:
        self._open_until = float("-inf")

    @property
    def is_open(self) -> bool:
        return time.monotonic() < self._open_until

    def record(self) -> None:
        """The key is down: everything from now on belongs to that recording."""
        self.forget()
        self._now = _Speech(bytearray(self._before), state="called", named=True)
        self._recording = True

    @property
    def quiet_ms(self) -> int:
        """How long they have been silent at the end of this recording."""
        return self._now.quiet if self._now else 0

    async def recorded(self) -> str:
        """The key is up. The words, "" for none."""
        now, self._now, self._recording = self._now, None, False
        self._before = b""  # the next recording does not begin with the end of this one
        if now is None:
            return ""
        if now.writing is not None:
            await asyncio.wait([now.writing])
        self.last_text = now.text if now.text is not None else await self._text(bytes(now.sound))
        return self._words(self.last_text, now)

    def forget(self) -> None:
        """Drop what is being said right now."""
        self._now, self._recording, self._speaking = None, False, 0
        for task in self._tasks:
            task.cancel()

    # --- the microphone

    def feed(self, chunk: bytes) -> None:
        """The next piece of sound, of any length."""
        self.fed_at = time.monotonic()
        self._rest += chunk
        size = self._bytes(FRAME_MS)
        while len(self._rest) >= size:
            frame, self._rest = self._rest[:size], self._rest[size:]
            self._hear(frame)

    def _hear(self, frame: bytes) -> None:
        if self._voice is None:
            self._voice = Voice(self._rate)
        above = self._voice(frame)
        speaks, sounds = above > SPEAKS_DB, above > SOUNDS_DB
        self.level = min(1.0, max(0.0, above - SOUNDS_DB) / 14)
        self._speaking = self._speaking + FRAME_MS if speaks else 0
        self._before = (self._before + frame)[-self._bytes(BEFORE_MS) :]
        now = self._now
        if now is None:
            if self._speaking >= START_MS:
                self._now = _Speech(bytearray(self._before), loud=self._speaking)
                if self.is_open:
                    self._now.state = "called"
                    self._on_called()
            return
        now.sound += frame
        now.loud += FRAME_MS if speaks else 0
        now.mute = 0 if speaks else now.mute + FRAME_MS
        now.quiet = 0 if sounds else now.quiet + FRAME_MS
        if sounds:
            now.text, now.stale = None, True
        enough = now.enough_ms or max(self.pause_ms, SHORT_PAUSE_MS)
        over = now.quiet >= enough or now.mute >= enough + 300
        if not self._recording and (over or len(now.sound) >= self._bytes(MAX_SPEECH_S * 1000)):
            self._now, self._speaking = None, 0
            self._run(self._finish(now, bytes(now.sound[now.part :])))
        else:
            self._more(now)

    def _more(self, now: _Speech) -> None:
        pause = now.quiet >= PART_PAUSE_MS
        if now.state == "passed":
            if pause:
                self._next_part(now)
        elif now.writing is None and now.text is None and now.loud >= MIN_PART_MS:
            if pause or now.state == "open" and len(now.sound) - now.part >= self._bytes(PROBE_S * 1000):
                now.stale = False
                if now.state == "called" or pause and not now.part:
                    self._on_pause()
                now.writing = self._run(self._write(now, bytes(now.sound[now.part :])))

    def _next_part(self, now: _Speech) -> None:
        now.state, now.loud, now.text = "open", 0, None
        now.part = max(0, len(now.sound) - self._bytes(150))

    def _run(self, coro) -> asyncio.Task:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _text(self, pcm: bytes) -> str:
        text = clean_transcript(await self._speech.transcribe(for_text(pcm, self._rate), self._rate))
        return "" if _NO_WORDS.match(text) else text

    async def _write(self, now: _Speech, pcm: bytes) -> None:
        """What was said so far in this part. The first time that also decides
        whether it is for us."""
        try:
            text = await self._text(pcm)
        finally:
            now.writing = None
        if now.state == "open":
            if (named := after_name(text, self.names) is not None) or self._bare(text):
                now.state, now.named = "called", named
                if self._now is now:
                    self._on_called()
            elif self._now is now and now.quiet >= PART_PAUSE_MS:
                self._next_part(now)
            else:
                now.state = "passed"
        if now.state != "called" or now.stale:
            return
        now.text = text
        words = self._words(text, now)
        if words and self._now is now:
            self._on_early(words, now.named)
            now.enough_ms = SHORT_PAUSE_MS if self._quick(words) or is_stop(words) else 0

    def _words(self, text: str, now: _Speech) -> str:
        """`text` without the name, should it begin with that."""
        if (rest := after_name(text, self.names)) is None:
            return text
        now.named = True
        return rest

    async def _finish(self, now: _Speech, pcm: bytes) -> None:
        """They are silent."""
        if now.writing is not None:
            await asyncio.wait([now.writing])
        if now.state == "open" and now.loud >= MIN_PART_MS:
            await self._write(now, pcm[: self._bytes(PROBE_S * 1000)])
        if now.state != "called":
            return
        self.last_text = now.text if now.text is not None else await self._text(pcm)
        words = self._words(self.last_text, now)
        if words:
            self.close()
            self._on_said(words, now.named)
        elif now.named:
            self.open_for(AFTER_NAME_S)
            self._on_said("", True)
        else:
            self._on_nothing()
