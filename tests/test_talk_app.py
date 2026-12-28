"""`hyprfall talk`, the service: from what is said or pressed to what runs, and
back to the user."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import brain_host
from talk_fakes import Claude, Voice, buzz, hear, silence

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from PIL import Image

    from freefall import _hyprland as hypr
    from freefall.audio.linux import MicError
    from freefall.capture import displays
    from freefall.config import Config
    from freefall.safety.acting import acting
    from freefall.talk import agent, app, desktop, hotkey, quick, run
    from freefall.talk.desktop import KEY_ESCAPE
    from freefall.talk.launch import APP_ID
    from freefall.talk.quick import Quick
    from freefall.types import DisplayGeometry

    DISPLAY = DisplayGeometry(display_id=0, x=0, y=0, width_pt=100, height_pt=50, scale=1.0, is_main=True)


# --- the key


@pytest.mark.parametrize(
    "combo, expected",
    [("SUPER + SPACE", (64, "SPACE")), ("ctrl+alt+t", (12, "T")), ("F9", (0, "F9"))],
)
def test_a_key_combination_is_read_like_hyprland_does(combo, expected):
    assert hotkey.parse(combo) == expected


@pytest.mark.parametrize("combo", ["", "SUPER +", "HYPER + A", "SUPER + NOKEY"])
def test_an_unknown_key_combination_is_refused(combo, monkeypatch):
    monkeypatch.setattr(hotkey, "user_keymap", lambda: None)
    with pytest.raises(hotkey.HotkeyError):
        hotkey.Hotkey(combo)


@pytest.fixture
def compositor(monkeypatch, tmp_path):
    """Hyprland's bindings and its event socket."""
    state = {"binds": [], "lua": []}

    def lua(code):
        state["lua"].append(code)
        if code.startswith("hl.bind("):
            state["binds"].append({"modmask": 64, "key": "SPACE", "submap": "", "description": hotkey.EVENT})
        elif code.startswith("hl.unbind("):
            state["binds"].clear()

    monkeypatch.setattr(hypr, "lua", lua)
    monkeypatch.setattr(hypr, "query", lambda what: list(state["binds"]))
    monkeypatch.chdir(tmp_path)  # a socket's path may have 108 characters, a relative one always fits
    monkeypatch.setattr(hypr, "instance_dir", lambda env=None: Path())
    return state


def test_a_key_the_user_has_bound_is_left_alone(compositor):
    compositor["binds"] = [{"modmask": 64, "key": "Space", "submap": "", "description": "menu"}]
    with pytest.raises(hotkey.HotkeyError) as exc:
        hotkey.Hotkey("SUPER + SPACE").bind()
    assert exc.value.kind == "taken" and not compositor["lua"]


def test_the_key_is_bound_again_after_a_reload_and_gone_at_the_end(compositor):
    async def go():
        lines = ["workspace>>2", "custom>>other", "custom>>hyprfall-talk", "configreloaded>>", "custom>>hyprfall-talk"]

        async def events(reader, writer):
            for line in lines:
                if line.startswith("configreloaded"):
                    compositor["binds"].clear()
                writer.write(line.encode() + b"\n")
                await writer.drain()
                await asyncio.sleep(0.02)
            writer.close()

        s = await asyncio.start_unix_server(events, ".socket2.sock")
        got = [pressed async for pressed in hotkey.Hotkey("SUPER + SPACE").presses()]
        s.close()
        return got

    assert asyncio.run(go()) == [False, True, True]
    assert sum(code.startswith("hl.bind(") for code in compositor["lua"]) == 2 and not compositor["binds"]


def test_the_key_is_back_after_hyprland_was_too_busy_to_answer(compositor, service, monkeypatch):
    """It is while monitors come and go, and that reloads its config too."""
    monkeypatch.setattr(app, "RETRY_S", 0.05)
    query, fails = hypr.query, []

    def busy(what):
        if fails:
            fails.pop()
            raise hypr.HyprlandError("Hyprland did not answer: timed out")
        return query(what)

    monkeypatch.setattr(hypr, "query", busy)

    async def go():
        s, writers, presses = service(talk_hotkey="SUPER + SPACE"), [], []

        async def pressed(_):
            presses.append(1)

        monkeypatch.setattr(s.talk, "_press", pressed)
        server = await asyncio.start_unix_server(lambda reader, writer: writers.append(writer), ".socket2.sock")
        s.talk._speech_ready = True
        s.talk._go("key", s.talk._keys)
        await until(lambda: compositor["binds"] and writers)
        fails.extend("xx")
        compositor["binds"].clear()
        writers[-1].write(b"configreloaded>>\n")
        await until(lambda: "timed out" in " ".join(s.talk.state()["problems"]))
        assert s.talk.state()["phase"] == "problem"
        await until(lambda: compositor["binds"] and not s.talk.problems)
        writers[-1].write(b"custom>>hyprfall-talk\n")
        await until(lambda: presses)
        s.talk._end("key")
        await until(lambda: not compositor["binds"])
        server.close()

    asyncio.run(go())


def test_a_part_of_the_service_that_breaks_starts_again(service, monkeypatch, capfd):
    monkeypatch.setattr(app, "RETRY_S", 0.02)

    async def go():
        s, tries = service(), []

        async def part():
            tries.append(1)
            if len(tries) < 3:
                raise ValueError("oh")

        s.talk._go("microphone", part)
        await until(lambda: s.talk.problems)
        assert s.talk.problems == {"microphone": "ValueError: oh"}
        await until(lambda: s.talk._tasks["microphone"].done())
        assert len(tries) == 3 and not s.talk.problems

    asyncio.run(go())
    assert capfd.readouterr().err.count("ValueError: oh") == 2


def test_release_is_read_from_the_keyboard(monkeypatch):
    class Board:
        fd, closed = 7, False

        def close(self):
            self.closed = True

    board, until_ = Board(), time.monotonic() + 0.15
    monkeypatch.setattr(hotkey.evdev, "open_devices", lambda **k: {"x": board})
    monkeypatch.setattr(hotkey.evdev, "keys_down", lambda fd: 1 << 57 if time.monotonic() < until_ else 0)
    key = hotkey.Hotkey("SUPER + SPACE")
    held = asyncio.run(key.released(5))
    assert 0.1 < held < 1 and board.closed
    until_ = time.monotonic() + 60
    assert asyncio.run(key.released(0.05)) < 1  # a limit, should the key be stuck
    monkeypatch.setattr(hotkey.evdev, "open_devices", lambda **k: {})
    with pytest.raises(hotkey.HotkeyError):
        asyncio.run(key.released(1))


# --- the service with a voice, a screen and a Claude of its own


class Screen:
    def __init__(self):
        self.notes, self.messages, self.questions, self.up, self.reply = [], [], [], None, None

    def note(self, text, *_):
        self.notes.append(text)
        self.up = text

    def clear(self):
        self.up = None

    async def message(self, text, *, urgent=False):
        self.messages.append((text, urgent))

    async def ask(self, title, question, yes, no):
        self.questions.append(question)
        while self.reply is None:
            await asyncio.sleep(0.005)
        return self.reply


class Capture:
    """The screen changes with everything that is done. `notes`: hyprfall's
    own note at every picture."""

    def __init__(self, screen, did):
        self.screen, self.did = screen, did
        self.notes, self.colors, self.given, self.fails = [], [], [], False

    def grab(self, display, max_edge):
        if self.fails:
            raise RuntimeError("grim failed")
        self.notes.append(self.screen.up)
        color = self.colors.pop(0) if self.colors else (255, 255 - 60 * len(self.did) % 256, 0)
        self.given.append(Image.new("RGB", (100, 50), color))
        return self.given[-1]


class Backend:
    def __init__(self, log):
        self.log = log

    def post(self, e):
        if e.kind in ("mouse_down", "scroll", "key_down"):
            self.log.append((e.kind, round(e.x), round(e.y)) if e.kind == "mouse_down" else (e.kind, e.key or e.dy))

    def close(self):
        self.log.append("closed")


class Monitor:
    error, user_events, on_user_input = None, 0, None

    def __init__(self, kill):
        pass

    def start(self):
        return self

    def stop(self):
        pass

    def idle_for(self):
        return float("inf")


class Service:
    def __init__(self, folder: Path, *answers, **settings):
        cfg = Config(data_dir=str(folder / "data"), stt_language="de", talk_always_listen=True, talk_messages="all")
        for key, value in settings.items():
            setattr(cfg, key, value)
        self.claudes, self.answers, self.did = [], list(answers), []
        self.voice, self.screen = Voice(), Screen()
        self.capture, self.monitor = Capture(self.screen, self.did), Monitor
        self.talk = app.Talk(
            cfg,
            speech=self.voice,
            screen=self.screen,
            capture=self.capture,
            make_backend=lambda: Backend(self.did),
            make_monitor=lambda kill: self.monitor(kill),
            make_conversation=self.conversation,
            config_path=folder / "config.toml",
        )
        self.talk._stream, self.talk._mic = object(), ("on", "Mic")

    def conversation(self):
        self.claudes.append(Claude())
        self.claudes[-1].answers = self.answers  # they go on with the next one
        return self.claudes[-1]

    @property
    def sent(self):
        return [text for c in self.claudes for text, _ in c.sent]

    @property
    def clicks(self):
        return [(e[1], e[2]) for e in self.did if e[0] == "mouse_down"]

    async def hear(self, *parts):
        """Words, and pauses in ms."""
        await hear(self.talk._from_stream, *(silence(p) if isinstance(p, int) else self.voice.say(p) for p in parts))

    async def begin(self, words="Hyprfall öffne Moodle"):
        """A request that has begun to work, long enough ago for more words to need the name."""
        await self.hear(300, words, 900)
        await until(lambda: self.clicks)
        self.talk.ear.close()

    async def write(self, words):
        self.talk.say(words)
        await self.over()

    def moods(self):
        """What the bar shows from now on, one after the other."""
        seen, changed = [self.talk.indicator()], self.talk.control.changed

        def told():
            changed()
            if self.talk.indicator() != seen[-1]:
                seen.append(self.talk.indicator())

        self.talk.control.changed = told
        return seen

    async def over(self):
        await until(lambda: self.talk._job is None and not self.talk._loose)


async def until(true, seconds=4.0):
    async with asyncio.timeout(seconds):
        while not true():
            await asyncio.sleep(0.003)


