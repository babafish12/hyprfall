"""One request of `freefall talk`: what Claude writes, when a step needs a
yes, the conversation with the user's own Claude Code, and how it all ends."""

from __future__ import annotations

import asyncio
import json
import sys
import textwrap
import time
from pathlib import Path

import pytest

from talk_fakes import Claude

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall.safety.killswitch import KillSwitch
    from freefall.talk import agent, consent, prompt
    from freefall.talk import run as r
    from freefall.talk.desktop import Seen
    from freefall.talk.desktop import Closer
    from freefall.talk.lines import Done, Ignore, Look, Mark, Prose, Show, Step, read
    from freefall.types import Frame


# --- the lines


@pytest.mark.parametrize(
    "raw, means",
    [
        ("click 4 5 | Send", ("click 4 5", "Send")),
        ("- `click 4 5 | Send`", ("click 4 5", "Send")),
        ("2. press ctrl+l | address bar", ("press ctrl+l", "address bar")),
        ('type "a | b" | Name field', ('type "a | b"', "Name field")),
        ('type "she said \\"hi | there\\"" | "Note"', ('type "she said \\"hi | there\\""', "Note")),
        ("scroll 1 2 0 500", ("scroll 1 2 0 500", "")),
        ("look", "look"),
        ("ignore", "ignore"),
        ('done "Erledigt."', "Erledigt."),
        ('done "Er sagte \\"ja\\"."', 'Er sagte "ja".'),
        ("done Alles offen", "Alles offen"),
        ("I will look for it now", None),
        ("Click on the button first", None),  # no command, a sentence
        ("```", ""),
        ("", ""),
    ],
)
def test_a_line_is_read_as_it_was_meant(raw, means):
    got = read(raw)
    if means == "":
        assert got is None
    elif means is None:
        assert isinstance(got, Prose)
    elif isinstance(means, tuple):
        assert got == Step(*means)
    else:
        assert got == {"look": Look(), "ignore": Ignore()}.get(means, Done(means))


# --- what they said is a yes


@pytest.mark.parametrize(
    "kind, on, said, yes",
    [
        (
            "signin",
            "Log in",
            "Geh auf die Moodle-Seite und logge dich dann ein mit dem eingespeicherten Passwort",
            True,
        ),
        ("signin", "Anmelden", "melde dich an", True),
        ("signin", "Anmelden", "öffne Moodle", False),
        ("delete", "Löschen", "lösch die alte Datei", True),
        ("delete", "Löschen", "räum auf, aber nichts löschen", False),
        ("send", "Senden", "schreib Anna, dass ich komme", True),
        ("send", "Senden", "schreib einen Entwurf an Anna", False),
        ("send", "Senden", "antworte ihm, aber schick es nicht ab", False),
        ("pay", "Kaufen", "such mir ein Velo", False),
        ("pay", "Kaufen", "kauf das Velo", True),
        ("other", "Weiter machen", "klick auf Weiter machen", True),
        ("discard", "Verwerfen", "schliess das Fenster", False),
        ("discard", "Verwerfen", "schliess es ohne zu speichern", True),
    ],
)
def test_a_step_they_asked_for_is_agreed(kind, on, said, yes):
    assert consent.said(kind, on, [said]) == yes
    assert consent.must_ask("unless_said", kind, on, [said]) != yes
    assert consent.must_ask("always", kind, on, [said]) and not consent.must_ask("never", kind, on, [said])


def test_later_words_take_an_earlier_yes_back():
    assert consent.said("delete", "Löschen", ["lösch die Mails", "die von Anna auch"])
    assert not consent.said("delete", "Löschen", ["lösch die Mails", "doch nicht löschen"])


