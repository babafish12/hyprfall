"""`freefall talk`, the service: from what is said or pressed to what runs, and
back to the user."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

import brain_host
from talk_fakes import Claude, Voice, hear, silence

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from PIL import Image

    from freefall import _hyprland as hypr
    from freefall.audio.linux import MicError
    from freefall.capture import displays
    from freefall.config import Config
    from freefall.safety.acting import acting
    from freefall.talk import agent, app, desktop, hotkey, quick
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
        lines = ["workspace>>2", "custom>>other", "custom>>freefall-talk", "configreloaded>>", "custom>>freefall-talk"]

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
        await until(lambda: compositor["binds"])
        fails.extend("xx")
        compositor["binds"].clear()
        writers[-1].write(b"configreloaded>>\n")
        await until(lambda: "timed out" in " ".join(s.talk.state()["problems"]))
        assert s.talk.state()["phase"] == "problem"
        await until(lambda: compositor["binds"] and not s.talk.problems)
        writers[-1].write(b"custom>>freefall-talk\n")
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
    """The screen changes with everything that is done. `notes`: freefall's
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

    async def write(self, words):
        self.talk.say(words)
        await self.over()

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
    }.items():
        monkeypatch.setattr(desktop, name, value)
    return lambda *answers, **settings: Service(tmp_path, *answers, **settings)


# --- saying it


def test_a_request_after_the_name_is_done_and_answered(service):
    s = service(['done "Moodle ist offen."'])

    async def go():
        await s.hear(300, "Freefall öffne Moodle", 900)
        await s.over()

    asyncio.run(go())
    assert "The person says: 'öffne Moodle'" in s.sent[0] and "did not say your name" not in s.sent[0]
    assert s.screen.messages == [("Moodle ist offen.", False)] and s.talk.ear.is_open
    assert set(s.capture.notes) == {None}, "freefall's own notes are not in the picture"


def test_claude_hears_it_in_the_pause_but_nothing_runs_before_it_is_certain(service):
    s = service(["click 10 10 | A", 'done "ok"'])

    async def go():
        await s.hear(300, "Freefall öffne Moodle", 300)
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
        await s.hear(300, "Freefall öffne Moodle", 300)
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
        await s.hear(300, "Freefall öffne Moodle", 900)
        await s.over()
        await s.hear("und jetzt Physik", 900)
        await s.over()

    asyncio.run(go())
    assert "'und jetzt Physik'" in s.sent[1] and "They did not say your name this time" in s.sent[1]
    assert len(s.claudes) == 1 and [h["text"] for h in s.talk.history] == ["Physik ist offen.", "Moodle ist offen."]


def test_talk_that_was_not_for_freefall_leaves_no_trace(service):
    s = service(['done "ok"'], ["ignore"])

    async def go():
        await s.hear(300, "Freefall öffne Moodle", 900)
        await s.over()
        await s.hear("hast du Hunger", 900)
        await s.over()

    asyncio.run(go())
    assert len(s.sent) == 2 and len(s.talk.history) == 1 and len(s.screen.messages) == 1 and s.screen.up is None


def test_more_said_while_it_works_belongs_to_it(service):
    s = service(["click 10 10 | A", 4.0, "click 11 11 | old"], ["click 20 20 | Physik", 'done "beides"'])

    async def go():
        await s.hear(300, "Freefall öffne Moodle", 900)
        await until(lambda: s.clicks)
        await s.hear("und dann noch Physik", 900)
        await s.over()

    asyncio.run(go())
    assert "Meanwhile the person says: 'und dann noch Physik'" in s.sent[1] and "Run so far: click 10 10" in s.sent[1]
    assert s.clicks == [(10, 10), (20, 20)] and s.screen.messages == [("beides", False)]


def test_everything_waits_while_somebody_speaks(service):
    s = service([0.15, "click 10 10 | A", 'done "ok"'], ['done "ok"'])

    async def go():
        await s.hear(300, "Freefall öffne Moodle", 900)
        await until(lambda: s.sent)
        await s.hear("und")  # they begin
        await asyncio.sleep(0.25)
        assert not s.clicks
        await s.hear("so weiter", 900)
        await s.over()

    asyncio.run(go())
    assert "'und so weiter'" in s.sent[1]


