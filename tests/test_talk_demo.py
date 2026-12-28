"""`hyprfall talk`, the demo: what it shows and for how long, that it ends when
nobody wants it any more, and that it leaves nothing behind."""

from __future__ import annotations

import asyncio
import sys

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall import _hyprland as hypr
    from freefall.talk.demo import demo
    from freefall.talk.words import Words

INDICATORS = {"listening", "thinking", "working", "asking", "ready", ""}


class QuickClock(asyncio.SelectorEventLoop):
    """Sleeping takes no time: the clock jumps to when the next one wakes up."""

    def __init__(self):
        super().__init__()
        self.now, select = 0.0, self._selector.select

        def jump(timeout):
            self.now += timeout or 0.0
            return select(0)

        self._selector.select = jump

    def time(self):
        return self.now


class Overlay:
    """What is on the screen, and since when. Has only what the demo may use."""

    def __init__(self):
        self.title = self.screen = self.toasted = ""
        self.text, self.marks, self.log = [], [], []
        self.running = False
        self.turned = asyncio.Event()

    def note(self, what, *more):
        self.log.append((asyncio.get_running_loop().time(), what, *more))
        self.turned.set()

    def begin(self, title, screen):
        self.title, self.screen, self.running = title, screen, True

    def say(self, paragraph):
        self.text.append(paragraph)
        self.note("say", paragraph)

    def mark(self, kind, *at, text=""):
        self.marks.append((kind, at, text))
        self.note("mark", kind, at, text)

    def toast(self, text, tone="plain", seconds=4.0):
        self.toasted = text
        self.note("toast", text, tone, seconds)

    def finish(self):
        self.running = False

    def clear(self):
        self.text, self.marks, self.toasted = [], [], ""
        self.note("clear")

    async def until(self, showing):
        while bool(self.text or self.marks) != showing:
            self.turned.clear()
            await self.turned.wait()

    @property
    def nothing_left(self):
        return not (self.text or self.marks or self.toasted or self.running)


def quickly(coro):
    with asyncio.Runner(loop_factory=QuickClock) as runner:
        return runner.run(coro)


@pytest.fixture
def show(monkeypatch):
    """Play it. `meanwhile(overlay, task)` runs beside it. What was on the
    screen, what the bar showed when, and how long it took."""

    def play(meanwhile=None, monitor=(1536, 960), mouse=(1000, 400), language="de"):
        width, height = monitor
        there = [{"name": "DP-9", "x": 0, "y": 0, "logical_width": 640, "logical_height": 480}]
        there += [{"name": "DP-1", "focused": True, "x": 640, "y": 9, "logical_width": width, "logical_height": height}]
        monkeypatch.setattr(hypr, "monitors", lambda: there)
        monkeypatch.setattr(hypr, "cursor", lambda: (640.0 + mouse[0], 9.0 + mouse[1]))

        async def main():
            overlay, bar, clock = Overlay(), [], asyncio.get_running_loop().time

            task = asyncio.create_task(demo(overlay, lambda i: bar.append((clock(), i)), Words(language)))
            if meanwhile is not None:
                await meanwhile(overlay, task)
            await asyncio.wait([task])
            return overlay, bar, clock()

        return quickly(main())

    return play


@pytest.mark.parametrize("language", ["de", "en"])
def test_it_shows_every_state_an_answer_a_circle_and_an_arrow(show, language):
    overlay, bar, took = show(language=language)
    assert 23 <= took <= 27 and overlay.nothing_left
    assert {i for _, i in bar} == INDICATORS and bar[0] == (0.0, "listening") and bar[-1] == (took, "")
    said = [e for e in overlay.log if e[1] == "say"]
    assert len(said) == 4 and [e[2] for e in overlay.log if e[1] == "mark"] == ["circle", "arrow"]
    assert overlay.title == Words(language)("demo_asked") and overlay.screen == "DP-1"
    assert [e[3] for e in overlay.log if e[1] == "toast"] == ["plain", "ok"]