@pytest.mark.parametrize(
    "on, reason, words, kind",
    [
        ("Log in", "target is Log in", [], "signin"),
        ("Jetzt bezahlen", "risk 0.90 >= 0.6", ["bezahl das"], "pay"),
        ("address bar", "risk 1.00 >= 0.6", ["bezahl das"], "as_said"),
        ("", "risk 1.00 >= 0.6", ["bezahl das"], "pay"),
        ("Discard", "target is Discard", [], "discard"),
        ("", "locks the screen", [], "system"),
        ("tab", "quits or closes something", [], "close"),
        ("Etwas", "target is Etwas", [], "other"),
    ],
)
def test_the_kind_of_a_step_comes_from_what_it_lands_on(on, reason, words, kind):
    assert consent.kind_of(on, reason, words) == kind


def test_a_bare_yes_belongs_to_what_was_said_before():
    assert consent.goes_on("Ja, mach das") and consent.goes_on("okay weiter")
    assert not consent.goes_on("Ja, öffne Moodle")


# --- Claude Code


@pytest.fixture
def claude(tmp_path):
    """A `claude` that notes how it was started and answers each message as
    `script` (Python, with `text`, `n`, `say(...)`, `end(...)`) tells it."""

    def write(script: str) -> str:
        exe = tmp_path / "bin" / "claude"
        exe.parent.mkdir(exist_ok=True)
        exe.write_text(
            f"#!{sys.executable}\n"
            + textwrap.dedent(f"""\
            import json, os, signal, subprocess, sys, time
            json.dump(dict(argv=sys.argv[1:], env=dict(os.environ), cwd=os.getcwd()), open({str(tmp_path / "note.json")!r}, "w"))
            got = open({str(tmp_path / "got.jsonl")!r}, "a")
            def out(event): print(json.dumps(event), flush=True)
            def say(text): out(dict(type="stream_event", event=dict(type="content_block_delta", delta=dict(type="text_delta", text=text))))
            def end(**more): out(dict(dict(type="result", subtype="success"), **more))
            def interrupted():
                line = json.loads(sys.stdin.readline())
                assert line["request"]["subtype"] == "interrupt"
                end(subtype="error_during_execution", is_error=True)
            n = 0
            for line in sys.stdin:
                got.write(line); got.flush()
                message = json.loads(line)
                if message["type"] != "user": continue
                n += 1
                text = message["message"]["content"][-1]["text"]
            """)
            + textwrap.indent(textwrap.dedent(script), "    ")
        )
        exe.chmod(0o755)
        return str(exe)

    return write


def talk_to(exe: str, cwd: Path, go, env=None):
    async def main():
        argv = agent.command(exe, model="m", effort="low", system="rules")
        c = agent.Conversation(argv, agent.child_env(exe, env), str(cwd))
        try:
            return await go(c)
        finally:
            await c.close()

    return asyncio.run(main())


async def ask(c, text, pictures=()):
    return [line async for line in c.ask(text, pictures)]


def test_claude_gets_the_picture_no_tools_and_no_keys(claude, tmp_path):
    exe = claude('say("click 1 2 | A\\nlo"); say("ok"); end()')
    env = {"HOME": "/h", "ANTHROPIC_API_KEY": "sk-1", "ANTHROPIC_BASE_URL": "x", "FOO": "y", "LC_ALL": "C"}

    async def go(c):
        assert await ask(c, "do it", [b"JPEG"]) == ["click 1 2 | A", "look"]
        assert await ask(c, "and now") == ["click 1 2 | A", "look"] and (c.messages, c.pictures) == (2, 1)

    talk_to(exe, tmp_path, go, env)
    note = json.loads((tmp_path / "note.json").read_text())
    assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "FOO"} & note["env"].keys()
    assert note["env"]["HOME"] == "/h" and note["env"]["LC_ALL"] == "C" and note["cwd"] == str(tmp_path)
    argv = note["argv"]
    assert argv[argv.index("--tools") + 1] == "" and "--strict-mcp-config" in argv and "--restricted" in argv
    assert "--no-session-persistence" in argv and "--mcp-config" not in argv
    first = json.loads((tmp_path / "got.jsonl").read_text().splitlines()[0])["message"]["content"]
    assert [c["type"] for c in first] == ["image", "text"] and first[1]["text"] == "do it"


