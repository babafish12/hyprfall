"""One request: Claude writes lines, freefall runs them, until all of it is done.

An answer ends with `look` (Claude gets a fresh screenshot and goes on) or
with `done`. A line runs the moment it is complete, while Claude still writes
the next one. If a step does not go through, the rest of that answer is not
run: it was written for a screen that is not there.

A request can start before its last word is certain. It then waits with
everything it would do (`desktop.hold()`) and either goes on, or begins again
with what they really said. More words may also come while it runs.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass, field
from typing import Callable

from . import prompt
from .agent import AgentError, Conversation
from .desktop import Desktop, Seen, describe_front
from .lines import Done, Ignore, Look, Mark, Prose, Show, read

AIM_S = 5.0  # for the closer look at small marks; then they are drawn as they are
MAX_ROUNDS = 40
TIMED_OUT = "the time limit was reached"
CHECKED_AFTER = {"open", "press", "click", "double"}  # steps that show when they worked


@dataclass
class Result:
    said: str
    text: str
    ok: bool
    reason: str = ""  # why it stopped, if it did
    ignored: bool = False  # it was not meant for freefall
    shown: bool = False  # `text` is on the screen already
    timings: dict[str, float] = field(default_factory=dict)


class Run:
    def __init__(
        self,
        said: str,
        conversation: Conversation,
        desktop: Desktop,
        *,
        notes: list[str] = (),  # what Claude has to know besides the words
        unsure: bool = False,  # said without the name
        max_seconds: float = 300.0,
        earlier: list[str] = (),  # what they said before that this refers to
        meant: Callable[[], None] = lambda: None,  # called when Claude answers, so the words are for it
    ):
        self.said, self.unsure = said, unsure
        self.conversation, self.desktop = conversation, desktop
        self.max_seconds = max_seconds
        self._notes = list(notes)
        self._news: list[tuple[str, bool]] = []  # what they have said since, and whether it may be for somebody else
        self._again = False
        self._late = False  # the screen has changed since the picture Claude is looking at
        self._earlier, self._meant = list(earlier), meant
        self.over = False
        self.answer: list[str] = []  # what it has put on the screen for them to read
        self._drawn = False
        self._ended: str | None = None
        self._aims: list[Mark] = []  # small marks whose place is checked before they are drawn
        self.timings: dict[str, float] = {}  # name -> time.monotonic() when it was reached
        desktop.words = [*self._earlier, said]

    # --- more words

    def add(self, words: str, unsure: bool = False) -> None:
        """They say something else while it runs."""
        self.said = f"{self.said} … {words}"
        self.desktop.words.append(words)
        self._news.append((words, unsure))
        self.desktop.void = True  # what is written already was for the words before
        self.conversation.nudge()

    def restate(self, words: str) -> None:
        """They had not finished: this is all of it."""
        self.said = words
        self.desktop.words = [*self._earlier, words]
        self._again = self.desktop.void = True
        self.conversation.nudge()

    # --- the work

    async def go(self) -> Result:
        """AgentError when Claude Code cannot go on."""
        kill, working = self.desktop.killswitch, asyncio.create_task(self._work())
        spent, last = 0.0, time.monotonic()
        try:
            while not working.done():
                await asyncio.wait([working], timeout=0.05)
                now = time.monotonic()
                spent += 0.0 if self.desktop.waits_for_user else now - last
                last = now
                if spent > self.max_seconds > 0:
                    kill.trigger(TIMED_OUT)
                if kill.stopped:
                    await asyncio.wait([working], timeout=0.4)  # let go of what is held down
                    break
            if kill.stopped:
                return self._stopped() if self._ended is None or self._news else self._done(self._ended)
            return working.result()
        finally:
            self.over = True
            if not working.done():
                working.cancel()
                await asyncio.wait([working])
                if not working.cancelled():
                    working.exception()  # looked at, so asyncio does not report it
                await self.conversation.interrupt()

    async def _work(self) -> Result:
        frame, self._again = self.desktop.frame, False
        text = prompt.request(self.said, seen=seen_text(frame), notes=self._notes, unsure=self.unsure)
        pictures, checked, unseen, watch = [frame.jpeg], False, 0, False
        for _ in range(MAX_ROUNDS):
            end, ran, problem, prose = await self._answer(text, pictures, watch)
            if self._aims and not self._again and not self.desktop.killswitch.stopped:
                if isinstance(end, Done) and problem is None and not self._news:
                    if checked or self.desktop.last not in CHECKED_AFTER:
                        self._ended = end.text  # only the marks are left: a stop ends the look, not the request
                await self._aim()
            self._aims = []
            if self.desktop.killswitch.stopped:
                return self._stopped()
            if self._again:
                self._again, self._news = False, []
                so_far = f"Run already: {'; '.join(s.line[:80] for s in ran)}. Nothing else" if ran else "Nothing"
                text = prompt.request(
                    self.said, seen=f"They had not finished speaking. {so_far} you wrote was run.", unsure=self.unsure
                )
                pictures, watch = [], False
                continue
            if self._late:
                seen = await self.desktop.look()
                text = self._report([], None, seen, "The screen has changed since the last picture.")
                pictures, watch = [*seen.zooms, seen.frame.jpeg], False
                continue
            if isinstance(end, Ignore) and not self.desktop.done and not self._news:
                return Result(self.said, "", True, ignored=True, timings=self.timings)
            if problem is None and not self._news:
                said = end.text if isinstance(end, Done) else None
                if end is None and not ran and prose:
                    said = " ".join(prose)  # an answer in plain words
                if said is not None:
                    if checked or self.desktop.last not in CHECKED_AFTER:
                        return self._done(said)
                    seen = await self.desktop.look()
                    if seen.changed and not self._news:
                        return self._done(said)
                    checked, watch = True, seen.still
                    text = self._report(ran, None, seen, "If it is done all the same, write done again.")
                    pictures = [*seen.zooms, seen.frame.jpeg]
                    continue
            unseen = 0 if ran or problem or self._drawn else unseen + 1
            if unseen > 4:
                raise AgentError("Claude only looks and does nothing")
            seen = await self.desktop.look()
            text = self._report(ran, problem, seen)
            pictures, watch = [*seen.zooms, seen.frame.jpeg], seen.still
        raise AgentError(f"gave up after {MAX_ROUNDS} rounds")

    async def _answer(self, text: str, pictures: list[bytes], watch: bool) -> tuple:
        """Send it and run what comes back: (how the answer ended, the steps
        that ran, (the step that did not, why), what else it said). `watch`:
        until its first line, a page may still come that is not in the picture."""
        ran, prose, problem, end = [], [], None, None
        self.desktop.void = self._late = False
        watching = asyncio.create_task(self._watch()) if watch else None
        async with contextlib.aclosing(self.conversation.ask(text, pictures)) as lines:
            async for raw in lines:
                if watching is not None:
                    watching.cancel()
                if self._again or self._news or self._late:
                    break
                self.timings.setdefault("first line", time.monotonic())
                line = read(raw)
                if line is not None and not isinstance(line, (Ignore, Prose)):
                    self._meant()
                if isinstance(line, Prose):
                    prose.append(line.text)
                elif isinstance(line, (Show, Mark)):
                    await self.desktop.nobody_speaks()
                    if self._again or self._news or self.desktop.killswitch.stopped:
                        break
                    self._put_up(line)
                elif isinstance(line, (Look, Done, Ignore)):
                    end = line
                    break
                elif line is not None:
                    why = await self.desktop.run(line)
                    if why is None:
                        self.timings.setdefault("first step", time.monotonic())
                        ran.append(line)
                    if self._again or self._news:
                        break
                    if why is not None:
                        problem = (line, why)
                        break
        if watching is not None:
            watching.cancel()
        if end is None:
            await self.conversation.interrupt()
        await self.desktop.nobody_speaks()  # what they say now may change what this answer is worth
        return end, ran, problem, prose

    def _put_up(self, line: Show | Mark) -> None:
        if isinstance(line, Show):
            self.answer.append(line.text)
        self._drawn = True
        if isinstance(line, Mark) and self.desktop.closer(line) is not None:
            self._aims.append(line)
            return
        self.desktop.draw(line)
        self.timings.setdefault("first text", time.monotonic())

    async def _aim(self) -> None:
        """Claude reads small print well, but can point a row or a column
        beside it. So it looks at the enlarged part around every small mark
        before that is drawn. What it cannot find there stays where it was."""
        left, placed, cut = list(enumerate(self._aims)), dict(enumerate(self._aims)), not self._news
        with contextlib.suppress(TimeoutError, AgentError):
            async with asyncio.timeout(AIM_S):
                for wide in (1.0, 2.5):
                    if not left or self._news:
                        break
                    left = await self._closer(left, placed, wide)
                cut = cut and bool(self._news)
        if cut:  # it was left before its last line
            await self.conversation.interrupt()
        await self.desktop.nobody_speaks()
        if self._again or self.desktop.killswitch.stopped:
            return
        for mark in placed.values():
            self.desktop.draw(mark)
        self.timings.setdefault("first text", time.monotonic())

    async def _closer(self, marks: list[tuple[int, Mark]], placed: dict[int, Mark], wide: float) -> list:
        """One such look. The marks whose target was not to be seen."""
        looks = [(number, mark, self.desktop.closer(mark, wide)) for number, mark in marks]
        looks = [look for look in looks if look[2] is not None]  # on another monitor by now
        if not looks:
            return []
        marks, parts = [look[:2] for look in looks], [look[2] for look in looks]
        n, missing = 0, []
        text = prompt.aim([(m.kind, m.text, p.width, p.height) for (_, m), p in zip(marks, parts, strict=True)])
        async with contextlib.aclosing(self.conversation.ask(text, [p.jpeg for p in parts])) as lines:
            async for raw in lines:
                if self._again or self._news or self.desktop.killswitch.stopped:
                    break
                line = read(raw)
                if isinstance(line, Mark) and line.kind in ("box", "circle"):
                    number, mark = marks[n]
                    placed[number] = parts[n].moved(mark, line.at)
                elif isinstance(line, Prose) and line.text.strip(" .").lower() == "none":
                    missing.append(marks[n])
                else:
                    continue  # a sentence in between is no place
                n += 1
                if n == len(marks):
                    break
        return missing + marks[n:]

    async def _watch(self) -> None:
        with contextlib.suppress(OSError, RuntimeError):  # no picture: then it is not known
            await self.desktop.changes()
            self._late = True
            self.conversation.nudge()

    def _report(self, ran: list, problem: tuple | None, seen: Seen, more: str = "") -> str:
        what = []
        if problem is not None:
            step, why = problem
            what.append(f"`{step.line[:160]}`: {why}. Nothing after it was run.")
        elif self._news and ran:
            what.append(f"Run so far: {'; '.join(s.line[:80] for s in ran)}. Nothing after that.")
        if not seen.changed and not self._late and (ran or problem is None):
            what.append("The screen looks the same as before.")
        if more:
            what.append(more)
        news, self._news = self._news, []
        return prompt.report(what, seen=seen_text(seen.frame, len(seen.zooms)), said=news)

    def _stopped(self) -> Result:
        return Result(self.said, "", False, self.desktop.killswitch.reason or "stopped", timings=self.timings)

    def _done(self, text: str) -> Result:
        self.timings["done"] = time.monotonic()
        shown = self._drawn and not text
        return Result(self.said, text or "\n\n".join(self.answer), True, shown=shown, timings=self.timings)


def seen_text(frame, zooms: int = 0) -> str:
    first = f"{zooms} enlarged part{'s' * (zooms > 1)} first, then the screen. " if zooms else ""
    return f"{first}Screenshot {frame.width}x{frame.height}. {describe_front()}"
