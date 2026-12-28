"""Hearing the microphone all the time, for the name.

Everything here happens on this computer and in memory. Nothing is stored, and
nothing leaves this module but what follows the name, what comes within a few
seconds after an answer, and what is said while a request runs (`aside`).

Speech (voice.py) is cut at its pauses. The beginning of every part is turned into text,
at most PROBE_S of it, and if it does not start with the name the rest of that
part is not even transcribed. That keeps a film in the background from costing
a processor core. After the name everything counts until they are silent for
`pause_ms`.

While a request runs the rest is turned into text as well, all of it at once
when they are silent. Only a long talk among people who talk all the time is
not: that is the film again, or a phone call. And there is a first look at every
part when it has hardly begun, because "nein" must hold the request at once,
however long they go on after it.

Turning words into text takes a tenth of a second and more. So it begins with
the first moment of silence, and the text is there when that has become a
pause. If they go on instead, it was for nothing; next to people who talk all
the time it is therefore left out.
"""

from __future__ import annotations

import asyncio
import difflib
import re
import time
import unicodedata
from collections import deque
from dataclasses import dataclass
from typing import Callable

from ..audio.utterance import clean_transcript, is_stop
from ..names import ordinary, wake_words
from .interject import idle, stops
from .voice import FRAME_MS, SOUNDS_DB, SPEAKS_DB, Voice, for_text

PROBE_S = 1.6
GLANCE_S = 0.6  # beside a request a first look comes that early: time for one word, or for half of another
START_MS = 90  # that much speech, and somebody says something
BEFORE_MS = 300  # what came before that belongs to it: it began softly
PART_PAUSE_MS = 240  # people pause for a moment before they call a name
AHEAD_MS = 120  # so much silence, and their words begin to become text
MIN_PART_MS = 180
SHORT_PAUSE_MS = 330  # enough when the words are a whole command, such as "stopp"
AFTER_NAME_S = 7.0  # "Hyprfall?" and then nothing: how long it stays all ears
ALIKE = 0.76  # how close to the name a word must sound
MAYBE = 0.5  # only that close, and a longer look decides
MAX_SPEECH_S = 60.0
OTHERS, OTHERS_S = 6, 45.0  # so much that was not for us in so short a time: people talk, or a film
VOICE_MS = 300  # so much speech is a voice, and not something that fell down
TALK_S = 15.0  # among people who talk all the time, longer than that is not for us
DEAF_S = 2.0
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


def after_name(text: str, names: list[str], enough: float = ALIKE) -> str | None:
    """What follows the name at the beginning of `text`, "" if it is all they
    said. None if it does not begin with the name."""
    text = text.strip()
    for start in dict.fromkeys([text, _CALLS.sub("", text)]):
        words = list(re.finditer(r"\S+", start))
        best, end = 0.0, 0
        for name in names:
            ours = enough >= ALIKE and len(wake_words(name)) > 1  # not one they have chosen or practised
            most = len(name.split()) + 1  # "Hyprfall" may be written "free fall"
            for n in range(1, min(most, len(words)) + 1):
                said = start[: words[n - 1].end()]
                score = alike(said, name)
                if score > best and not (ours and ordinary(said)):
                    best, end = score, words[n - 1].end()
        if best >= enough:
            return start[end:].lstrip(" ,.!?;:-–…").strip()
    return None


def has_name(text: str, names: list[str]) -> bool:
    """Whether the name is somewhere in it, not only at the beginning."""
    return any(after_name(text[word.start() :], names) is not None for word in re.finditer(r"\S+", text))


def last_stop(text: str, then: str = "", named: bool = False) -> str:
    """The stop at the end of "nein, nicht das, stopp", "" if there is none."""
    clauses = re.split(r"[.,;:!?]", text)
    for n in range(len(clauses) + 1):
        if stops(said := " ".join([*clauses[len(clauses) - n :], then]), named):
            return " ".join(said.split())
    return ""


def stop_by_name(text: str, names: list[str]) -> str:
    """The stop in "das ist falsch, Hyprfall, stopp" and in "stopp, Hyprfall",
    "" if there is none."""
    for word in list(re.finditer(r"\S+", text))[-10:]:  # it is short, and comes last
        if (then := after_name(text[word.start() :], names)) is not None:
            if said := last_stop(text[: word.start()], then, named=True):
                return said
    return ""


# --- the ear


