"""One request: Claude writes lines, hyprfall runs them, until all of it is done.

An answer ends with `look` (Claude gets a fresh screenshot and goes on) or
with `done`. A line runs the moment it is complete, while Claude still writes
the next one. If a step does not go through, the rest of that answer is not
run: it was written for a screen that is not there.

A request can start before its last word is certain. It then waits with
everything it would do (`desktop.hold()`) and either goes on, or begins again
with what they really said.

They can say more while it runs. The step under way is finished, then Claude
hears it with a fresh picture. What was said without the name is an aside: only
Claude can tell whether it was for it, with the first line of its next answer,
and until then it gives no consent.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable

from . import prompt
from .agent import AgentError, Conversation
from .desktop import NOT_NOW, Desktop, Seen, describe_front
from .lines import Clear, Done, Heard, Ignore, Line, Look, Mark, Prose, Show, Step, read
from .session import takes_back

AIM_S = 5.0  # for the closer look at small marks; then they are drawn as they are
MAX_ROUNDS = 40  # in which something was run, since they last said something
MAX_PICTURES = 55  # in one request. A conversation can take 100, and there may be a few in it already (app.py)
# How long Claude waits for the next picture when it looks again and again and
# does nothing. With `look 20` it asks for a time of its own.
PAUSES_S = (0.0, 0.0, 2.0, 4.0, 8.0, 15.0, 30.0)
SAME_LOOKS = 9  # so many in a row without anything new are two minutes, and enough
MAX_WAIT_S = 900.0  # for slow things, altogether
# So long what people say to each other waits while the request only waits too.
# Every time it is twice as long, or a film would use up all the pictures.
LATER_S, MAX_LATER_S = 8.0, 64.0
PART_S = 0.1  # so often an answer grows on the screen while it is written
TIMED_OUT = "the time limit was reached"
LONG_AGO = "not run, some time has passed since the picture"
CHECKED_AFTER = {"open", "press", "click", "double"}  # steps that show when they worked


@dataclass
class Result:
    said: str
    text: str
    ok: bool
    reason: str = ""  # why it stopped, if it did
    ignored: bool = False  # it was not meant for hyprfall
    shown: bool = False  # `text` is on the screen already
    timings: dict[str, float] = field(default_factory=dict)


@dataclass
class Said:
    """Something that was said while the request runs."""

    words: str
    aside: bool = False  # without the name
    later: bool = False  # an aside that can wait for the next picture
    ours: bool = True  # it belongs to the request
    told: bool = False  # Claude knows of it
    open: bool = True  # and has not got to it yet
    at: float = field(default_factory=lambda: time.monotonic())


@dataclass
class Message:
    """What Claude is told next."""

    text: str
    pictures: list[bytes] = field(default_factory=list)
    watch: bool = False  # until its first line, a page may still come that is not in the picture


@dataclass
class Answer:
    """What became of one of Claude's answers."""

    end: Look | Done | Ignore | None = None
    did: list[str] = field(default_factory=list)  # the lines that had an effect
    ran: bool = False  # and there are steps among them
    half: bool = False  # its last paragraph was cut off
    problem: tuple[Step, str] | None = None  # the step that did not go through, and why
    prose: list[str] = field(default_factory=list)
    aims: dict[str, Mark] = field(default_factory=dict)  # small marks, by their lines: their place is checked first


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
        judged: Callable[[str, bool], None] = lambda words, ours: None,  # words of an aside(), and whether for it
    ):
        self.conversation, self.desktop = conversation, desktop
        self.unsure, self.max_seconds = unsure, max_seconds
        self._first, self._earlier, self._notes = said, list(earlier), list(notes)
        self._meant, self._judged = meant, judged
        self._since: list[Said] = []
        self._again = False  # they had not finished speaking
        self._late = False  # the screen has changed since the picture Claude is looking at
        self._opening = True  # Claude has been told the request and nothing else yet
        self._taken = False  # and has taken it for one
        self.over = False
        self.drew: list[str] = []  # the marks, for the next conversation's history
        self.looks = 0  # how many answers of Claude it took
        self.answer: list[str] = []  # what it has put on the screen for them to read
        self._drawn = False  # there is something of it on the screen
        self._half = False  # and a paragraph that is not complete yet
        self._part_at = 0.0
        self._watching: asyncio.Task | None = None  # looks out for a page that still comes
        self._ended: str | None = None
        self._finished: str | None = None  # what it ends with if nothing else is to be done
        self._pictures = 0
        self.timings: dict[str, float] = {}  # name -> time.monotonic() when it was reached
        self._begin_anew()
        self._weigh()

    def _begin_anew(self) -> None:
        """At first, and whenever they have said something: its time and its
        patience start from the beginning."""
        self._spent = self._waited = 0.0
        self._rounds = self._idle = self._same = self._refusals = 0
        self._checked = False  # whether the last step has worked
        self._acted = time.monotonic()  # when something other than waiting happened
        self._later_s = LATER_S
        self._heard_out = False  # what people said to each other has kept it from ending

    # --- more words

    def add(self, words: str) -> None:
        """They say something else while it runs."""
        self._since.append(Said(words))
        self._begin_anew()
        self._weigh()
        self._cut()

    def aside(self, words: str, later: bool = False) -> None:
        """Somebody says something without the name while it runs. Claude finds
        out whether it was for it: at once, or with `later` along with the next
        picture."""
        self._since.append(Said(words, aside=True, later=later, ours=False))
        self._weigh()
        # Whoever talks without a pause would else keep Claude from ever saying whether it is for it.
        if not later and not self._undecided():
            self._cut()

    def restate(self, words: str) -> None:
        """They had not finished: this is all of it."""
        self._first, self._again = words, True
        self._weigh()
        self._cut()

    def _cut(self) -> None:
        self.desktop.void = True  # what is written already was for the words before
        self.conversation.nudge()

    def _weigh(self) -> None:
        """Which words can be a yes to a step. Of what was said aside only a
        "nicht löschen" counts, and all that can do is take a yes back. That of
        people who talk to each other, or of a film, does not."""
        counts = [said for said in self._since if said.ours or not said.later and takes_back(said.words)]
        self.desktop.words = [*self._earlier, self._first, *(said.words for said in counts)]
        self.desktop.asides = [said.words for said in counts if not said.ours]

    @property
    def said(self) -> str:
        """All of their words that belong to the request."""
        return " … ".join([self._first, *(said.words for said in self._since if said.ours)])

    @property
    def unanswered(self) -> list[tuple[str, bool]]:
        """What they have said that Claude has not got to, and whether without
        the name."""
        return [(said.words, said.aside) for said in self._since if said.open and not said.later]

    @property
    def _new(self) -> bool:
        """There is something that Claude has to hear at once."""
        return any(not said.told and not said.later for said in self._since)

    @property
    def _doubtful(self) -> bool:
        """Perhaps none of it was meant for hyprfall."""
        return self.unsure and not self._taken and all(said.aside for said in self._since)

    def _undecided(self) -> list[Said]:
        """The asides in the message that Claude is answering, as long as it has
        not shown what it makes of them."""
        return [said for said in self._since if said.aside and said.told and said.open]

    def _judge(self, heard: Heard | None = None) -> None:
        """Which of these were for Claude: those it names by number, else all.
        If it does not say which of several, nobody knows which one it was, and
        none of them becomes what they have asked for."""
        asides = self._undecided()
        which = set(heard.which if heard is not None else ())
        named = bool(which) and which <= set(range(1, len(asides) + 1))
        meant = [heard is not None and (number in which or not named) for number in range(1, len(asides) + 1)]
        for said, ours in zip(asides, meant, strict=True):
            said.open, said.ours = False, ours and (named or len(asides) == 1)
        if any(meant):
            self._begin_anew()
            self._weigh()
        for said, ours in zip(asides, meant, strict=True):
            self._judged(said.words, ours)

    # --- the work

    async def go(self) -> Result:
        """AgentError when Claude Code cannot go on."""
        kill, working = self.desktop.killswitch, asyncio.create_task(self._work())
        last = time.monotonic()
        try:
            while not working.done():
                await asyncio.wait([working], timeout=0.05)
                now = time.monotonic()
                self._spent += 0.0 if self.desktop.waits_for_user or self.desktop.waiting else now - last
                last = now
                if self.desktop.waiting and not self.desktop.void and self._overdue(now):
                    self._later_s, self.desktop.void = min(2 * self._later_s, MAX_LATER_S), True
                if self._spent > self.max_seconds > 0:
                    kill.trigger(TIMED_OUT)
                if kill.stopped:
                    await asyncio.wait([working], timeout=0.4)  # let go of what is held down
                    break
            if kill.stopped:
                return self._stopped() if self._ended is None or self._new else self._done(self._ended)
            return working.result()
        finally:
            self.over = True
            if not working.done():
                working.cancel()
                await asyncio.wait([working])
                if not working.cancelled():
                    working.exception()  # looked at, so asyncio does not report it
                await self.conversation.interrupt()

    def _overdue(self, now: float) -> bool:
        """An aside waits for the next picture, and that would be a long time."""
        return any(not said.told and now - said.at >= self._later_s for said in self._since)

    async def _work(self) -> Result:
        frame = self.desktop.frame
        message = Message(self._request(seen_text(frame), self._notes), [frame.jpeg])
        while not self.desktop.killswitch.stopped:
            then = await self._after(await self._answer(message))
            if isinstance(then, Result):
                return then
            message = then
        return self._stopped()

    def _request(self, seen: str, notes: list[str] = ()) -> str:
        """The request, with everything of it that they have said by now."""
        self._again, self._taken, self._opening, self._finished = False, False, True, None
        for said in self._since:
            said.told = said.told or said.ours
        return prompt.request(self.said, seen=seen, notes=notes, unsure=self._doubtful)

    async def _answer(self, message: Message) -> Answer:
        """Send it and run what comes back."""
        if self._rounds >= MAX_ROUNDS or self._pictures + len(message.pictures) > MAX_PICTURES:
            raise AgentError(f"gave up after {self._rounds} rounds and {self._pictures} pictures", "too_long")
        self._pictures += len(message.pictures)
        self.looks += 1
        self.desktop.void = self._late = False
        self._ended, answer = None, Answer()
        watching = asyncio.create_task(self._watch()) if message.watch else None
        self._watching, self.conversation.on_part = watching, self._part
        try:
            async with contextlib.aclosing(self.conversation.ask(message.text, message.pictures)) as lines:
                async for raw in lines:
                    if watching is not None:
                        watching.cancel()
                    if (line := read(raw)) is not None:
                        self._got_to(line)
                    if self._again or self._new or self._late:
                        if (answer.did or answer.aims) and not isinstance(line, Done):
                            self._finished = None  # there was more to come
                        break
                    self.timings.setdefault("first line", time.monotonic())
                    if line is not None and not await self._carry_out(line, raw.strip(), answer):
                        break
                else:
                    self._judge()  # it has gone on without them
        finally:
            if watching is not None:
                watching.cancel()
            for said in self._undecided():  # it was cut off before it could say so, and has to hear them again
                said.told = False
            self.conversation.on_part = None
        if self._half:  # the rest of it will not come
            self._half, answer.half = False, True
            self.desktop.draw(Show(""), part=True)
        if answer.end is None:
            await self.conversation.interrupt()
        await self.desktop.nobody_speaks()  # what they say now may change what this answer is worth
        return answer

    def _got_to(self, line: Line) -> None:
        """What a line shows, run or not: Claude has got to what it was told,
        and knows whether that was for it. It says so first of all."""
        for said in self._since:
            said.open = said.open and (said.aside or not said.told)
        if isinstance(line, Prose):
            return
        self._judge(line if isinstance(line, Heard) else None)
        if not isinstance(line, Ignore) and not self._again:
            self._taken, self._refusals = True, 0
            self._finished = (line.text or self._finished or "") if isinstance(line, Done) else None
            self._meant()

    async def _carry_out(self, line: Line, raw: str, answer: Answer) -> bool:
        """Whether the answer goes on after this line."""
        if isinstance(line, (Look, Done, Ignore)):
            answer.end = line
            return False
        if isinstance(line, Prose):
            answer.prose.append(line.text)
        elif isinstance(line, (Show, Mark, Clear)):
            await self.desktop.nobody_speaks()
            if self._again or self._new or self.desktop.killswitch.stopped:
                return False
            self._put_up(line, raw, answer)
        elif isinstance(line, Step):
            why = await self.desktop.run(line)
            if why is None:
                self.timings.setdefault("first step", time.monotonic())
                answer.did.append(line.line)
                answer.ran = True
            elif why != NOT_NOW:
                answer.problem = (line, why)
            elif not self._new:  # else Claude is told what they have said, and that is why
                answer.problem = (line, LONG_AGO)
            return why is None and not self._again and not self._new
        return True

    async def _after(self, answer: Answer) -> Message | Result:
        """What follows from an answer: the end, or what Claude is told next."""
        if answer.aims and not self._again and not self.desktop.killswitch.stopped:
            if not self._unseen:
                self._ended = self._last_words(answer)  # only the marks are left: a stop ends the look, not the request
            await self._aim(answer)
        if answer.did or answer.problem is not None:
            self._rounds, self._idle, self._same, self._acted = self._rounds + 1, 0, 0, time.monotonic()
        if self.desktop.killswitch.stopped:
            return self._stopped()
        if self._again:
            self.timings.clear()  # those were of an answer to half a sentence
            so_far = f"Run already: {_listed(answer.did)}. Nothing else" if answer.did else "Nothing"
            return Message(self._request(f"They had not finished speaking. {so_far} you wrote was run."))
        if self._late:
            return self._report(answer, await self._see(), "The screen has changed since the last picture.")
        if isinstance(answer.end, Ignore) and not self._new:
            return await self._refused(answer)
        if (text := self._last_words(answer)) is None:
            return await self._look(answer)
        if not self._heard_out and any(not said.told for said in self._since):
            self._heard_out, self._finished = True, text  # once, or a film would keep it going
            return await self._look(answer, at_once=True)
        return await self._finish(answer, text)

    @property
    def _unseen(self) -> bool:
        """The last step shows when it has worked, and nobody has looked yet."""
        return not self._checked and self.desktop.last in CHECKED_AFTER

    def _last_words(self, answer: Answer) -> str | None:
        """What the request ends with, if this answer ends it."""
        if answer.problem is not None or self._new:
            return None
        if isinstance(answer.end, Done):
            return self._finished
        return " ".join(answer.prose) if answer.end is None and answer.prose and not answer.ran else None

    async def _finish(self, answer: Answer, text: str) -> Message | Result:
        if not self._unseen:
            return self._done(text)
        seen = await self._see()
        if seen.changed and not self._new:
            return self._done(text)
        self._checked = not self._new
        return self._report(answer, seen, "If it is done all the same, write done again.")

    async def _refused(self, answer: Answer) -> Message | Result:
        """Claude says `ignore`. That is about the request only if this is what
        it was asked, else about what was said since: then it goes on with the
        rest, if there is any. Who says so twice has nothing left to do."""
        nothing, self._refusals = not self.desktop.done and not self._drawn, self._refusals + 1
        if nothing and (self._doubtful or self._opening and not self._taken or self._refusals > 1):
            return Result(self.said, "", True, ignored=True, timings=self.timings)
        if self._finished is not None or self._refusals > 1:
            return self._done(self._finished or "")
        return await self._look(
            answer, "That was not for you, then. Carry on with the request, or write done if all of it is done."
        )

    async def _look(self, answer: Answer, more: str = "", at_once: bool = False) -> Message:
        """Show Claude the screen again. As long as it does nothing, that takes
        longer every time: whatever it is looking for needs its time. `at_once`:
        what they have said comes first."""
        at_once = at_once or self._new
        wait = asked = answer.end.seconds if isinstance(answer.end, Look) and not at_once else 0.0
        if not (at_once or answer.did or answer.problem is not None):
            wait, self._idle = max(asked, PAUSES_S[min(self._idle, len(PAUSES_S) - 1)]), self._idle + 1
        if wait > 0 and (self._waited >= MAX_WAIT_S or self._same >= SAME_LOOKS and not asked):
            raise AgentError("Claude only looks and does nothing", "stuck")
        self.desktop.void = self.desktop.void or at_once
        seen = await self._see(wait)
        if seen.changed or asked:
            self._same = 0
        elif not self.desktop.void:
            self._same += 1
        return self._report(answer, seen, more)

    async def _see(self, wait: float = 0.0) -> Seen:
        seen = await self.desktop.look(wait, MAX_WAIT_S - self._waited)
        self._waited += seen.waited
        if seen.locked and not self.desktop.killswitch.stopped:
            raise AgentError("the screen stayed locked", "stuck")
        return seen

    def _part(self, written: str) -> None:
        """A paragraph for them that is not complete yet: they can begin to read."""
        now = time.monotonic()
        if now - self._part_at < PART_S or not written.lstrip().startswith('show "') or not self._may_draw():
            return
        line = read(re.sub(r"\s\S*\Z", "", written) + '"')  # whole words
        if not isinstance(line, Show):
            return
        self._part_at = now
        # Which words Claude has got to is for the whole line to say: if this one
        # breaks off, they still wait for an answer.
        self._taken, self._refusals, self._finished = True, 0, None
        self._meant()
        if not self._may_draw():  # now it knows of something else that they have said
            return
        if self._watching is not None:  # what changes from now on is our own card
            self._watching.cancel()
        self._half = True
        self.desktop.draw(line, part=True)
        self.timings.setdefault("first text", now)

    def _may_draw(self) -> bool:
        waits = self.desktop.waits_for_user or self.desktop.killswitch.stopped
        return not (waits or self._again or self._new or self._late or self._undecided())

    def _put_up(self, line: Show | Mark | Clear, raw: str, answer: Answer) -> None:
        if isinstance(line, Mark) and self.desktop.closer(line) is not None:
            answer.aims[raw], self._finished = line, ""
            return
        if isinstance(line, Clear):
            self.answer, self.drew, self._drawn = [], [], False
            answer.aims.clear()
        else:
            self.answer += [line.text] if isinstance(line, Show) else []
            self.drew += [_drew(line)] if isinstance(line, Mark) else []
            self._drawn, self._finished = True, ""
            self.timings.setdefault("first text", time.monotonic())
        self._half = False
        self.desktop.draw(line)
        answer.did.append(raw)

    async def _aim(self, answer: Answer) -> None:
        """Claude reads small print well, but can point a row or a column
        beside it. So it looks at the enlarged part around every small mark
        before that is drawn. What it cannot find there stays where it was."""
        marks, cut = list(answer.aims.values()), not self._new
        left, placed = list(enumerate(marks)), dict(enumerate(marks))
        with contextlib.suppress(TimeoutError, AgentError):
            async with asyncio.timeout(AIM_S):
                for wide in (1.0, 2.5):
                    if not left or self._new:
                        break
                    left = await self._closer(left, placed, wide)
                cut = cut and self._new
        if cut:  # it was left before its last line
            await self.conversation.interrupt()
        await self.desktop.nobody_speaks()
        if self._again or self._new or self.desktop.killswitch.stopped:
            self._finished = None  # they may be about something else by now, and nothing is drawn
            return
        for mark in placed.values():
            self.desktop.draw(mark)
            self.drew.append(_drew(mark))
        answer.did += answer.aims
        answer.aims, self._drawn = {}, True
        self.timings.setdefault("first text", time.monotonic())

    async def _closer(self, marks: list[tuple[int, Mark]], placed: dict[int, Mark], wide: float) -> list:
        """One such look. The marks whose target was not to be seen."""
        looks = [(number, mark, self.desktop.closer(mark, wide)) for number, mark in marks]
        looks = [look for look in looks if look[2] is not None]  # on another monitor by now
        if not looks or self._pictures + len(looks) > MAX_PICTURES:
            return []
        self._pictures += len(looks)
        marks, parts = [look[:2] for look in looks], [look[2] for look in looks]
        n, missing = 0, []
        text = prompt.aim([(m.kind, m.text, p.width, p.height) for (_, m), p in zip(marks, parts, strict=True)])
        async with contextlib.aclosing(self.conversation.ask(text, [p.jpeg for p in parts])) as lines:
            async for raw in lines:
                if self._again or self._new or self.desktop.killswitch.stopped:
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

    def _report(self, answer: Answer, seen: Seen, more: str = "") -> Message:
        what = []
        if answer.problem is not None:
            step, why = answer.problem
            what.append(f"`{step.line[:160]}`: {why}. Nothing after it was run.")
        elif self._new and answer.did:
            what.append(f"Run so far: {_listed(answer.did)}. Nothing after that.")
        if answer.aims:
            what.append(f"Not drawn, because more was said: {_listed(answer.aims)}.")
        if answer.half:
            what.append("Your last show was cut off and is not on the screen. Write it again if it is still wanted.")
        if not seen.changed and not self._late and (answer.ran or answer.problem is None):
            what.append("The screen looks the same as before.")
        if seen.waited and (seconds := round(time.monotonic() - self._acted)):
            what.append(f"You have waited {seconds} seconds in a row.")
        if seen.about:
            what.append(seen.about)
        if more:
            what.append(more)
        news, self._opening = [said for said in self._since if not said.told], False
        for said in news:
            said.told, self._refusals = True, 0  # an `ignore` is about these now
        text = prompt.report(
            what,
            seen=seen_text(seen.frame, len(seen.zooms)),
            news=[(said.words, said.aside) for said in news],
        )
        watch = seen.still and not seen.waited and not self._late
        if self._drawn:  # every look would hide what they are reading
            watch, self.desktop.unwatched = False, answer.problem is None  # and nothing is refused for that twice
        return Message(text, [*seen.zooms, seen.frame.jpeg], watch)

    def _stopped(self) -> Result:
        return Result(self.said, "", False, self.desktop.killswitch.reason or "stopped", timings=self.timings)

    def _done(self, text: str) -> Result:
        self.timings["done"] = time.monotonic()
        shown = self._drawn and not text
        return Result(self.said, text or "\n\n".join(self.answer), True, shown=shown, timings=self.timings)


def _drew(mark: Mark) -> str:
    return f"drew {mark.kind} {mark.text!r}"


def _listed(lines: Iterable[str]) -> str:
    return "; ".join(line[:80] for line in lines)


def seen_text(frame, zooms: int = 0) -> str:
    first = f"{zooms} enlarged part{'s' * (zooms > 1)} first, then the screen. " if zooms else ""
    return f"{first}Screenshot {frame.width}x{frame.height}. {describe_front()}"
