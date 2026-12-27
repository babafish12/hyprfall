"""`freefall talk`: the text and the drawings on the screen. What is up there,
when it has to be out of the way, and that it goes by itself or with Esc."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall import _hyprland as hypr
    from freefall.talk import control
    from freefall.talk import overlay as o
    from freefall.talk.screen import Screen


class Shell:
    """The other end: remembers what it was sent and, if it is well, answers."""

    FRAME_S = 0.06

    def __init__(self, answers: bool = True):
        self.got: list[dict] = []
        self.answers = answers
        self.overlay = o.Overlay(self.take)
        self.overlay.attach()
        self.got.clear()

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
        return self.drawing["card"]

    @property
    def drawing(self) -> dict:
        return [m for m in self.got if m["op"] == "set"][-1]

    def answers_them(self, title: str, *paragraphs: str) -> int:
        """A whole request. The number of its last drawing."""
        self.overlay.begin(title, "DP-1")
        for paragraph in paragraphs:
            self.overlay.say(paragraph)
        self.overlay.finish()
        return self.drawing["id"]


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


def test_it_is_the_same_answer_with_another_title_and_another_one_after_that():
    shell = Shell()
    shell.overlay.begin("eins", "DP-1")
    shell.overlay.say("Eins.")
    first = shell.drawing["first"]
    shell.overlay.begin("eins und zwei", "DP-1")
    shell.overlay.finish()
    assert shell.card["title"] == "eins und zwei" and shell.drawing["first"] == first
    shell.answers_them("drei", "Drei.")
    assert shell.drawing["first"] > first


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


def test_who_closes_a_card_and_then_asks_for_more_sees_it():
    shell = Shell()
    shell.overlay.begin("eins", "DP-1")
    shell.overlay.say("Eins.")
    shell.overlay.received({"do": "dismissed"})
    shell.overlay.begin("eins", "DP-1")
    shell.overlay.say("Und noch etwas.")
    assert not shell.overlay.showing
    shell.overlay.begin("eins … und zwei", "DP-1")
    shell.overlay.say("Zwei.")
    assert shell.card["text"].endswith("Zwei.") and shell.card["title"] == "eins … und zwei"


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


def test_what_they_cannot_have_read_yet_stays_without_its_marks_and_goes_by_itself():
    shell = Shell()
    overlay = shell.overlay
    overlay.begin("eins", "DP-1")
    overlay.say("Eins.")
    overlay.mark("circle", 1, 2, 3, 4, text="hier")
    overlay.finish()
    overlay.toast("Fertig.")
    shell.got.clear()
    overlay.clear(unread=True)
    assert overlay.showing and shell.card["text"] == "Eins." and not shell.drawing["marks"]
    assert shell.drawing["stay"] == 10 and shell.ops() == ["set"]
    overlay.clear(unread=True)
    assert overlay.showing and not shell.got  # its time runs on
    overlay.begin("zwei", "DP-1")
    overlay.say("Zwei.")
    assert shell.card["title"] == "zwei" and shell.card["text"] == "Zwei."
    overlay.finish()
    shell.got.clear()
    overlay.clear()
    assert not overlay.showing and shell.ops() == ["clear"]


def test_marks_alone_go_even_if_they_were_not_seen_and_the_caption_stays():
    shell = Shell()
    shell.overlay.mark("note", 1, 2, text="da")
    shell.overlay.toast("Fertig.")
    shell.got.clear()
    shell.overlay.clear(unread=True)
    assert not shell.overlay.showing and shell.card is None and not shell.drawing["marks"]
    assert shell.ops() == ["set"]


def test_new_colours_reach_what_is_up():
    shell = Shell()
    shell.overlay.style = ("#ffffff", "#202020")
    assert not shell.got
    shell.overlay.say("Eins.")
    assert shell.got[-1]["style"] == {"text": "#ffffff", "background": "#202020"}
    shell.overlay.style = ("", "")
    assert shell.got[-1]["style"] == {"text": "", "background": ""}


# --- how long it stays


@pytest.mark.parametrize(
    "stay, words, marks, seconds",
    [
        ("reading", 3, 0, 10),
        ("reading", 50, 0, 28),
        ("reading", 3, 1, 20),
        ("reading", 50, 1, 28),
        ("reading", 2000, 1, 120),
        ("longer", 3, 0, 30),
        ("longer", 50, 0, 70),
        ("longer", 3, 1, 50),
        ("longer", 2000, 0, 300),
        ("until_closed", 50, 1, 0),
        ("no such setting", 50, 0, 28),
    ],
)
def test_there_is_time_to_read_it_and_none_is_counted_while_more_may_come(stay, words, marks, seconds):
    shell = Shell()
    shell.overlay.stay = stay
    shell.overlay.begin("Was ist das?", "DP-1")
    shell.overlay.say("Wort " * words)
    for _ in range(marks):
        shell.overlay.mark("arrow", 1, 2, 3, 4)
    assert not any(m["stay"] for m in shell.got if m["op"] == "set")
    shell.overlay.finish()
    assert shell.drawing["stay"] == seconds and shell.card["more"] is False


def test_marks_alone_go_by_themselves_too_and_their_words_are_read():
    shell = Shell()
    shell.overlay.begin("Wo ist das?", "DP-1")
    shell.overlay.mark("circle", 1, 2, 3, 4, text="Hier " * 30)
    shell.overlay.mark("note", 1, 2, text="und hier " * 10)
    shell.overlay.finish()
    assert shell.drawing["stay"] == 28 and shell.ops() == ["set", "set", "set"]


def test_what_was_up_long_enough_is_gone_but_was_not_closed():
    shell, closed = Shell(), []
    shell.overlay.on_dismissed = lambda: closed.append(1)
    drawn = shell.answers_them("eins", "Eins.")
    shell.overlay.begin("zwei", "DP-1")
    shell.got.clear()
    shell.overlay.received({"do": "expired", "id": drawn})
    assert not shell.overlay.showing and not closed
    assert not shell.got  # the shell knows, and a caption that is up belongs to something else
    shell.overlay.say("Zwei.")
    assert shell.overlay.showing and shell.card["text"] == "Zwei."


@pytest.mark.parametrize("what", ["expired", "dismissed"])
def test_what_is_said_of_an_old_answer_does_not_cost_them_the_next(what):
    shell = Shell()
    old = shell.answers_them("eins", "Eins.")
    shell.overlay.begin("zwei", "DP-1")
    shell.overlay.say("Zwei.")
    shell.overlay.received({"do": what, "id": old})  # they have crossed on the line
    shell.overlay.say("Drei.")
    assert shell.overlay.showing and shell.card["text"] == "Zwei.\n\nDrei."


def test_an_answer_is_closed_even_if_more_of_it_is_on_its_way():
    shell = Shell()
    shell.overlay.begin("eins", "DP-1")
    shell.overlay.say("Eins.")
    seen = shell.drawing["id"]
    shell.overlay.say("Zwei.")
    shell.overlay.received({"do": "dismissed", "id": seen})
    assert not shell.overlay.showing and shell.ops()[-1] == "clear"
    shell.overlay.say("Drei.")
    assert not shell.got


def test_what_is_drawn_anew_has_its_time_anew():
    shell = Shell()
    old = shell.answers_them("eins", "Eins.")
    shell.overlay.style = ("#ffffff", "")
    shell.overlay.received({"do": "expired", "id": old})
    assert shell.overlay.showing and shell.drawing["id"] > old
    shell.overlay.received({"do": "expired", "id": shell.drawing["id"]})
    assert not shell.overlay.showing


def test_an_answer_goes_by_itself_whatever_becomes_of_the_next_request():
    shell = Shell()
    shell.answers_them("eins", "Eins.")
    shell.overlay.begin("zwei", "DP-1")
    shell.overlay.style = ("#ffffff", "")
    assert shell.drawing["stay"] == 10 and shell.card["more"] is False
    shell.got.clear()
    shell.overlay.finish()  # and has put nothing up
    assert shell.overlay.showing and not shell.got


def test_another_setting_holds_for_what_is_up_and_for_the_box():
    shell = Shell()
    shell.answers_them("eins", "Eins.")
    shell.got.clear()
    for stay, box, answer in (("longer", 20, 30), ("until_closed", 0, 0), ("reading", 8, 10)):
        shell.overlay.stay = stay
        assert shell.overlay.stay == stay
        assert shell.got[0] == {"op": "stay", "box": box} and shell.drawing["stay"] == answer
        assert shell.ops() == ["stay", "set"]
    shell.overlay.clear()
    shell.got.clear()
    shell.overlay.stay = "longer"
    assert shell.ops() == ["stay"]


def test_who_draws_it_says_that_it_is_gone_and_nobody_else(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # a socket's path may have 108 characters, a relative one always fits

    async def go():
        talk = SimpleNamespace()
        line = control.Control(talk, Path("talk.sock"))
        talk.overlay = o.Overlay(line.to_overlay)
        await line.start()
        (reader, shell), (_, other) = [await asyncio.open_unix_connection("talk.sock") for _ in range(2)]
        shell.write(b'{"do": "overlay"}\n')
        await until(lambda: talk.overlay.connected)
        talk.overlay.say("Eins.")
        assert json.loads(await reader.readline()) == {"overlay": {"op": "stay", "box": 8.0}}
        assert json.loads(await reader.readline()) == {"answer": None}
        drawing = json.loads(await reader.readline())["overlay"]
        gone = json.dumps({"do": "expired", "id": drawing["id"]}).encode() + b"\n"
        other.write(gone)
        await asyncio.sleep(0.02)
        assert talk.overlay.showing
        shell.write(gone)
        await until(lambda: not talk.overlay.showing)
        shell.close()
        other.close()
        await until(lambda: not talk.overlay.connected)
        await line.stop()

    asyncio.run(go())


def test_a_bar_does_not_hear_of_what_was_over_at_once(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    async def go():
        talk = SimpleNamespace(phase="ready", brief=lambda: {"indicator": talk.phase})
        line = control.Control(talk, Path("talk.sock"))
        await line.start()
        reader, bar = await asyncio.open_unix_connection("talk.sock")
        bar.write(b'{"do": "watch", "brief": true}\n')

        async def told() -> str:
            return json.loads(await asyncio.wait_for(reader.readline(), 1))["state"]["indicator"]

        def shows(*phases: str) -> None:
            for talk.phase in phases:
                line.changed()

        assert await told() == "ready"
        shows("listening")
        assert await told() == "listening"
        shows("thinking", "working")
        assert await told() == "working"
        shows("ready", "working")  # one request is over, and what they said meanwhile is the next
        await asyncio.sleep(0.01)
        shows("asking")
        assert await told() == "asking"
        bar.close()
        await until(lambda: not line.in_bar)
        await line.stop()

    asyncio.run(go())


@pytest.mark.parametrize("urgent, seconds", [(False, 8), (True, 15)])
def test_a_message_of_the_desktop_goes_by_itself_too(monkeypatch, urgent, seconds):
    ran = []

    async def run(*argv, **_):
        ran.append(argv)
        return SimpleNamespace(wait=lambda: asyncio.sleep(0))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", run)
    asyncio.run(Screen().message("a < b", urgent=urgent))
    assert f"--expire-time={1000 * seconds}" in ran[0] and ran[0][-1] == "a &lt; b"
    assert not [part for part in ran[0] if "urgency" in part]  # a critical one may stay for ever


# --- how long it stays, on the other side


RUNNER = shutil.which("qmltestrunner", path="/usr/lib/qt6/bin:/usr/lib64/qt6/bin")
# What the box takes from the shell, as far as it matters here.
SHELL = {
    "Common/Theme.qml": """
