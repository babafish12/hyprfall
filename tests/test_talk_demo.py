"""`freefall talk`, the demo: what it shows and for how long, that it ends when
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

    def play(meanwhile=None, monitor=(1536, 960), language="de"):
        width, height = monitor
        there = [{"name": "DP-9", "logical_width": 640, "logical_height": 480}]
        there += [{"name": "DP-1", "focused": True, "logical_width": width, "logical_height": height}]
        monkeypatch.setattr(hypr, "monitors", lambda: there)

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


@pytest.mark.parametrize("size", [(1536, 960), (1280, 800), (3440, 1440), (1080, 1920)])
def test_the_arrow_points_at_the_circle_and_both_are_on_the_monitor(show, size):
    overlay, _, _ = show(monitor=size)
    (x, y, w, h), (x1, y1, x2, y2) = (e[3] for e in overlay.log if e[1] == "mark")
    assert all(0 < v < size[0] for v in (x, x + w, x1, x2)) and all(0 < v < size[1] for v in (y, y + h, y1, y2))
    out = ((x2 - x - w / 2) / (w / 2)) ** 2 + ((y2 - y - h / 2) / (h / 2)) ** 2
    assert 1.0 < out < 1.6 and (x1, y1) > (x2, y2)  # its head just outside of the line, the rest away from it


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


def test_all_it_wants_to_know_is_the_monitor(monkeypatch):
    asked = []

    def silent(what):
        asked.append(what)
        raise hypr.HyprlandError("no answer")

    for answer in (lambda what: asked.append(what) or [], silent):
        monkeypatch.setattr(hypr, "query", answer)
        overlay = Overlay()
        quickly(demo(overlay, lambda indicator: None, Words("de")))
        assert len(overlay.log) > 8 and overlay.screen == "" and overlay.nothing_left
    assert asked == ["monitors"] * 2


def test_the_real_overlay_takes_all_of_it(monkeypatch):
    real = pytest.importorskip("freefall.talk.overlay").Overlay
    monkeypatch.setattr(hypr, "query", lambda what: [])
    sent = []

    async def main():
        overlay = real(sent.append)
        overlay.attach()
        await demo(overlay, lambda indicator: None, Words("de"))
        return overlay.showing

    assert quickly(main()) is False
    content = [m for m in sent if m["op"] == "set"]
    assert sent[0]["op"] == "toast" and sent[-1]["op"] == "clear"
    assert content[0]["card"]["more"] is True and content[-1]["card"]["more"] is False
    assert [m["kind"] for m in content[-1]["marks"]] == ["circle", "arrow"]