@pytest.fixture
def service(monkeypatch, tmp_path):
    brain_host.as_brain_host(monkeypatch, "linux")
    monkeypatch.setenv("HOME", str(tmp_path))
    front = {"address": "0xa", "class": "app", "title": "Window", "at": [0, 0], "size": [100, 50]}
    monkeypatch.setattr(hypr, "active_window", lambda: dict(front))
    monkeypatch.setattr(hypr, "focus_window", lambda address: front.update(address=address))
    monkeypatch.setattr(hypr, "locked", lambda: False)
    monkeypatch.setattr(hypr, "windows", lambda: [])
    monkeypatch.setattr(hypr, "layers", lambda: {"bar"})
    monkeypatch.setattr(hypr, "cursor", lambda: (5.0, 5.0))
    monkeypatch.setattr(displays, "pick_display", lambda index: DISPLAY)
    monkeypatch.setattr(app, "_app_names", lambda: ["Files", "Firefox"])
    monkeypatch.setattr(quick, "installed_apps", dict)
    for name, value in {
        "SETTLE_FIRST_S": 0,
        "SETTLE_POLL_S": 0.002,
        "STILL_S": 0.004,
        "STILL_SMALL_S": 0.004,
        "SHOWS_WITHIN_S": dict.fromkeys(("open", "press", "click", ""), 0.01),
        "BLANK_MAX_S": 0.01,
        "NOTE_HEIGHT": 10,
    }.items():
        monkeypatch.setattr(desktop, name, value)
    return lambda *answers, **settings: Service(tmp_path, *answers, **settings)


# --- saying it


def test_a_request_after_the_name_is_done_and_answered(service):
    s = service(['done "Moodle ist offen."'])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 900)
        await s.over()

    asyncio.run(go())
    assert "The person says: 'öffne Moodle'" in s.sent[0] and "did not say your name" not in s.sent[0]
    assert s.screen.messages == [("Moodle ist offen.", False)] and s.talk.ear.is_open
    assert set(s.capture.notes) == {None}, "hyprfall's own notes are not in the picture"


def test_claude_hears_it_in_the_pause_but_nothing_runs_before_it_is_certain(service):
    s = service(["click 10 10 | A", 'done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 300)
        await until(lambda: s.sent)
        await asyncio.sleep(0.05)
        assert not s.clicks and s.talk.state()["phase"] == "listening"
        await s.hear(600)
        await s.over()

    asyncio.run(go())
    assert s.clicks == [(10, 10)] and len(s.sent) == 1


def test_who_goes_on_after_a_pause_gets_all_of_it_done(service):
    s = service(["click 10 10 | A", 'done "offen"'], ["click 20 20 | B", 'done "angemeldet"'])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 300)
        await until(lambda: s.sent)
        await s.hear("und logge dich ein", 900)
        await s.over()

    asyncio.run(go())
    assert "'öffne Moodle und logge dich ein'" in s.sent[1] and s.clicks == [(20, 20)]
    assert (
        s.screen.messages == [("angemeldet", False)] and s.talk.history[0]["said"] == "öffne Moodle und logge dich ein"
    )


def test_a_follow_up_needs_no_name_and_goes_on_in_the_same_conversation(service):
    s = service(['done "Moodle ist offen."'], ['done "Physik ist offen."'])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 900)
        await s.over()
        await s.hear("und jetzt Physik", 900)
        await s.over()

    asyncio.run(go())
    assert "'und jetzt Physik'" in s.sent[1] and "They did not say your name this time" in s.sent[1]
    assert len(s.claudes) == 1 and [h["text"] for h in s.talk.history] == ["Physik ist offen.", "Moodle ist offen."]


def test_talk_that_was_not_for_hyprfall_leaves_no_trace(service):
    s = service(['done "ok"'], ["ignore"])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 900)
        await s.over()
        await s.hear("hast du Hunger", 900)
        await s.over()

    asyncio.run(go())
    assert len(s.sent) == 2 and len(s.talk.history) == 1 and len(s.screen.messages) == 1 and s.screen.up is None


def test_more_said_while_it_works_belongs_to_it(service):
    s = service(["click 10 10 | A", 60.0, "click 11 11 | old"], ["click 20 20 | Physik", 'done "beides"'])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 900)
        await until(lambda: s.clicks)
        await s.hear("und dann noch Physik", 900)
        await s.over()

    asyncio.run(go())
    assert "without your name: 'und dann noch Physik'" in s.sent[1] and "Run so far: click 10 10" in s.sent[1]
    assert s.clicks == [(10, 10), (20, 20)] and s.screen.messages == [("beides", False)]


def test_everything_waits_while_somebody_speaks(service):
    ready = asyncio.Event()
    s = service([ready, "click 10 10 | A", 'done "ok"'], ['done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 900)
        await until(lambda: s.sent)
        await s.hear("und")  # they begin
        ready.set()
        await asyncio.sleep(0.05)
        assert not s.clicks
        await s.hear("so weiter", 900)
        await s.over()

    asyncio.run(go())
    assert "'und so weiter'" in s.sent[1]


def test_stop_needs_no_name(service):
    s = service([60.0, "click 1 1 | A"])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 900)
        await until(lambda: s.sent)
        s.talk.ear.close()
        await s.hear("stopp", 600)
        await s.over()

    asyncio.run(go())
    assert not s.clicks and s.screen.notes[-1] == "Gestoppt." and not s.talk.history[0]["ok"]


def test_what_is_said_in_the_moment_it_ends_is_the_next_request(service):
    s = service(['done "eins"'], ['done "zwei"'])
    do = s.talk._do

    async def ends(job, view=None):
        result = await do(job, view)
        if job.said == "öffne Moodle":
            s.talk._take("und dann Physik")
        return result

    s.talk._do = ends

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 900)
        await until(lambda: len(s.talk.history) == 2)

    asyncio.run(go())
    assert "'und dann Physik'" in s.sent[1]