def test_a_line_is_there_before_the_answer_is_complete(claude, tmp_path):
    exe = claude('say("click 1 2 | A\\n"); time.sleep(5); say("look"); end()')

    async def go(c):
        t0 = time.monotonic()
        async for line in c.ask("x"):
            return line, time.monotonic() - t0

    line, took = talk_to(exe, tmp_path, go)
    assert line == "click 1 2 | A" and took < 2


def test_an_answer_can_be_cut_short_and_the_conversation_goes_on(claude, tmp_path):
    exe = claude('say(f"click {n} 0 | A\\n")\nif n == 1: interrupted()\nelse: end()')

    async def go(c):
        async for _ in c.ask("one"):
            break
        await c.interrupt()
        assert c.alive and await ask(c, "two") == ["click 2 0 | A"]
        await c.interrupt()  # nothing is being written: nothing happens

    talk_to(exe, tmp_path, go)


def test_an_answer_read_to_its_last_line_is_not_cut_short(claude, tmp_path):
    exe = claude('say("look\\n"); time.sleep(0.1); end()')

    async def go(c):
        for _ in range(2):
            async for _ in c.ask("x"):
                break

    talk_to(exe, tmp_path, go)
    sent = [json.loads(line)["type"] for line in (tmp_path / "got.jsonl").read_text().splitlines()]
    assert sent == ["user", "user"]


def test_whoever_waits_for_a_line_can_be_woken(claude, tmp_path):
    exe = claude("interrupted()")

    async def go(c):
        asyncio.get_running_loop().call_later(0.2, c.nudge)
        async for line in c.ask("x"):
            await c.interrupt()
            return line

    assert talk_to(exe, tmp_path, go) == ""


@pytest.mark.parametrize(
    "script, kind, said",
    [
        ('end(is_error=True, result="Not logged in · Please run /login")', "signed_out", "login"),
        ('end(is_error=True, result="usage limit reached")', "failed", "usage limit"),
        ('sys.stderr.write("it broke"); sys.exit(1)', "gone", "it broke"),
        ("sys.exit(0)", "gone", "without an answer"),
    ],
)
def test_why_claude_gave_no_answer(claude, tmp_path, script, kind, said):
    async def go(c):
        with pytest.raises(agent.AgentError, match=said) as exc:
            await ask(c, "x")
        assert exc.value.kind == kind

    talk_to(claude(script), tmp_path, go)


def test_the_end_takes_everything_with_it(claude, tmp_path):
    exe = claude(
        f"""\
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        p = subprocess.Popen(["sleep", "60"])
        open({str(tmp_path / "child")!r}, "w").write(str(p.pid))
        say("look\\n")
        time.sleep(60)
        """
    )

    async def go(c):
        async for _ in c.ask("x"):
            break
        await c.close()
        assert not c.alive
        await c.close()

    talk_to(exe, tmp_path, go)
    pid, deadline = int((tmp_path / "child").read_text()), time.monotonic() + 3
    while time.monotonic() < deadline and _alive(pid):
        time.sleep(0.02)
    assert not _alive(pid)


def _alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(") ")[1][0] != "Z"
    except OSError:
        return False


@pytest.mark.parametrize(
    "raw, means",
    [
        ('show "**Zehn** Franken\\nim Monat"', Show("**Zehn** Franken\nim Monat")),
        ("circle 10 20 30 40 | Speichern", Mark("circle", (10, 20, 30, 40), "Speichern")),
        ("- arrow 1 2 3 4", Mark("arrow", (1, 2, 3, 4))),
        ('note 5 6 "Zuerst hier"', Mark("note", (5, 6), "Zuerst hier")),
        ("note 5 6 | Zuerst hier", Mark("note", (5, 6), "Zuerst hier")),
        ("circle 10 20 | zu wenig", Prose("circle 10 20 | zu wenig")),
        ("Note that 5 of 6 are gone", Prose("Note that 5 of 6 are gone")),
        ("desk close firefox | Firefox", Step("desk close firefox", "Firefox")),
        ('show ""', None),
    ],
)
def test_what_goes_on_the_screen_is_read_too(raw, means):
    assert read(raw) == means