pragma Singleton
import QtQuick
QtObject {
    readonly property color primary: "blue"
    readonly property color error: "red"
    readonly property color surfaceText: "black"
    readonly property color surfaceVariantText: "black"
    readonly property color standaloneSurface: "white"
    readonly property real fontSizeSmall: 12
    readonly property real fontSizeMedium: 14
    readonly property int fontWeight: 400
    readonly property real windowRadius: 16
    readonly property var elevationLevel3: null
    function withAlpha(color, alpha) {
        return Qt.rgba(color.r, color.g, color.b, alpha);
    }
}""",
    "Widgets/StyledText.qml": "import QtQuick\nText {}",
    "DCommon/Widgets/DIcon.qml": """
import QtQuick
Item {
    property string name
    property real size
    property color color
    property bool filled
}""",
    "DCommon/Widgets/ElevationShadow.qml": """
import QtQuick
Item {
    property var level
    property real fallbackOffset
    property color targetColor
    property real targetRadius
    property color borderColor
    property real borderWidth
    property bool shadowEnabled
}""",
}


def qml(folder: Path, test: str) -> None:
    """Run a test for Qt's own test runner on files of the plugin. No window
    appears."""
    for name, source in SHELL.items():
        path = folder / "qs" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
        with (path.parent / "qmldir").open("a") as qmldir:
            qmldir.write(f"{'singleton ' * ('Singleton' in source)}{path.stem} {path.name}\n")
    plugin = Path(o.__file__).parent / "shell" / "freefall"
    (folder / "tst_it.qml").write_text(test.replace("PLUGIN", plugin.as_uri()))
    # Without a theme of the desktop, which would connect to that.
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software", "QT_QPA_PLATFORMTHEME": ""}
    argv = [RUNNER, "-import", folder, "-input", folder]
    done = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


COUNTING = """
import QtQuick
import QtTest
import "PLUGIN"

