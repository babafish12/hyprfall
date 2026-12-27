"""`freefall talk`: what runs in the background and brings the parts together.

Two ways to speak: hold the key, or say the name (listen.py). Either way the
words become text on this computer and one request runs at a time. Said while
one runs, they belong to it. While somebody still speaks, everything waits.

Claude hears the words as soon as there is a pause, before it is certain that
this was all. Nothing is clicked until it is: if they go on, that answer is
thrown away.
"""

from __future__ import annotations

import asyncio
import fcntl
import re
import signal
import sys
import time
import traceback
from collections import deque
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Awaitable, Callable

from .. import __version__, config
from .. import _hyprland as hypr
from ..audio import linux as mic
from ..audio import local_speech
from ..audio.utterance import is_stop
from ..commands import Command
from ..config import Config
from ..safety.acting import AgentActing, acting
from ..safety.gate import SafetyGate, Verdict
from ..safety.killswitch import KillSwitch
from . import agent as claude
from . import consent, prompt, settings
from . import screen as ui
from .control import Control
from .desktop import ESCAPE, TOOK_OVER, Desktop, View, look_at, where, without_popup
from .hotkey import Hotkey, HotkeyError, until_hyprland_ends
from .launch import APP_ID
from .listen import AFTER_NAME_S, Ear
from .quick import Quick, plain, quick, run_program
from .run import TIMED_OUT, Result, Run
from .texts import how_to
from .words import Words, pick_language