# --- the request


class Desk:
    """A desktop on which every step goes through, unless `fails` says else."""

    def __init__(self):
        self.killswitch, self.frame, self.words = KillSwitch(), Frame(b"jpg", 100, 50, 0.0), []
        self.ran, self.done, self.fails, self.on_step = [], [], {}, {}
        self.last, self.void, self.held, self.changed, self.looks = "", False, False, True, 0
        self.late = asyncio.Event()
        self.drawn = []

    @property
    def waits_for_user(self):
        return self.held

    async def run(self, step):
        while self.held and not self.void:
            await asyncio.sleep(0.005)
        if self.void:
            return "not run, the person has said something new"
        if why := self.fails.pop(step.line, None):
            return why
        self.ran.append(step.line)
        self.done.append(step.line)
        self.last = step.line.split()[0]
        if then := self.on_step.pop(step.line, None):
            then()
        return None

    def draw(self, line):
        self.drawn.append(line)

    def closer(self, mark, wide=1.0):
        """Only marks named "klein…" are small. The part begins at 10, 10 and is twice as large."""
        return Closer(b"part", 200, 100, 10, 10, 2.0) if mark.text.startswith("klein") else None

    async def look(self):
        self.looks, self.last = self.looks + 1, ""
        return Seen(self.frame, [], self.changed)

    async def changes(self):
        await self.late.wait()

    async def nobody_speaks(self):
        while self.held and not self.void:
            await asyncio.sleep(0.005)


def go(answers, said="mach das", prepare=lambda run, desk: None, **more):
    """(result, Claude, the desktop) of one request."""

    async def main():
        claude, desk = Claude(*answers), Desk()
        run = r.Run(said, claude, desk, **more)
        prepare(run, desk)
        return await asyncio.wait_for(run.go(), 5), claude, desk

    return asyncio.run(main())


@pytest.fixture(autouse=True)
def front(monkeypatch):
    if sys.platform.startswith("linux"):
        monkeypatch.setattr(r, "describe_front", lambda: "In front: app.")


def test_a_request_with_several_parts_goes_on_until_all_is_done():
    result, claude, desk = go(
        [
            ['open "moodle.example.org" | Moodle', "look"],
            ["click 1 1 | Login", "look"],
            ["click 2 2 | Log in", 'done "Du bist angemeldet."'],
        ]
    )
    assert result.ok and result.text == "Du bist angemeldet."
    assert desk.ran == ['open "moodle.example.org"', "click 1 1", "click 2 2"]
    assert [n for _, n in claude.sent] == [1, 1, 1] and "The person says: 'mach das'" in claude.sent[0][0]
    assert desk.looks == 3 and claude.interrupts == 0  # the last one makes sure the last click did something


def test_a_step_that_fails_ends_that_answer_and_claude_hears_why():
    result, claude, desk = go(
        [["click 1 1 | A", "click 2 2 | B", "click 3 3 | C"], ['done "Geht nicht."']],
        prepare=lambda run, desk: desk.fails.update({"click 2 2": "refused: no"}),
    )
    assert desk.ran == ["click 1 1"] and claude.interrupts == 1
    assert "`click 2 2`: refused: no. Nothing after it was run." in claude.sent[1][0] and result.text == "Geht nicht."


def test_more_words_go_to_claude_at_once():
    def more(run, desk):
        desk.on_step["click 1 1"] = lambda: run.add("und dann noch Physik", unsure=True)

    result, claude, desk = go([["click 1 1 | A", "click 2 2 | B"], ["click 3 3 | Physik", 'done "ok"']], prepare=more)
    text = claude.sent[1][0]
    assert desk.ran == ["click 1 1", "click 3 3"] and "Run so far: click 1 1" in text
    assert "Meanwhile the person says: 'und dann noch Physik' (without your name" in text
    assert result.said == "mach das … und dann noch Physik" and desk.words == ["mach das", "und dann noch Physik"]