Item {
    id: scene

    property int over: 0
    property real since: 0
    property real took: 0

    width: 300
    height: 200

    OverlayStay {
        id: stay
        _step: 10
        onOver: {
            scene.over++;
            scene.took = Date.now() - scene.since;
        }
    }

    Item {
        id: card
        x: 100
        width: 100
        height: 100

        OverlayPointer {
            id: pointer
        }
    }

    TestCase {
        name: "OverlayStay"
        when: windowShown

        function init() {
            stay._fading = 20;
            stay.held = stay.unseen = false;
            stay.least = 0;
            stay.seconds = 0;
            stay.restart();
            mouseMove(scene, 5, 5);
            scene.over = 0;
            scene.since = Date.now();
        }

        function goes(after) {
            tryCompare(scene, "over", 1);
            verify(scene.took > after - 20, `it was over after ${scene.took} ms`);
        }

        function stays() {
            wait(100);
            compare(scene.over, 0);
            compare(stay.strength, 1);
        }

        function fades(seconds) {
            stay._fading = 60000;
            stay.seconds = seconds;
            tryVerify(() => stay.strength < 1);
        }

        function test_it_goes_once_its_time_is_over() {
            stay.seconds = 0.05;
            compare(stay.strength, 1);
            goes(70);
            compare(stay.strength, 0);
            wait(100);
            compare(scene.over, 1);
        }

        function test_without_a_time_it_stays() {
            stay.least = 0.02;
            stays();
            stay.held = true;
            stay.held = false;
            stays();
        }

        function test_nothing_is_counted_while_they_are_at_it_and_then_some_time_is_left() {
            stay.seconds = 0.02;
            stay.held = true;
            stays();
            stay.least = 0.15;
            scene.since = Date.now();
            stay.held = false;
            goes(170);
        }

        function test_nothing_is_counted_while_nobody_can_see_it() {
            stay.seconds = 60;
            tryVerify(() => stay._left < 60);
            stay.unseen = true;
            const left = stay._left;
            stays();
            compare(stay._left, left);
            stay.unseen = false;
            tryVerify(() => stay._left < left);
        }

        function test_who_reaches_for_it_while_it_fades_has_it_back() {
            stay.least = 0.1;
            fades(0.02);
            stay.held = true;
            compare(stay.strength, 1);
            stay._fading = 20;
            stays();
            scene.since = Date.now();
            stay.held = false;
            goes(120);
        }

        function test_hidden_while_it_fades_it_is_over() {
            fades(0.02);
            stay.unseen = true;
            stay.unseen = false;
            tryCompare(scene, "over", 1);
        }

        function test_what_comes_up_while_it_fades_is_there_at_once_and_has_all_its_time() {
            fades(0.02);
            stay.restart();
            compare(stay.strength, 1);
            compare(stay._left, 0.02);
            compare(scene.over, 0);
        }

        function test_another_time_holds_from_now_on() {
            fades(0.02);
            stay.seconds = 0;
            stay._fading = 20;
            stays();
            stay.seconds = 0.02;
            goes(0);
        }

        function test_it_is_not_pointed_at_by_a_mouse_that_just_lies_there() {
            card.visible = false;
            mouseMove(scene, 150, 50);
            card.visible = true;
            tryVerify(() => pointer.hovered);
            mouseMove(scene, 151, 52);
            wait(50);
            verify(!pointer.brought);
            mouseMove(scene, 160, 50);
            tryVerify(() => pointer.brought);
            pointer.rest();
            mouseMove(scene, 161, 50);
            wait(50);
            verify(!pointer.brought);
        }

        function test_hidden_for_a_moment_it_is_pointed_at_again_but_not_for_another_answer() {
            const hide = () => {
                card.visible = false;
                tryVerify(() => !pointer.hovered && !pointer.brought);
            };
            mouseMove(scene, 120, 50);
            mouseMove(scene, 140, 50);
            tryVerify(() => pointer.brought);
            hide();
            card.visible = true;
            tryVerify(() => pointer.brought);
            hide();
            pointer.rest();
            card.visible = true;
            tryVerify(() => pointer.hovered);
            wait(50);
            verify(!pointer.brought);
        }

        function test_it_is_pointed_at_until_the_mouse_leaves() {
            mouseMove(scene, 101, 50);
            mouseMove(scene, 120, 50);
            tryVerify(() => pointer.brought);
            wait(50);
            verify(pointer.brought);
            mouseMove(scene, 90, 50);
            tryVerify(() => !pointer.brought);
        }
    }
}
"""
BOX = """
import QtQuick
import QtTest
import "PLUGIN"