@dataclass(eq=False)  # each is one of its kind, whatever is in it
class _Speech:
    """One stretch of talk, from the first sound until they are silent."""

    sound: bytearray  # all of it
    part: int = 0  # the byte where the part begins that may start with the name
    quiet: int = 0  # ms without a sound at the end of it
    mute: int = 0  # ms without speech at the end of it; the last word may still fade away
    loud: int = 0  # ms of speech in this part
    enough_ms: int = 0  # so long a silence ends it, if not the usual one
    state: str = "open"  # open | called | passed (not for us, until the next pause)
    look_s: float = PROBE_S  # how much of this part shows whether it is for us
    named: bool = False  # they called by name, and only what follows that is for us
    mentions: bool = False  # the name is in it, wherever that is
    glanced: bool = False  # this part has had its first look
    held: bool = False  # they seem to have called, going by that first look alone
    text: str | None = None  # what was said in this part, as long as nothing was added
    writing: asyncio.Task | None = None  # turns it into text
    stale: bool = False  # they went on while that ran
    aside: bool = False  # a request runs, so all of it is wanted, with the name or without
    spoken: int = 0  # ms of speech in all of it
    before: int = 0  # and in the parts before this one, as far as it can have been words
    whole: str | None = None  # all of it as text, up to that many ms of speech
    whole_ms: int = 0
    earlier: asyncio.Task | None = None  # turns into text what they said before they called
    crowded: bool = False  # and people were talking to each other then

    @property
    def first(self) -> bool:
        """Nothing was said before this part."""
        return self.before < MIN_PART_MS