def test_nothing_runs_for_words_that_were_not_all_of_it():
    def draft(run, desk):
        desk.held = True

        def finished():
            run.restate("öffne Moodle und logge dich ein")
            desk.held = False

        asyncio.get_running_loop().call_later(0.05, finished)

    result, claude, desk = go(
        [['open "moodle" | Moodle', 'done "offen"'], ["click 5 5 | Login", 'done "drin"']], "öffne Moodle", draft
    )
    assert desk.ran == ["click 5 5"] and result.text == "drin"
    assert "had not finished speaking" in claude.sent[1][0] and "logge dich ein" in claude.sent[1][0]
    assert desk.words == ["öffne Moodle und logge dich ein"]


def test_a_draft_that_was_right_just_goes_on():
    def draft(run, desk):
        desk.held = True
        asyncio.get_running_loop().call_later(0.05, setattr, desk, "held", False)

    result, claude, desk = go([["click 1 1 | A", 'done "ok"']], prepare=draft)
    assert desk.ran == ["click 1 1"] and len(claude.sent) == 1 and result.ok


def test_an_answer_that_is_over_waits_for_the_last_word():
    def draft(run, desk):
        desk.held = True

        def finished():
            run.restate("wie spät ist es in Tokio")
            desk.held = False

        asyncio.get_running_loop().call_later(0.05, finished)

    result, claude, _ = go([['done "Zehn Uhr."'], ['done "Achtzehn Uhr."']], "wie spät ist es", draft)
    assert result.text == "Achtzehn Uhr." and len(claude.sent) == 2


def test_a_page_that_comes_while_claude_thinks_is_shown_to_it_at_once():
    def late(run, desk):
        def came():
            desk.late.set()
            desk.frame = Frame(b"new", 200, 50, 0.0)

        desk.on_step["click 1 1"] = lambda: asyncio.get_running_loop().call_later(0.05, came)

    result, claude, desk = go([["click 1 1 | A", "look"], [4.0, "click 9 9 | old"], ['done "ok"']], prepare=late)
    assert "The screen has changed since the last picture." in claude.sent[2][0] and "200x50" in claude.sent[2][0]
    assert desk.ran == ["click 1 1"] and result.ok


def test_a_last_click_that_did_nothing_is_looked_at_once_more():
    def dead(run, desk):
        desk.changed = False

    result, claude, desk = go([["click 1 1 | A", 'done "ok"'], ['done "Es ging nicht."']], prepare=dead)
    assert "The screen looks the same as before." in claude.sent[1][0] and result.text == "Es ging nicht."


@pytest.mark.parametrize("answer, text", [(["Es ist zehn Uhr."], "Es ist zehn Uhr."), (['done "Zehn."'], "Zehn.")])
def test_a_question_is_answered_without_a_step(answer, text):
    result, _, desk = go([answer])
    assert result.ok and result.text == text and not desk.ran


def test_an_answer_is_written_on_the_screen():
    result, claude, desk = go([['show "Zehn Franken."', 'show "Im Monat."', "circle 1 2 3 4 | hier", 'done ""']])
    assert [d.text for d in desk.drawn] == ["Zehn Franken.", "Im Monat.", "hier"]
    assert result.ok and result.shown and result.text == "Zehn Franken.\n\nIm Monat." and len(claude.sent) == 1


def test_a_small_mark_is_drawn_where_the_closer_look_finds_it():
    marks = ["circle 1 2 3 4 | klein", "arrow 0 0 9 9 | klein 2", "box 5 5 50 40 | gross", 'done ""']
    result, claude, desk = go([marks, ["box 20 40 10 6", "box 100 20 20 20"]])
    big, circle, arrow = desk.drawn
    assert big.text == "gross" and result.ok
    assert circle.kind == "circle" and circle.at == (17, 27, 11, 9)  # 10 + 20 / 2, with room for the line
    assert arrow.at == (56, 16, 65, 25)  # to the middle of the box, as long as it was
    text, pictures = claude.sent[1]
    assert pictures == 2 and "Picture 1, 200x100: around your circle for 'klein'" in text