def test_a_draft_ends_with_the_microphone(service):
    s = service(["click 10 10 | A", 'done "ok"'], ['done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 300)
        await until(lambda: s.sent)
        s.talk._mic_is("muted", "Mic")
        await s.over()
        s.talk._mic_is("on", "Mic")
        await s.hear(300, "Hyprfall öffne Physik", 900)
        await s.over()

    asyncio.run(go())
    assert not s.clicks and len(s.talk.history) == 1
    assert "Forget their last words" in s.sent[1]


def test_only_the_name_asks_what_they_want(service):
    s = service(['done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall", 900)
        await until(lambda: s.screen.up == "Ich höre zu …")
        assert s.talk._job is None
        await s.hear("öffne Moodle", 900)
        await s.over()

    asyncio.run(go())
    assert "'öffne Moodle'" in s.sent[0]


def test_nothing_is_heard_behind_the_lock_screen(service, monkeypatch):
    s = service()
    monkeypatch.setattr(hypr, "locked", lambda: True)
    asyncio.run(s.hear(300, "Hyprfall öffne Moodle", 900))
    assert s.talk._job is None and not s.sent


# --- said while it works


@pytest.mark.parametrize("said", ["nein lieber Physik", "und dann noch Physik", "Hyprfall dann noch Physik"])
def test_what_is_said_long_after_a_request_began_still_reaches_it(service, said):
    s = service(["click 10 10 | A", 60.0, "click 11 11 | old"], ["heard", "click 20 20 | Physik", 'done "ok"'])

    async def go():
        await s.begin()
        await s.hear(said, 900)
        await s.over()

    asyncio.run(go())
    assert f"{said.removeprefix('Hyprfall ')!r}" in s.sent[1] and s.clicks == [(10, 10), (20, 20)]
    assert len(s.sent) == 2 and len(s.talk.history) == 1


def test_who_only_adds_something_does_not_hold_up_the_work(service):
    s = service(["click 10 10 | A", 0.1, "click 11 11 | B", 60.0], ["heard", 'done "ok"'])

    async def go():
        await s.begin()
        await s.hear("und dann noch")  # they have not finished
        assert s.talk.indicator() == "listening" and s.talk.state()["phase"] == "working"
        await until(lambda: len(s.clicks) == 2)
        await s.hear("Physik", 900)
        await s.over()

    asyncio.run(go())
    assert "'und dann noch Physik'" in s.sent[1]


def test_nothing_more_is_clicked_while_they_correct_it(service):
    ready = asyncio.Event()
    s = service(["click 10 10 | A", ready, "click 11 11 | B", 60.0], ["heard", "click 20 20 | C", 'done "ok"'])

    async def go():
        await s.begin()
        await s.hear("nein", 270)
        assert s.talk._job.held
        ready.set()
        await asyncio.sleep(0.05)
        assert len(s.clicks) == 1
        await s.hear("lieber Physik", 900)
        await s.over()

    asyncio.run(go())
    assert "'nein lieber Physik'" in s.sent[1] and s.clicks == [(10, 10), (20, 20)]


@pytest.mark.parametrize("said, stops", [("brich ab", True), ("Hyprfall vergiss es", True), ("vergiss es", False)])
def test_it_stops_when_that_is_all_they_can_mean(service, said, stops):
    s = service(["click 10 10 | A", 60.0], ['done "ok"'])

    async def go():
        await s.begin()
        await s.hear(said, 900)
        await s.over()

    asyncio.run(go())
    assert (len(s.sent) == 1 and not s.talk.history[0]["ok"]) is stops


@pytest.mark.parametrize("said, forgets", [("Hyprfall vergiss alles", True), ("vergiss alles", False)])
def test_everything_is_forgotten_only_if_that_was_surely_meant(service, said, forgets):
    s = service(["click 10 10 | A", 60.0], ["heard", 'done "ok"'])

    async def go():
        await s.begin()
        await s.hear(said, 900)
        await s.over()
        s.talk._end("tidy")

    asyncio.run(go())
    assert bool(s.talk.past) is bool(s.talk.history) is (len(s.sent) == 2) is not forgets


@pytest.mark.parametrize("all_ears", [False, True])
def test_thanks_in_between_change_nothing(service, all_ears):
    ready = asyncio.Event()
    s = service(["click 10 10 | A", ready, "click 11 11 | B", 'done "ok"'])

    async def go():
        await s.begin()
        if all_ears:
            s.talk._open_for(5)
        seen = s.moods()
        await s.hear("ja super danke", 900)
        ready.set()
        await s.over()
        return seen

    assert "heard" not in asyncio.run(go())
    assert len(s.sent) == 1 and len(s.clicks) == 2


@pytest.mark.parametrize("why", ["switched off", "locked", "a question", "practising", "not surely theirs"])
def test_talk_beside_a_request_is_left_alone(service, monkeypatch, why):
    s = service(["click 10 10 | A", 60.0], ['done "ok"'], talk_interject=why != "switched off")

    async def go():
        await s.begin()
        if why == "locked":
            monkeypatch.setattr(hypr, "locked", lambda: True)
        elif why == "a question":
            s.talk._question = asyncio.get_running_loop().create_future()
        elif why == "practising":
            s.talk._learning = asyncio.get_running_loop().create_future()
        elif why == "not surely theirs":
            s.talk._job.meant = False
        await s.hear("und dann noch Chemie", 900)
        await s.hear("nein lieber Physik", 900)
        assert s.talk.indicator() == ("asking" if why == "a question" else "working") and not s.talk._job.held
        assert not any(waits is not None and waits.done() for waits in (s.talk._question, s.talk._learning))
        s.talk._question = s.talk._learning = None
        await s.talk.stop(app.OVER)

    asyncio.run(go())
    assert len(s.sent) == 1


def test_switching_it_on_counts_at_once(service):
    s = service(["click 10 10 | A", 60.0], ["heard", 'done "ok"'], talk_interject=False)

    async def go():
        await s.begin()
        await s.talk.set("talk_interject", True)
        await s.hear("und dann noch Physik", 900)
        await s.over()

    asyncio.run(go())
    assert len(s.sent) == 2


def test_a_request_without_the_name_hears_more_once_claude_has_taken_it(service):
    s = service(["click 10 10 | A", 'done "ok"'], [0.1, "click 20 20 | B", 60.0], ["heard", 'done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 900)
        await s.over()
        await s.hear("und jetzt Physik", 900)  # in the time after the answer
        await until(lambda: len(s.sent) == 2)
        s.talk.ear.close()
        await s.hear("hast du Hunger", 900)
        await until(lambda: len(s.clicks) == 2)
        await s.hear("und dann Chemie", 900)
        await s.over()

    asyncio.run(go())
    assert len(s.sent) == 3 and "Hunger" not in "".join(s.sent) and "'und dann Chemie'" in s.sent[2]


def test_words_that_come_while_it_is_set_up_reach_it_once(service):
    s = service([0.05, 'done "ok"'], ["heard", 'done "ok"'])

    async def go():
        ready, now = asyncio.Event(), s.talk._conversation_now

        async def slow():
            await ready.wait()
            return await now()

        s.talk._conversation_now = slow
        s.talk.say("öffne Moodle")
        s.talk.say("dann Physik")
        await s.hear(300, "und noch Chemie", 900)
        assert s.talk._job.run is None
        ready.set()
        await s.over()

    asyncio.run(go())
    everything = "".join(s.sent)
    assert "The person says: 'öffne Moodle … dann Physik'" in s.sent[0] and len(s.talk.history) == 1
    assert everything.count("dann Physik") == everything.count("und noch Chemie") == 1


@pytest.mark.parametrize("pause", [(270,), ()])  # with music on there is none
def test_who_says_the_name_holds_it_up_as_long_as_they_speak(service, pause):
    s = service(["click 10 10 | A", 60.0], ["heard", 'done "ok"'])

    async def go():
        await s.begin()
        await s.hear("Hyprfall nein das habe ich", *pause, "dir doch schon oft")
        s.talk._long_enough()
        assert s.talk._job.held
        await s.hear("gesagt", 900)
        await s.over()

    asyncio.run(go())
    assert "'nein das habe ich dir doch schon oft gesagt'" in s.sent[1]


def test_who_does_not_say_the_name_holds_it_up_for_a_moment(service, monkeypatch):
    monkeypatch.setattr(app, "HOLD_S", 0.01)
    ready = asyncio.Event()
    s = service(["click 10 10 | A", ready, "click 11 11 | B", 60.0], ["click 20 20 | C", 60.0], ["heard", 'done "ok"'])

    async def go():
        await s.begin()
        await s.hear("nein", 270, "das habe ich")  # on the phone, perhaps
        await until(lambda: not s.talk._job.held)
        ready.set()
        await until(lambda: len(s.clicks) == 2)
        assert s.talk.indicator() == "listening"
        await s.hear("gesagt", 900)
        assert s.talk.indicator() == "heard"
        await s.over()

    asyncio.run(go())
    assert s.clicks == [(10, 10), (20, 20)]  # B was a place on the screen from before
    assert "'nein das habe ich gesagt'" in s.sent[2]


def test_a_request_that_is_still_being_said_waits_as_long_as_it_takes(service, monkeypatch):
    monkeypatch.setattr(app, "HOLD_S", 0.05)
    s = service(['done "ok"'], ["click 10 10 | A", 'done "ok"'], ["click 20 20 | B", 'done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall hallo du", 900)
        await s.over()
        await s.hear("öffne Moodle", 300)  # without the name, in the time after the answer
        await until(lambda: len(s.sent) == 2)
        await asyncio.sleep(0.15)
        assert not s.clicks and s.talk._job.held
        await s.hear("und Physik", 900)
        await s.over()

    asyncio.run(go())
    assert s.clicks == [(20, 20)]


@pytest.mark.parametrize(
    "said, open_for_more",
    [("und dann noch Physik", False), ("nein lieber Physik", False), ("Hyprfall dann noch Physik", True)],
)
def test_only_words_for_hyprfall_keep_it_all_ears(service, said, open_for_more):
    s = service(["click 10 10 | A", 60.0], [60.0])

    async def go():
        await s.begin()
        await s.hear(said, 900)
        await until(lambda: len(s.sent) == 2)
        assert s.talk.ear.is_open is open_for_more
        await s.talk.stop(app.OVER)

    asyncio.run(go())


@pytest.mark.parametrize("by, stops", [("voice", True), ("first words", True), ("box", False), ("key", False)])
def test_one_esc_stops_what_only_their_voice_holds_up(service, by, stops):
    """At the key and in the box they use the keyboard, and that is no use of the computer."""
    s = service(["click 10 10 | A", 60.0])

    async def go():
        Watcher(s.talk)
        if by == "first words":
            await s.hear(300, "Hyprfall öffne Moodle", 300)
            await until(lambda: s.talk._job is not None and s.talk._job.run is not None)
        else:
            await s.begin()
        if by == "box":
            s.talk.overlay.received({"do": "typing", "on": True})
        elif by == "key":
            s.talk._job.hold()
        if by != "first words":
            await s.hear("nein", 270)
        job = s.talk._job
        assert job.held
        job.run.desktop.monitor.on_user_input("key_down", KEY_ESCAPE, time.monotonic())
        assert job.stopped is stops
        await s.talk.stop(app.OVER)

    asyncio.run(go())


@pytest.mark.parametrize("writes, voice, is_voice", [(False, True, True), (False, False, False), (True, True, False)])
def test_what_holds_it_up_is_known_to_a_run_that_comes_later(writes, voice, is_voice):
    held = []
    job = app.Job("öffne Moodle", draft=True, writing=lambda: writes)
    job.hold(voice=voice)
    job.attach(SimpleNamespace(desktop=SimpleNamespace(hold=lambda voice: held.append(voice))))
    assert held == [is_voice]


def test_a_step_that_cannot_be_taken_back_hears_of_everybody_who_begins_to_speak(service, monkeypatch):
    s = service(["click 10 10 | A", 60.0], ["ignore", 60.0], [60.0], [60.0])
    noise = buzz(500) * 5, silence(900)

    async def go():
        await s.begin()
        desk = s.talk._job.run.desktop
        assert not desk.speaking
        monkeypatch.setattr(app, "BEGINS_S", 60.0)
        await hear(s.talk._from_stream, *noise)
        assert desk.speaking  # it could have been one
        monkeypatch.setattr(app, "BEGINS_S", 0.01)
        await hear(s.talk._from_stream, *noise)
        await until(lambda: not desk.speaking)
        monkeypatch.setattr(app, "BEGINS_S", 0.0)
        await s.hear("und dann noch")
        assert desk.speaking
        await s.hear("Physik", 900)
        await until(lambda: not desk.speaking)
        monkeypatch.setattr(app, "BEGINS_S", 60.0)
        await s.hear("nein", 270)
        assert s.talk._job.held and not desk.speaking
        await s.hear(900)
        s.talk._refused.extend([time.monotonic()] * 2)  # people talk to each other, and that goes on and on
        s.talk._hears("")
        await hear(s.talk._from_stream, *noise)
        assert not desk.speaking
        await s.talk.stop(app.OVER)

    asyncio.run(go())


def test_a_call_to_wait_begins_nothing_when_nothing_runs(service):
    s = service(['done "Welches?"'], ['done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall warte mal kurz", 900)
        assert s.talk._job is None and not s.sent and s.talk.ear.is_open
        await s.hear("Hyprfall öffne Moodle", 900)
        await s.over()
        await s.hear("einen Moment", 900)
        assert s.talk._job is None and len(s.sent) == 1 and s.talk.ear.is_open
        await s.hear("das linke", 900)
        await until(lambda: len(s.sent) == 2)
        await s.over()

    asyncio.run(go())


def test_an_okay_counts_only_while_it_waits_for_one(service):
    """ "Warte mal kurz", and after a while: "okay"."""
    s = service(["click 10 10 | A", 60.0], ["heard", "look 60"], ["look 60"], ["look 60"], [60.0])

    async def go():
        await s.begin()
        await s.hear("okay", 900)
        assert len(s.sent) == 1
        await s.hear("warte mal kurz", 900)
        for n in (3, 4):
            await until(lambda: s.talk._job.run.desktop.waiting)
            await s.hear("okay so", 900)
            await until(lambda n=n: len(s.sent) == n)
        assert "'okay so'" in s.sent[2]
        await until(lambda: s.talk._job.run.desktop.waiting)
        assert not s.talk._crowded  # it does not tell whom they are talking to
        await s.talk.stop(app.OVER)

    asyncio.run(go())


@pytest.mark.parametrize("breaks", ["muted", "unplugged", "locked", "a noise", "practised"])
def test_a_voice_that_breaks_off_leaves_nothing_on_hold(service, monkeypatch, breaks):
    ready = asyncio.Event()
    s = service(["click 10 10 | A", ready, "click 11 11 | B", 'done "ok"'])

    async def go():
        await s.begin()
        if breaks == "practised":
            learned = asyncio.create_task(s.talk.learn())
            await asyncio.sleep(0)
            await s.hear("Friedhelm")
            assert not s.talk._job.held
            await s.hear(900)
            assert await learned == "Friedhelm"
        elif breaks == "locked":
            s.talk._open_for(5)
            monkeypatch.setattr(hypr, "locked", lambda: True)
            await s.hear("nein lieber", 270)
            monkeypatch.setattr(hypr, "locked", lambda: False)
        elif breaks == "a noise":
            s.talk._open_for(5)
            await hear(s.talk._from_stream, buzz(3000) * 10)
            assert s.talk._job.held
            await s.hear(900)
        else:
            await s.hear("nein", 270)
            assert s.talk._job.held
            s.talk.mute(True) if breaks == "muted" else s.talk._mic_is("none", "")
        assert not s.talk._job.held and s.talk.indicator() == "working"
        ready.set()
        await s.over()

    asyncio.run(go())
    assert len(s.clicks) == 2 and len(s.sent) == 1


def test_what_the_microphone_lost_is_not_the_beginning_of_what_comes_next(service, monkeypatch):
    monkeypatch.setattr(app, "ALIVE_EVERY_S", 0.01)
    s = service(["click 10 10 | A", 60.0], ["heard", 'done "ok"'])

    async def go():
        await s.begin()
        s.talk._go("alive", s.talk._alive)
        await s.hear("nein")
        s.talk.ear.fed_at -= 60
        await until(lambda: s.talk._heard_state[0] == "no sound")
        await s.hear(300, "und dann noch Physik", 900)
        s.talk._end("alive")
        await s.over()

    asyncio.run(go())
    assert "'und dann noch Physik'" in s.sent[1]


def test_who_begins_to_practise_the_name_in_the_middle_of_a_sentence_leaves_nothing_on_hold(service):
    s = service(["click 10 10 | A", 60.0])

    async def go():
        await s.begin()
        await s.hear("nein", 270)
        assert s.talk._job.held
        learned = asyncio.create_task(s.talk.learn())
        await asyncio.sleep(0)
        await s.hear("Friedhelm", 900)
        assert await learned and not s.talk._job.held
        await s.talk.stop(app.OVER)

    asyncio.run(go())


# --- people who talk to each other


def test_talk_that_was_not_for_hyprfall_twice_does_not_cut_the_work_short_again(service):
    s = service(
        ["click 10 10 | A", 60.0],
        ["click 20 20 | B", 60.0],
        ["look"],
        ["click 30 30 | C", 0.2, "click 40 40 | D", "look"],
        ["heard", "click 50 40 | E", 60.0],
        ["heard", 'done "ok"'],
    )

    async def go():
        await s.begin()
        for n, said in enumerate(("hast du Hunger", "ich koche Nudeln"), 2):
            await s.hear(said, 900)
            await until(lambda n=n: len(s.sent) >= n)
        await until(lambda: len(s.clicks) == 3)
        s.talk._job.heard_at = 0.0
        assert s.talk.ear._others_talk()
        s.talk.ear.for_us()  # it forgets that sooner
        seen = s.moods()
        await s.hear("nein mit Käse", 900)  # not even what begins like a correction
        assert "listening" not in seen and not s.talk._job.held
        await until(lambda: len(s.clicks) == 5)
        await s.hear("und dann noch Physik", 900)  # Claude has taken something: it is quiet again
        await s.over()

    asyncio.run(go())
    assert s.clicks == [(10, 10), (20, 20), (30, 30), (40, 40), (50, 40)] and len(s.sent) == 6
    assert "'nein mit Käse'" in s.sent[4] and "'und dann noch Physik'" in s.sent[5]


@pytest.mark.parametrize("waits", [True, False])
def test_a_wish_after_a_phone_call_is_heard_all_the_same(service, monkeypatch, waits):
    monkeypatch.setattr(run, "LATER_S", 0.05)
    ready = asyncio.Event()
    s = service(
        ["click 10 10 | A", 60.0],
        ["click 20 20 | B", 60.0],
        ["look 60"] if waits else ["click 30 30 | C", ready, 'done "ok"'],
        ["heard", 'done "ok"'],
    )

    async def go():
        await s.begin()
        for n, said in enumerate(("hast du Hunger", "kein Problem bis später"), 2):
            await s.hear(said, 900)
            await until(lambda n=n: len(s.sent) == n)
        await until(lambda: s.talk._crowded)
        await s.hear("und dann noch Physik", 900)
        ready.set()
        await s.over()

    asyncio.run(go())
    assert "'und dann noch Physik'" in s.sent[3] and len(s.sent) == 4
    assert s.talk.history[0]["said"] == "öffne Moodle … und dann noch Physik"


def test_the_name_in_the_middle_of_a_sentence_counts_among_people_too(service):
    s = service(["click 10 10 | A", 60.0], ["heard", 'done "ok"'])

    async def go():
        await s.begin()
        s.talk._aside("das linke Hyprfall bitte", True)
        await s.over()  # nobody has to wait for the next picture

    asyncio.run(go())
    assert "'das linke Hyprfall bitte'" in s.sent[1]


def test_what_people_say_to_each_other_never_begins_a_request(service, capsys):
    ready = asyncio.Event()
    s = service(["click 10 10 | A", ready, 'done "ok"'])

    async def go():
        await s.begin()
        s.talk.ear.for_others()
        await s.hear("mit viel Käse", 900, "und dann haben wir")
        ready.set()
        await until(lambda: s.talk.history)
        await s.hear("gegessen", 900)
        await s.over()

    asyncio.run(go())
    assert len(s.talk.history) == 1 and "gegessen" not in "".join(s.sent)
    assert capsys.readouterr().out.count("in between") == 1  # one line is enough


def test_what_they_began_to_say_beside_a_request_that_is_done_is_the_next_one(service):
    ready = asyncio.Event()
    s = service(["click 10 10 | A", ready, 'done "ok"'], [0.1, 'done "zwei"'])

    async def go():
        await s.begin()
        await s.hear("und dann noch")
        ready.set()
        await until(lambda: s.talk.history)
        assert s.talk.indicator() == "ready"  # nothing is left of the voice
        s.talk.ear.close()  # they take their time
        await s.hear("Physik", 900)
        assert s.talk._job is not None and s.talk.ear.is_open  # they may think of more
        await until(lambda: len(s.talk.history) == 2)

    asyncio.run(go())
    assert "The person says: 'und dann noch Physik'" in s.sent[1] and "did not say your name" in s.sent[1]


def test_who_closes_a_request_while_they_say_the_next_one_is_still_being_heard(service):
    s = service(["click 10 10 | A", 60.0], ['done "zwei"'])

    async def go():
        await s.begin()
        await s.hear("Hyprfall dann", 270)
        await s.talk.stop(app.OVER)
        assert s.talk._job is None and s.talk.indicator() == "listening"
        await s.hear("Physik", 900)
        await s.over()

    asyncio.run(go())
    assert "The person says: 'dann Physik'" in s.sent[1]


@pytest.mark.parametrize(
    "said, more, begins",
    [
        ("ach und dann noch", "Physik", False),
        ("nein nein", "das ist falsch", False),
        ("nein nein", "Hyprfall lieber Physik", True),
        ("ach und dann noch", "Hyprfall Physik", True),
    ],
)
def test_who_stops_it_does_not_begin_another_with_what_they_were_saying(service, said, more, begins):
    s = service(["click 10 10 | A", 60.0])

    async def go():
        await s.begin()
        await s.hear(said, 270)
        s.talk._job.kill.trigger(desktop.ESCAPE)
        await until(lambda: s.talk._job is None)
        await s.hear(more, 300)
        assert begins or s.talk._job is None
        await s.hear(600)
        await s.over()
        assert not s.talk.ear.is_open or begins

    asyncio.run(go())
    assert len(s.sent) == len(s.talk.history) == 1 + begins


@pytest.mark.parametrize("has_stopped", [True, False])
def test_what_was_still_becoming_text_when_they_stopped_it_is_over_too(service, has_stopped):
    """Somebody has made another sound by then."""
    s = service(["click 10 10 | A", 60.0])
    ready, transcribe = asyncio.Event(), s.voice.transcribe

    async def slow(*sound):
        await ready.wait()
        return await transcribe(*sound)

    async def go():
        await s.begin()
        s.voice.transcribe = slow
        await s.hear("ach und dann noch Physik", 900)
        s.talk._job.kill.trigger(desktop.ESCAPE)
        if has_stopped:
            await until(lambda: s.talk._job is None)
        await hear(s.talk._from_stream, buzz(500) * 5)
        ready.set()
        await s.hear(900)
        await s.over()

    asyncio.run(go())
    assert len(s.sent) == 1


def test_a_stop_is_never_too_late(service):
    """They began to say it beside the request before this one."""
    s = service(["click 10 10 | A", 60.0])
    before = app.Job("öffne Physik")
    before.kill.trigger(desktop.ESCAPE)

    async def go():
        await s.begin()
        s.talk._beside = before
        s.talk._said("stopp", False)
        await s.over()

    asyncio.run(go())
    assert not s.talk.history[0]["ok"]


@pytest.mark.parametrize("asked", [False, True])
def test_what_they_want_instead_of_what_they_have_stopped_is_heard(service, asked):
    s = service(["click 10 10 | A", "click 11 11 | Jetzt bezahlen" if asked else 60.0], ['done "ok"'])
    confirm, still_open = s.talk.confirm, []

    async def asks(*about):
        answer = await confirm(*about)
        still_open.append(s.talk.ear.is_open)
        return answer

    s.talk.confirm = asks

    async def go():
        await s.begin()
        if asked:
            await until(lambda: s.talk._question is not None)
        await s.hear("stopp", 450)
        assert s.talk.ear.is_open  # at once, and not only when it has stopped
        await until(lambda: s.talk._job is None or still_open)
        await s.hear("nimm lieber Physik", 900)
        await s.over()

    asyncio.run(go())
    assert "The person says: 'nimm lieber Physik'" in s.sent[1] and len(s.clicks) == 1
    assert still_open == [True] * asked


# --- what counts as a yes


def test_a_no_counts_without_the_name_and_a_yes_does_not():
    job = app.Job("schalte den Computer aus")
    job.add("mach alles zu", unsure=True)
    assert job.named == job.said == "schalte den Computer aus"
    job.add("nein doch nicht", unsure=True)
    assert job.named == "schalte den Computer aus\nnicht" and job.said == "schalte den Computer aus"
    job.judge("mach alles zu", True)
    assert job.said == "schalte den Computer aus … mach alles zu" and "zu" not in job.named
    job.judge("nein doch nicht", False)
    assert job.named.endswith("\nnicht")  # doing nothing was the safer way to take it


@pytest.mark.parametrize(
    "said, counts", [("kein Problem bis später", False), ("Nein, nicht!", True), ("lass das", True)]
)
def test_what_was_not_for_hyprfall_is_a_no_only_if_it_is_nothing_else(said, counts):
    job = app.Job("schalte den Computer aus")
    job.add(said, unsure=True)
    assert job.named == "schalte den Computer aus\nnicht"  # nobody knows yet
    job.judge(said, False)
    assert job.named.endswith("\nnicht") is counts


def test_talk_among_people_is_no_part_of_a_request_until_claude_says_so():
    job = app.Job("schalte den Computer aus")
    job.add("nein doch nicht", unsure=True, later=True)
    assert job.named == job.said == "schalte den Computer aus"
    job.judge("nein doch nicht", True)
    assert job.named.endswith("\nnicht") and job.said.endswith(" … nein doch nicht")
    job.add("mach doch aus", unsure=True, later=True)
    job.add("nein", unsure=True, later=True)
    job.judge("nein", False)
    assert job.named.count("nicht") == 1


def test_what_comes_after_words_without_the_name_waits_until_claude_has_taken_those():
    class Run:
        over, unanswered, got = False, [], []

        def add(self, words):
            self.got.append(words)

        def aside(self, words, later):
            self.got.append((words, later))

    job = app.Job("hast du Hunger", unsure=True)
    job.add("dann Physik")
    job.attach(Run())
    job.add("und Chemie", unsure=True)
    assert not Run.got and job.left == [("dann Physik", False), ("und Chemie", True)]
    job.hand_over()
    job.add("und Musik", unsure=True, later=True)
    assert Run.got == ["dann Physik", ("und Chemie", False), ("und Musik", True)] and not job.left


@pytest.mark.parametrize(
    "asides, counts", [(["mach alle Fenster zu"], True), (["mach alle Fenster zu", "und dann noch Physik"], False)]
)
def test_what_claude_takes_together_with_something_else_is_no_yes(service, monkeypatch, asides, counts):
    """It may have meant only one of them, and nobody knows which."""
    s, orders = service(["click 10 10 | A", 60.0], ["heard", "desk close everything", 'done "ok"']), []
    s.talk.cfg.talk_ask_close = "never"

    async def run(what, **words):
        orders.append(words)
        return app.desk.Outcome(None, "closed it")

    monkeypatch.setattr(app.desk, "run", run)

    async def go():
        await s.begin()
        for words in asides:
            s.talk._take(words, unsure=True)
        await s.over()

    asyncio.run(go())
    assert ("alle Fenster" in orders[0]["said"]) is counts and orders[0]["named"] == "öffne Moodle"


# --- nothing is lost


@pytest.mark.parametrize("ends", ["failed", "time"])
def test_words_it_has_not_got_to_are_the_next_request(service, ends):
    unread = [agent.AgentError("overloaded")] if ends == "failed" else [60.0]
    s = service(["click 10 10 | A", 60.0], unread, ['done "zwei"'], talk_max_seconds=0.3 if ends == "time" else 300)

    async def go():
        await s.begin()
        s.talk.say("dann Physik")
        await until(lambda: len(s.talk.history) == 2)

    asyncio.run(go())
    assert "The person says: 'dann Physik'" in s.sent[2] and "did not say your name" not in s.sent[2]
    assert [h["ok"] for h in s.talk.history] == [True, False]


@pytest.mark.parametrize(
    "said", [[("dann Physik", False), ("und Chemie", True)], [("und Chemie", True), ("dann Physik", False)]]
)
def test_each_of_the_words_left_over_is_as_surely_meant_as_it_was(service, said):
    s = service(
        ["click 10 10 | A", 60.0], [agent.AgentError("overloaded")], [0.05, "click 20 20 | B", 0.1], ['done "ok"']
    )
    began = []

    async def go():
        await s.begin()
        for words, unsure in said:
            s.talk._take(words, unsure=unsure)
        await until(lambda: len(s.talk.history) == 1)
        began.append(s.talk._job)
        await until(lambda: len(s.talk.history) == 2)

    asyncio.run(go())
    (first, unsure), (second, _) = said
    assert first in s.sent[2] and ("did not say your name" in s.sent[2]) is unsure
    assert second in "".join(s.sent[2:]) and began[0].named == "dann Physik"


def test_words_with_the_name_count_even_if_those_before_them_were_not_for_hyprfall(service):
    s = service(["click 10 10 | A", 60.0], [agent.AgentError("overloaded")], ["ignore"], ['done "ok"'])

    async def go():
        await s.begin()
        s.talk._take("hast du Hunger", unsure=True)
        s.talk._take("dann Physik")
        await until(lambda: len(s.talk.history) == 2)

    asyncio.run(go())
    assert "Hunger" in s.sent[2] and "Physik" not in s.sent[2] and "did not say your name" in s.sent[2]
    assert "The person says: 'dann Physik'" in s.sent[3] and "did not say your name" not in s.sent[3]


@pytest.mark.parametrize("why", ["stopped", "stop", "Esc", "took over", "closed"])
def test_who_ends_a_request_does_not_want_the_rest_of_it_either(service, capsys, why):
    s = service(["click 10 10 | A", 60.0], [60.0])

    async def go():
        await s.begin()
        s.talk.say("dann Physik")
        await until(lambda: len(s.sent) == 2)
        if why == "stop":
            await s.hear("stopp", 900)
        elif why in ("stopped", "closed"):
            await s.talk.stop({"closed": app.OVER}.get(why, why))
        else:
            s.talk._job.kill.trigger({"Esc": desktop.ESCAPE, "took over": desktop.TOOK_OVER}[why])
        await s.over()

    asyncio.run(go())
    assert len(s.sent) == 2 and "2 words, over with the request" in capsys.readouterr().out


@pytest.mark.parametrize(
    "said, unsure, goes_on",
    [("mit viel Käse", True, False), ("mit viel Käse Hyprfall", True, True), ("dann Physik", False, True)],
)
def test_who_gets_nowhere_with_words_left_over_begins_no_further_one(service, capsys, said, unsure, goes_on):
    """With a film running that would never end."""
    nowhere = agent.AgentError("Claude only looks and does nothing", "stuck")
    s = service(["click 10 10 | A", 60.0], [nowhere], ["click 20 20 | B", 60.0], [nowhere], ['done "ok"'])

    async def go():
        await s.begin()
        s.talk._take("ich koche Nudeln", unsure=True)
        await until(lambda: len(s.clicks) == 2)
        s.talk.ear.close()
        s.talk._take(said, unsure=unsure)
        await s.over()
        assert s.talk.ear.is_open is goes_on
        if not goes_on:
            s.talk._aside("und einem Salat", False)  # they were still saying that
            await s.over()

    asyncio.run(go())
    assert len(s.sent) == 4 + goes_on
    assert ("over with the request" in capsys.readouterr().out) is not goes_on


def test_nothing_begins_again_and_again_when_claude_cannot_be_reached(service):
    s = service(["click 10 10 | A", 60.0], *[[agent.AgentError("overloaded")] for _ in range(20)])

    async def go():
        await s.begin()
        s.talk.say("dann Physik")
        s.talk.say("und Chemie")
        await s.over()

    asyncio.run(go())
    assert not s.talk.history[0]["ok"] and len(s.sent) <= 4


def test_nothing_begins_any_more_when_the_service_ends(service):
    s = service(["click 10 10 | A", 60.0], [0.05, agent.AgentError("overloaded")])

    async def go():
        await s.begin()
        s.talk.say("dann Physik")
        s.talk._ending = True
        await s.over()

    asyncio.run(go())
    assert len(s.sent) == 2


def test_the_next_request_waits_as_well_while_they_speak(service):
    s = service(["click 10 10 | A", 60.0], [0.1, agent.AgentError("overloaded")], ["click 20 20 | B"], ['done "ok"'])

    async def go():
        await s.begin()
        s.talk.say("dann Physik")
        await until(lambda: len(s.sent) == 2)
        s.talk._open_for(5)
        await s.hear(300, "und")
        await until(lambda: len(s.sent) == 3)
        await asyncio.sleep(0.05)
        assert len(s.clicks) == 1 and s.talk._job.held
        await s.hear("Chemie", 900)
        await s.over()

    asyncio.run(go())
    assert "'dann Physik'" in s.sent[2] and "'und Chemie'" in s.sent[3]


def test_how_it_went_is_shown_once_it_turns_out_that_nobody_wanted_anything(service):
    s = service([0.1, agent.AgentError("overloaded")])

    async def go():
        s.talk.say("öffne Moodle")
        await until(lambda: s.sent)
        s.talk._open_for(5)
        await hear(s.talk._from_stream, silence(300), buzz(3000) * 10)  # somebody seems to speak
        await until(lambda: s.talk.history)
        await asyncio.sleep(0.02)
        assert not s.screen.messages and s.talk.indicator() == "listening"
        await s.hear(900)
        await s.over()
        s.talk._nothing()
        await s.over()

    asyncio.run(go())
    assert len(s.screen.messages) == 1 and "overloaded" in s.screen.messages[0][0]


# --- they see that they were heard


@pytest.mark.parametrize("said", ["und dann noch Physik", "nein lieber Physik", "Hyprfall dann noch Physik"])
def test_the_bar_shows_that_they_are_heard_and_that_it_has_arrived(service, monkeypatch, said):
    monkeypatch.setattr(app, "HEARD_S", 0.05)
    s = service(["click 10 10 | A", 60.0], ["heard", 0.3, 'done "ok"'])

    async def go():
        await s.begin()
        seen = s.moods()
        await s.hear(said, 900)
        await s.over()
        return seen

    assert asyncio.run(go()) == ["working", "listening", "heard", "working", "ready"]


def test_what_they_write_or_say_with_the_key_has_arrived_too(service, press):
    s = service(["click 10 10 | A", 60.0], [60.0], ['done "ok"'])

    async def go():
        await s.begin()
        seen = s.moods()
        s.talk.say("dann Physik")
        assert seen == ["working", "heard"]
        await until(lambda: len(s.sent) == 2)
        await press(s, "und Chemie", 300)
        return seen

    seen = asyncio.run(go())
    assert seen[2:5] == ["listening", "thinking", "heard"] and seen[-1] not in ("heard", "listening")


def test_among_people_who_talk_only_what_was_meant_shows_as_heard(service):
    s = service(["click 10 10 | A", 1.0, "look"], ["heard", 0.05, 'done "ok"'])

    async def go():
        await s.begin()
        s.talk.ear.for_others()
        seen = s.moods()
        await s.hear("und dann noch Physik", 900)
        assert seen == ["working"]
        await s.over()
        return seen

    assert asyncio.run(go()) == ["working", "heard", "ready"]


@pytest.mark.parametrize("in_bar", [False, True])
def test_without_a_bar_a_note_says_so_and_is_in_no_picture(service, monkeypatch, in_bar):
    monkeypatch.setattr(app, "HEARD_S", 0.05)
    monkeypatch.setattr(app.Control, "in_bar", in_bar)
    s = service(["click 10 10 | A", 60.0], ["heard", 0.3, "click 20 20 | B", "look"], ['done "ok"'])

    async def go():
        await s.begin()
        await s.hear("und dann noch Physik", 900)
        await until(lambda: len(s.sent) == 2)
        await asyncio.sleep(0.15)
        up = s.screen.up
        await s.over()
        return up

    up = asyncio.run(go())
    assert ("Gehört." in s.screen.notes) is not in_bar and set(s.capture.notes) == {None}
    assert up is None if in_bar else up.endswith("Esc stoppt")


@pytest.mark.parametrize("speaks, note", [(False, "Gehört."), (True, "Ich höre zu …")])
def test_a_note_waits_until_the_picture_is_taken(service, speaks, note):
    s = service(["click 10 10 | A", "look"], ["click 20 20 | B", 'done "ok"'])
    grab, came = s.capture.grab, []

    async def go():
        loop = asyncio.get_running_loop()

        def slow(*a):
            if s.clicks and not came:
                came.append(1)
                loop.call_soon_threadsafe(s.talk._called if speaks else lambda: s.talk.say("dann Physik"))
                time.sleep(0.02)
            return grab(*a)

        s.capture.grab = slow
        s.talk.say("öffne Moodle")
        await until(lambda: note in s.screen.notes)
        s.talk._nothing()
        await s.over()

    asyncio.run(go())
    assert came and set(s.capture.notes) == {None}


def test_a_picture_that_fails_keeps_no_note_back(service):
    s = service([0.1, "click 10 10 | A", "look"], talk_messages="none")

    async def go():
        s.talk.say("öffne Moodle")
        await until(lambda: s.sent)
        s.capture.fails = True
        await s.over()

    asyncio.run(go())
    assert "grim failed" in s.screen.up


def test_what_it_waits_for_is_told_without_a_bar_too(service):
    s = service(["click 10 10 | Senden", "click 20 20 | Jetzt bezahlen", 'done "ok"'], ['done "ok"'])
    s.talk.cfg.talk_ask_send, s.talk.cfg.talk_review_s = "never", 0.1

    async def go():
        s.talk.say("schreib Anna")
        await until(lambda: any("Senden" in note for note in s.screen.notes))
        assert not s.clicks
        await until(lambda: s.talk._question is not None)
        await s.hear(300, "ja")
        assert s.screen.up == "Ich höre zu …"
        await s.hear("bitte", 900)
        await s.over()

    asyncio.run(go())
    assert s.clicks == [(10, 10), (20, 20)]


def test_the_bar_knows_that_something_runs_whatever_else_it_shows(service):
    s = service(["click 10 10 | A", 60.0])

    async def go():
        assert not s.talk.brief()["busy"]
        await s.hear(300, "Hyprfall öffne Moodle", 300)
        await until(lambda: s.sent)
        assert not s.talk.brief()["busy"]  # they are still saying it
        await s.hear(600)
        await until(lambda: s.clicks)
        await s.hear("nein", 270)
        brief = s.talk.brief()
        assert brief["busy"] and brief["indicator"] == "listening"
        await s.talk.stop(app.OVER)
        assert not s.talk.brief()["busy"]

    asyncio.run(go())


def test_how_long_answers_stay_is_known_from_the_start_and_changes_at_once(service):
    s = service(talk_answers_stay="until_closed")

    async def go():
        before = s.talk.overlay.stay
        await s.talk.set("talk_answers_stay", "longer")
        return before, s.talk.overlay.stay

    assert asyncio.run(go()) == ("until_closed", "longer")


@pytest.mark.parametrize("ends", ["done", "failed", "stopped"])
def test_the_time_of_an_answer_begins_when_the_request_is_over_however_it_ends(service, ends):
    last = {"done": 'done ""', "failed": agent.AgentError("overloaded"), "stopped": 60.0}[ends]
    s = service(['show "Zehn Franken."', last])

    async def go():
        w = Watcher(s.talk)
        s.talk.say("was kostet das")
        await until(lambda: w.cards)
        if ends == "stopped":
            await s.talk.stop(app.STOPPED)
        await s.over()
        return [(m["card"]["more"], m["stay"] > 0) for m in w.got if m["op"] == "set"]

    drawn = asyncio.run(go())
    assert drawn[0] == (True, False) and drawn[-1] == (False, True)


def test_the_journal_says_what_became_of_it_and_never_the_words(service, capsys):
    s = service(["click 10 10 | A", 60.0], ["heard", "click 20 20 | B", 60.0], ["look"], [60.0])

    async def go():
        await s.begin()
        await s.hear("und dann noch Physik", 900)
        await until(lambda: len(s.clicks) == 2)
        await s.hear("hast du Hunger", 900)
        await until(lambda: len(s.sent) == 4)
        s.talk.ear.for_others()
        for said in ("ich koche Nudeln", "mit viel Käse", "und einem Salat"):  # a film would go on like that
            await s.hear(said, 900)
        await s.talk.stop(app.OVER)

    asyncio.run(go())
    out = capsys.readouterr().out
    lines = [line.split(" ", 1)[1] for line in out.splitlines() if "in between" in line]
    assert lines == [
        "said in between: 4 words, taken",
        "said in between: 3 words, not for it",
        "said in between: 3 words, without the name, people are talking",
    ]
    assert not any(word in out for word in ("Physik", "Hunger", "Nudeln", "Moodle"))


# --- a question


@pytest.mark.parametrize(
    "how, clicked",
    [
        (lambda s: s.hear("ja", 900), True),
        (lambda s: s.hear("ja mach das", 900), True),
        (lambda s: s.hear("nein", 900), False),
        (lambda s: s.hear("öffne lieber Physik", 900), False),
        (lambda s: asyncio.sleep(0, s.talk.answer(True)), True),
        (lambda s: asyncio.sleep(0, setattr(s.screen, "reply", True)), True),
        (lambda s: asyncio.sleep(0, setattr(s.screen, "reply", False)), False),
    ],
)
def test_a_question_is_answered_by_voice_window_or_dialog(service, how, clicked):
    s = service(["click 10 10 | Jetzt bezahlen", 'done "ok"'], ['done "nicht bezahlt"'])

    async def go():
        await s.hear(300, "Hyprfall mach weiter mit der Bestellung", 900)
        await until(lambda: s.talk._question)
        state = s.talk.state()
        assert state["phase"] == "asking" and state["question"] == "„Jetzt bezahlen“ anklicken?"
        await how(s)
        await s.over()

    asyncio.run(go())
    assert bool(s.clicks) == clicked and len(s.screen.questions) == 1
    assert clicked or "refused" in s.sent[1] or "öffne lieber Physik" in s.sent[1]


def test_agreement_that_is_no_plain_yes_is_for_claude_to_weigh(service):
    s = service(["click 10 10 | Jetzt bezahlen", 'done "ok"'], ['done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall mach weiter mit der Bestellung", 900)
        await until(lambda: s.talk._question is not None)
        await s.hear("passt so", 900)
        await s.over()

    asyncio.run(go())
    assert not s.clicks and "'passt so'" in s.sent[1]


@pytest.mark.parametrize("said, goes_on", [("nein", True), ("nein vergiss es", True), ("nein brich ab", False)])
def test_a_stop_in_the_answer_ends_all_of_it_and_a_no_only_the_step(service, said, goes_on):
    s = service(["click 10 10 | Jetzt bezahlen", 'done "ok"'], ['done "dann nicht"'])

    async def go():
        await s.hear(300, "Hyprfall mach weiter mit der Bestellung", 900)
        await until(lambda: s.talk._question is not None)
        await s.hear(said, 900)
        await s.over()

    asyncio.run(go())
    assert not s.clicks and (len(s.sent) == 2) is s.talk.history[0]["ok"] is goes_on


@pytest.mark.parametrize(
    "said, clicked, told",
    [
        ("ja und danach noch Physik", True, True),
        ("ja mach das jetzt", True, False),
        ("nein lieber an Bob", False, True),
        ("ja das ist falsch", False, True),
        ("nein danke", False, False),
        ("nein bitte nicht", False, False),
    ],
)
def test_a_wish_behind_the_answer_is_heard_too(service, said, clicked, told):
    s = service(["click 10 10 | Jetzt bezahlen", "click 20 20 | A", "look"], ["heard", 'done "ok"'], ['done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall mach weiter mit der Bestellung", 900)
        await until(lambda: s.talk._question is not None)
        await s.hear(said, 900)
        await s.over()

    asyncio.run(go())
    assert len(s.clicks) == 2 * clicked  # a yes and what comes after it cut nothing short
    assert (repr(said) in "".join(s.sent)) is told


@pytest.mark.parametrize("said", ["stopp", "ok abbrechen", "nein"])
def test_a_step_without_claude_is_stopped_at_its_question_too(service, monkeypatch, said):
    s = service(talk_ask_close="always")
    front = {"address": "0xa", "class": "firefox", "at": [0, 0], "size": [100, 50]}
    monkeypatch.setattr(hypr, "active_window", lambda: front)

    async def go():
        s.talk.say("Tab schliessen")
        await until(lambda: s.talk._question is not None)
        await s.hear(300, said, 900)
        await s.over()

    asyncio.run(go())
    assert not s.sent and not [e for e in s.did if e[0] == "key_down"]


def test_what_they_asked_for_is_no_question(service):
    s = service(["click 10 10 | Log in", 'done "angemeldet"'])

    async def go():
        await s.hear(300, "Hyprfall logge dich ein", 900)
        await s.over()

    asyncio.run(go())
    assert s.clicks and not s.screen.questions


# --- the key


class Key:
    combo = "SUPER + SPACE"

    def __init__(self, held=1.0):
        self.held = held

    async def released(self, limit_s):
        return self.held


@pytest.fixture
def press(service, monkeypatch):
    """`press(s, sound, held)`: with a microphone that is only on for it."""

    async def go(s, *parts, held=1.0, error=None):
        class Recorder:
            def __init__(self, wanted, on_pcm):
                self.on_pcm = on_pcm

            async def start(self):
                if error:
                    raise error
                await hear(self.on_pcm, *(silence(p) if isinstance(p, int) else s.voice.say(p) for p in parts))

            async def stop(self, tail_s=0):
                return b""

        monkeypatch.setattr(app.mic, "Recorder", Recorder)
        s.talk._stream, s.talk._mic = None, ("off", "")
        await s.talk._press(Key(held))
        await s.over()

    return go


def test_what_is_said_with_the_key_is_done(service, press):
    s = service(["click 10 10 | A", 'done "ok"'])
    asyncio.run(press(s, "öffne Moodle", 300))
    assert "'öffne Moodle'" in s.sent[0] and "did not say your name" not in s.sent[0]
    assert s.clicks == [(10, 10)] and s.screen.messages == [("ok", False)]


@pytest.mark.parametrize("second, taken", [("white", 0), ("black", 1)])
def test_the_picture_is_from_the_key_without_notes_and_popups(service, press, monkeypatch, second, taken):
    s = service(['done "ok"'])
    s.capture.colors, seen = ["white", second], []
    monkeypatch.setattr(hypr, "layers", lambda: {"bar"} | ({"popup"} if s.capture.given else set()))
    do = s.talk._do
    s.talk._do = lambda job, view=None: seen.append(view) or do(job, view)
    asyncio.run(press(s, "öffne Moodle", 60))  # no pause: the words come when the key is up
    assert seen[0].image is s.capture.given[taken] and s.capture.notes[:2] == [None, None]


@pytest.mark.parametrize("sound, note", [((600,), "Nichts gehört"), (("stopp", 60), "Gestoppt.")])
def test_silence_and_stop_start_nothing(service, press, sound, note):
    s = service()
    asyncio.run(press(s, *sound))
    assert not s.sent and note in s.screen.notes[-1]


def test_a_short_tap_explains_the_key_or_stops_what_runs(service, press):
    s = service([60.0, "click 1 1 | A"])
    asyncio.run(press(s, 90, held=0.05))
    assert not s.sent and s.screen.notes[-1] == "Super + Leertaste halten, während du sprichst."

    async def go():
        s.talk.say("öffne Moodle")
        await until(lambda: s.sent)
        await press(s, 90, held=0.05)

    asyncio.run(go())
    assert s.screen.notes[-1] == "Gestoppt." and not s.clicks


@pytest.mark.parametrize("kind, said", [("none", "kein Mikrofon"), ("in_call", "Discord"), ("failed", "geklappt")])
def test_a_microphone_that_cannot_be_used_is_explained(service, press, kind, said):
    s = service()
    asyncio.run(press(s, error=MicError("Discord", kind)))
    text, urgent = s.screen.messages[0]
    assert said in text and urgent and not s.sent and s.talk.state()["phase"] == "ready"


def test_nothing_is_recorded_behind_the_lock_screen(service, press, monkeypatch):
    s = service()
    monkeypatch.setattr(hypr, "locked", lambda: True)
    asyncio.run(press(s, error=AssertionError("recorded")))
    assert not s.sent and not s.screen.notes


# --- at once, and written


def test_a_plain_request_needs_no_claude_but_it_hears_of_it(service):
    s = service(['done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall scroll runter", 420)
        await s.over()
        assert not s.sent and [e[0] for e in s.did[:-1]] and s.talk.history[0]["ok"]
        await s.write("was steht da")

    asyncio.run(go())
    assert "They said 'scroll runter' since, and hyprfall did it at once" in s.sent[0]
    s = service(['done "ok"'], talk_quick=False)
    asyncio.run(s.talk.once("scroll runter"))
    assert "'scroll runter'" in s.sent[0]


def test_what_is_written_in_the_window_is_about_the_window_behind_it(service, monkeypatch):
    s, focused = service(['done "ok"']), []
    windows = [
        {"class": APP_ID, "address": "0xw", "focusHistoryID": 0},
        {"class": "old", "address": "0x1", "focusHistoryID": 2},
        {"class": "browser", "address": "0x2", "focusHistoryID": 1},
    ]
    monkeypatch.setattr(hypr, "active_window", lambda: windows[0])
    monkeypatch.setattr(hypr, "visible_windows", lambda: windows)
    monkeypatch.setattr(hypr, "focus_window", focused.append)

    async def go():
        await s.write("  öffne\nMoodle ")

    asyncio.run(go())
    assert focused == ["0x2"] and "'öffne Moodle'" in s.sent[0]


# --- the conversation


def test_a_new_conversation_hears_what_was_before_and_an_old_one_is_let_go(service):
    s = service(['done "Moodle ist offen."'], ['done "ok"'], ['done "ok"'])

    async def go():
        await s.write("öffne Moodle")
        s.claudes[0].pictures = app.MAX_PICTURES + 1
        await s.write("und jetzt Physik")
        s.talk.past = [app.replace(p, at=p.at - 3600) for p in s.talk.past]
        s.claudes[1].alive = False
        await s.write("öffne Moodle")

    asyncio.run(go())
    assert "Installed apps: Files, Firefox." in s.sent[0] and "Outcome" not in s.sent[0]
    assert "'öffne Moodle'. Outcome: Moodle ist offen." in s.sent[1] and not s.claudes[0].alive
    assert "Outcome" not in s.sent[2]


@pytest.mark.parametrize("said, asks", [("ja mach das", False), ("öffne Physik", True)])
def test_a_yes_to_claudes_own_question_counts_for_the_step(service, said, asks):
    s = service(['done "Soll ich dich anmelden?"'], ["click 10 10 | Log in", 'done "ok"'])
    s.screen.reply = True
    s.talk._claude = "claude"

    async def go():
        await s.write("geh auf Moodle")
        s.talk.past[-1] = app.replace(s.talk.past[-1], outcome="Soll ich dich anmelden?" if not asks else "Offen.")
        await s.write(said)

    asyncio.run(go())
    assert bool(s.screen.questions) == asks and s.clicks


# --- when it does not work


@pytest.mark.parametrize(
    "breaks, told",
    [
        (lambda s: setattr(s.capture, "fails", True), "grim failed"),
        (lambda s: setattr(s, "monitor", type("Blind", (Monitor,), {"error": "cannot read the keyboard"})), "keyboard"),
        (lambda s: setattr(s.talk, "_make_backend", lambda: 1 / 0), "ZeroDivisionError"),
        (lambda s: setattr(s.talk, "_make_conversation", _signed_out), "nicht angemeldet"),
        (lambda s: s.answers.insert(0, [agent.AgentError("only looks", "stuck")]), "tut sich nichts mehr"),
        (lambda s: s.answers.insert(0, [agent.AgentError("gave up", "too_long")]), "mach weiter"),
    ],
)
def test_the_user_hears_what_went_wrong(service, capsys, breaks, told):
    s = service(["click 10 10 | A"])
    breaks(s)

    async def go():
        await s.write("öffne Moodle")

    asyncio.run(go())
    [(text, urgent)] = s.screen.messages
    assert told in text and urgent and not s.clicks and s.talk.state()["phase"] == "ready"


def _signed_out():
    raise agent.AgentError("Please run /login", "signed_out")


def test_two_agents_do_not_act_at_once(service):
    s = service()
    with acting():
        result = asyncio.run(s.talk.once("öffne Moodle"))
    assert not result.ok and "Another Freefall agent" in result.text and not s.sent


@pytest.mark.parametrize("reason, told", [("took over", "Maus und Tastatur"), ("time", "0 Sekunden"), ("Esc", None)])
def test_what_ended_it_is_said_and_claude_hears_of_it_next_time(service, reason, told):
    s = service(["click 10 10 | A", 60.0], ['done "ok"'], talk_max_seconds=0.3 if reason == "time" else 300)
    why = {"took over": desktop.TOOK_OVER, "Esc": desktop.ESCAPE}.get(reason)

    async def go():
        s.talk.say("öffne Moodle")
        await until(lambda: s.clicks)
        if why:
            s.talk._job.kill.trigger(why)
        await s.over()
        await s.write("mach weiter")

    asyncio.run(go())
    shown = s.screen.messages[0][0] if told else s.screen.notes
    assert told in shown if told else "Gestoppt." in shown
    assert "They stopped the last request" in s.sent[1] and "Run until then: click on A." in s.sent[1]


def test_answers_can_be_kept_off_the_desktop(service):
    s = service(['done "ok"'], talk_messages="none")

    async def go():
        await s.write("öffne Moodle")

    asyncio.run(go())
    assert not s.screen.messages and s.screen.notes[-1] == "ok"
    s = service(['done "ok"'], talk_messages="none", talk_notes=False)
    asyncio.run(go())
    assert not s.screen.messages and not s.screen.notes


def test_the_log_never_has_the_words(service, capsys):
    s = service(['done "Geheime Antwort"'])

    async def go():
        await s.hear(300, "Hyprfall öffne Moodle", 900)
        await s.over()

    asyncio.run(go())
    out = capsys.readouterr().out
    assert "2 words, first line" in out and "Moodle" not in out and "Geheim" not in out


# --- the bar and the text on the screen


class Watcher:
    """What draws on the screen: hides at once and remembers everything."""

    def __init__(self, talk):
        self.talk, self.got, self.up = talk, [], False
        talk.overlay = app.Overlay(self.draw)
        talk.overlay.on_typing = talk._typing
        talk.overlay.attach()
        self.got.clear()

    def draw(self, message):
        self.got.append(message)
        if message["op"] == "hide":
            self.up = False
            asyncio.get_running_loop().call_soon(self.talk.overlay.received, {"do": "hidden", "id": message["id"]})
        elif message["op"] in ("set", "unhide"):
            self.up = True

    @property
    def cards(self):
        return [m["card"]["text"] for m in self.got if m["op"] == "set" and m.get("card")]


def test_an_answer_stands_on_the_screen_until_something_else_is_asked(service):
    s = service(
        ['show "Zehn Franken."', "circle 10 10 20 10 | hier", 'done ""'],
        ["none"],
        ["none"],
        ["click 1 1 | A", 'done "ok"'],
    )

    async def go():
        w = Watcher(s.talk)
        await s.write("was kostet das")
        assert w.cards[-1] == "Zehn Franken." and w.up and s.talk.overlay.showing
        assert not s.screen.messages and not [m for m in w.got if m["op"] == "toast"]
        assert s.talk.history[0]["text"] == "Zehn Franken."
        grab, seen = s.capture.grab, []
        s.capture.grab = lambda *a: seen.append(w.up) or grab(*a)
        await s.write("klick auf A")
        assert seen and not any(seen)  # no picture ever has it on it
        assert not s.talk.overlay.showing or [m for m in w.got if m["op"] == "toast"]
        assert w.got[-1]["op"] == "toast" and w.got[-1]["text"] == "ok" and s.clicks

    asyncio.run(go())


@pytest.mark.parametrize("answer", ["Zehn Franken.", "overloaded"])
@pytest.mark.parametrize(
    "before, after",
    [
        ((), "scroll runter"),
        ((), "klick auf A"),
        (("und dann", 270), "noch Physik"),
        (("nein dann", 270), "noch Physik"),
        (("Hyprfall",), "scroll runter"),
    ],
)
def test_what_they_cannot_have_read_yet_goes_by_itself(service, answer, before, after):
    """They have said that before the answer was up."""
    good, ready = answer != "overloaded", asyncio.Event()
    ends = [f'show "{answer}"', "note 10 10 | hier", 'done ""'] if good else [agent.AgentError(answer)]
    s = service(["click 10 10 | A", ready, *ends], ["click 20 20 | B", 'done "ok"'])

    async def go():
        w = Watcher(s.talk)
        await s.begin()
        if before:
            await s.hear(*before)
        else:
            s.talk._job.late.append((after, False))
        if s.talk._job.held:
            s.talk._long_enough()
        ready.set()
        await until(lambda: s.talk.history)
        if before:
            await s.hear(after, 900)
        await until(lambda: len(s.talk.history) == 2)
        await s.over()
        assert "clear" not in [m["op"] for m in w.got]
        shown = [m for m in w.got if m["op"] == "set"]
        assert not good or shown[-1]["card"]["text"] == answer and shown[-1]["stay"] and not shown[-1]["marks"]
        assert good or any(answer in m["text"] for m in w.got if m["op"] == "toast")

    asyncio.run(go())


@pytest.mark.parametrize("stay", ["reading", "until_closed"])
@pytest.mark.parametrize("said", ["scroll runter", "klick auf A"])
def test_who_closes_answers_themself_keeps_them_through_the_next_request(service, stay, said):
    s = service(['show "Zehn Franken."', 'done ""'], ["click 10 10 | A", 'done "ok"'], talk_answers_stay=stay)

    async def go():
        Watcher(s.talk)
        await s.write("was kostet das")
        await s.write(said)
        assert s.talk.overlay.showing is (stay == "until_closed")

    asyncio.run(go())


def test_they_can_read_on_while_claude_thinks(service):
    shows = asyncio.Event()
    s = service(["look"], [shows, 'show "Zehn Franken."', "look"], [60.0], [60.0])

    async def go():
        w = Watcher(s.talk)

        def back():
            return [m.get("only", "all") for m in w.got if m["op"] == "unhide"][-1]

        s.talk.overlay.toast("Gestoppt.")
        s.talk.say("was kostet das")
        await until(lambda: len(s.sent) == 2)
        assert back() == "input"  # what is up is about something else
        shows.set()
        await until(lambda: len(s.sent) == 3)
        assert back() == "all" and w.up and s.talk._job is not None
        s.talk._job.late.append(("und das", False))
        s.talk._job.kill.trigger(app.TIMED_OUT)
        await until(lambda: len(s.sent) == 4)
        assert back() == "all" and s.talk.overlay.showing  # nor has the next one anything to show yet
        await s.talk.stop(app.OVER)

    asyncio.run(go())


def test_claude_takes_away_what_it_has_put_up(service):
    s = service(['show "Zehn Franken."', "note 10 10 | hier", "look"], ["clear", 'show "Elf."', 'done ""'])

    async def go():
        w = Watcher(s.talk)
        await s.write("was kostet das")
        last = [m for m in w.got if m["op"] in ("set", "clear")]
        assert "clear" in [m["op"] for m in last] and last[-1]["card"]["text"] == "Elf." and not last[-1]["marks"]

    asyncio.run(go())
    assert s.talk.history[0]["text"] == "Elf."


def test_without_anything_to_draw_on_the_answer_is_a_message(service):
    s = service(['show "Zehn Franken."', 'done ""'])
    asyncio.run(s.write("was kostet das"))
    assert s.screen.messages == [("Zehn Franken.", False)]


@pytest.mark.parametrize("words", ["mach das weg", "danke", "stopp"])
def test_the_answer_goes_away_by_voice(service, words):
    s = service(['show "Zehn Franken."', 'done ""'])

    async def go():
        Watcher(s.talk)
        await s.write("was kostet das")
        await s.write(words)
        assert not s.talk.overlay.showing and len(s.sent) == 1

    asyncio.run(go())


def test_the_bar_never_says_ready_when_nobody_can_be_heard(service):
    s = service()

    async def go():
        t = s.talk
        assert t.indicator() == "ready"
        for mic_state, shown in (("none", "deaf"), ("in_call", "deaf"), ("muted", "deaf"), ("off", "starting")):
            t._mic = (mic_state, "x")
            assert t.indicator() == shown and not t.brief()["open"]
        t._mic = ("on", "Mic")
        t.ear.fed_at -= 60
        assert t.indicator() == "deaf" and t.brief()["microphone"][1] == "no sound"
        t.problems["claude"] = "gone"
        assert t.indicator() == "problem"

    asyncio.run(go())


def test_mute_switches_the_microphone_off_and_survives_a_restart(service, monkeypatch):
    s = service()

    async def go():
        ran = []

        async def run(self):
            ran.append(1)
            await asyncio.sleep(60)

        monkeypatch.setattr(app.mic.Stream, "run", run)
        s.talk.mute(True)
        assert s.talk._stream is None and s.talk.indicator() == "muted" and s.talk._muted_file.exists()
        assert app.Talk(s.talk.cfg, speech=s.voice, screen=s.screen).muted
        s.talk.mute(False)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert ran and s.talk.indicator() == "starting" and not s.talk._muted_file.exists()
        s.talk._end("microphone")
        await asyncio.sleep(0)

    asyncio.run(go())


def test_the_bar_hears_of_every_change_at_once_and_takes_the_notes_place(service, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # the whole path would be too long for a socket
    s = service(['done "ok"'])

    async def go():
        s.talk.control.path = Path("bar.sock")
        await s.talk.control.start()
        reader, writer = await asyncio.open_unix_connection("bar.sock")
        writer.write(b'{"do":"watch","brief":true,"id":1}\n')
        first = json.loads(await reader.readline())
        assert first["answer"] == 1 and first["state"]["indicator"] == "ready"
        await s.hear(300, "Hyprfall mach das", 900)
        await s.over()
        seen = []
        while not seen or seen[-1][:2] != ("ready", True):
            state = json.loads(await asyncio.wait_for(reader.readline(), 2))["state"]
            seen.append((state["indicator"], state["open"]))
        names = [n for n, _ in seen]
        assert names[0] == "listening" and "working" in names
        assert not s.screen.notes or all("Höre" not in n for n in s.screen.notes)
        writer.close()
        await until(lambda: not s.talk.control.in_bar)
        await s.talk.control.stop()

    asyncio.run(go())


def test_who_types_a_follow_up_is_waited_for(service):
    s = service([0.05, "click 1 1 | A", 'done "a"'], ["click 2 2 | B", 'done "b"'])

    async def go():
        Watcher(s.talk)
        s.talk.say("mach A")
        await until(lambda: s.talk._job and s.talk._job.run)
        s.talk.overlay.received({"do": "typing", "on": True})
        await asyncio.sleep(0.15)
        assert not s.clicks
        s.talk.say("nein B")
        s.talk.overlay.received({"do": "typing", "on": False})
        await s.over()
        assert len(s.clicks) == 1 and "nein B" in s.sent[1]

    asyncio.run(go())


def test_forget_everything_begins_anew(service):
    s = service(['done "a"'], ['done "b"'])

    async def go():
        await s.write("mach A")
        assert s.talk.past and s.talk.history
        await s.write("vergiss alles")
        assert not s.talk.past and not s.talk.history and len(s.sent) == 1
        await s.write("mach B")
        assert len(s.claudes) == 2 and "mach A" not in s.sent[1]
        s.talk._end("tidy")

    asyncio.run(go())


def test_a_window_is_closed_without_claude_and_claude_helps_if_that_fails(service, monkeypatch):
    s, asked = service(['done "Welches Firefox?"']), []

    async def run(args, *, said, unsure=False):
        asked.append(args)
        return app.desk.Outcome(None if len(asked) == 1 else "no window of it", "closed it")

    monkeypatch.setattr(app.desk, "run", run)
    monkeypatch.setattr(app, "quick", lambda words: Quick(desk='close "Firefox"'))

    async def go():
        await s.write("schliess Firefox")
        assert asked == ['close "Firefox"'] and not s.sent and s.talk.history[0]["ok"]
        await s.write("schliess Firefox")
        assert len(s.sent) == 1 and "no window of it" in s.sent[0]

    asyncio.run(go())


def test_what_went_wrong_at_once_stays_on_the_screen(service):
    s = service()
    s.capture.fails = True

    async def go():
        w = Watcher(s.talk)
        await s.write("scroll runter")
        assert not s.talk.history[0]["ok"]
        shown = [m["op"] for m in w.got if m["op"] in ("set", "toast", "clear")]
        assert shown and shown[-1] != "clear"

    asyncio.run(go())


@pytest.mark.parametrize(
    "said, does",
    [
        ("ja", True),
        ("ja bitte", True),
        ("ja kein Problem", True),
        ("ja warum nicht", True),
        ("ja das ist falsch", False),
        ("okay falsch", False),
        ("ja andersrum", False),
        ("ja stattdessen das andere", False),
        ("yes wrong one", False),
        ("okay vergiss es", False),
        ("ok abbrechen", False),
        ("sicher nicht", False),
        ("ja aber erst morgen", False),
    ],
)
def test_a_yes_with_a_but_is_no_yes(service, said, does):
    s = service(["click 10 10 | Jetzt bezahlen", 'done "ok"'], ['done "ok"'], ['done "ok"'])

    async def go():
        await s.hear(300, "Hyprfall mach weiter mit der Bestellung", 900)
        await until(lambda: s.talk._question is not None)
        await s.hear(said, 900)
        await s.over()

    asyncio.run(go())
    assert bool(s.clicks) is does


def test_nothing_is_done_while_they_write_in_the_box(service):
    s = service(["click 10 10 | A", 'done "ok"'])

    async def go():
        w = Watcher(s.talk)
        s.talk.overlay.received({"do": "typing", "on": True})
        s.talk.say("klick auf A")
        await until(lambda: s.sent)
        s.talk.answer(True)  # nor does anything else let it go on
        s.talk._nothing()
        await asyncio.sleep(0.2)
        assert not s.clicks and w.talk._job.held
        s.talk.overlay.received({"do": "typing", "on": False})
        await s.over()
        assert s.clicks

    asyncio.run(go())


def test_the_ear_forgets_a_recording_that_never_began(service):
    s = service()

    class Broken:
        combo = "SUPER + SPACE"

        async def released(self, _):
            raise app.HotkeyError("gone", "lost")

    async def go():
        await s.talk._press(Broken())
        assert not s.talk.ear._recording and s.talk.ear._now is None

    asyncio.run(go())


def test_muted_means_that_the_microphone_is_off_whatever_the_disk_says(service, monkeypatch):
    s = service()

    async def go():
        s.talk._muted_file = s.talk._folder / "not" / "there"
        with pytest.raises(OSError):
            s.talk.mute(True)
        assert s.talk._stream is None and s.talk.indicator() == "muted"

    asyncio.run(go())


@pytest.mark.parametrize("answer, still_writing", [(['show "Zehn."', 'done ""'], False), (["ignore"], True)])
def test_words_without_the_name_end_the_writing_only_if_they_were_meant(service, answer, still_writing):
    s = service(answer)

    async def go():
        w = Watcher(s.talk)
        s.talk.overlay.received({"do": "typing", "on": True})
        s.talk._take("was kostet das", unsure=True)
        await until(lambda: s.sent)
        await asyncio.sleep(0.1)
        closed = [m for m in w.got if m["op"] == "input" and not m["open"]]
        assert bool(closed) is not still_writing
        s.talk.overlay.received({"do": "typing", "on": False})
        await s.over()
        assert bool(w.cards) is not still_writing

    asyncio.run(go())


def test_a_voice_while_speech_to_text_loads_is_no_problem(service):
    s = service()

    async def go():
        s.talk._speech = None
        assert await s.talk.transcribe(b"", 16000) == "" and not s.talk.problems

    asyncio.run(go())


def test_a_conversation_with_many_pictures_is_replaced_before_the_next_request(service):
    s = service(['done "Zehn."'], ['done "ok"'])

    async def go():
        await s.write("was kostet das")
        first = s.talk._conversation
        first.pictures = app.MAX_PICTURES + 1
        s.talk._claude = "claude"
        s.talk._ready_again()
        await until(lambda: s.talk._conversation is not first)
        ready = s.talk._conversation
        await s.write("und im Jahr")
        assert s.talk._conversation is ready and "was kostet das" in s.sent[-1]  # it knows what came before
        s.talk._end("tidy")

    asyncio.run(go())


def test_a_new_conversation_knows_what_was_shown_and_nothing_it_has_not_heard(service):
    s = service(["circle 10 10 200 200 | Bluetooth", 'done ""'], ['done "ok"'])
    s.talk._claude = "claude"

    async def go():
        Watcher(s.talk)
        await s.write("zeig mir wie ich Bluetooth einschalte")
        for _ in range(7):
            await s.talk._quickly("lauter", app.Quick(program=("true",)))
        s.talk._notes.append(app.TAKEN_BACK)
        s.talk._conversation.pictures = app.MAX_PICTURES + 1
        await s.write("fertig")

    asyncio.run(go())
    assert "drew circle 'Bluetooth'" in s.sent[1] and "shown to them" in s.sent[1]
    assert app.TAKEN_BACK not in s.sent[1] and s.sent[1].count("lauter") == 7


def test_the_sound_goes_off_at_once_only_if_it_was_surely_meant():
    off = app.Quick(program=("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"))
    assert app._elsewhere("mach den Ton aus", off) and not app._elsewhere("Ton aus", off)
