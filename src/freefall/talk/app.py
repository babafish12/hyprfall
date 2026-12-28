"""`hyprfall talk`: what runs in the background and brings the parts together.

Two ways to speak: hold the key, or say the name (listen.py). Either way the
words become text on this computer and one request runs at a time. Said while
one runs, they belong to it. While they speak to it, everything waits.

What is said without the name while a request runs is heard as well. The work
does not wait for it: Claude is told once the step is done, and finds out
whether it was for it. Words it has not got to when a request ends are the next
one.

Claude hears the words as soon as there is a pause, before it is certain that
this was all. Nothing is clicked until it is: if they go on, that answer is
thrown away.
"""

from __future__ import annotations

import asyncio
import fcntl
import math
import re
import signal
import sys
import time
import traceback
from collections import deque
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Awaitable, Callable

from .. import __version__, config, names
from .. import _hyprland as hypr
from ..audio import linux as mic
from ..audio import local_speech
from ..audio.utterance import is_stop
from ..commands import Command
from ..config import Config
from ..names import wake_words
from ..safety.acting import AgentActing, acting
from ..safety.gate import SafetyGate, Verdict
from ..safety.killswitch import KillSwitch
from . import agent as claude
from . import bar, consent, desk, interject, open_windows, prompt, settings
from . import screen as ui
from .control import Control
from .demo import demo
from .desktop import ESCAPE, TOOK_OVER, Desktop, View, look_at, where, without_popup
from .hotkey import Hotkey, HotkeyError, until_hyprland_ends
from .knowledge import Knowledge
from .launch import APP_ID
from .listen import AFTER_NAME_S, Ear, has_name
from .overlay import EscKey, Overlay
from .quick import Quick, plain, quick, run_program
from .run import TIMED_OUT, Result, Run
from .session import only_no, takes_back
from .texts import how_to
from .words import Words, pick_language

SHORT_PRESS_S = 0.25
MAX_SPEECH_S = 90.0
TAIL_MS = 150  # people let go of the key while the last word still sounds
RETRY_S = 3.0  # until a part that broke starts again
MORE_S = 4.0  # how long after their words more of them counts without the name
HOLD_S = 8.0  # so long a request waits for somebody who speaks and has not said the name
BEGINS_S = 1.5  # until it is clear whether somebody who begins to speak wants something
CROWDED_S = 90.0  # two things in that time that were not for hyprfall: people talk to each other
HEARD_S = 2.5  # how long they see that their words were taken in
HISTORY = 50
PAST = 5
AHEAD_S = 1.0  # how old a picture taken in advance may be
MAX_APPS = 150
# So many, and the next request begins a new conversation, with a short memory
# of the last one: Claude reads all of it again before every answer. After 30
# pictures its first line comes a second later than after 3.
MAX_PICTURES = 5
STALE_S = 7200.0  # an idle Claude Code that old is replaced: it may be a version behind
ALIVE_EVERY_S = 1.0  # how often it is checked that the microphone still delivers
BOX_GOES_S = 0.5  # how long the box for writing may take to give the keyboard back
TAKEN_BACK = "Forget their last words, they took them back. Nothing of it was run."
STOPPED = "the user said stop"
OVER = "the request is over"
ENDED = "it has come to its own end"
_YES = re.compile(
    r"(?:ja+|jo|jap|klar|sicher|okay|ok|genau|gerne|yes|yeah|yep|sure)(?: .{0,30})?\Z|mach(?: das| es)?\Z|do it\Z"
)
# "Ja, aber erst morgen" and "sicher nicht" are no yes, and neither is what begins like a correction.
_YET = re.compile(
    r"\b(?:nicht|nichts|kein\w*|nein|nee?|nö|nie|niemals|warte?|moment|stopp?|aber|erst|später|lieber|lass|vergiss|"
    r"abbrechen|abbruch|not|no|nope|dont|never|wait|hold|but|later|cancel|forget|abort|wrong)\b"
)
_FINE = re.compile(r"\b(?:kein problem|nichts dagegen|warum (?:auch )?nicht|no problem|why not)\b")
# "Ja, und öffne danach noch Physik" is a yes and another wish, "ja, schick es ab" only a yes.
_ALSO = re.compile(r"\b(?:und|danach|au(?:ss|ß)erdem|anschlie(?:ss|ß)end|and|afterwards)\b")
_THANKS = re.compile(r"\b(?:danke|thanks|thank you)\b")
# Said about the text and the drawings on the screen, while there are some.
_AWAY = re.compile(
    r"(?:mach(?:e)?|nimm|tu|räum(?:e)?)?(?: das| den| die| es| alles)?(?: text| markierung(?:en)?| antwort)? ?(?:weg|ausblenden)|"
    r"mach(?:e)? (?:das|es|die antwort|den text) zu|(?:das|es|die antwort|den text) zu ?machen|"
    r"blende? (?:das|den text|es|alles) aus|schlie(?:ss|ß)e? (?:das|es|die antwort|den text)|"
    r"(?:hide|close|clear|dismiss) (?:that|this|it|the text|the answer|the drawing|the screen)|danke|thanks|thank you"
)
_FORGET = re.compile(
    r"vergi(?:ss|ß) (?:alles|das alles|unser gespräch)|(?:neues gespräch|neue unterhaltung|fang(?:e)? (?:ganz )?neu an)|"
    r"forget (?:everything|all of it|it all)|(?:new|start a new) conversation|start over"
)
_NO = re.compile(r"(?:nein|nee|ne|nicht|lieber nicht|auf keinen fall|no|nope|dont)(?: .{0,30})?\Z")


class SetupError(RuntimeError):
    """Something is missing; the message lists what and how to fix it."""


def speech_spec(cfg: Config) -> str:
    """The on-device model from the config, else the default one. What is
    said never leaves this computer, so a cloud service there is not used."""
    return cfg.stt if local_speech.is_local(cfg.stt) else local_speech.DEFAULT


def no_desktop() -> list[str]:
    if not sys.platform.startswith("linux") or not hypr.available():
        return ["hyprfall talk needs Linux with a running Hyprland session."]
    return []


def problems(cfg: Config, *, voice: bool = True) -> list[str]:
    """What keeps `hyprfall talk` from working here, each with the way out."""
    from ..act import interrupt_linux
    from ..capture.linux import GrimBackend

    if out := no_desktop():
        return out
    if claude.find_claude() is None:
        out.append(claude.NOT_FOUND)
    try:
        GrimBackend()
    except RuntimeError as exc:
        out.append(str(exc))
    devices = interrupt_linux.open_devices(keyboards_only=True)
    if not devices:
        out.append(interrupt_linux.NO_ACCESS)
    for device in devices.values():
        device.close()
    if tools := ui.missing_tools() + (mic.missing_tools() if voice else []):
        out.append(f"missing programs: {', '.join(tools)}")
    if voice:
        try:
            if cfg.talk_hotkey:
                Hotkey(cfg.talk_hotkey)
        except HotkeyError:
            out.append(f"talk_hotkey = {cfg.talk_hotkey!r} is not a key combination such as SUPER + SPACE")
        if why := local_speech.problem(speech_spec(cfg)):
            out.append(why)
    return out


@contextmanager
def only_one(folder: Path):
    """Two of them would both hear the key and both act on it. That goes for a
    Freefall from before the new name too, and it looks at its own lock."""
    if folder == names.data_dir() / "talk" and (old := names.old_data_dir() / "talk").is_dir():
        with _alone(old, "Freefall is still running. Stop it first: systemctl --user disable --now freefall-talk"):
            with _alone(folder):
                yield
    else:
        with _alone(folder):
            yield