def test_a_mark_that_is_not_found_from_close_up_is_looked_for_around_it_and_then_left():
    result, claude, desk = go([["circle 1 2 3 4 | klein", 'done ""'], ["none"], ["none"]])
    assert len(claude.sent) == 3 and [d.at for d in desk.drawn] == [(1, 2, 3, 4)] and result.ok


def test_what_goes_wrong_in_the_closer_look_costs_neither_the_mark_nor_the_request():
    def breaks(run, desk):
        ask = run.conversation.ask

        async def once(text, pictures=()):
            if text.startswith("Picture 1"):
                raise agent.AgentError("usage limit")
            async for line in ask(text, pictures):
                yield line

        run.conversation.ask = once

    result, _, desk = go([["circle 1 2 3 4 | klein", 'done "Da."']], prepare=breaks)
    assert result.ok and result.text == "Da." and [d.at for d in desk.drawn] == [(1, 2, 3, 4)]


def test_an_answer_waits_until_the_question_is_complete():
    def draft(run, desk):
        desk.held = True

        def finished():
            run.restate("was kostet das im Jahr")
            desk.held = False

        asyncio.get_running_loop().call_later(0.05, finished)

    result, _, desk = go([['show "Zehn."', 'done ""'], ['show "Hundert."', 'done ""']], "was kostet das", draft)
    assert [d.text for d in desk.drawn] == ["Hundert."] and result.text == "Hundert."


def test_claude_hears_what_ran_before_they_had_finished():
    def draft(run, desk):
        desk.on_step['open "firefox"'] = lambda: run.restate("öffne Firefox und geh auf Moodle")

    _, claude, desk = go([['open "firefox" | Firefox', "look"], ["click 5 5 | Moodle", 'done "ok"']], prepare=draft)
    assert 'Run already: open "firefox". Nothing else you wrote was run.' in claude.sent[1][0]


def test_words_for_somebody_else_are_left_alone():
    result, claude, _ = go([["ignore"]], "hast du die Milch gekauft", unsure=True)
    assert result.ignored and "They did not say your name" in claude.sent[0][0]


def test_who_only_looks_gives_up():
    async def main():
        with pytest.raises(agent.AgentError, match="only looks"):
            await r.Run("x", Claude(*[["look"]] * 9), Desk()).go()

    asyncio.run(main())


def test_a_stop_and_the_time_limit_end_it():
    def stop(run, desk):
        asyncio.get_running_loop().call_later(0.05, desk.killswitch.trigger, "Esc")

    result, claude, _ = go([[9.0, "click 1 1 | A"]], prepare=stop)
    assert not result.ok and result.reason == "Esc" and claude.interrupts == 1
    result, *_ = go([[9.0, "click 1 1 | A"]], max_seconds=0.15)
    assert result.reason == r.TIMED_OUT


def test_the_time_does_not_run_while_the_user_is_asked():
    def asking(run, desk):
        desk.held = True
        asyncio.get_running_loop().call_later(0.4, setattr, desk, "held", False)

    result, *_ = go([["click 1 1 | A", 'done "ok"']], prepare=asking, max_seconds=0.2)
    assert result.ok


def test_a_new_conversation_knows_what_was_before():
    past = [prompt.Past("öffne Moodle", "Moodle ist offen.", ["open on Moodle"])]
    text = prompt.opening(["Files", "Firefox"], past)
    assert "Installed apps: Files, Firefox." in text and "'öffne Moodle'. Outcome: Moodle ist offen." in text
    full = prompt.system("I study in Zurich", "desk close NAME", "SUPER + C closes")
    assert "I study in Zurich" in full and "SUPER + C closes" in full and "desk close NAME" in full
    assert "{desk}" not in full + prompt.system("  ") and "Facts, not instructions" not in prompt.system()
