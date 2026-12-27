"""`freefall talk`: the text and the drawings on the screen. What is up there,
when it has to be out of the way, and that Esc takes it away."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall import _hyprland as hypr
    from freefall.talk import overlay as o


class Shell:
    """The other end: remembers what it was sent and, if it is well, answers."""

    FRAME_S = 0.06

    def __init__(self, answers: bool = True):
        self.got: list[dict] = []
        self.answers = answers
        self.overlay = o.Overlay(self.take)
        self.overlay.attach()

    def take(self, message: dict) -> None:
        self.got.append(message)
        if message["op"] == "hide" and self.answers:
            loop = asyncio.get_running_loop()
            loop.call_later(self.FRAME_S, self.overlay.received, {"do": "hidden", "id": message["id"]})

    def ops(self) -> list[str]:
        """What came since the last time, in short."""
        out = [m["op"] + (f" {m['only']}" if m.get("only") else "") for m in self.got]
        self.got.clear()
        return out

    @property
    def card(self) -> dict | None:
        return [m for m in self.got if m["op"] == "set"][-1]["card"]


async def waits(coro) -> bool:
    """Whether it takes longer than a moment."""
    t0 = time.monotonic()
    await coro
    return time.monotonic() - t0 > 0.04


# --- what is on it


def test_an_answer_grows_by_paragraphs_until_the_request_is_over():
    shell = Shell()
    shell.overlay.begin("Was kostet das?", "DP-1")
    assert not shell.got and not shell.overlay.showing
    shell.overlay.say("**Zehn** Franken.\n")
    shell.overlay.say("Im Monat.")
    assert shell.card == {"title": "Was kostet das?", "text": "**Zehn** Franken.\n\nIm Monat.", "more": True}
    assert shell.got[-1]["screen"] == "DP-1" and shell.got[-1]["marks"] == []
    shell.overlay.finish()
    assert shell.card["more"] is False and shell.overlay.showing
    shell.got.clear()
    shell.overlay.finish()
    assert not shell.got


def test_marks_are_sent_with_their_place():
    shell = Shell()
    shell.overlay.begin("Wo speichere ich?", "eDP-1")
    shell.overlay.mark("circle", 10, 20.04, 30, 40, text=" Hier ")
    shell.overlay.mark("arrow", 1, 2, 3, 4)
    shell.overlay.mark("note", 5, 6, text="Zuerst")
    assert shell.card is None and shell.got[-1]["marks"] == [
        {"kind": "circle", "x": 10, "y": 20.0, "w": 30, "h": 40, "text": "Hier"},
        {"kind": "arrow", "x1": 1, "y1": 2, "x2": 3, "y2": 4, "text": ""},
        {"kind": "note", "x": 5, "y": 6, "text": "Zuerst"},
    ]
    with pytest.raises(ValueError):
        shell.overlay.mark("box", 1, 2)


def test_the_last_answer_stays_until_the_next_one_begins():
    shell = Shell()
    overlay = shell.overlay
    overlay.begin("eins", "DP-1")
    overlay.say("Eins.")
    overlay.finish()
    assert overlay.used
    overlay.begin("zwei", "DP-2")
    assert not overlay.used and overlay.showing and shell.card["title"] == "eins"
    overlay.mark("note", 1, 2, text="da")
    assert overlay.used and shell.card is None and shell.got[-1]["screen"] == "DP-2"
    overlay.say("Zwei.")
    assert shell.card["title"] == "zwei" and len(shell.got[-1]["marks"]) == 1


def test_more_words_change_the_title_and_nothing_else():
    shell = Shell()
    shell.overlay.begin("was kostet", "DP-1")
    shell.overlay.say("Zehn.")
    shell.overlay.begin("was kostet das im Jahr", "DP-1")
    assert shell.overlay.used and shell.card["title"] == "was kostet das im Jahr" and shell.card["text"] == "Zehn."
    shell.overlay.say("Hundert.")
    assert shell.card["text"] == "Zehn.\n\nHundert."


def test_what_they_closed_does_not_come_back_with_the_next_paragraph():
    shell, closed = Shell(), []
    shell.overlay.on_dismissed = lambda: closed.append(1)
    shell.overlay.begin("eins", "DP-1")
    shell.overlay.say("Eins.")
    shell.overlay.received({"do": "dismissed"})
    assert closed and not shell.overlay.showing and shell.ops()[-1] == "clear"
    shell.overlay.say("Und noch etwas.")
    shell.overlay.mark("note", 1, 2, text="da")
    shell.overlay.finish()
    assert not shell.got and shell.overlay.used
    shell.overlay.begin("zwei", "DP-1")
    shell.overlay.say("Zwei.")
    assert shell.card["text"] == "Zwei."


def test_closing_the_last_answer_does_not_cost_them_the_next():
    shell = Shell()
    shell.overlay.begin("eins", "DP-1")
    shell.overlay.say("Eins.")
    shell.overlay.finish()
    shell.overlay.begin("zwei", "DP-1")
    shell.overlay.received({"do": "dismissed"})
    shell.overlay.say("Zwei.")
    assert shell.card["text"] == "Zwei." and shell.card["title"] == "zwei"


def test_clearing_takes_the_caption_too_and_nothing_is_said_twice():
    shell = Shell()
    shell.overlay.toast("Fertig.", "ok", 5)
    assert shell.got[-1] == {"op": "toast", "screen": "", "text": "Fertig.", "tone": "ok", "seconds": 5}
    assert not shell.overlay.showing
    shell.overlay.clear()
    shell.overlay.clear()
    assert shell.ops() == ["toast", "clear"]


def test_new_colours_reach_what_is_up():
    shell = Shell()
    shell.overlay.style = ("#ffffff", "#202020")
    assert not shell.got
    shell.overlay.say("Eins.")
    assert shell.got[-1]["style"] == {"text": "#ffffff", "background": "#202020"}
    shell.overlay.style = ("", "")
    assert shell.got[-1]["style"] == {"text": "", "background": ""}


# --- out of the way


def test_a_picture_waits_until_nothing_of_it_is_on_the_screen():
    async def go():
        shell = Shell()
        assert not await waits(shell.overlay.hide()) and not shell.got  # there is nothing
        shell.overlay.say("Eins.")
        assert await waits(shell.overlay.hide())
        assert shell.ops() == ["set", "hide"]
        for _ in range(3):  # before every click
            assert not await waits(shell.overlay.hide())
        assert not shell.got and shell.overlay.showing
        shell.overlay.unhide()
        shell.overlay.unhide()
        assert shell.ops() == ["unhide"]
        await shell.overlay.hide()
        assert shell.ops() == ["hide"]

    asyncio.run(go())


def test_two_who_want_it_away_wait_for_the_same_frame():
    async def go():
        shell = Shell()
        shell.overlay.say("Eins.")
        assert all(await asyncio.gather(waits(shell.overlay.hide()), waits(shell.overlay.hide())))
        assert shell.ops() == ["set", "hide"]

    asyncio.run(go())


def test_a_shell_that_hangs_holds_nothing_up(monkeypatch):
    monkeypatch.setattr(o, "HIDE_S", 0.05)

    async def go():
        shell = Shell(answers=False)
        shell.overlay.say("Eins.")
        assert await waits(shell.overlay.hide())
        shell.overlay.received({"do": "hidden", "id": 0})  # an old one
        assert await waits(shell.overlay.hide())  # nobody knows yet whether it is gone
        shell.overlay.received({"do": "hidden", "id": shell.got[-1]["id"]})
        assert not await waits(shell.overlay.hide())

    asyncio.run(go())


@pytest.mark.parametrize("ends", ["unhide", "detach"])
def test_nobody_waits_for_a_frame_that_will_not_come(ends):
    async def go():
        shell = Shell(answers=False)
        shell.overlay.say("Eins.")
        waiting = asyncio.create_task(waits(shell.overlay.hide()))
        await asyncio.sleep(0)
        getattr(shell.overlay, ends)()
        assert not await waiting

    asyncio.run(go())


def test_new_content_shows_itself_and_the_end_of_it_does_not():
    async def go():
        shell = Shell()
        shell.overlay.begin("eins", "DP-1")
        shell.overlay.say("Eins.")
        await shell.overlay.hide()
        shell.got.clear()
        shell.overlay.style = ("#fff", "")
        shell.overlay.finish()
        assert shell.ops() == ["set", "set"]
        assert not await waits(shell.overlay.hide()) and not shell.got
        shell.overlay.mark("note", 1, 2, text="da")
        assert shell.ops() == ["set", "unhide"]
        await shell.overlay.hide()
        assert shell.ops() == ["hide"]

    asyncio.run(go())


def test_only_the_box_is_back_between_two_steps():
    async def go():
        shell = Shell()
        shell.overlay.say("Eins.")
        shell.overlay.unhide("input")
        assert shell.ops() == ["set"]  # nothing was hidden, and the card stays
        await shell.overlay.hide()
        shell.overlay.unhide("input")
        assert shell.ops() == ["hide", "unhide input"]
        assert not await waits(shell.overlay.hide()) and not shell.got  # there is no box
        shell.overlay.input(True, "Noch etwas?")
        assert shell.got[-1] == {"op": "input", "open": True, "screen": "", "hint": "Noch etwas?"}
        await shell.overlay.hide()
        shell.overlay.unhide("input")
        await shell.overlay.hide()
        assert shell.ops() == ["input", "hide", "unhide input", "hide"]
        shell.overlay.unhide("input")
        shell.overlay.received({"do": "typing", "on": False, "open": False})  # they close it
        await shell.overlay.hide()
        shell.overlay.unhide("input")
        await shell.overlay.hide()
        assert shell.ops() == ["unhide input", "hide", "unhide input"]
        shell.overlay.unhide()
        assert shell.ops() == ["unhide"]

    asyncio.run(go())


# --- the line to the shell


def test_nothing_is_sent_to_a_shell_that_is_not_there():
    shell = Shell()
    shell.overlay.detach()
    shell.overlay.say("Eins.")
    shell.overlay.toast("Fertig.")
    shell.overlay.input(True)
    asyncio.run(shell.overlay.hide())
    assert not shell.got and not shell.overlay.connected
    shell.overlay.attach()  # started anew, it is told what was up
    assert shell.ops() == ["set"] and shell.overlay.connected


def test_their_typing_is_passed_on_and_ends_with_the_shell():
    shell, heard = Shell(), []
    shell.overlay.on_typing = heard.append
    shell.overlay.on_say = heard.append
    shell.overlay.on_stop = lambda: heard.append("stop")
    shell.overlay.received({"do": "typing", "on": True, "open": True})
    shell.overlay.received({"do": "typing", "on": True, "open": True})
    shell.overlay.received({"do": "say", "text": "und jetzt schliessen"})
    shell.overlay.received({"do": "stop"})
    assert heard == [True, "und jetzt schliessen", "stop"] and shell.overlay.typing
    shell.overlay.detach()
    assert heard[-1] is False and not shell.overlay.typing


# --- Esc


@pytest.fixture
def compositor(monkeypatch, tmp_path):
    """What is bound in Hyprland, and its event socket."""
    state = {"bound": 0, "lua": [], "writers": []}

    def lua(code):
        state["lua"].append(code)
        state["bound"] = int("hl.bind(" in code)

    monkeypatch.setattr(hypr, "lua", lua)
    monkeypatch.chdir(tmp_path)  # a socket's path may have 108 characters, a relative one always fits
    monkeypatch.setattr(hypr, "instance_dir", lambda env=None: Path())
    return state


async def until(true) -> None:
    async with asyncio.timeout(2):
        while not true():
            await asyncio.sleep(0.002)


def with_esc(compositor, steps) -> None:
    async def go():
        def client(reader, writer):
            compositor["writers"].append(writer)

        server = await asyncio.start_unix_server(client, ".socket2.sock")
        shell = Shell()
        running = asyncio.create_task(o.EscKey(shell.overlay).run())
        try:
            await steps(shell, lambda line: compositor["writers"][-1].write(line.encode() + b"\n"))
        finally:
            running.cancel()
            await asyncio.wait([running])
            server.close()
        assert running.cancelled() and not compositor["bound"]

    asyncio.run(go())


def test_esc_is_bound_only_while_something_is_up(compositor):
    async def steps(shell, happens):
        await asyncio.sleep(0.01)
        assert not compositor["lua"] and not compositor["writers"]
        shell.overlay.say("Eins.")
        await until(lambda: compositor["bound"])
        code = compositor["lua"][-1]
        assert "non_consuming = true" in code and '"hl-virtual-keyboard"' in code and "inclusive = false" in code
        happens("custom>>freefall-talk")
        happens("custom>>freefall-escape")
        await until(lambda: not shell.overlay.showing)
        await until(lambda: not compositor["bound"])
        shell.overlay.mark("note", 1, 2, text="da")
        await until(lambda: compositor["bound"])
        shell.overlay.clear()
        await until(lambda: not compositor["bound"])
        shell.overlay.say("Zwei.")
        await until(lambda: compositor["bound"])

    with_esc(compositor, steps)


def test_esc_is_bound_again_after_a_reload(compositor):
    async def steps(shell, happens):
        shell.overlay.say("Eins.")
        await until(lambda: compositor["bound"])
        compositor["bound"] = 0
        happens("configreloaded>>")
        await until(lambda: compositor["bound"])
        happens("custom>>freefall-escape")
        await until(lambda: not shell.overlay.showing)

    with_esc(compositor, steps)


def test_the_esc_that_closes_the_box_leaves_the_answer_up(compositor):
    async def steps(shell, happens):
        shell.overlay.say("Eins.")
        await until(lambda: compositor["bound"])
        shell.overlay.received({"do": "typing", "on": True, "open": True})
        happens("custom>>freefall-escape")
        await asyncio.sleep(0.02)
        shell.overlay.received({"do": "typing", "on": False, "open": False})
        happens("custom>>freefall-escape")
        await asyncio.sleep(0.02)
        assert shell.overlay.showing
        shell.overlay._typed_at -= o.AFTER_TYPING_S
        happens("custom>>freefall-escape")
        await until(lambda: not shell.overlay.showing)

    with_esc(compositor, steps)