@pytest.mark.parametrize("language", ["de", "en"])
def test_there_is_time_to_read_it(show, language):
    overlay, _, took = show(language=language)
    puts = [e for e in overlay.log if e[1] in ("say", "toast")]
    for (at, _, text, *_), until in zip(puts, [e[0] for e in puts[1:]] + [took], strict=True):
        assert until - at >= len(text) / 20, text


@pytest.mark.parametrize("size", [(1536, 960), (1280, 800), (5120, 1440), (1080, 1920)])
@pytest.mark.parametrize("at", [(0.7, 0.4), (0.2, 0.9), (0, 0), (0.999, 0.999), (0.999, 0), (-0.1, 0.5), (0.5, 1.2)])
def test_the_circle_is_around_the_mouse_and_the_arrow_comes_out_of_the_open(show, size, at):
    mouse = (at[0] * size[0], at[1] * size[1])
    overlay, _, _ = show(monitor=size, mouse=mouse)
    (x, y, w, h), (x1, y1, x2, y2) = (e[3] for e in overlay.log if e[1] == "mark")
    assert 0 <= x and x + w <= size[0] and 0 <= y and y + h <= size[1]
    if all(0 <= part < 1 for part in at):  # else it is on another monitor
        assert x <= mouse[0] <= x + w and y <= mouse[1] <= y + h
    assert 0 < x1 < size[0] and 0 < y1 < size[1]
    middle = (x + w / 2, y + h / 2)
    assert 0 < max(abs(x2 - middle[0]) - w / 2, abs(y2 - middle[1]) - h / 2) < 40  # it ends right beside it
    towards = [(a - m) * (b - m) for a, b, m in zip((x1, y1), (x2, y2), middle, strict=True)]
    assert min(towards) > 0 and abs(x1 - middle[0]) > abs(x2 - middle[0]) + 100  # and points at it


def test_who_closes_the_card_has_seen_enough(show):
    async def close(overlay, task):
        await asyncio.sleep(7)
        assert overlay.text and overlay.running
        overlay.clear()

    overlay, bar, took = show(close)
    assert took == pytest.approx(7) and overlay.nothing_left and bar[-1][1] == ""
    assert not [e for e in overlay.log if e[0] > 7 or e[1] == "toast" and e[0] >= 7]


@pytest.mark.parametrize("after", [1, 4, 7, 13, 20, 24])
def test_a_stop_ends_it_at_any_time_and_leaves_nothing(show, after):
    async def stop(overlay, task):
        await asyncio.sleep(after)
        task.cancel()

    overlay, bar, took = show(stop)
    assert took == pytest.approx(after) and overlay.nothing_left and bar[-1][1] == ""


def test_all_it_wants_to_know_is_the_monitor_and_where_the_mouse_is(monkeypatch):
    asked = []

    def silent(what):
        asked.append(what)
        raise hypr.HyprlandError("no answer")

    def nothing(what):
        asked.append(what)
        return {"x": 5, "y": 5} if what == "cursorpos" else []

    for answer in (nothing, silent):
        monkeypatch.setattr(hypr, "query", answer)
        overlay = Overlay()
        quickly(demo(overlay, lambda indicator: None, Words("de")))
        assert len(overlay.log) > 8 and overlay.screen == "" and overlay.nothing_left
    assert asked == ["monitors", "cursorpos"] * 2


def test_the_real_overlay_takes_all_of_it(monkeypatch):
    real = pytest.importorskip("freefall.talk.overlay").Overlay
    monkeypatch.setattr(hypr, "monitors", list)
    monkeypatch.setattr(hypr, "cursor", lambda: (700.0, 700.0))
    sent = []

    async def main():
        overlay = real(sent.append)
        overlay.attach()
        await demo(overlay, lambda indicator: None, Words("de"))
        return overlay.showing

    assert quickly(main()) is False
    content = [m for m in sent if m["op"] == "set"]
    assert sent[1]["op"] == "toast" and sent[-1]["op"] == "clear"
    assert content[0]["card"]["more"] is True and content[-1]["card"]["more"] is False
    assert [m["kind"] for m in content[-1]["marks"]] == ["circle", "arrow"]