class Ear:
    """`feed()` it the microphone; it calls back with what was said to us.

    on_called()             the name was said, or something in the time after an answer
    on_pause()              they pause; what they said so far comes in a moment, if it is for us
    on_early(words, named)  so far, in a pause: they may go on
    on_said(words, named)   all of it. "" for the name alone
    on_nothing()            called, but nothing came, or it only sounded like that. They may still be speaking

    Every on_called() is followed by one of the last two, unless `forget()`
    comes first. While `aside()` says so, the rest is wanted too:

    on_voice(on)              somebody speaks and has not called; off when that is over, or they have
    on_aside(words, crowded)  all of what they said. `crowded`: among people who talk to each other

    What came before the name in the same breath ("das linke, Hyprfall, und dann
    …") is an aside too, right before the on_said() with the rest. Is there no
    rest ("das linke, Hyprfall, bitte"), all of it is one, after on_nothing().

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
        turns: Callable[[str], bool] = lambda words: False,  # the same, unless people talk to each other: "nein, …"
        aside: Callable[[], bool] = lambda: False,  # somebody begins to speak: is it wanted without the name too?
        idle: Callable[[str], bool] = idle,  # but not these: "okay" and the like
        on_aside: Callable[[str, bool], None] = lambda words, crowded: None,
        on_voice: Callable[[bool], None] = lambda on: None,
    ):
        self.names, self.pause_ms = names, pause_ms
        self._turns, self._aside, self._idle = turns, aside, idle
        self._on_aside, self._on_voice = on_aside, on_voice
        self._speech, self._rate = speech, rate
        self._on_called, self._on_early, self._on_said, self._on_nothing = on_called, on_early, on_said, on_nothing
        self._quick, self._bare, self._on_pause = quick, bare, on_pause
        self.fed_at = self._sound_at = time.monotonic()
        self.level = 0.0  # how well a voice stands out, up to 1
        self.last_text = ""  # the last thing that was for us, as it was understood
        self._voice: Voice | None = None
        self._speaking = 0  # ms of speech in a row
        self._rest = b""  # less than a frame
        self._before = b""  # the last moment, for a soft beginning and a key pressed a little late
        self._now: _Speech | None = None
        self._recording = False
        self._open_until = float("-inf")
        self._others: deque[float] = deque(maxlen=OTHERS)  # when there were words that were not for us
        self._voices: set[_Speech] = set()  # who on_voice() is on for: the next one may begin while one becomes text
        self._tasks: set[asyncio.Task] = set()

    def _bytes(self, ms: float) -> int:
        return int(self._rate * ms / 1000) * 2

    # --- from outside

    def open_for(self, seconds: float) -> None:
        """What comes next counts without the name."""
        self._open_until = time.monotonic() + seconds

    def close(self) -> None:
        self._open_until = float("-inf")

    def for_us(self) -> None:
        """What was passed on without the name was meant for us after all."""
        self._others.clear()

    def for_others(self) -> None:
        """It was not: people talk to each other here."""
        self._others.extend([time.monotonic()] * OTHERS)

    @property
    def named(self) -> bool:
        """The sentence that is being spoken right now has the name in it, as
        far as it has become text."""
        return self._now is not None and (self._now.named or self._now.mentions)

    @property
    def is_open(self) -> bool:
        return time.monotonic() < self._open_until

    @property
    def deaf(self) -> str:
        """Why nobody can be heard: "no sound" (nothing comes from the
        microphone), "silent" (nothing but zeros: it is muted or unplugged, a
        room is never that quiet), else ""."""
        now = time.monotonic()
        if now - self.fed_at > DEAF_S:
            return "no sound"
        return "silent" if now - self._sound_at > DEAF_S else ""

    def expect(self) -> None:
        """The microphone has just been switched on: give it a moment."""
        self.fed_at = self._sound_at = time.monotonic()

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
        for speech in list(self._voices):
            self._speaks(speech, False)

    # --- the microphone

    def feed(self, chunk: bytes) -> None:
        """The next piece of sound, of any length."""
        self.fed_at = time.monotonic()
        if any(chunk):
            self._sound_at = self.fed_at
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
                ms = self._speaking
                self._now = _Speech(bytearray(self._before), loud=ms, spoken=ms, aside=self._aside())
                if self.is_open:
                    self._now.state = "called"
                    self._on_called()
            return
        now.sound += frame
        now.loud += FRAME_MS if speaks else 0
        now.spoken += FRAME_MS if speaks else 0
        now.mute = 0 if speaks else now.mute + FRAME_MS
        now.quiet = 0 if sounds else now.quiet + FRAME_MS
        if sounds:
            now.text, now.stale, now.enough_ms = None, True, 0
        if now.state == "open" and not now.loud:  # this part has not begun yet
            now.part = max(now.part, len(now.sound) - self._bytes(BEFORE_MS))
        called = now.state == "called" or now.held
        if now.aside and not called and now.spoken >= VOICE_MS and not self._others_talk():
            self._speaks(now, True)
        enough = now.enough_ms or max(self.pause_ms, SHORT_PAUSE_MS)
        over = now.quiet >= enough or now.mute >= enough + 300
        if not self._recording and (over or len(now.sound) >= self._bytes(MAX_SPEECH_S * 1000)):
            self._now, self._speaking = None, 0
            self._run(self._finish(now))
        else:
            self._more(now)

    def _more(self, now: _Speech) -> None:
        """They speak, or have just stopped: is it time to write down what they
        said so far, or to tell about a pause?"""
        ahead = now.state == "called" or not self._others_talk()
        if now.writing is None and now.text is None and now.state != "passed" and now.loud >= MIN_PART_MS:
            length = len(now.sound) - now.part
            seen = now.state == "open" and length >= self._bytes(now.look_s * 1000)
            early = now.state == "open" and length >= self._bytes(GLANCE_S * 1000)
            if seen or now.quiet >= (AHEAD_MS if ahead else PART_PAUSE_MS):
                now.stale = False
                now.writing = self._run(self._write(now, bytes(now.sound[now.part :])))
            elif early and now.aside and ahead and not now.glanced and not now.quiet:
                now.glanced = True
                now.writing = self._run(self._glance(now, bytes(now.sound[now.part :])))
        if now.quiet == PART_PAUSE_MS:
            maybe = ahead and now.writing is not None and not now.part and not now.aside
            if maybe or now.state == "called" and now.loud >= MIN_PART_MS:
                self._on_pause()
            if now.writing is None:
                self._pause(now)

    def _speaks(self, speech: _Speech, on: bool) -> None:
        """They speak without having called, or that is over."""
        before = bool(self._voices)
        (self._voices.add if on else self._voices.discard)(speech)
        if bool(self._voices) != before:
            self._on_voice(on)

    def _others_talk(self) -> bool:
        """People talk to each other, or a film runs. Then it is not worth it
        to look at every short gap between their words, only after a pause."""
        return len(self._others) == OTHERS and time.monotonic() - self._others[0] < OTHERS_S

    def _pause(self, now: _Speech) -> None:
        """They are quiet long enough to call it a pause, and no text is on its way."""
        if now.state == "called":
            if now.text is not None and (words := self._words(now.text, now)):
                if now.earlier is None or not idle(words):  # what "bitte" is about came before the name
                    self._on_early(words, now.named)
                now.enough_ms = SHORT_PAUSE_MS if self._complete(words, now) else 0
        elif now.state == "passed" or now.text is not None or now.loud < MIN_PART_MS:
            # It was not for us. What comes next may begin with the name.
            now.before += 0 if now.text == "" else now.loud
            now.state, now.loud, now.text, now.look_s, now.glanced = "open", 0, None, PROBE_S, False
            now.part = len(now.sound) - self._bytes(150)  # nothing of the words before the pause

    def _complete(self, words: str, now: _Speech) -> bool:
        """Whether that is a whole command, and nothing more is to be expected."""
        return self._quick(words) or is_stop(words) or self._bare(words) or now.aside and stops(words, now.named)

    def _run(self, coro) -> asyncio.Task:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _text(self, pcm: bytes) -> str:
        text = clean_transcript(await self._speech.transcribe(for_text(pcm, self._rate), self._rate))
        return "" if _NO_WORDS.match(text) else text

    async def _glance(self, now: _Speech, pcm: bytes) -> None:
        """Whether a part begins as if they called or something was wrong. Half
        a word can look like that too ("No…body knows"), so it holds only until
        the next look."""
        try:
            text = await self._text(pcm)
        finally:
            now.writing = None
        seems = after_name(text, self.names) is not None or self._bare(text) or self._turns(text)
        if seems and self._now is now:
            now.held = True
            self._on_called()
            self._speaks(now, False)

    async def _write(self, now: _Speech, pcm: bytes) -> None:
        """What was said so far in this part. The first time that also decides
        whether it is for us."""
        try:
            text = await self._text(pcm)
        finally:
            now.writing = None
        now.mentions = now.mentions or now.named or has_name(text, self.names)
        if now.state == "open":
            words = self._words(text, now)
            surely = now.named or self._bare(words)
            if surely or not self._others_talk() and self._turns(words):
                now.state, held, now.held = "called", now.held, False
                if now.aside and not now.first:
                    if surely:  # by the time they are done that is text too
                        now.crowded = self._others_talk()
                        said = self._all(now, now.part, now.spoken - now.loud, now.crowded)
                        now.earlier = self._run(said)
                    else:  # "das linke … nein, das rechte" belongs together
                        now.part, now.stale = 0, True
                if surely:
                    self._others.clear()
                if self._now is now:
                    if not held:
                        self._on_called()
                    self._speaks(now, False)
            else:
                if now.held:
                    now.held = False
                    self._on_nothing()
                if not now.aside:
                    self._others.append(time.monotonic())
                if len(pcm) >= self._bytes(now.look_s * 1000):
                    if now.look_s == PROBE_S and after_name(text, self.names, MAYBE) is not None:
                        now.look_s *= 2
                    else:
                        now.state = "passed"
        if not now.stale:
            now.text = text
            if now.first:
                now.whole, now.whole_ms = text, now.spoken
        if self._now is now and now.quiet >= PART_PAUSE_MS:
            self._pause(now)

    def _words(self, text: str, now: _Speech) -> str:
        """`text` without the name, should it begin with that. Beside a
        request only the stop if there is one in it, whatever comes before."""
        rest = after_name(text, self.names)
        if now.aside and (stop := stop_by_name(text if rest is None else rest, self.names)):
            rest = stop
        if rest is not None:
            now.named = True
            return rest
        return now.aside and now.state == "called" and last_stop(text) or text

    async def _finish(self, now: _Speech) -> None:
        """They are silent."""
        try:
            await self._decide(now)
        except Exception:  # speech to text failed, and whoever does it has said so
            self._on_nothing()
        finally:
            self._speaks(now, False)

    async def _decide(self, now: _Speech) -> None:
        if now.writing is not None:
            await asyncio.wait([now.writing])
        part = bytes(now.sound[now.part :])
        while now.state == "open" and now.text is None and now.loud >= MIN_PART_MS:
            look = part[: self._bytes(now.look_s * 1000)]
            now.stale = len(look) < len(part)
            await self._write(now, look)
        if now.state == "called":
            text = now.text if now.text is not None else await self._text(bytes(now.sound[now.part :]))
        elif not now.aside:
            return
        elif (text := await self._all(now, len(now.sound), now.spoken, self._others_talk())) is None:
            self.for_others()  # and they have not finished yet
            return
        words = self._words(text, now)
        if now.state != "called" and not now.named and not self._bare(words):
            if not self._idle(words):
                self._on_aside(words, self._others_talk())
            return
        self.last_text = text
        if now.earlier is not None and not stops(words, now.named):
            before = await now.earlier or ""
            if idle(words) and (stop := stop_by_name(f"{before} {text}", self.names)):
                words = stop
            elif not idle(before) and self._passed_on(before, text, words, now):
                return
        if words:
            self.close()
            self._on_said(words, now.named)
        elif now.named:
            self.open_for(AFTER_NAME_S)
            self._on_said("", True)
        else:
            self._on_nothing()

    def _passed_on(self, before: str, text: str, words: str, now: _Speech) -> bool:
        """What came before they called is an aside: a name after it does not
        make it surely theirs. Whether that was all they wanted."""
        everything = not now.named or idle(words) and not now.crowded
        if everything:
            self._on_nothing()
        self._on_aside(f"{before} {text}" if everything else before, now.crowded)
        return everything

    async def _all(self, now: _Speech, end: int, spoken: int, crowded: bool) -> str | None:
        """What they said without calling, up to that byte, with so many ms of
        speech in it. None if it is a long talk among people who talk all the time."""
        if spoken - now.whole_ms < MIN_PART_MS:  # they said nothing since, or it was only a noise
            return now.whole or ""
        if crowded and end > self._bytes(TALK_S * 1000):
            return None
        return await self._text(bytes(now.sound[:end]))