Item {
    width: 640
    height: 200

    OverlayBox {
        id: box

        property var sent: []

        x: 20
        y: 20
        width: 600
        onSaid: text => {
            sent = sent.concat([text]);
            typing = false;
        }
    }

    TestCase {
        name: "OverlayBox"
        when: windowShown

        function init() {
            box.clear();
            box.typing = false;
            box.brief = null;
            box.sent = [];
            mouseMove(box, -10, -10);
            tryVerify(() => !box.needed);
        }

        function write(text) {
            box.typing = true;
            for (const key of text)
                keyClick(key);
        }

        function test_it_is_needed_while_they_write_and_until_that_is_sent() {
            write("");
            verify(box.needed);
            write("hallo");
            box.typing = false;
            verify(box.needed);
            box.typing = true;
            keyClick(Qt.Key_Return);
            compare(box.sent, ["hallo"]);
            verify(!box.needed);
        }

        function test_it_is_needed_with_its_stop_button_while_a_request_runs_data() {
            const phases = ["working", "listening", "thinking", "heard", "asking"];
            const shown = ["working", "heard", "asking"]; // by the demo
            return phases.map(phase => ({ "tag": phase, "busy": true }))
                .concat(shown.map(phase => ({ "tag": `${phase} in the demo`, "busy": false })));
        }

        function test_it_is_needed_with_its_stop_button_while_a_request_runs(data) {
            box.brief = { "indicator": data.tag.split(" ")[0], "busy": data.busy, "language": "de" };
            verify(box.needed);
            verify(box._busy);
        }

        function test_it_is_needed_while_somebody_speaks_but_there_is_nothing_to_stop() {
            box.brief = { "indicator": "listening", "busy": false, "language": "de" };
            verify(box.needed);
            verify(!box._busy);
        }

        function test_nothing_goes_on_in_the_other_moods_data() {
            return ["ready", "starting", "problem", "muted", "deaf"].map(phase => ({ "tag": phase }));
        }

        function test_nothing_goes_on_in_the_other_moods(data) {
            box.brief = { "indicator": data.tag, "busy": false, "language": "de" };
            verify(!box.needed);
        }

        function test_it_says_that_they_were_heard_data() {
            return [{ "tag": "de", "words": "Gehört" }, { "tag": "en", "words": "Got it" }];
        }

        function test_it_says_that_they_were_heard(data) {
            box.brief = { "indicator": "heard", "busy": true, "language": data.tag };
            compare(box._status, data.words);
        }

        function test_a_mouse_that_is_still_there_after_enter_does_not_keep_it() {
            mouseMove(box, 100, 24);
            mouseMove(box, 140, 24);
            tryVerify(() => box.needed);
            write("hallo");
            keyClick(Qt.Key_Return);
            verify(!box.needed);
            mouseMove(box, 180, 24);
            tryVerify(() => box.needed);
        }
    }
}
"""


@pytest.mark.skipif(RUNNER is None, reason="needs qmltestrunner of Qt 6")
@pytest.mark.parametrize("test", [COUNTING, BOX], ids=["counting", "box"])
def test_the_shell_counts_only_while_nobody_is_at_it(tmp_path, test):
    qml(tmp_path, test)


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


def test_what_has_just_gone_by_itself_may_still_be_on_the_screen():
    async def go():
        shell = Shell()
        shell.overlay.say("Eins.")
        shell.overlay.received({"do": "expired", "id": shell.drawing["id"]})
        assert await waits(shell.overlay.hide())
        shell.overlay.unhide()
        assert not await waits(shell.overlay.hide())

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
    assert shell.ops() == ["stay", "set"] and shell.overlay.connected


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
        await until(lambda: compositor["bound"] and compositor["writers"])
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


def test_esc_is_let_go_of_when_the_answer_went_by_itself(compositor):
    async def steps(shell, happens):
        for text in ("Eins.", "Zwei."):
            shell.overlay.say(text)
            await until(lambda: compositor["bound"])
            shell.overlay.received({"do": "expired", "id": shell.drawing["id"]})
            await until(lambda: not compositor["bound"])

    with_esc(compositor, steps)


def test_esc_is_bound_again_after_a_reload(compositor):
    async def steps(shell, happens):
        shell.overlay.say("Eins.")
        await until(lambda: compositor["bound"] and compositor["writers"])
        compositor["bound"] = 0
        happens("configreloaded>>")
        await until(lambda: compositor["bound"])
        happens("custom>>freefall-escape")
        await until(lambda: not shell.overlay.showing)

    with_esc(compositor, steps)


def test_the_esc_that_closes_the_box_leaves_the_answer_up(compositor):
    async def steps(shell, happens):
        shell.overlay.say("Eins.")
        await until(lambda: compositor["bound"] and compositor["writers"])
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


def test_a_paragraph_that_is_still_written_is_replaced_by_the_next_one():
    sent = []
    overlay = o.Overlay(sent.append)
    overlay.attach()
    overlay.begin("was ist das", "eDP-1")
    overlay.say("Ein")
    for text, part in (("Das ist", True), ("Das ist ein Rad", True), ("Das ist ein Rad.", False), ("Es", True)):
        overlay.say(text, part=part)
    texts = [m["card"]["text"] for m in sent if m["op"] == "set"]
    assert texts == [
        "Ein",
        "Ein\n\nDas ist",
        "Ein\n\nDas ist ein Rad",
        "Ein\n\nDas ist ein Rad.",
        "Ein\n\nDas ist ein Rad.\n\nEs",
    ]


def test_half_a_paragraph_does_not_stay_when_the_request_ends():
    sent = []
    overlay = o.Overlay(sent.append)
    overlay.attach()
    overlay.begin("was ist das", "eDP-1")
    overlay.say("Das ist", part=True)
    overlay.finish()
    assert not overlay.showing and sent[-1]["op"] == "clear"
    overlay.begin("und das", "eDP-1")
    overlay.say("Ein Rad.")
    overlay.say("Es hat", part=True)
    overlay.finish()
    assert sent[-1]["card"]["text"] == "Ein Rad."