@contextmanager
def _alone(folder: Path, else_: str = "hyprfall talk is running already"):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(folder / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SetupError(else_) from None
        yield


@dataclass
class _Said:
    """What was said at one time about a request."""

    words: str
    unsure: bool  # without the name
    later: bool = False  # it can wait for the next picture
    ours: bool | None = True  # it belongs to the request; None until Claude has said whether it does

    @property
    def says_no(self) -> bool:
        """Without the name only a "no" counts, and that at once, unless people
        talk to each other. What was not for hyprfall is one if it is nothing
        else: "kein Problem, bis später" was for somebody on the phone."""
        if self.ours is None and self.later:
            return False
        if self.ours is False:
            return not self.later and only_no(self.words)
        return takes_back(self.words) or only_no(self.words)


class Job:
    """A request, from its first words on. Its Run comes once everything
    around it is set up; until then the words can still change."""

    def __init__(
        self,
        said: str,
        *,
        unsure: bool = False,
        draft: bool = False,
        writing: Callable[[], bool] = lambda: False,
        unread: bool = False,
    ):
        self._writing = writing  # whether they are in the box right now, which has the keyboard
        self.unread = unread  # said before the last answer was up, so they cannot have read that
        self.past_box = unsure and writing()  # spoken without the name while they were: perhaps not for us
        self.first, self.unsure = said, unsure  # what its Run begins with
        self.meant = not unsure  # it is surely for hyprfall: they said so, or Claude did
        self._parts = [_Said(said, unsure)]
        self._waiting: list[_Said] = []  # the parts that its Run does not know yet
        self.heard_at = float("-inf")  # when more of their words were taken in
        self.kill = KillSwitch()
        self.run: Run | None = None
        self.late: list[tuple[str, bool]] = []  # said in the moment it ended
        self.task: asyncio.Task | None = None
        self.held = draft or writing()
        self._by_voice = not writing()  # held only because they speak
        self.crowded = False  # beside it people have talked to each other, and the journal says so
        self.gave_up = False  # nothing came of it, and it began with what another one had left over
        self.certain = asyncio.Event()  # these are the words, and nobody is speaking
        self.certain_at = 0.0
        if not draft:
            self._sure()

    def _sure(self) -> None:
        if not self.certain.is_set():
            self.certain_at = time.monotonic()
            self.certain.set()

    @property
    def draft(self) -> bool:
        return not self.certain.is_set()

    @property
    def said(self) -> str:
        """All of their words that belong to it."""
        return " … ".join(part.words for part in self._parts if part.ours)

    @property
    def named(self) -> str:
        """What was surely meant for hyprfall, a line for each time they spoke."""
        sure = [part for part in self._parts if not part.unsure or part.says_no]
        return "\n".join("nicht" if part.unsure else part.words for part in sure)

    @property
    def stopped(self) -> bool:
        """They do not want it any more."""
        return self.kill.stopped and self.kill.reason not in (ENDED, TIMED_OUT)

    @property
    def just_heard(self) -> float:
        """How many seconds longer they see that more words were taken in."""
        return max(0.0, self.heard_at + HEARD_S - time.monotonic())

    @property
    def left(self) -> list[tuple[str, bool]]:
        """What Claude has not got to, and whether it was said without the name."""
        told = self.run.unanswered if self.run is not None else []
        return [*told, *((part.words, part.unsure) for part in self._waiting if not part.later)]

    def attach(self, run: Run) -> None:
        self.run = run
        if self.held:
            run.desktop.hold(voice=self._by_voice)
        if not self.unsure:
            self.hand_over()

    def hand_over(self) -> None:
        """Its Run gets what they have said since the first words. Were those
        without the name, Claude says first whether they were for it: what
        comes after them must not make them any surer."""
        waiting, self._waiting = self._waiting, []
        for part in waiting:
            if part.unsure:
                self.run.aside(part.words, later=part.later)
            else:
                self.run.add(part.words)

    def rephrase(self, words: str) -> None:
        """This is what they have said so far."""
        if plain(words) != plain(self.first):
            self.first = self._parts[0].words = words
            if self.run is not None:
                self.run.restate(words)

    def settle(self, words: str) -> None:
        """This is all of it."""
        self.rephrase(words)
        self._sure()
        if self.run is not None:
            self.run.desktop.early = False
        self.go_on()

    def add(self, words: str, unsure: bool = False, later: bool = False) -> None:
        """They say something else. `unsure`: without the name, and Claude finds
        out whether it was for it. `later`: it can wait for the next picture, and
        counts for nothing until then."""
        if self.kill.stopped or self.run is not None and self.run.over:
            if not later:
                self.late.append((words, unsure))
            return
        at_once = self.run is not None and not self._waiting
        self.meant = self.meant or not unsure
        self._parts.append(_Said(words, unsure, later, ours=None if unsure else True))
        self._waiting.append(self._parts[-1])
        if at_once:
            self.hand_over()

    def judge(self, words: str, ours: bool) -> _Said:
        """Claude says whether that was for it, although without the name."""
        part = next(part for part in self._parts if part.ours is None and part.words == words)
        part.ours = ours
        return part

    def hold(self, voice: bool = False) -> None:
        """`voice`: because they speak, and not because they are at the key or
        in the box."""
        self._by_voice = voice and (self._by_voice or not self.held)
        self.held = True
        if self.run is not None:
            self.run.desktop.hold(voice=voice)

    def go_on(self) -> None:
        if self._writing():
            self.hold()  # hyprfall's keys would go into their box
            return
        self.held = False
        if self.run is not None:
            self.run.desktop.go_on()


class Talk:
    def __init__(
        self,
        cfg: Config,
        *,
        speech=None,
        capture=None,
        make_backend=None,
        make_monitor=None,
        make_conversation=None,
        screen=None,
        trace=None,
        config_path: Path | None = None,
    ):
        self.cfg = cfg
        self.words = Words(pick_language(cfg.stt_language))
        self.screen = screen or ui.Screen()
        self.control = Control(self)
        self.overlay = Overlay(self.control.to_overlay)
        self.overlay.style = settings.style(cfg)
        self.overlay.stay = cfg.talk_answers_stay
        self.overlay.on_dismissed = lambda: None
        self.overlay.on_typing = self._typing
        self.knowledge = Knowledge()
        self.knowledge.on_change = self._new_facts
        self.history: deque[dict] = deque(maxlen=HISTORY)
        self.problems: dict[str, str] = {}
        self.past: list[prompt.Past] = []
        self._config_path = config_path or config.CONFIG_PATHS[0]
        self._speech, self._speech_ready = speech, speech is not None
        self._capture = capture
        self._make_backend, self._make_monitor = make_backend, make_monitor
        self._make_conversation = make_conversation or self._new_conversation
        self._trace = trace or (lambda line: None)
        self._claude = ""
        self._folder = Path(cfg.data_dir).expanduser() / "talk"
        self._home = self._folder / "empty"  # where Claude Code starts: nothing to find there
        self._conversation: claude.Conversation | None = None
        self._notes: list[str] = []  # what Claude has to know with the next request
        self._apps: list[str] = []
        self._job: Job | None = None
        self._question: asyncio.Future | None = None
        self._question_text = ""
        self._hearing = ""  # listening | thinking
        self._voice = False  # somebody speaks beside the running request, which goes on
        self._begun = float("-inf")  # when somebody began to speak, until it is clear what that means
        self._patience: asyncio.TimerHandle | None = None  # until it goes on although they still speak
        self._beside: Job | None = None  # the request that ran when somebody last began to speak
        self._last: Job | None = None  # the one that ended last
        self._refused: deque[float] = deque(maxlen=2)  # when something without the name was not for hyprfall
        self._unshown: Result | None = None  # how a request went that ended while they were speaking
        self._pressed: View | None = None  # the screen when the key went down
        self._ahead: tuple[float, asyncio.Task | None] = (0.0, None)  # the picture for words still to come
        self._looking = 0  # pictures being taken right now, without a note on them
        self._request_looks = False  # the same by the running request, until it says that it works
        self._held_note: tuple | None = None  # the note that is shown right after
        self._key_down = False
        self._learning: asyncio.Future | None = None
        self._recorder: mic.Recorder | None = None  # for one recording, while the microphone is not on anyway
        self._download: list | None = None  # [speech model, how much of it is there]
        self._ending = False
        self._saving = asyncio.Lock()
        self._muted_file = self._folder / "muted"  # still muted after the next login
        self.muted = self._muted_file.exists()
        self._heard_state = ("", False)  # the ear's troubles and whether it is open, as last told
        self._closes: asyncio.TimerHandle | None = None
        self._demo: asyncio.Task | None = None
        self._demo_shows = ""
        self._mic = ("off", "")
        self._stream: mic.Stream | None = None
        self._tasks: dict[str, asyncio.Task] = {}
        self._loose: set[asyncio.Task] = set()
        self.ear = Ear(
            self,
            names=self._names(),
            rate=mic.RATE,
            pause_ms=cfg.talk_pause_ms,
            on_called=self._called,
            on_early=self._early,
            on_said=self._said,
            on_nothing=self._nothing,
            quick=lambda words: (found := self._quick(words)) is not None and found.harmless,
            bare=lambda words: self._job is not None and interject.stops(words, named=False),
            on_pause=self._pausing,
            turns=lambda words: self._listens_in() and not self._crowded and interject.turns(words),
            aside=self._speaks_up,
            idle=self._idle,
            on_aside=self._aside,
            on_voice=self._speaks,
        )

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        """For the ear: whatever model is set right now."""
        if self._speech is None:  # still loading, or `problems` says why there is none
            return ""
        try:
            text = await self._speech.transcribe(pcm, rate)
        except Exception as exc:  # whatever the model runs into, they have to see that it did not hear them
            traceback.print_exc()
            self._problem("speech", self.words("failed", why=exc))
            raise local_speech.LocalSpeechError(str(exc)) from exc
        if self._speech_ready and "speech" in self.problems:
            self._problem("speech")
        return text

    # --- setting up

    def _set_up(self) -> None:
        self._claude = claude.find_claude() or ""
        if not self._claude:
            self._problem("claude", claude.NOT_FOUND)
        self._home.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self._capture is None:
            from ..capture.linux import GrimBackend

            self._capture = GrimBackend(self.cfg.exclude_bundle_ids)
        open_windows.hide(self.cfg.exclude_bundle_ids)
        if self._make_backend is None:
            from ..act.linux import WaylandBackend

            self._make_backend = WaylandBackend
        if self._make_monitor is None:
            from ..act.interrupt import UserInputMonitor

            self._make_monitor = UserInputMonitor

    def _new_conversation(self) -> claude.Conversation:
        if not self._claude:
            raise claude.AgentError(claude.NOT_FOUND)
        argv = claude.command(
            self._claude,
            model=self.cfg.talk_model,
            effort=self.cfg.talk_effort,
            system=prompt.system(self.cfg.talk_instructions, desk.PROMPT, self._facts()),
        )
        return claude.Conversation(argv, claude.child_env(self._claude), str(self._home))

    def _facts(self) -> str:
        return self.knowledge.text if self.cfg.talk_desk_knowledge else ""

    def _new_facts(self) -> None:
        """Their Hyprland config has changed: a new conversation knows the new one."""
        if self.cfg.talk_desk_knowledge:
            self._renew()

    def _names(self) -> list[str]:
        return [*wake_words(self.cfg.talk_name), *self.cfg.talk_name_variants]

    def _problem(self, what: str, why: str = "") -> None:
        """Something is missing (or, with "", is there again)."""
        if why:
            if self.problems.get(what) != why:
                log(why)
            self.problems[what] = why
        else:
            self.problems.pop(what, None)
        self.control.changed()

    def _go(self, name: str, part: Callable[[], Awaitable[None]]) -> None:
        """Run a lasting part of the service, in place of the one before."""
        self._end(name)
        self._tasks[name] = asyncio.create_task(self._keep(name, part))

    async def _keep(self, name: str, part: Callable[[], Awaitable[None]]) -> None:
        """Until it is over. A part that breaks says so and starts again:
        hyprfall would only look as if it was there without it."""
        while True:
            try:
                return await part()
            except (OSError, hypr.HyprlandError) as exc:  # Hyprland is busy while monitors come and go
                why = str(exc)
            except Exception as exc:
                traceback.print_exc()
                why = f"{type(exc).__name__}: {exc}"
            self._problem(name, why)
            await asyncio.sleep(RETRY_S)
            self._problem(name)

    def _end(self, name: str) -> None:
        if (task := self._tasks.pop(name, None)) is not None:
            task.cancel()
            self._later(_over(task))
            self._problem(name)

    def _later(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._loose.add(task)
        task.add_done_callback(self._loose.discard)
        return task

    # --- the service

    async def serve(self) -> None:
        """Until cancelled or Hyprland ends."""
        self._set_up()
        with only_one(self._folder):
            await self.control.start()
            try:
                self._go("speech", self._load_speech)
                self._go("key", self._keys)
                self._go("facts", self.knowledge.run)
                self._go("esc", EscKey(self.overlay).run)
                self._go("tidy", self._tidy)
                self._go("alive", self._alive)
                self._listen_as_set()
                await until_hyprland_ends()
            finally:
                self._ending = True
                for name in list(self._tasks):
                    self._end(name)
                await self.stop(OVER)
                if self._conversation is not None:
                    await self._conversation.close()
                while self._loose:
                    await asyncio.wait(self._loose)
                await self.control.stop()

    async def once(self, said: str) -> Result:
        """One typed request, without key and microphone."""
        self._set_up()
        try:
            if (found := self._quick(said)) is not None:
                result = await self._quickly(said, found)
                if self._job is None:
                    return result
                await self._job.task  # Claude tries it
                if not self.history:  # it took the words as meant for somebody else
                    return Result(said, "", True, ignored=True)
                last = self.history[0]
                return Result(said, last["text"], last["ok"])
            return await self._do(Job(said))
        finally:
            self._ending = True
            self._end("tidy")
            if self._conversation is not None:
                await self._conversation.close()

    async def _load_speech(self) -> None:
        spec = speech_spec(self.cfg)
        self._speech_ready = False
        self.control.changed()
        try:
            speech = local_speech.LocalTranscription(spec, self.cfg.stt_language)
            await speech.warm()
        except Exception as exc:  # a broken model file fails in ways of its own
            if not isinstance(exc, local_speech.LocalSpeechError):
                traceback.print_exc()
            self._problem("speech", f"{spec}: {exc}")
            return
        self._speech, self._speech_ready = speech, True
        self._problem("speech")
        log(f"ready: {self.how_to()}")
        if not self.control.in_bar:
            self._note(self.words("ready", how=self.how_to()), ui.GREEN, 5)

    def how_to(self) -> str:
        cfg = self.cfg
        key = self.words.combo(cfg.talk_hotkey) if cfg.talk_hotkey and "key" not in self.problems else ""
        return how_to(self.words, cfg.talk_name if cfg.talk_always_listen else "", key)

    async def _keys(self) -> None:
        """Every press of the key, as long as one is set."""
        self._problem("key")
        combo = self.cfg.talk_hotkey
        if not combo:
            return
        try:
            hotkey = Hotkey(combo)
            async for pressed in hotkey.presses():
                if pressed and self._speech_ready:
                    await self._press(hotkey)
        except HotkeyError as exc:
            name = "key_taken" if exc.kind == "taken" else "key_unknown"
            text = self.words(name, key=combo) if exc.kind in ("taken", "unknown") else str(exc)
            self._problem("key", text)
            await self.screen.message(text, urgent=True)

    async def _tidy(self) -> None:
        """Keep one Claude Code ready, and end conversations that are over."""
        self._apps = self._apps or await asyncio.to_thread(_app_names)
        if self.cfg.talk_desk_knowledge:
            await self.knowledge.ready(2.0)
        while True:
            c = self._conversation
            if self._job is None and self._claude and (c is None or self._is_over(c)):
                try:
                    await self._fresh_conversation()
                except claude.AgentError as exc:
                    self._problem("claude", str(exc))
            if self._listening and time.monotonic() - self.ear.fed_at > 3:
                self._unheard()
            await asyncio.sleep(10)

    async def _alive(self) -> None:
        """A microphone that stops delivering says nothing about it. The bar
        must not go on looking as if somebody could be heard."""
        while True:
            now = (self._trouble(), self.ear.is_open)
            if now[0] == "no sound" and not self._key_down:
                self._unheard()  # also what was only begun: what comes later may be said to somebody else
            if now != self._heard_state:
                self._heard_state = now
                self.control.changed()
            await asyncio.sleep(ALIVE_EVERY_S)

    def _trouble(self) -> str:
        return self.ear.deaf if self._streaming or self._recorder is not None else ""

    def _open_for(self, seconds: float) -> None:
        """What they say next needs no name, and the bar shows for how long."""
        self.ear.open_for(seconds)
        if self._closes is not None:
            self._closes.cancel()
        self._closes = asyncio.get_running_loop().call_later(seconds + 0.02, self.control.changed)
        self.control.changed()

    def _renew(self) -> None:
        """The next request begins a conversation with a new Claude Code."""
        if self._conversation is None:
            return
        if self._job is None:
            old, self._conversation = self._conversation, None
            self._later(old.close())
            self._go("tidy", self._tidy)
        else:
            self._conversation.pictures = MAX_PICTURES + 1

    def _ready_again(self) -> None:
        """The next request finds a Claude Code that is up already."""
        if self._ending or self._job is not None or not self._claude:
            return
        if (c := self._conversation) is not None and self._is_over(c):
            self._go("tidy", self._tidy)

    def _is_over(self, c: claude.Conversation) -> bool:
        idle = time.monotonic() - c.used_at
        memory = self.cfg.talk_memory_minutes * 60
        return not c.alive or c.pictures > MAX_PICTURES or idle > STALE_S or c.messages > 0 and idle > memory

    async def _fresh_conversation(self) -> claude.Conversation:
        old, self._conversation = self._conversation, self._make_conversation()
        if old is not None:
            self._later(old.close())
        await self._conversation.start()
        self._problem("claude")
        return self._conversation

    # --- the microphone

    def _listen_as_set(self) -> None:
        if self.cfg.talk_always_listen and not self.muted:
            self._stream = mic.Stream(
                self._from_stream, self._mic_is, wanted=self.cfg.talk_microphone, in_calls=self.cfg.talk_in_calls
            )
            self._go("microphone", self._stream.run)
        else:
            self._stream = None
            self._end("microphone")
            self.ear.close()
            self._mic_is("off", "")

    def mute(self, on: bool) -> None:
        """The microphone off, or on again. The key still works: whoever holds
        it wants to be heard."""
        if on == self.muted:
            return
        self.muted = on
        if on and self._listening:
            self._unheard()
        self._listen_as_set()
        self.control.changed()
        if on:  # last: it is off also if this cannot be written
            self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._muted_file.touch()
        else:
            self._muted_file.unlink(missing_ok=True)

    def _from_stream(self, pcm: bytes) -> None:
        if self._recorder is None:  # else the ear would get everything twice
            self.ear.feed(pcm)

    def _mic_is(self, state: str, detail: str) -> None:
        if (state, detail) != self._mic:
            went_off = self._mic[0] == "on" and state != "on"
            self._mic = (state, detail)
            if state == "on":
                self.ear.expect()
            log(f"microphone: {state}{f' ({detail})' if detail else ''}")
            if went_off and self._recorder is None:
                self._unheard()
            self.control.changed()

    def _unheard(self) -> None:
        """The microphone is gone, and with it the rest of what was being said."""
        heard = self._hearing or self._voice
        self.ear.forget()
        if heard:
            self._nothing()

    @asynccontextmanager
    async def _microphone(self):
        """The microphone for one recording. MicError if there is none."""
        if self._streaming:
            yield
            return
        recorder = self._recorder = mic.Recorder(self.cfg.talk_microphone, self.ear.feed)
        try:
            await recorder.start()
            self.ear.expect()
            yield
        finally:
            try:
                await recorder.stop(0)
            finally:
                self._recorder = None

    @property
    def _streaming(self) -> bool:
        return self._stream is not None and self._mic[0] == "on"

    def level(self) -> float:
        """How well a voice stands out right now, 0 to 1."""
        return round(self.ear.level, 2) if self._streaming or self._key_down else 0.0

    @property
    def _listening(self) -> bool:
        """Whether somebody is being heard by the microphone that is always on."""
        return (self._hearing == "listening" or self._voice) and not self._key_down

    def _called(self) -> None:
        """The name, a correction, or a voice within the time after an answer."""
        if not self._speech_ready or hypr.locked():
            self.ear.forget()
            return
        if self._learning is not None:
            return
        self._hears("listening", self.words("listening"), ui.GREEN)
        self._patience = asyncio.get_running_loop().call_later(HOLD_S, self._long_enough)
        if self._job is not None:
            self._job.hold(voice=True)

    def _long_enough(self) -> None:
        """They speak on and on and nobody has heard the name: it may be to
        somebody else. The request goes on, and gets their words in the end."""
        job = self._job
        if job is None or job.draft or self._key_down or self.ear.named:
            return
        self._hearing, self._voice = "", True
        self._tell_speaking()
        if job.run is not None:
            job.run.desktop.void = True  # it looks first: they can have done something themselves meanwhile
        job.go_on()
        self.control.changed()

    def _pausing(self) -> None:
        """They may be done, and it may have been for hyprfall. Claude's picture
        can be taken while the last words are still becoming text."""
        if self._job is None and self._question is None and self._learning is None and not self._key_down:
            self._ahead = time.monotonic(), self._later(self._view(clear=True))

    def _early(self, words: str, named: bool) -> None:
        """What they have said so far. Claude can have it already, as long as
        it does nothing with it."""
        if is_stop(words) or self._question is not None or self._learning is not None:
            return
        if not named and self._went_with(self._beside, words):
            return
        if self._job is not None and self._job.draft:
            self._job.rephrase(words)
            self._retitle(self._job)
        elif self._job is None and self._quick(words) is None and not interject.waits(words):
            self._begin(
                Job(words, unsure=not named, draft=True, writing=self._writes, unread=self._outlived),
                self._pressed if self._key_down else None,
            )

    def _said(self, words: str, named: bool) -> None:
        self._hears("")
        if self._learning is not None:
            if not self._learning.done():
                self._learning.set_result(self.ear.last_text)
            self._carry_on()
        elif words and not named and self._went_with(self._beside, words):
            _in_between(words, "over with the request")
            self._carry_on()
        elif words:
            if named:
                self._later(self._box_away())
            self._take(words, unsure=not named, unread=self._outlived)
            if named or not self._listens_in():  # else they are heard anyway, and a phone call must not hold it up
                self._wait_for_more()
        else:  # only the name: what do they want?
            self._open_for(AFTER_NAME_S)
            self._state_note(self.words("listening"), ui.GREEN, AFTER_NAME_S)
            self._carry_on()

    def _wait_for_more(self) -> None:
        """ "... and then log in", after a moment's thought."""
        if self._streaming and self._job is not None:
            self._open_for(min(MORE_S, self.cfg.talk_followup_s))

    def _nothing(self) -> None:
        self._hears("")
        self._clear()
        self._carry_on()

    def _carry_on(self) -> None:
        """Nobody wanted anything after all."""
        if (job := self._job) is None:
            return
        if job.draft:  # begun with words that turned out to be none
            self._later(self.stop(OVER))
        elif job.held:
            job.go_on()

    def _hears(self, phase: str, note: str = "", color: str = "") -> None:
        self._hearing, self._voice, self._begun = phase, False, float("-inf")
        self._tell_speaking()
        if self._patience is not None:
            self._patience.cancel()
            self._patience = None
        if note:
            self._state_note(note, color, MAX_SPEECH_S)
        if not phase and (result := self._unshown) is not None:  # now that they are silent
            self._unshown = None
            self._later(self._show(result))
        if phase:
            self.control.changed()
        else:  # what becomes of their words is clear in a moment: the bar goes from one to the other
            asyncio.get_running_loop().call_soon(self.control.changed)

    # --- said without the name, beside a request

    def _listens_in(self) -> bool:
        """Whether what is said without the name is wanted too: a request runs
        that is surely theirs, and the words can belong to nothing else."""
        job = self._job
        if job is None or job.draft or job.stopped or not job.meant or not self.cfg.talk_interject:
            return False
        busy = self._question is not None or self._learning is not None or self._key_down
        return not busy and self._speech_ready and not hypr.locked()

    def _speaks_up(self) -> bool:
        """Somebody begins to speak. Whether that is an aside, should it have
        no name in it."""
        self._beside = None if self._job is None or self._job.stopped else self._job
        if not self._crowded:
            self._begun = time.monotonic()
            self._tell_speaking()
            asyncio.get_running_loop().call_later(BEGINS_S + 0.02, self._tell_speaking)
        return self._listens_in()

    def _speaks(self, on: bool) -> None:
        """They are speaking beside the request, or have stopped."""
        self._voice = on and not self._crowded
        self._tell_speaking()
        self._work_note()
        self.control.changed()

    def _tell_speaking(self) -> None:
        """A step that cannot be taken back waits a moment for somebody who is
        speaking: it can be a "no"."""
        if self._job is not None and self._job.run is not None:
            begins = time.monotonic() < self._begun + BEGINS_S
            self._job.run.desktop.speaking = self._voice or begins

    def _idle(self, words: str) -> bool:
        """Whether that changes nothing. While the request only waits, "okay"
        does: they may have said "warte mal kurz" before."""
        job = self._job
        waits = job is not None and job.run is not None and job.run.desktop.lingers
        return interject.idle(words) and not (words and waits)

    @property
    def _outlived(self) -> bool:
        """What they are saying began beside a request that is over by now."""
        return self._beside is not None and self._beside is not self._job

    def _went_with(self, job: Job | None, words: str) -> bool:
        """Whether what was said without the name beside this request is over
        with it: they have stopped it since, or it gave up and is to be the
        last. With the name somewhere in it, it is something else they want,
        and a stop is never too late."""
        over = job is not None and (job.stopped or job.gave_up)
        return over and not is_stop(words) and not has_name(words, self._names())

    @property
    def _crowded(self) -> bool:
        """People talk to each other here: Claude was not meant twice in a row."""
        return len(self._refused) == 2 and time.monotonic() - self._refused[0] < CROWDED_S

    def _aside(self, words: str, crowded: bool) -> None:
        """All of what somebody has said beside a request. If that has ended
        meanwhile it is what they want next, as in the time after an answer.
        What people say to each other never begins a request."""
        job, beside = self._job, self._beside or self._job or self._last  # somebody may have begun again since
        if self._went_with(beside, words):
            _in_between(words, "over with the request")
            return
        crowded = (crowded or self._crowded) and not has_name(words, self._names())
        if crowded and not (job or beside).crowded:  # once, or a film would fill the journal
            (job or beside).crowded = True
            _in_between(words, "without the name, people are talking")
        if job is not None:
            self._add(job, words, unsure=True, later=crowded)
        elif not crowded:
            _in_between(words, "the next request")
            self._take(words, unsure=True, unread=True)
            self._wait_for_more()

    def _judged(self, job: Job, words: str, ours: bool) -> None:
        """Claude has seen such words and knows whether they were for it."""
        among_others = job.judge(words, ours).later
        if ours or not among_others:
            _in_between(words, "taken" if ours else "not for it")
        if not ours:
            if not interject.idle(words):  # an "okay" says nothing about who is talking
                self._refused.append(time.monotonic())
            if self._crowded:
                self.ear.for_others()
            return
        self._refused.clear()
        self.ear.for_us()
        self._retitle(job)
        if among_others:  # nobody could say so before
            self._heard(job)

    async def learn(self) -> str:
        """How speech-to-text writes the next thing they say."""
        if self._learning is not None or not self._speech_ready:
            return ""
        self._learning = asyncio.get_running_loop().create_future()
        try:
            async with self._microphone(), asyncio.timeout(10):
                self.ear.open_for(8)
                return await self._learning
        except TimeoutError:
            return ""
        except mic.MicError as exc:
            raise RuntimeError(self._mic_problem(exc)) from None
        finally:
            self._learning = None
            self.ear.close()

    # --- the key

    async def _press(self, hotkey: Hotkey) -> None:
        """From the key going down until the words are on their way."""
        if hypr.locked():
            return
        self._end_demo()
        self._key_down, self._pressed, running, heard = True, None, self._job, False
        self._beside = running
        if running is not None:
            running.hold()
        try:
            self.screen.clear()  # an older note, for the picture
            await self.overlay.hide()
            looking = self._later(self._view())
            self.ear.record()
            async with self._microphone():
                self._pressed = await looking
                self.overlay.unhide()
                self._hears("listening", self.words("listening"), ui.GREEN)
                held = await hotkey.released(MAX_SPEECH_S)
                if self.ear.quiet_ms < TAIL_MS:
                    await asyncio.sleep(TAIL_MS / 1000)
            if held < SHORT_PRESS_S:
                self.ear.forget()
                text = self.words("hold", key=self.words.combo(hotkey.combo))
                if running is not None and self._job is running:
                    text = self.words("stopped")
                    await self.stop(STOPPED)
                elif self.overlay.connected:
                    self.type_in()
                    return
                self._note(text, ui.GREY, 3)
                return
            self._hears("thinking", self.words("thinking"), ui.BLUE)
            words, heard = await self.ear.recorded(), True
            self._clear()
            if words:
                await self._box_away()
                view = None if self._job else without_popup(self._pressed, await self._view())
                self._take(words, view=view, unread=self._outlived)
            else:
                self._note(self.words("nothing"), ui.RED, 5)
        except mic.MicError as exc:
            await self._show(Result("", self._mic_problem(exc), False))
        except (HotkeyError, local_speech.LocalSpeechError, OSError) as exc:
            await self._show(Result("", self.words("failed", why=exc), False))
        finally:
            if not heard:
                self.ear.forget()
            self._key_down, self._pressed = False, None
            self._hears("")
            if self._job is not None and self._job.held:
                self._carry_on()

    def _mic_problem(self, exc: mic.MicError) -> str:
        kinds = {"none": self.words("no_mic"), "in_call": self.words("in_call", why=exc)}
        return kinds.get(exc.kind) or self.words("failed", why=exc)

    async def _view(self, clear: bool = False) -> View | None:
        """What the user has in front of them now; None if that fails, and the
        request itself looks again and says why."""
        try:
            return await self._look(clear)
        except (OSError, RuntimeError):
            return None

    async def _look(self, clear: bool = True) -> View:
        """`clear`: without hyprfall's own note on it. Its text and drawings
        never are."""
        self._looking += 1
        try:
            if clear and not self.control.in_bar:
                self.screen.clear()
                await asyncio.sleep(0.03)
            await self.overlay.hide()
            return await asyncio.to_thread(look_at, self._capture, self.cfg)
        finally:
            self._looking -= 1
            if not self._looking:
                self.overlay.unhide()
            if (note := self._held_note) is not None:
                self._note(*note)
            elif clear and self._hearing == "listening":
                self._state_note(self.words("listening"), ui.GREEN, MAX_SPEECH_S)

    # --- what they want

    def type_in(self) -> None:
        """Open the box for writing instead of speaking."""
        if self.overlay.connected and not hypr.locked():
            self.overlay.input(True)

    def _writes(self) -> bool:
        return self.overlay.typing

    def _meant(self, job: Job) -> None:
        """Claude takes the words as meant for it: they wait for the box no longer."""
        job.meant = True
        job.hand_over()
        if job.past_box:
            job.past_box = False
            self._later(self._box_away())

    async def _box_away(self) -> None:
        """They have spoken instead: the keyboard goes back to their app."""
        if self.overlay.typing:
            self.overlay.input(False)
            end = time.monotonic() + BOX_GOES_S
            while self.overlay.typing and time.monotonic() < end:
                await asyncio.sleep(0.01)

    def _typing(self, on: bool) -> None:
        """Their keys belong to the box for as long as they write there."""
        if self._job is not None and on:
            self._job.hold()
        elif not on and not self._hearing:
            self._carry_on()

    async def reset(self) -> None:
        """Forget everything that was said."""
        await self.stop(OVER)
        self.history.clear()
        self.past, self._notes = [], []
        self.overlay.clear()
        self._renew()
        self.control.changed()

    async def _forget(self) -> None:
        await self.reset()
        self._tell(self.words("forgotten"), ui.GREY, 3)

    def say(self, words: str) -> None:
        """A request written in the window. It is about what is behind it."""
        if words.strip():
            _step_aside()
            self._take(" ".join(words.split()))

    def _take(self, words: str, *, unsure: bool = False, view: View | None = None, unread: bool = False) -> None:
        """These are the words. `unread`: said before what is up now was there."""
        job, text = self._job, plain(words).replace("'", "")
        beside = job is not None and not job.draft  # one runs, and these are not its first words
        stops = interject.stops(words, named=not unsure) if beside else is_stop(words)
        if _FORGET.fullmatch(text) and not (beside and unsure):  # they may have said that to somebody else
            self._later(self._forget())
        elif stops:  # also as the answer to a question: "nein, stopp" is more than a no
            self._later(self._stop_said())
        elif self._question is not None and (_YES.match(text) or _NO.match(text)):
            fine = _FINE.sub("", text)
            yes = _YES.match(text) is not None and _YET.search(fine) is None and not interject.turns(fine)
            more = _ALSO.search(text) if yes else not only_no(_THANKS.sub("", text))
            self.answer(yes)
            if more and job is not None:  # after a yes it must not keep that step from running
                self._add(job, words, unsure or yes, later=yes)
        elif not beside and self.overlay.showing and _AWAY.fullmatch(text):
            self._later(self._put_away())
        elif beside:
            nothing = unsure and self._question is None and self._idle(words)
            self.answer(False)
            if nothing:
                _in_between(words, "nothing to do")
                self._work_note()
            else:
                self._add(job, words, unsure)
        elif job is not None:
            job.settle(words)
            self._retitle(job)
        elif hypr.locked():
            pass
        elif interject.waits(words):  # nothing runs that could, so they need a moment themselves
            if self._streaming:
                self._open_for(self.cfg.talk_followup_s)
        elif (found := self._quick(words)) is not None and not (unsure and _elsewhere(words, found)):
            self._later(self._quickly(words, found, unsure, unread))
        else:
            self._begin(Job(words, unsure=unsure, writing=self._writes, unread=unread), view)

    def _add(self, job: Job, words: str, unsure: bool, later: bool = False) -> None:
        """More words for the request that is running."""
        job.add(words, unsure, later)
        self._retitle(job)
        if not unsure:
            _in_between(words, "taken")
        if not later:
            self._heard(job)

    def _heard(self, job: Job) -> None:
        """They see for a moment that their words have arrived."""

        def tell() -> None:
            self._work_note()
            self.control.changed()

        job.heard_at = time.monotonic()
        tell()
        asyncio.get_running_loop().call_later(HEARD_S + 0.02, tell)

    def _retitle(self, job: Job) -> None:
        """The answer stands under all of their words."""
        if job.run is not None and not job.run.over:
            self.overlay.begin(job.said, _screen_name(job.run.desktop))

    def _quick(self, words: str) -> Quick | None:
        found = quick(words) if self.cfg.talk_quick else None
        if found is not None and found.desk and (kind := desk.kind(found.desk)):
            if consent.must_ask(getattr(self.cfg, f"talk_ask_{kind}"), kind, found.desk, [words]):
                return None  # they want to be asked: Claude's way does that
        return found

    async def _stop_said(self) -> None:
        self._wait_for_more()  # at once: what they want instead can come before it has stopped
        self.overlay.clear()
        await self.stop(STOPPED)
        self.answer(False)  # to the question of a step that ran without a request
        self._tell(self.words("stopped"), ui.GREY, 3)

    async def _put_away(self) -> None:
        await self.stop(OVER)
        self.overlay.clear()

    def _end_demo(self) -> None:
        if self._demo is not None:
            self._demo.cancel()

    def _begin(self, job: Job, view: View | None) -> None:
        self._end_demo()
        self._job = job
        if self._hearing or self._key_down:  # they are speaking already
            job.hold(voice=not self._key_down)
        job.task = asyncio.create_task(self._work(job, view))
        job.task.add_done_callback(_report)
        self.control.changed()

    async def stop(self, reason: str) -> bool:
        """End the running request, or the demo. Whether there was a request."""
        self._end_demo()
        job = self._job
        if job is None or job.task is None or job.task.done():
            return False
        job.kill.trigger(reason)
        job.go_on()
        job.certain.set()
        await asyncio.wait([job.task], timeout=5)
        return True

    async def _work(self, job: Job, view: View | None) -> None:
        """Do it, then show how it went."""
        result = Result(job.said, "", False, OVER)
        try:
            result = await self._do(job, view)
            await job.certain.wait()
            job.gave_up = job.unread and not result.ok and not job.stopped
        finally:
            self._last = job
            if self._job is job:
                self._job = None
            self.overlay.finish()
            self.control.changed()
        self._ready_again()
        self.overlay.unhide()
        if result.reason == OVER or result.ignored:
            if not self._hearing:  # else they are saying the next thing already
                self._clear()
            self._go_on_after(job)
            return
        # Never the words themselves: this ends up in the system's journal.
        waited = {k: max(0.0, v - job.certain_at) for k, v in result.timings.items()}
        looks = job.run.looks if job.run is not None else 0
        seen = self._conversation.pictures if self._conversation is not None else 0
        log(
            f"{len(result.said.split())} words, {_times(waited) or result.reason or 'failed'}"
            f" ({looks} answers, {seen} pictures so far)"
        )
        steps = job.run.desktop.done if job.run is not None else []
        drew, wrote = (job.run.drew, "\n\n".join(job.run.answer)) if job.run is not None else ([], "")
        self._remember(result, steps, waited, drew, wrote)
        self._go_on_after(job)
        if not self.overlay.used and self._job is None:
            self._sweep(job.unread)
        if self._hearing:
            self._unshown = result
        else:
            await self._show(result)
        if self._streaming and result.reason != ESCAPE and not job.gave_up and self.cfg.talk_followup_s > 0:
            self._open_for(self.cfg.talk_followup_s)

    def _go_on_after(self, job: Job) -> None:
        """What they have said and Claude has not got to is the next request,
        everything as surely meant as it was. Unless they have stopped it: then
        only what they have said since. And after a request that gave up and had
        begun like that itself only what has the name in it, for with a film
        that would go on for ever."""
        said = [*job.left, *job.late]
        left = [part for part in said if not (part[1] and self._went_with(job, part[0]))]
        if job.stopped:
            left = job.late
        for part in said:
            _in_between(part[0], "the next request" if part in left else "over with the request")
        if not left or self._ending:
            return
        (words, unsure), *more = left
        if not more:
            self._take(words, unsure=unsure, unread=True)
        elif not hypr.locked():
            job = Job(words, unsure=unsure, writing=self._writes, unread=True)
            for words, unsure in more:
                job.add(words, unsure)
            self._begin(job, None)

    def _remember(
        self,
        result: Result,
        steps: list[str],
        waited: dict[str, float],
        drew: list[str] = (),
        wrote: str = "",
        quick: bool = False,
    ) -> None:
        now, outcome = time.monotonic(), result.text or result.reason
        if drew and result.shown:
            outcome = wrote or "It was shown to them on the screen."  # they may want the next step
        self.past.append(prompt.Past(result.said, outcome, [*steps, *drew], now, quick))
        kept = [p for p in self.past if not p.quick][-PAST:]  # "louder", five times, pushes nothing out
        kept += [p for p in self.past if p.quick][-2:]
        self.past = [p for p in self.past if p in kept]
        entry = {"at": time.time(), "said": result.said, "text": result.text, "ok": result.ok, "steps": steps[-30:]}
        self.history.appendleft({**entry, "seconds": round(waited.get("done", 0.0), 1)})
        self.control.changed()

    async def _show(self, result: Result) -> None:
        self._clear()
        if result.reason in (ESCAPE, STOPPED):
            self._tell(self.words("stopped"), ui.GREY, 3)
            return
        problem = not result.ok and not result.reason
        if self.cfg.talk_overlay and self.overlay.connected:
            if not result.shown:
                self.overlay.toast(result.text, "problem" if problem else "ok", 12 if problem else 5)
            return
        wanted = self.cfg.talk_messages
        if wanted == "all" or wanted == "problems" and problem:
            await self.screen.message(result.text, urgent=problem)
        elif self.cfg.talk_notes:
            self._note(result.text, ui.RED if problem else ui.GREEN, 6)

    def _note(self, text: str, color: str, seconds: float) -> None:
        looks = self._looking or self._request_looks
        self._held_note = (text, color, seconds) if looks else None
        if self.cfg.talk_notes and not looks:
            self.screen.note(text, color, seconds)

    def _state_note(self, text: str, color: str, seconds: float) -> None:
        """What the bar shows, for a desktop where it does not."""
        if not self.control.in_bar:
            self._note(text, color, seconds)

    def _work_note(self) -> None:
        """How it is with the request that is running. While they speak to it
        another note is up, or a picture is taken for them."""
        if (job := self._job) is None or self._hearing or self._key_down:
            return
        if self._voice:
            self._state_note(self.words("listening"), ui.GREEN, MAX_SPEECH_S)
        elif seconds := job.just_heard:
            self._state_note(self.words("heard"), ui.GREEN, seconds)
        else:
            self._state_note(self.words("working", said=job.said), ui.BLUE, 30)

    def _is_looking(self) -> None:
        """The request that is running looks at the screen: no note on it now."""
        self._request_looks = True
        self.screen.clear()

    def _has_looked(self) -> None:
        self._request_looks = False
        if (note := self._held_note) is not None:
            self._note(*note)

    def _tell(self, text: str, color: str, seconds: float) -> None:
        """Something short they have to know, under the bar if that is possible."""
        if self.cfg.talk_overlay and self.overlay.connected:
            self.overlay.toast(text, "problem" if color == ui.RED else "plain", seconds)
        else:
            self._note(text, color, seconds)

    def _draws(self, job: Job, kind: str, at: tuple[float, ...], text: str) -> None:
        """An answer or a mark of this request, as Claude writes it."""
        if not self.cfg.talk_overlay or not self.overlay.connected:
            return  # the answer comes as a message at the end
        if job.run is not None:
            self.overlay.move(_screen_name(job.run.desktop))  # it may work on another monitor by now
        if kind == "clear":
            self.overlay.clear()
        elif kind == "part" and not text:
            self.overlay.cut_off()
        elif kind in ("show", "part"):
            self.overlay.say(text, part=kind == "part")
        else:
            self.overlay.mark(kind, *at, text=text)

    def _clear(self) -> None:
        self._held_note = None
        self.screen.clear()

    def _sweep(self, unread: bool) -> None:
        """A request has shown nothing: what is still up was about something
        else. If they cannot have read that yet, or want to close everything
        themselves, only the marks go."""
        self.overlay.clear(unread=unread or self.cfg.talk_answers_stay == "until_closed")

    async def _quickly(self, said: str, found: Quick, unsure: bool = False, unread: bool = False) -> Result:
        """Without Claude."""
        self._end_demo()
        t0 = time.monotonic()
        if found.program:
            why = await asyncio.to_thread(run_program, found.program)
            result = Result(said, self.words("failed", why=why) if why else "", not why)
        elif found.desk:
            outcome = await desk.run(found.desk, said=said, unsure=unsure)
            if outcome.problem and self._job is None:  # a misheard name: Claude may know what they meant
                self._notes.append(f"hyprfall tried `desk {found.desk}` for this at once: {outcome.problem}")
                self._begin(Job(said, unsure=unsure, writing=self._writes, unread=unread), None)
                return Result(said, "", False)
            result = Result(said, outcome.problem or "", not outcome.problem)
        else:
            result = await self._one_step(said, found)
        if result.ok:
            self._notes.append(f"They said {said!r} since, and hyprfall did it at once: {found.what}")
        waited = {"done": time.monotonic() - t0}
        log(f"{len(said.split())} words, at once, {_times(waited)}")
        self._remember(result, [found.what], waited, quick=True)
        self._sweep(unread)  # first: what went wrong is shown there too
        self.overlay.unhide()
        if not result.ok:
            await self._show(result)
        if self._streaming and self.cfg.talk_followup_s > 0:
            self._open_for(self.cfg.talk_followup_s)
        return result

    async def _one_step(self, said: str, found: Quick) -> Result:
        job = Job(said)
        await self._box_away()
        try:
            with acting():
                view = await asyncio.to_thread(look_at, self._capture, self.cfg)
                async with _Hands(self, job, view) as desktop:
                    step = found.step
                    if step.line in ("up", "down"):
                        x, y, dy = _middle(desktop, step.line)
                        step = replace(step, line=f"scroll {x} {y} 0 {dy}")
                    why = await desktop.run(step)
        except (AgentActing, OSError, RuntimeError) as exc:
            why = str(exc)
        return Result(said, self.words("failed", why=why) if why else self.words("done"), not why)

    # --- one request

    async def _do(self, job: Job, view: View | None = None) -> Result:
        """`view`: the screen as it was when they said it; None looks now."""
        try:
            if hypr.locked():
                return Result(job.said, self.words("locked"), False)
            with acting():
                conversation, notes = await self._conversation_now()
                (at, looking), self._ahead = self._ahead, (0.0, None)
                if view is None and looking is not None and time.monotonic() - at < AHEAD_S:
                    view = await looking
                if view is None:
                    view = await self._look()
                self.overlay.begin(job.said, _screen_name(view))
                if self.cfg.talk_desk_knowledge:
                    notes = [*notes, await asyncio.to_thread(self.knowledge.live)]
                async with _Hands(self, job, view) as desktop:
                    run = Run(
                        job.first,
                        conversation,
                        desktop,
                        notes=notes,
                        unsure=job.unsure,
                        max_seconds=self.cfg.talk_max_seconds,
                        earlier=self._earlier(job.first),
                        meant=lambda: self._meant(job),
                        judged=lambda words, ours: self._judged(job, words, ours),
                    )
                    job.attach(run)
                    self._tell_speaking()
                    self._retitle(job)
                    self._works(job)
                    result = await run.go()
        except claude.AgentError as exc:
            own = exc.kind in ("signed_out", "stuck", "too_long")
            text = self.words(exc.kind) if own else self.words("failed", why=str(exc)[:300])
            return Result(job.said, text, False)
        except (AgentActing, OSError, RuntimeError) as exc:
            return Result(job.said, self.words("failed", why=exc), False)
        except Exception as exc:  # a mistake in here: the user hears of it, the journal has the rest
            traceback.print_exc()
            return Result(job.said, self.words("failed", why=type(exc).__name__), False)
        if result.reason == OVER:
            self._notes.append(TAKEN_BACK)
        elif result.reason:
            reasons = {TOOK_OVER: self.words("took_over")}
            reasons[TIMED_OUT] = self.words("timeout", seconds=round(self.cfg.talk_max_seconds))
            result.text = reasons.get(result.reason, self.words("stopped"))
            ran = "; ".join(desktop.done[-6:]) or "nothing"
            self._notes.append(f"They stopped the last request ({result.reason}). Run until then: {ran}.")
        elif not result.text and not result.ignored:
            result.text = self.words("done")
        return result

    def _rests(self) -> None:
        """It only waits for something: they may see everything again."""
        self._has_looked()
        self.overlay.unhide()

    def _works(self, job: Job) -> None:
        """Claude has its picture. The rest of the time they see what this
        request has put up."""
        self._has_looked()
        if not job.held:
            self.overlay.unhide("" if self.overlay.used else "input")
            self._work_note()

    async def _conversation_now(self) -> tuple[claude.Conversation, list[str]]:
        """The one that is going on, else a new one, and what it has to know."""
        c = self._conversation
        if c is None or self._is_over(c):
            c = await self._fresh_conversation()
        notes, self._notes = self._notes, []
        if c.messages == 0:
            notes = [n for n in notes if n != TAKEN_BACK]  # this one has never heard those words
            if not self._apps:
                self._apps = await asyncio.to_thread(_app_names)
            recent = time.monotonic() - self.cfg.talk_memory_minutes * 60

            def told(p: prompt.Past) -> bool:  # one of the notes says it already
                return p.quick and any(repr(p.said) in note for note in notes)

            opening = prompt.opening(self._apps, [p for p in self.past if p.at >= recent and not told(p)])
            notes = [opening, *notes] if opening else notes
        await c.start()
        return c, notes

    def _earlier(self, said: str) -> list[str]:
        """What they said before, if these words only make sense with it."""
        if not self.past or time.monotonic() - self.past[-1].at > self.cfg.talk_memory_minutes * 60:
            return []
        last = self.past[-1]
        if consent.goes_on(said):
            return [last.said, last.outcome]
        return [last.said] if last.outcome.rstrip().endswith("?") else []

    def gate(self) -> SafetyGate:
        """The gate as the config sets it. It judges by its rules alone: no
        second model is asked."""
        cfg = self.cfg
        return SafetyGate(
            None,
            threshold=cfg.risk_threshold,
            mode=cfg.risk_check,
            confirmations=cfg.confirmations,
            platform="linux",
            fast_path=cfg.risk_fast_path,
        )

    # --- questions

    async def confirm(self, cmd: Command, verdict: Verdict, on: str, kill: KillSwitch) -> bool:
        self._end_demo()
        self._has_looked()
        self.overlay.unhide()
        secret = "credentials" in verdict.reason or "payment" in verdict.reason
        self._question_text = self.words.question(cmd, on, secret=secret)
        self._question = asyncio.get_running_loop().create_future()
        self.control.changed()
        if self._streaming:
            self._open_for(ui.ASK_TIMEOUT_S)  # "ja" will do
        asking = asyncio.create_task(
            self.screen.ask(self.words("ask_title"), self._question_text, self.words("yes"), self.words("no"))
        )
        try:
            while not asking.done() and not self._question.done() and not kill.stopped:
                await asyncio.wait([asking, self._question], timeout=0.1, return_when=asyncio.FIRST_COMPLETED)
            if kill.stopped:
                return False
            return self._question.result() if self._question.done() else asking.result()
        finally:
            self._question, self._question_text = None, ""
            self.ear.close()
            if kill.reason == STOPPED:
                self._wait_for_more()
            self.control.changed()
            if not asking.done():
                asking.cancel()
            await _over(asking)

    async def review(self, text: str, seconds: float) -> bool:
        """Count down before something is sent or deleted. Cancelled when they
        stop it."""
        self._has_looked()
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self._tell(f"{text}  ·  {math.ceil(left)}", ui.GREY, left + 0.3)
            await asyncio.sleep(left % 1 or 1)
        return True

    def answer(self, yes: bool) -> None:
        """The user's answer to the open question, from the window or by voice."""
        if self._question is not None and not self._question.done():
            self._question.set_result(yes)
            self._later(self._box_away())  # they have decided: nothing waits for the box any more
        if self._job is not None:
            self._job.go_on()

    # --- for the settings window

    def indicator(self) -> str:
        """What the bar shows. Never "ready" when nothing can be heard."""
        if self._ending:
            return "off"
        if self._demo_shows:
            return self._demo_shows
        if self._question is not None:
            return "asking"
        if self._hearing:
            return "deaf" if self._hearing == "listening" and self._trouble() else self._hearing
        if self._job is not None and not (self._job.held and self._job.draft):
            if self._voice and not self._trouble():
                return "listening"
            return "heard" if self._job.just_heard else "working"
        if self.problems:
            return "problem"
        if not self._speech_ready:
            return "starting"
        if self.muted:
            return "muted"
        if self.cfg.talk_always_listen and self._mic[0] == "off":
            return "starting"  # it is only just being switched on
        if self.cfg.talk_always_listen and (not self._streaming or self._trouble()):
            return "deaf"
        return "ready"

    def brief(self) -> dict:
        """For the bar: only what it shows, as it gets every change at once."""
        return {
            "indicator": self.indicator(),
            "open": self._streaming and self.ear.is_open,
            "muted": self.muted,
            "said": self._job.said[:200] if self._job is not None else "",
            "busy": self._job is not None and not self._job.draft,  # whatever it shows, there is something to stop
            "question": self._question_text,
            "microphone": [self._mic[0], self._trouble() or self._mic[1]],
            "problems": list(self.problems.values()),
            "language": self.words.language,
            "name": self.cfg.talk_name if self.cfg.talk_always_listen else "",
            "key": self.words.combo(self.cfg.talk_hotkey) if self.cfg.talk_hotkey else "",
        }

    def demo(self) -> None:
        """Show what it looks like, without the screen and the microphone."""
        if self._demo is not None or self._job is not None:
            return
        if not self.overlay.connected:
            raise RuntimeError(self.words("no_overlay"))

        def shows(indicator: str) -> None:
            self._demo_shows = indicator
            self.control.changed()

        async def run() -> None:
            try:
                await demo(self.overlay, shows, self.words)
            finally:
                self._demo = None
                self.overlay.clear()
                shows("")

        self._demo = self._later(run())

    async def bar(self, action: str) -> dict:
        """The symbol in the top bar: put it there, take it out, is it there."""
        if action not in ("install", "remove", "status"):
            raise ValueError(action)
        if action != "status":
            await asyncio.to_thread(bar.install if action == "install" else bar.remove, self.words.language)
        return {"available": bar.available(), "installed": bar.installed()}

    def state(self) -> dict:
        phase = self._hearing or ("working" if self._job is not None and not self._job.held else "ready")
        if self._question is not None:
            phase = "asking"
        elif phase == "ready" and self.problems:
            phase = "problem"
        elif phase == "ready" and not self._speech_ready:
            phase = "starting"
        return {
            "version": __version__,
            "language": self.words.language,
            "phase": phase,
            "indicator": self.indicator(),
            "muted": self.muted,
            "said": self._job.said if self._job is not None else "",
            "question": self._question_text,
            "microphone": list(self._mic),
            "silent": bool(self._trouble()),
            "problems": list(self.problems.values()),
            "history": list(self.history),
            "download": self._download,
            "settings": {s.key: getattr(self.cfg, s.key) for s in settings.ALL},
            "key": self.words.combo(self.cfg.talk_hotkey) if self.cfg.talk_hotkey else "",
            "config": str(self._config_path),
        }

    async def choices(self) -> dict:
        """What can be picked right now: it changes with what is plugged in."""
        try:
            microphones = await mic.microphones()
        except (mic.MicError, OSError, ValueError):
            microphones = []
        try:
            monitors = [[n, str(m.get("description") or m.get("name"))] for n, m in enumerate(hypr.monitors(), 1)]
        except hypr.HyprlandError:
            monitors = []
        schema = [
            {"key": s.key, "kind": s.kind, "page": s.page, "group": s.group, "options": list(s.options)}
            | {"low": s.low, "high": s.high, "step": s.step}
            for s in settings.ALL
        ]
        speech = [
            [spec, local_speech.installed(spec), round(sum(size for _, size, _ in model.files.values()) / 1e6)]
            for spec, model in local_speech.MODELS.items()
        ]
        return {"microphones": microphones, "monitors": monitors, "speech": speech, "settings": schema}

    async def download(self, spec: str) -> None:
        """Get a speech model they picked, then use it."""
        if spec not in local_speech.MODELS or self._download is not None:
            raise ValueError(spec)
        loop, shown = asyncio.get_running_loop(), [0.0]
        self._download = [spec, 0.0]
        self.control.changed()

        def there(part: float) -> None:
            if self._download is not None:  # it may come after the last byte
                self._download = [spec, part]
                self.control.changed()

        def progress(part: float) -> None:  # from the thread that loads it
            if self._ending:
                raise local_speech.LocalSpeechError("stopped")
            if part - shown[0] >= 0.01:
                shown[0] = part
                loop.call_soon_threadsafe(there, round(part, 2))

        try:
            await asyncio.to_thread(local_speech.install, spec, progress)
        finally:
            self._download = None
            self.control.changed()
        await self.set("stt", spec)

    async def set(self, key: str, value):
        """Save one setting and go by it from now on."""
        value = settings.check(key, value)
        if key == "talk_hotkey" and value:
            try:
                Hotkey(value)
            except HotkeyError:
                raise ValueError(self.words("key_unknown", key=value)) from None
        if key == "stt" and (why := local_speech.problem(value)):
            raise ValueError(why)
        async with self._saving:
            await asyncio.to_thread(settings.write, self._config_path, key, value)
        setattr(self.cfg, key, value)
        self._apply(key)
        self.control.changed()
        return value

    def _apply(self, key: str) -> None:
        cfg = self.cfg
        if key == "talk_hotkey":
            self._go("key", self._keys)
        elif key in ("talk_name", "talk_name_variants"):
            self.ear.names = self._names()
        elif key == "talk_pause_ms":
            self.ear.pause_ms = cfg.talk_pause_ms
        elif key == "talk_always_listen":
            self._listen_as_set()
        elif key in ("talk_microphone", "talk_in_calls"):
            if self._stream is not None:
                self._stream.choose(cfg.talk_microphone, cfg.talk_in_calls)
        elif key in ("stt", "stt_language"):
            self.words = Words(pick_language(cfg.stt_language))
            self._go("speech", self._load_speech)
        elif key in ("talk_model", "talk_effort", "talk_instructions", "talk_desk_knowledge"):
            self._renew()
        elif key == "talk_overlay" and not cfg.talk_overlay:
            self.overlay.clear()
        elif key in ("talk_text_color", "talk_text_background"):
            self.overlay.style = settings.style(cfg)
        elif key == "talk_answers_stay":
            self.overlay.stay = cfg.talk_answers_stay
        elif key == "exclude_bundle_ids":
            self._capture = None
            self._set_up()


class _Hands:
    """The desktop for one request, and everything about it put back afterwards."""

    def __init__(self, talk: Talk, job: Job, view: View):
        self._talk, self._job, self._view = talk, job, view
        self._backend = self._monitor = self._desktop = None

    async def __aenter__(self) -> Desktop:
        talk, job, cfg = self._talk, self._job, self._talk.cfg
        self._backend = talk._make_backend()
        self._backend.glide = cfg.talk_mouse_speed
        try:
            monitor = self._monitor = talk._make_monitor(job.kill)
            desktop = self._desktop = Desktop(
                display=self._view.display,
                screen=talk._capture,
                backend=self._backend,
                confirm=lambda cmd, verdict, on: talk.confirm(cmd, verdict, on, job.kill),
                clear=talk._is_looking,
                working=lambda: talk._works(job),
                resting=talk._rests,
                hide=talk.overlay.hide,
                draw=lambda kind, at, text: talk._draws(job, kind, at, text),
                review_s=cfg.talk_review_s,
                review=talk.review,
                announce=talk.words.review,
                # The run knows best which words count as a yes: Claude may take several at once, and not all are.
                desk=lambda what: desk.run(what, said=job.run.said, unsure=not job.named, named=job.named),
                trace=talk._trace,
                max_edge=max(self._view.image.size),
                gate=talk.gate(),
                killswitch=job.kill,
                asks={kind: getattr(cfg, f"talk_ask_{kind}") for kind in consent.KINDS},
                stops_on_touch=cfg.talk_takeover == "stop",
                where=lambda window: where(window, cfg),
                draws=lambda: cfg.talk_overlay and talk.overlay.connected,
            )
            desktop.words = [job.said]
            desktop.early = cfg.talk_early and job.draft and not job.unsure
            desktop.saw(self._view)
            await asyncio.to_thread(monitor.start)
            if monitor.error:  # without it Esc could not stop anything
                raise RuntimeError(monitor.error)
            desktop.watch(monitor)
            return desktop
        except BaseException:
            await self.__aexit__()
            raise

    async def __aexit__(self, *exc) -> None:
        if self._desktop is not None:
            self._desktop.stop(ENDED)
            self._desktop.executor.release_all()
        if not self._talk._hearing:
            self._talk._clear()
        self._talk._has_looked()
        if self._monitor is not None:
            await asyncio.to_thread(self._monitor.stop)
        self._backend.close()


def _middle(desktop: Desktop, way: str) -> tuple[int, int, int]:
    """Where to scroll, and how far: the middle of the window in front."""
    frame = desktop.frame
    x, y, height = frame.width // 2, frame.height // 2, frame.height
    try:
        window = hypr.active_window() or {}
        k = frame.width / desktop.display.width_pt
        (left, top), (w, h) = window["at"], window["size"]
        x = min(frame.width - 1, max(0, round((left - desktop.display.x + w / 2) * k)))
        y = min(frame.height - 1, max(0, round((top - desktop.display.y + h / 2) * k)))
        height = h * k
    except (KeyError, TypeError, ValueError, hypr.HyprlandError):
        pass
    far = max(100, round(height * 0.7))
    return x, y, far if way == "down" else -far


def _elsewhere(words: str, found: Quick) -> bool:
    """Without the name, "mach das Fenster zu" may be about the one in the
    wall and "mach den Ton aus" about the television."""
    return found.desk in ("close", "lock") or "set-mute" in found.program and len(words.split()) > 2


def _screen_name(view: View | Desktop) -> str:
    try:
        return next((m["name"] for m in hypr.monitors() if m["id"] == view.display.display_id), "")
    except hypr.HyprlandError:
        return ""


def _step_aside() -> None:
    try:
        if (hypr.active_window() or {}).get("class") == APP_ID:
            others = [w for w in hypr.visible_windows() if w.get("class") != APP_ID]
            if others:
                hypr.focus_window(min(others, key=lambda w: w.get("focusHistoryID", 0))["address"])
    except hypr.HyprlandError:
        pass


def _app_names() -> list[str]:
    from ..act.open_linux import installed_apps

    return sorted({a.name for a in installed_apps().values()}, key=str.lower)[:MAX_APPS]


async def _over(task: asyncio.Task | None) -> None:
    """Wait for `task`, whatever becomes of it. Cancelling the caller still
    cancels the caller, and leaves `task` alone."""
    if task is not None:
        await asyncio.wait([task])
        if not task.cancelled():
            task.exception()  # looked at, so asyncio does not report it


def _report(task: asyncio.Task) -> None:
    """A part of the service that breaks must not do so in silence."""
    if not task.cancelled() and (exc := task.exception()) is not None:
        traceback.print_exception(exc)


def _times(waited: dict[str, float]) -> str:
    return ", ".join(f"{k} {v:.2f} s" for k, v in waited.items())


def _in_between(words: str, became: str) -> None:
    """What became of something said while a request was running. The journal
    gets the number of words, never the words."""
    log(f"said in between: {len(words.split())} words, {became}")


def log(text: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


def complain(found: list[str]) -> None:
    """Started at login there is no terminal to read why nothing happens."""
    if not sys.stdout.isatty() and hypr.available():
        asyncio.run(ui.Screen().message("hyprfall talk: " + " ".join(found), urgent=True))


async def main(cfg: Config, say: str | None = None, config_path: Path | None = None) -> int:
    # Typed in a terminal, the steps show there. The service writes none down.
    trace = (lambda line: print(f"  {line}", file=sys.stderr)) if say is not None else None
    talk = Talk(cfg, trace=trace, config_path=config_path)
    loop, task = asyncio.get_running_loop(), asyncio.current_task()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, task.cancel)
    try:
        if say is not None:
            result = await talk.once(say)
            talk.screen.clear()
            print(result.text)
            return 0 if result.ok else 1
        await talk.serve()
    except asyncio.CancelledError:
        pass
    return 0