def test_stop_needs_no_name(service):
    s = service([9.0, "click 1 1 | A"])

    async def go():
        await s.hear(300, "Freefall öffne Moodle", 900)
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
        await s.hear(300, "Freefall öffne Moodle", 900)
        await until(lambda: len(s.talk.history) == 2)

    asyncio.run(go())
    assert "'und dann Physik'" in s.sent[1]


def test_a_draft_ends_with_the_microphone(service):
    s = service(["click 10 10 | A", 'done "ok"'], ['done "ok"'])

    async def go():
        await s.hear(300, "Freefall öffne Moodle", 300)
        await until(lambda: s.sent)
        s.talk._mic_is("muted", "Mic")
        await s.over()
        s.talk._mic_is("on", "Mic")
        await s.hear(300, "Freefall öffne Physik", 900)
        await s.over()

    asyncio.run(go())
    assert not s.clicks and len(s.talk.history) == 1
    assert "Forget their last words" in s.sent[1]


def test_only_the_name_asks_what_they_want(service):
    s = service(['done "ok"'])

    async def go():
        await s.hear(300, "Freefall", 900)
        await until(lambda: s.screen.up == "Ich höre zu …")
        assert s.talk._job is None
        await s.hear("öffne Moodle", 900)
        await s.over()

    asyncio.run(go())
    assert "'öffne Moodle'" in s.sent[0]


def test_nothing_is_heard_behind_the_lock_screen(service, monkeypatch):
    s = service()
    monkeypatch.setattr(hypr, "locked", lambda: True)
    asyncio.run(s.hear(300, "Freefall öffne Moodle", 900))
    assert s.talk._job is None and not s.sent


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
        await s.hear(300, "Freefall mach weiter mit der Bestellung", 900)
        await until(lambda: s.talk._question)
        state = s.talk.state()
        assert state["phase"] == "asking" and state["question"] == "„Jetzt bezahlen“ anklicken?"
        await how(s)
        await s.over()

    asyncio.run(go())
    assert bool(s.clicks) == clicked and len(s.screen.questions) == 1
    assert clicked or "refused" in s.sent[1] or "öffne lieber Physik" in s.sent[1]


def test_what_they_asked_for_is_no_question(service):
    s = service(["click 10 10 | Log in", 'done "angemeldet"'])

    async def go():
        await s.hear(300, "Freefall logge dich ein", 900)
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
    s = service([9.0, "click 1 1 | A"])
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
        await s.hear(300, "Freefall scroll runter", 420)
        await s.over()
        assert not s.sent and [e[0] for e in s.did[:-1]] and s.talk.history[0]["ok"]
        await s.write("was steht da")

    asyncio.run(go())
    assert "They said 'scroll runter' since, and freefall did it at once" in s.sent[0]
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
    s = service(["click 10 10 | A", 9.0], ['done "ok"'], talk_max_seconds=0.3 if reason == "time" else 300)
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
        await s.hear(300, "Freefall öffne Moodle", 900)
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


def test_the_bar_hears_of_every_change_at_once_and_takes_the_notes_place(service, tmp_path):
    s = service(['done "ok"'])

    async def go():
        s.talk.control.path = Path("bar.sock")
        await s.talk.control.start()
        reader, writer = await asyncio.open_unix_connection("bar.sock")
        writer.write(b'{"do":"watch","brief":true,"id":1}\n')
        first = json.loads(await reader.readline())
        assert first["answer"] == 1 and first["state"]["indicator"] == "ready"
        await s.hear(300, "Freefall mach das", 900)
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
        ("okay vergiss es", False),
        ("ok abbrechen", False),
        ("sicher nicht", False),
        ("ja aber erst morgen", False),
    ],
)
def test_a_yes_with_a_but_is_no_yes(service, said, does):
    s = service(["click 10 10 | Jetzt bezahlen", 'done "ok"'], ['done "ok"'], ['done "ok"'])

    async def go():
        await s.hear(300, "Freefall mach weiter mit der Bestellung", 900)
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