SHORT_PRESS_S = 0.25
MAX_SPEECH_S = 90.0
TAIL_MS = 150  # people let go of the key while the last word still sounds
RETRY_S = 3.0  # until a part that broke starts again
MORE_S = 4.0  # how long after their words more of them counts without the name
HISTORY = 50
PAST = 3
AHEAD_S = 1.0  # how old a picture taken in advance may be
MAX_APPS = 150
MAX_PICTURES = 45  # then a conversation starts anew, with a short memory of the last one
STALE_S = 7200.0  # an idle Claude Code that old is replaced: it may be a version behind
STOPPED = "the user said stop"
OVER = "the request is over"
_YES = re.compile(
    r"(?:ja+|jo|jap|klar|sicher|okay|ok|genau|gerne|yes|yeah|yep|sure)(?: .{0,30})?\Z|mach(?: das| es)?\Z|do it\Z"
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
        return ["freefall talk needs Linux with a running Hyprland session."]
    return []


def problems(cfg: Config, *, voice: bool = True) -> list[str]:
    """What keeps `freefall talk` from working here, each with the way out."""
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
    """Two of them would both hear the key and both act on it."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(folder / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SetupError("freefall talk is running already") from None
        yield


class Job:
    """A request, from its first words on. Its Run comes once everything
    around it is set up; until then the words can still change."""

    def __init__(self, said: str, *, unsure: bool = False, draft: bool = False):
        self.said, self.unsure = said, unsure
        self.kill = KillSwitch()
        self.run: Run | None = None
        self.late: list[str] = []  # said in the moment it ended
        self.task: asyncio.Task | None = None
        self.held = draft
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

    def attach(self, run: Run) -> None:
        self.run = run
        if self.held:
            run.desktop.hold()

    def rephrase(self, words: str) -> None:
        """This is what they have said so far."""
        if plain(words) != plain(self.said):
            self.said = words
            if self.run is not None:
                self.run.restate(words)

    def settle(self, words: str) -> None:
        """This is all of it."""
        self.rephrase(words)
        self._sure()
        self.go_on()

    def add(self, words: str, unsure: bool = False) -> None:
        if self.run is not None and self.run.over:
            self.late.append(words)
            return
        self.said = f"{self.said}. {words}"
        if self.run is not None:
            self.run.add(words, unsure)
        self.go_on()

    def hold(self) -> None:
        self.held = True
        if self.run is not None:
            self.run.desktop.hold()

    def go_on(self) -> None:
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
        self._pressed: View | None = None  # the screen when the key went down
        self._ahead: tuple[float, asyncio.Task | None] = (0.0, None)  # the picture for words still to come
        self._looking = 0  # pictures being taken right now, without a note on them
        self._held_note: tuple | None = None  # the note that is shown right after
        self._key_down = False
        self._learning: asyncio.Future | None = None
        self._recorder: mic.Recorder | None = None  # for one recording, while the microphone is not on anyway
        self._download: list | None = None  # [speech model, how much of it is there]
        self._ending = False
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
            quick=lambda words: self._quick(words) is not None,
            bare=lambda words: self._job is not None and is_stop(words),
            on_pause=self._pausing,
        )

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        """For the ear: whatever model is set right now."""
        return await self._speech.transcribe(pcm, rate)

    # --- setting up

    def _set_up(self) -> None:
        self._claude = claude.find_claude() or ""
        if not self._claude:
            self._problem("claude", claude.NOT_FOUND)
        self._home.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self._capture is None:
            from ..capture.linux import GrimBackend

            self._capture = GrimBackend(self.cfg.exclude_bundle_ids)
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
            system=prompt.system(self.cfg.talk_instructions),
        )
        return claude.Conversation(argv, claude.child_env(self._claude), str(self._home))

    def _names(self) -> list[str]:
        return [self.cfg.talk_name, *self.cfg.talk_name_variants]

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
        freefall would only look as if it was there without it."""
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
                self._go("tidy", self._tidy)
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
        if (found := quick(said)) is not None and self.cfg.talk_quick:
            return await self._quickly(said, found)
        job = Job(said)
        try:
            return await self._do(job)
        finally:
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
        while True:
            c = self._conversation
            if self._job is None and self._claude and (c is None or self._is_over(c)):
                try:
                    await self._fresh_conversation()
                except claude.AgentError as exc:
                    self._problem("claude", str(exc))
            if self._hearing == "listening" and not self._key_down and time.monotonic() - self.ear.fed_at > 3:
                self._unheard()
            await asyncio.sleep(10)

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
        if self.cfg.talk_always_listen:
            self._stream = mic.Stream(
                self._from_stream, self._mic_is, wanted=self.cfg.talk_microphone, in_calls=self.cfg.talk_in_calls
            )
            self._go("microphone", self._stream.run)
        else:
            self._stream = None
            self._end("microphone")
            self.ear.close()
            self._mic_is("off", "")

    def _from_stream(self, pcm: bytes) -> None:
        if self._recorder is None:  # else the ear would get everything twice
            self.ear.feed(pcm)

    def _mic_is(self, state: str, detail: str) -> None:
        if (state, detail) != self._mic:
            went_off = self._mic[0] == "on" and state != "on"
            self._mic = (state, detail)
            log(f"microphone: {state}{f' ({detail})' if detail else ''}")
            if went_off and self._recorder is None:
                self._unheard()
            self.control.changed()

    def _unheard(self) -> None:
        """The microphone is gone, and with it the rest of what was being said."""
        self.ear.forget()
        if self._hearing:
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

    def _called(self) -> None:
        """The name, or a voice within the time after an answer."""
        if not self._speech_ready or hypr.locked():
            self.ear.forget()
            return
        if self._job is not None:
            self._job.hold()
        if self._learning is None:
            self._hears("listening", self.words("listening"), ui.GREEN)

    def _pausing(self) -> None:
        """They may be done, and it may have been for freefall. Claude's picture
        can be taken while the last words are still becoming text."""
        if self._job is None and self._question is None and self._learning is None and not self._key_down:
            self._ahead = time.monotonic(), self._later(self._view(clear=True))

    def _early(self, words: str, named: bool) -> None:
        """What they have said so far. Claude can have it already, as long as
        it does nothing with it."""
        if is_stop(words) or self._question is not None or self._learning is not None:
            return
        if self._job is not None and self._job.draft:
            self._job.rephrase(words)
        elif self._job is None and self._quick(words) is None:
            self._begin(Job(words, unsure=not named, draft=True), self._pressed if self._key_down else None)

    def _said(self, words: str, named: bool) -> None:
        self._hears("")
        if self._learning is not None:
            if not self._learning.done():
                self._learning.set_result(self.ear.last_text)
        elif words:
            self._take(words, unsure=not named)
            if self._streaming and self._job is not None:  # "... and then log in", after a moment's thought
                self.ear.open_for(min(MORE_S, self.cfg.talk_followup_s))
        else:  # only the name: what do they want?
            self._note(self.words("listening"), ui.GREEN, AFTER_NAME_S)
            self._carry_on()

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
        else:
            job.go_on()

    def _hears(self, phase: str, note: str = "", color: str = "") -> None:
        self._hearing = phase
        if note:
            self._note(note, color, MAX_SPEECH_S)
        self.control.changed()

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
        self._key_down, self._pressed, running = True, None, self._job
        if running is not None:
            running.hold()
        try:
            self.screen.clear()  # an older note, for the picture
            looking = self._later(self._view())
            self.ear.record()
            async with self._microphone():
                self._pressed = await looking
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
                self._note(text, ui.GREY, 3)
                return
            self._hears("thinking", self.words("thinking"), ui.BLUE)
            words = await self.ear.recorded()
            self._clear()
            if words:
                self._take(words, view=None if self._job else without_popup(self._pressed, await self._view()))
            else:
                self._note(self.words("nothing"), ui.RED, 5)
        except mic.MicError as exc:
            await self._show(Result("", self._mic_problem(exc), False))
        except (HotkeyError, local_speech.LocalSpeechError, OSError) as exc:
            await self._show(Result("", self.words("failed", why=exc), False))
        finally:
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
        """`clear`: without freefall's own note on it."""
        if not clear:
            return await asyncio.to_thread(look_at, self._capture, self.cfg)
        self._looking += 1
        try:
            self.screen.clear()
            await asyncio.sleep(0.03)
            return await asyncio.to_thread(look_at, self._capture, self.cfg)
        finally:
            self._looking -= 1
            if (note := self._held_note) is not None:
                self._note(*note)
            elif self._hearing == "listening":
                self._note(self.words("listening"), ui.GREEN, MAX_SPEECH_S)

    # --- what they want

    def say(self, words: str) -> None:
        """A request written in the window. It is about what is behind it."""
        if words.strip():
            _step_aside()
            self._take(" ".join(words.split()))

    def _take(self, words: str, *, unsure: bool = False, view: View | None = None) -> None:
        """These are the words."""
        job, text = self._job, plain(words).replace("'", "")
        if self._question is not None and (_YES.match(text) or _NO.match(text)):
            self.answer(bool(_YES.match(text)))
        elif is_stop(words):
            self._later(self._stop_said())
        elif job is not None and job.draft:
            job.settle(words)
        elif job is not None:
            self.answer(False)
            job.add(words, unsure)
        elif hypr.locked():
            pass
        elif (found := self._quick(words)) is not None:
            self._later(self._quickly(words, found))
        else:
            self._begin(Job(words, unsure=unsure), view)

    def _quick(self, words: str) -> Quick | None:
        return quick(words) if self.cfg.talk_quick else None

    async def _stop_said(self) -> None:
        await self.stop(STOPPED)
        self._note(self.words("stopped"), ui.GREY, 3)

    def _begin(self, job: Job, view: View | None) -> None:
        self._job = job
        job.task = asyncio.create_task(self._work(job, view))
        job.task.add_done_callback(_report)
        self.control.changed()

    async def stop(self, reason: str) -> bool:
        """End the running request. Whether there was one."""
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
        finally:
            if self._job is job:
                self._job = None
            self.control.changed()
        if result.reason == OVER or result.ignored:
            self._nothing()
            self._too_late_for(job)
            return
        # Never the words themselves: this ends up in the system's journal.
        waited = {k: max(0.0, v - job.certain_at) for k, v in result.timings.items()}
        log(f"{len(result.said.split())} words, {_times(waited) or result.reason or 'failed'}")
        steps = job.run.desktop.done if job.run is not None else []
        self._remember(result, steps, waited)
        self._too_late_for(job)
        if not self._hearing and self._job is None:
            await self._show(result)
        if self._streaming and result.reason != ESCAPE and self.cfg.talk_followup_s > 0:
            self.ear.open_for(self.cfg.talk_followup_s)

    def _too_late_for(self, job: Job) -> None:
        """What they said while it was ending is the next request."""
        if job.late and self._job is None:
            self._take(" ".join(job.late))

    def _remember(self, result: Result, steps: list[str], waited: dict[str, float]) -> None:
        now, outcome = time.monotonic(), result.text or result.reason
        self.past = [*self.past, prompt.Past(result.said, outcome, steps, now)][-PAST:]
        entry = {"at": time.time(), "said": result.said, "text": result.text, "ok": result.ok, "steps": steps[-30:]}
        self.history.appendleft({**entry, "seconds": round(waited.get("done", 0.0), 1)})
        self.control.changed()

    async def _show(self, result: Result) -> None:
        self._clear()
        if result.reason in (ESCAPE, STOPPED):
            self._note(self.words("stopped"), ui.GREY, 3)
            return
        problem = not result.ok and not result.reason
        wanted = self.cfg.talk_messages
        if wanted == "all" or wanted == "problems" and problem:
            await self.screen.message(result.text, urgent=problem)
        elif self.cfg.talk_notes:
            self._note(result.text, ui.RED if problem else ui.GREEN, 6)

    def _note(self, text: str, color: str, seconds: float) -> None:
        self._held_note = (text, color, seconds) if self._looking else None
        if self.cfg.talk_notes and not self._looking:
            self.screen.note(text, color, seconds)

    def _clear(self) -> None:
        self._held_note = None
        self.screen.clear()

    async def _quickly(self, said: str, found: Quick) -> Result:
        """Without Claude."""
        t0 = time.monotonic()
        if found.program:
            why = await asyncio.to_thread(run_program, found.program)
            result = Result(said, self.words("failed", why=why) if why else "", not why)
        else:
            result = await self._one_step(said, found)
        if result.ok:
            self._notes.append(f"They said {said!r} since, and freefall did it at once: {found.what}")
        waited = {"done": time.monotonic() - t0}
        log(f"{len(said.split())} words, at once, {_times(waited)}")
        self._remember(result, [found.what], waited)
        if not result.ok:
            await self._show(result)
        if self._streaming and self.cfg.talk_followup_s > 0:
            self.ear.open_for(self.cfg.talk_followup_s)
        return result

    async def _one_step(self, said: str, found: Quick) -> Result:
        job = Job(said)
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
                async with _Hands(self, job, view) as desktop:
                    run = Run(
                        job.said,
                        conversation,
                        desktop,
                        notes=notes,
                        unsure=job.unsure,
                        max_seconds=self.cfg.talk_max_seconds,
                        earlier=self._earlier(job.said),
                    )
                    job.attach(run)
                    self._works(job)
                    result = await run.go()
        except claude.AgentError as exc:
            text = self.words("signed_out") if exc.kind == "signed_out" else self.words("failed", why=str(exc)[:300])
            return Result(job.said, text, False)
        except (AgentActing, OSError, RuntimeError) as exc:
            return Result(job.said, self.words("failed", why=exc), False)
        except Exception as exc:  # a mistake in here: the user hears of it, the journal has the rest
            traceback.print_exc()
            return Result(job.said, self.words("failed", why=type(exc).__name__), False)
        if result.reason == OVER:
            self._notes.append("Forget their last words, they took them back. Nothing of it was run.")
        elif result.reason:
            reasons = {TOOK_OVER: self.words("took_over")}
            reasons[TIMED_OUT] = self.words("timeout", seconds=round(self.cfg.talk_max_seconds))
            result.text = reasons.get(result.reason, self.words("stopped"))
            ran = "; ".join(desktop.done[-6:]) or "nothing"
            self._notes.append(f"They stopped the last request ({result.reason}). Run until then: {ran}.")
        elif not result.text and not result.ignored:
            result.text = self.words("done")
        return result

    def _works(self, job: Job) -> None:
        if not job.held:
            self._note(self.words("working", said=job.said), ui.BLUE, 30)

    async def _conversation_now(self) -> tuple[claude.Conversation, list[str]]:
        """The one that is going on, else a new one, and what it has to know."""
        c = self._conversation
        if c is None or self._is_over(c):
            c = await self._fresh_conversation()
        notes, self._notes = self._notes, []
        if c.messages == 0:
            if not self._apps:
                self._apps = await asyncio.to_thread(_app_names)
            recent = time.monotonic() - self.cfg.talk_memory_minutes * 60
            opening = prompt.opening(self._apps, [p for p in self.past if p.at >= recent])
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
        secret = "credentials" in verdict.reason or "payment" in verdict.reason
        self._question_text = self.words.question(cmd, on, secret=secret)
        self._question = asyncio.get_running_loop().create_future()
        self.control.changed()
        if self._streaming:
            self.ear.open_for(ui.ASK_TIMEOUT_S)  # "ja" will do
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
            self.control.changed()
            if not asking.done():
                asking.cancel()
            await _over(asking)

    def answer(self, yes: bool) -> None:
        """The user's answer to the open question, from the window or by voice."""
        if self._question is not None and not self._question.done():
            self._question.set_result(yes)
        if self._job is not None:
            self._job.go_on()

    # --- for the settings window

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
            "said": self._job.said if self._job is not None else "",
            "question": self._question_text,
            "microphone": list(self._mic),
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
        elif key in ("talk_model", "talk_effort", "talk_instructions"):
            if self._conversation is not None and self._job is None:
                old, self._conversation = self._conversation, None
                self._later(old.close())
                self._go("tidy", self._tidy)
            elif self._conversation is not None:
                self._conversation.pictures = MAX_PICTURES + 1  # a new one after this request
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
        try:
            monitor = self._monitor = talk._make_monitor(job.kill)
            desktop = self._desktop = Desktop(
                display=self._view.display,
                screen=talk._capture,
                backend=self._backend,
                confirm=lambda cmd, verdict, on: talk.confirm(cmd, verdict, on, job.kill),
                clear=talk.screen.clear,
                working=lambda: talk._works(job),
                trace=talk._trace,
                max_edge=max(self._view.image.size),
                gate=talk.gate(),
                killswitch=job.kill,
                asks={kind: getattr(cfg, f"talk_ask_{kind}") for kind in consent.KINDS},
                stops_on_touch=cfg.talk_takeover == "stop",
                where=lambda window: where(window, cfg),
            )
            desktop.words = [job.said]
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
            self._desktop.stop(OVER)
            self._desktop.executor.release_all()
        if not self._talk._hearing:
            self._talk.screen.clear()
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


def log(text: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


def complain(found: list[str]) -> None:
    """Started at login there is no terminal to read why nothing happens."""
    if not sys.stdout.isatty() and hypr.available():
        asyncio.run(ui.Screen().message("freefall talk: " + " ".join(found), urgent=True))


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
