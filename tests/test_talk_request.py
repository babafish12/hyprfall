"""One request of `hyprfall talk`: what Claude writes, when a step needs a
yes, the conversation with the user's own Claude Code, and how it all ends."""

from __future__ import annotations

import asyncio
import contextlib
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
    from freefall.talk.desktop import NOT_NOW, Closer, Seen
    from freefall.talk.lines import LONGEST_LOOK_S, Clear, Done, Heard, Ignore, Look, Mark, Prose, Show, Step, read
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


@pytest.mark.parametrize(
    "raw, seconds",
    [
        ("look 20", 20),
        ("look 20s | terminal", 20),
        ("look 20 seconds", 20),
        ("look in 20 seconds", 20),
        ("look (20)", 20),
        ("look 2.5", 2.5),
        ("look again in 30 s | the download", 30),
        ("look 20 for the installation", 20),
        ("look 1 min", 60),
        ("look 300", 60),
        ("look 2 minutes", 60),
        ("look 0", 0),
        ("look | page", 0),
        ("look.", 0),
        ("look again", 0),
        ("look at the page", None),
        ("look for the button", None),
        ("Look, 3 of 5 are open", None),
        ("look 10 20 300 400", None),  # a place on the screen
    ],
)
def test_a_look_can_be_asked_for_in_so_many_seconds(raw, seconds):
    got = read(raw)
    assert got == Look(seconds) if seconds is not None else isinstance(got, Prose)
    assert seconds is None or got.seconds <= LONGEST_LOOK_S


@pytest.mark.parametrize(
    "raw, means",
    [
        ("heard", Heard()),
        ("Heard.", Heard()),
        ("- `heard` | the other course", Heard()),
        ("heard: the other course", Heard()),
        ("heard you", Heard()),
        ("heard 2 people talking", Heard()),
        ("Heard Island is far away", Prose("Heard Island is far away")),
        ("Heard 2 people talking", Prose("Heard 2 people talking")),
        ("ignore.", Ignore()),
        ("ignore: they talk to somebody else", Ignore()),
        ('ignore "ja Mama"', Ignore()),
        ("ignore the banner", Prose("ignore the banner")),
    ],
)
def test_whether_it_was_for_claude_is_one_word(raw, means):
    assert read(raw) == means


@pytest.mark.parametrize(
    "raw, which",
    [
        ("heard 2", (2,)),
        ("Heard 2.", (2,)),
        ("- `heard 2` | the other course", (2,)),
        ("heard 2: the other course", (2,)),
        ("heard #2", (2,)),
        ("heard (2)", (2,)),
        ("heard 1 3", (1, 3)),
        ("heard 1, 3", (1, 3)),
        ("heard 1, 2 and 13", (1, 2, 13)),
    ],
)
def test_several_things_were_said_and_the_numbers_say_which_were_for_claude(raw, which):
    assert read(raw) == Heard(which)


@pytest.mark.parametrize(
    "raw, means",
    [
        ("clear", Clear()),
        ("Clear.", Clear()),
        ("- `clear` | the old marks", Clear()),
        ("clear (it was about the other course)", Clear()),
        ("clear the form first", Prose("clear the form first")),
        ("Clear. I will do that.", Prose("Clear. I will do that.")),
    ],
)
def test_what_it_has_shown_is_taken_away_with_one_word(raw, means):
    assert read(raw) == means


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
    "kind, on, words, yes",
    [
        ("delete", "Löschen", ["räum die Downloads auf", "aber lösch nichts"], False),
        ("delete", "Löschen", ["lösch keine Dateien"], False),
        ("delete", "Delete", ["delete nothing"], False),
        ("delete", "Löschen", ["lösch die Mails", "nein, nicht"], False),
        ("delete", "Löschen", ["lösch die Mails", "nein, die von Anna"], True),
        ("close", "Schliessen", ["mach das Fenster zu"], True),
        ("close", "Schliessen", ["mach das Fenster nicht zu"], False),
        ("close", "Schliessen", ["mach nichts zu"], False),
        ("send", "Senden", ["schreib Anna, dass ich komme", "warte mit dem Abschicken"], False),
        ("send", "Senden", ["schreib Anna, dass ich komme", "schick noch nichts ab"], False),
        ("send", "Senden", ["schreib Anna, dass ich nicht komme"], True),
        ("send", "Senden", ["schreib Anna, dass ich nicht komme, aber schick es nicht ab"], False),
        ("send", "Senden", ["schick Anna die Datei ohne den Anhang"], True),
        ("other", "Weiter machen", ["klick nicht auf Weiter machen"], False),
        ("other", "Weiter machen", ["klick auf Weiter machen, nicht auf Abbrechen"], True),
        ("other", "Abbrechen", ["klick auf Weiter machen, nicht auf Abbrechen"], False),
    ],
)
def test_a_no_is_never_taken_for_a_yes(kind, on, words, yes):
    assert consent.said(kind, on, words) == yes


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
    `script` (Python, with `text`, `n`, `say(...)`, `end(...)`) tells it. It
    `begins` with that as soon as it has taken the message up."""

    def write(script: str, begins: str = "begin()") -> str:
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
            def begin(): out(dict(type="system", subtype="init"))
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
                {begins}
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


def test_who_was_woken_for_an_answer_is_not_woken_again_for_the_next(claude, tmp_path):
    exe = claude('say(f"click {n} 0 | A\\nlook\\n"); end()')

    async def go(c):
        for n in (1, 2):
            async for line in c.ask("x"):
                if line == "look":
                    break
            assert line == "look", n
            await asyncio.sleep(0.1)  # the end of it is there, but nobody has read it yet
            for _ in range(3):
                c.nudge()
        assert await ask(c, "three") == ["click 3 0 | A", "look"]
        c.nudge()  # nobody waits
        assert await ask(c, "four") == ["click 4 0 | A", "look"]

    talk_to(exe, tmp_path, go)


def test_a_nudge_while_the_last_answer_ends_is_for_the_next_one(claude, tmp_path):
    exe = claude('if n == 2: interrupted()\nelse: say("look\\n"); time.sleep(0.3); end()')

    async def go(c):
        async for _ in c.ask("one"):
            break
        asyncio.get_running_loop().call_later(0.1, c.nudge)
        async for line in c.ask("two"):
            assert line == ""
            break
        await c.interrupt()
        assert await ask(c, "three") == ["look"]

    talk_to(exe, tmp_path, go)
    sent = [json.loads(line) for line in (tmp_path / "got.jsonl").read_text().splitlines()]
    assert [m["message"]["content"][-1]["text"] for m in sent if m["type"] == "user"] == ["one", "two", "three"]


def test_three_cuts_in_a_row_cost_neither_the_conversation_nor_a_line(claude, tmp_path):
    exe = claude('if n < 4: interrupted()\nelse: say("click 1 1 | A\\nlook"); end()')

    async def go(c):
        for n in range(3):
            asyncio.get_running_loop().call_later(0.01 * n, c.nudge)
            async for line in c.ask(f"words {n}"):
                assert line == ""
                break
            await c.interrupt()
        assert c.alive and await ask(c, "four") == ["click 1 1 | A", "look"]

    talk_to(exe, tmp_path, go)


def test_an_answer_is_not_cut_short_before_it_has_begun(claude, tmp_path, monkeypatch):
    """Claude Code does not hear an interrupt that comes before."""
    monkeypatch.setattr(agent, "INTERRUPT_S", 2.0)
    begins = """\
    import select
                early = n == 1 and select.select([sys.stdin], [], [], 0.3)[0]
                begin()
                if early: time.sleep(60)"""
    exe = claude('if n == 1: interrupted()\nelse: say("look"); end()', begins.strip())

    async def go(c):
        async def once_it_is_there():
            while not (tmp_path / "got.jsonl").exists() or not (tmp_path / "got.jsonl").read_text():
                await asyncio.sleep(0.005)
            c.nudge()

        soon = asyncio.create_task(once_it_is_there())
        async for _ in c.ask("one"):
            break
        await soon
        await c.interrupt()
        assert c.alive and await ask(c, "two") == ["look"]

    talk_to(exe, tmp_path, go)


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

    clock = None

    def __init__(self):
        self.killswitch, self.frame, self.words, self.asides = KillSwitch(), Frame(b"jpg", 100, 50, 0.0), [], []
        self.ran, self.done, self.fails, self.on_step = [], [], {}, {}
        self.last, self.void, self.held, self.changed, self.looks = "", False, False, True, 0
        self.late, self.watched = asyncio.Event(), False
        self.waiting, self.waits, self.on_look = False, [], {}  # for how long, and what happens in which look
        self.wait_takes, self.up_to, self.locked, self.about = 0.0, [], False, ""
        self.took, self.voids, self.unwatched = [], [], False
        self.drawn, self.judged, self.meant = [], [], 0

    @property
    def waits_for_user(self):
        return self.held

    async def run(self, step):
        while self.held and not self.void:
            await asyncio.sleep(0.005)
        if self.void:
            return NOT_NOW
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

    async def look(self, wait=0.0, up_to=0.0):
        self.looks, self.last = self.looks + 1, ""
        self.waits.append(wait)
        self.up_to.append(up_to)
        self.waiting = wait > 0
        if then := self.on_look.pop(self.looks, None):
            then()
        if self.clock is not None:
            self.clock.now += wait
        self.voids.append(self.void)
        await asyncio.sleep(0)
        start = time.monotonic()
        while wait and not self.void and time.monotonic() - start < self.wait_takes:
            await asyncio.sleep(0.005)
        self.took.append(time.monotonic() - start)
        self.waiting = False
        return Seen(self.frame, [], self.changed, waited=wait, locked=self.locked, about=self.about)

    async def changes(self):
        self.watched = True
        try:
            await self.late.wait()
        finally:
            self.watched = False

    async def nobody_speaks(self):
        while self.held and not self.void:
            await asyncio.sleep(0.005)


class Between(Claude):
    """A function among the lines is called with the run when it is its turn."""

    run = None

    async def ask(self, text, pictures=()):
        async with contextlib.aclosing(super().ask(text, pictures)) as lines:
            async for line in lines:
                if callable(line):
                    line(self.run)
                else:
                    yield line


def go(answers, said="mach das", prepare=lambda run, desk: None, **more):
    """(result, Claude, the desktop) of one request."""

    async def main():
        claude, desk = Between(*answers), Desk()
        run = claude.run = r.Run(
            said,
            claude,
            desk,
            judged=lambda words, ours: desk.judged.append((words, ours)),
            meant=lambda: setattr(desk, "meant", desk.meant + 1),
            **more,
        )
        prepare(run, desk)
        return await asyncio.wait_for(run.go(), 5), claude, desk

    return asyncio.run(main())


def fails(answers, prepare=lambda run, desk: None, **more):
    """(the error, the run) of a request that ends with one."""
    runs = []

    def keep(run, desk):
        runs.append(run)
        prepare(run, desk)

    with pytest.raises(agent.AgentError) as exc:
        go(answers, prepare=keep, **more)
    return exc.value, runs[0]


def at(step, what):
    """`what(run)` while that step runs."""
    return lambda run, desk: desk.on_step.update({step: lambda: what(run)})


def in_look(number, what):
    return lambda run, desk: desk.on_look.update({number: lambda: what(run)})


def asides(*words, **more):
    def say(run):
        for each in words:
            run.aside(each, **more)

    return say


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


def test_a_last_click_for_words_that_came_while_one_was_checked_is_checked_too():
    def prepare(run, desk):
        in_look(1, lambda run: run.add("und B"))(run, desk)
        desk.on_look[2] = lambda: setattr(desk, "changed", False)

    answers = [["click 1 1 | A", 'done "A."'], ["click 2 2 | B", 'done "B."'], ['done "B."']]
    result, claude, desk = go(answers, prepare=prepare)
    assert result.text == "B." and desk.looks == 2 and "write done again" in claude.sent[2][0]


@pytest.mark.parametrize(
    "why, told",
    [
        ("refused: the person said no", True),
        ("the text is in the field, but Return was not pressed: the person has said something new", True),
        ("not run, the person has said something new", False),  # that is told with their words
    ],
)
def test_why_a_step_was_not_run_is_told_along_with_what_they_said(why, told):
    def prepare(run, desk):
        step = desk.run

        async def asked(line):
            if line.line != "click 2 2" or desk.ran[1:]:
                return await step(line)
            desk.ran.append("asked")
            run.add("nimm Physik")
            return why

        desk.run = asked

    _, claude, _ = go([["click 1 1 | A", "click 2 2 | B"], ['done "ok"']], prepare=prepare)
    text = claude.sent[1][0]
    assert "nimm Physik" in text and (f"`click 2 2`: {why}. Nothing after it was run." in text) == told
    assert ("Run so far: click 1 1" in text) == (not told)


def test_a_step_that_waited_too_long_for_somebody_who_speaks_is_not_run():
    """The desktop wants another look, and nobody knows yet what was said."""

    def long(run):
        run.desktop.void = True

    _, claude, desk = go([["click 1 1 | A", long, "click 2 2 | B"], ["click 2 2 | B", 'done "ok"']])
    assert "`click 2 2`: not run, some time has passed since the picture. Nothing after it" in claude.sent[1][0]
    assert "said something new" not in claude.sent[1][0] and desk.ran == ["click 1 1", "click 2 2"]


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


# --- what they say while it runs


def test_more_words_go_to_claude_at_once():
    answers = [["click 1 1 | A", "click 2 2 | B"], ["click 3 3 | Physik", 'done "ok"']]
    result, claude, desk = go(answers, prepare=at("click 1 1", lambda run: run.add("und dann noch Physik")))
    text = claude.sent[1][0]
    assert desk.ran == ["click 1 1", "click 3 3"] and "Run so far: click 1 1. Nothing after that." in text
    assert "Meanwhile the person says: 'und dann noch Physik'" in text and "without your name" not in text
    assert result.said == "mach das … und dann noch Physik" and desk.words == ["mach das", "und dann noch Physik"]
    assert not desk.judged and not claude.run.unanswered


def test_an_aside_is_part_of_the_request_once_claude_says_it_was_for_it():
    before = []
    answers = [
        ["click 1 1 | A", "click 2 2 | B"],
        [lambda run: before.append((run.said, run.desktop.words)), "heard", "click 3 3 | Physik", 'done "ok"'],
    ]
    result, claude, desk = go(answers, prepare=at("click 1 1", asides("das ist der falsche Kurs")))
    text = claude.sent[1][0]
    assert desk.ran == ["click 1 1", "click 3 3"] and "Run so far: click 1 1. Nothing after that." in text
    assert "without your name: 'das ist der falsche Kurs'" in text and "write heard" in text
    assert before == [("mach das", ["mach das"])] and desk.judged == [("das ist der falsche Kurs", True)]
    assert result.said == "mach das … das ist der falsche Kurs"
    assert desk.words == ["mach das", "das ist der falsche Kurs"] and not claude.run.unanswered


def test_an_aside_that_was_not_for_claude_changes_nothing():
    answers = [["click 1 1 | A", "click 2 2 | B"], ["click 2 2 | B", 'done "ok"']]
    result, claude, desk = go(answers, prepare=at("click 1 1", asides("hast du die Milch gekauft")))
    assert desk.ran == ["click 1 1", "click 2 2"] and desk.judged == [("hast du die Milch gekauft", False)]
    assert result.said == "mach das" and desk.words == ["mach das"] and not claude.run.unanswered


@pytest.mark.parametrize("say", [lambda run: run.add("nimm Physik"), asides("nimm Physik")])
def test_nobody_waits_until_claude_has_thought_to_the_end(say):
    def soon(run, desk):
        asyncio.get_running_loop().call_later(0.05, say, run)

    result, claude, desk = go([[4.0, "click 9 9 | old"], ["click 1 1 | Physik", 'done "ok"']], prepare=soon)
    assert desk.ran == ["click 1 1"] and claude.interrupts == 1 and "'nimm Physik'" in claude.sent[1][0]
    assert "Run so far" not in claude.sent[1][0]


@pytest.mark.parametrize("say", [lambda run: run.add("nimm Physik"), asides("nimm Physik")])
def test_what_is_said_during_a_look_goes_along_with_that_picture(say):
    answers = [["click 1 1 | A", "look"], ["heard", "click 2 2 | Physik", 'done "ok"']]
    _, claude, desk = go(answers, prepare=in_look(1, say))
    assert "'nimm Physik'" in claude.sent[1][0] and len(claude.sent) == 2 and desk.ran == ["click 1 1", "click 2 2"]


def test_what_is_said_during_the_closer_look_keeps_the_marks_from_being_drawn():
    answers = [
        ['show "Hier."', "circle 1 2 3 4 | klein", 'done ""'],
        [asides("nein, das andere"), "box 9 9 9 9"],
        ["heard", "circle 5 6 3 4 | gross", 'done ""'],
    ]
    result, claude, desk = go(answers)
    assert [d.text for d in desk.drawn] == ["Hier.", "gross"] and claude.interrupts == 1 and result.shown
    text = claude.sent[2][0]
    assert "'nein, das andere'" in text and 'Run so far: show "Hier.". Nothing after that.' in text
    assert "Not drawn, because more was said: circle 1 2 3 4 | klein." in text
    # If it was not for Claude, the mark is still missing.
    result, claude, desk = go([*answers[:2], ["ignore"], ["circle 1 2 3 4 | gross", 'done ""']])
    assert "Carry on with the request" in claude.sent[3][0] and [d.text for d in desk.drawn] == ["Hier.", "gross"]


def test_what_it_has_put_up_can_be_taken_away_again():
    result, claude, desk = go([['show "Alt."', "circle 1 2 3 4 | klein", "clear", 'show "Neu."', 'done ""']])
    assert desk.drawn == [Show("Alt."), Clear(), Show("Neu.")] and len(claude.sent) == 1
    assert result.text == "Neu." and result.shown
    result, *_ = go([['show "Alt."', "clear", 'done ""']])
    assert result.ok and not result.text and not result.shown


def test_an_answer_that_was_cut_in_the_middle_is_not_the_end():
    begun = ['show "Eins."', 'show "Zwei."', asides("das Essen steht auf dem Tisch"), 4.0, 'show "Drei."', 'done ""']
    result, claude, _ = go([begun, ["ignore"], ['show "Drei."', 'done ""']])
    assert result.text == "Eins.\n\nZwei.\n\nDrei." and "Carry on with the request" in claude.sent[2][0]


@pytest.mark.parametrize("say", [lambda run: run.add("und Physik"), asides("und Physik")])
def test_it_is_not_done_while_something_was_said_that_claude_has_not_heard(say):
    answers = [['type "a" | A', say, 'done "A ist offen."'], ["heard", "click 2 2 | Physik", 'done "Beides."']]
    result, claude, desk = go(answers)
    assert desk.ran == ['type "a"', "click 2 2"] and result.text == "Beides." and result.said == "mach das … und Physik"
    # Nor when it is said during the last look, whether the click has worked.
    answers = [["click 1 1 | A", 'done "A ist offen."'], ["heard", "click 2 2 | Physik", 'done "Beides."']]
    result, claude, desk = go(answers, prepare=in_look(1, say))
    assert desk.ran == ["click 1 1", "click 2 2"] and result.text == "Beides."


@pytest.mark.parametrize("say, unsure", [(lambda run: run.add("und Physik"), False), (asides("und Physik"), True)])
def test_what_is_said_in_the_last_moment_is_not_lost(say, unsure):
    """It is done already, but whoever has asked for it does not know yet."""

    def last(run, desk):
        async def nobody_speaks():
            asyncio.get_running_loop().call_soon(say, run)

        desk.nobody_speaks = nobody_speaks

    result, claude, _ = go([['done "ok"']], prepare=last)
    assert result.ok and result.said == "mach das" and claude.run.unanswered == [("und Physik", unsure)]


def test_what_claude_has_not_got_to_is_known_when_it_fails():
    broken = agent.AgentError("usage limit")

    def both(run):
        run.add("und Physik")
        run.aside("und Chemie")

    for answer, left in [
        ([broken], [("und Physik", False), ("und Chemie", True)]),
        (["Mal sehen.", broken], [("und Chemie", True)]),
        (["heard", broken], []),
        (["click 2 2 | B", broken], []),
    ]:
        _, run = fails([["click 1 1 | A"], answer], at("click 1 1", both))
        assert run.unanswered == left, answer


def test_what_was_said_right_before_a_stop_was_not_answered():
    def stop(run):
        run.add("und Physik")
        run.desktop.killswitch.trigger(r.TIMED_OUT)

    result, claude, _ = go([["click 1 1 | A", "look"]], prepare=at("click 1 1", stop))
    assert result.reason == r.TIMED_OUT and claude.run.unanswered == [("und Physik", False)]


@pytest.mark.parametrize(
    "heard, meant, ours",
    [
        ("heard 2", [False, True, False], ["zwei"]),
        ("heard 1 3", [True, False, True], ["eins", "drei"]),
        ("heard 4", [True, True, True], []),
        ("heard 1 4", [True, True, True], []),
        ("look", [False, False, False], []),
    ],
)
def test_claude_says_by_number_which_of_several_it_was(heard, meant, ours):
    words = ["eins", "zwei", "drei"]
    answers = [["click 1 1 | A"], [heard, "click 2 2 | B", 'done "ok"'], ['done "ok"']]
    result, claude, desk = go(answers, prepare=at("click 1 1", asides(*words)))
    assert "2. Meanwhile somebody says, without your name: 'zwei'" in claude.sent[1][0]
    assert desk.judged == list(zip(words, meant, strict=True)) and desk.words == ["mach das", *ours]
    assert result.said == " … ".join(["mach das", *ours]) and not claude.run.unanswered


@pytest.mark.parametrize("heard", ["heard", "heard 1", "heard 2"])
def test_if_there_is_only_one_it_was_that_one(heard):
    result, _, desk = go([["click 1 1 | A"], [heard, 'done "ok"']], prepare=at("click 1 1", asides("nimm Physik")))
    assert result.said == "mach das … nimm Physik" and desk.judged == [("nimm Physik", True)]


def test_two_asides_at_once_are_heard_but_nobody_knows_which_one_it_was():
    """The other one may be somebody else's, and must never be a yes."""
    answers = [["click 1 1 | A"], ["heard", "click 2 2 | Physik", 'done "ok"']]
    say = asides("lösch das alles", "nimm Physik")
    result, claude, desk = go(answers, prepare=at("click 1 1", say))
    assert "'lösch das alles'" in claude.sent[1][0] and "'nimm Physik'" in claude.sent[1][0]
    assert desk.judged == [("lösch das alles", True), ("nimm Physik", True)] and desk.ran == ["click 1 1", "click 2 2"]
    assert result.said == "mach das" and desk.words == ["mach das"] and not claude.run.unanswered


def test_an_aside_and_an_addition_at_once_are_told_as_what_they_are():
    def both(run):
        run.aside("hast du Hunger")
        run.add("und dann Physik")

    _, claude, desk = go([["click 1 1 | A"], ["click 2 2 | Physik", 'done "ok"']], prepare=at("click 1 1", both))
    text = claude.sent[1][0]
    assert text.index("without your name: 'hast du Hunger'") < text.index("the person says: 'und dann Physik'")
    assert desk.words == ["mach das", "und dann Physik"] and desk.judged == [("hast du Hunger", False)]


@pytest.mark.parametrize("answer", [["Das war für mich.", "heard"], ["click 2 2 | B", "heard"], ["look 5", "heard"]])
def test_whether_it_was_for_claude_is_what_it_says_first(answer):
    """A step after that has to know already."""
    known = []

    def prepare(run, desk):
        at("click 1 1", asides("nimm Physik"))(run, desk)
        at("click 2 2", lambda run: known.append(list(desk.judged)))(run, desk)

    _, _, desk = go([["click 1 1 | A"], answer, ['done "ok"']], prepare=prepare)
    assert desk.judged == [("nimm Physik", answer[0].startswith("Das"))]
    assert known == ([[("nimm Physik", False)]] if answer[0].startswith("click") else [])


def test_an_answer_without_a_command_shows_that_it_was_not_for_claude():
    result, _, desk = go([["click 1 1 | A"], ["Fertig."]], prepare=at("click 1 1", asides("hast du Hunger")))
    assert desk.judged == [("hast du Hunger", False)] and result.text == "Fertig."


def test_heard_is_no_step_and_nothing_that_was_done():
    result, claude, desk = go(
        [["heard", "click 1 1 | A", "look"], ["heard", "look"], ["heard", 'done "ok"']], unsure=True
    )
    assert desk.ran == ["click 1 1"] and not desk.judged and desk.meant and result.ok
    assert "Run so far" not in claude.sent[2][0]


def test_what_an_answer_that_was_cut_off_has_not_judged_is_told_again():
    """`heard` is about its own message only, and counts what is in there."""

    def more(run):
        run.add("schnell")
        run.aside("hast du Hunger")

    answers = [["click 1 1 | A"], [more, 4.0, "heard"], ["heard 1", "click 2 2 | Physik", 'done "ok"']]
    result, claude, desk = go(answers, prepare=at("click 1 1", asides("nimm Physik")))
    assert "'nimm Physik'" in claude.sent[1][0] and "1. Meanwhile" not in claude.sent[1][0]
    places = [
        claude.sent[2][0].index(each)
        for each in ("1. Meanwhile", "'nimm Physik'", "'schnell'", "2. Meanwhile", "'hast du Hunger'")
    ]
    assert places == sorted(places), "in the order they were said"
    assert desk.judged == [("nimm Physik", True), ("hast du Hunger", False)]
    assert result.said == "mach das … nimm Physik … schnell"


def test_who_talks_on_does_not_keep_claude_from_saying_whether_it_was_for_it():
    answers = [["click 1 1 | A"], [asides("zwei"), 0.05, "heard", "click 2 2 | B"], ["click 3 3 | C", 'done "ok"']]
    _, claude, desk = go(answers, prepare=at("click 1 1", asides("eins")))
    assert desk.judged == [("eins", True), ("zwei", False)] and desk.ran == ["click 1 1", "click 3 3"]
    assert "'zwei'" in claude.sent[2][0] and "'eins'" not in claude.sent[2][0]


def test_among_people_who_talk_an_aside_waits_for_the_next_picture():
    answers = [["click 1 1 | A", "click 2 2 | B", "look"], ["click 3 3 | C", 'done "ok"']]
    _, claude, desk = go(answers, prepare=at("click 1 1", asides("sagt der im Film", later=True)))
    assert desk.ran == ["click 1 1", "click 2 2", "click 3 3"] and claude.interrupts == 0 and not desk.void
    assert "without your name: 'sagt der im Film'" in claude.sent[1][0] and "Run so far" not in claude.sent[1][0]
    assert desk.judged == [("sagt der im Film", False)]


def test_what_people_say_to_each_other_is_told_once_before_the_end():
    film = asides("sagt der im Film", later=True)
    for answer in (["ignore"], ['done ""']):
        result, claude, desk = go([['type "a" | A', film, 'done "ok"'], [film, *answer]])
        assert result.text == "ok" and len(claude.sent) == 2 and "'sagt der im Film'" in claude.sent[1][0]
        assert desk.judged == [("sagt der im Film", False)] and not claude.run.unanswered and desk.voids == [True]
    result, *_ = go([[film, "Das ist Moodle."], ["ignore"]])
    assert result.text == "Das ist Moodle.", "an answer without a command is not lost"
    answers = [['type "a" | A', film, 'done "ok"'], ["heard", 'type "b" | B', film, 'done "b"'], ['done "b"']]
    result, claude, desk = go(answers)
    assert result.text == "b" and len(claude.sent) == 3, "it was for Claude, so there is another end"


def test_what_people_say_to_each_other_ends_a_long_wait_and_every_time_later(monkeypatch):
    monkeypatch.setattr(r, "LATER_S", 0.06)
    monkeypatch.setattr(r, "MAX_LATER_S", 0.2)

    def film(run, desk):
        def goes_on():
            run.aside("sagt der im Film", later=True)
            asyncio.get_running_loop().call_later(0.01, goes_on)

        desk.wait_takes = 30
        goes_on()

    answers = [["click 1 1 | A", 0.15, "click 2 2 | B", "look 60"], *[["look 60"]] * 3, ['done "ok"'], ['done "ok"']]
    result, claude, desk = go(answers, prepare=film)
    assert result.ok and desk.ran == ["click 1 1", "click 2 2"], "a step does not wait for them"
    assert all(took >= least for took, least in zip(desk.took[1:4], (0.11, 0.19, 0.19), strict=True))
    assert "sagt der im Film" in claude.sent[1][0]


def test_a_no_that_people_say_to_each_other_is_none_until_it_is_theirs():
    seen = []

    def look_at(run):
        seen.append(run.desktop.words)

    answers = [["click 1 1 | A", look_at, "look"], ["heard", look_at, 'done "ok"']]
    go(answers, "räum auf", at("click 1 1", asides("aber nicht löschen", later=True)))
    assert seen == [["räum auf"], ["räum auf", "aber nicht löschen"]]


def test_a_no_said_aside_counts_at_once_but_only_as_one():
    seen = []

    def look_at(run):
        seen.append((run.desktop.words, run.desktop.asides, run.said))

    answers = [["click 1 1 | A", "look"], [look_at, "heard", look_at, 'done "ok"']]
    result, _, desk = go(answers, "räum auf", at("click 1 1", asides("aber nicht löschen")))
    assert seen[0] == (["räum auf", "aber nicht löschen"], ["aber nicht löschen"], "räum auf")
    assert seen[1] == (["räum auf", "aber nicht löschen"], [], "räum auf … aber nicht löschen")
    _, _, desk = go([["click 1 1 | A"], ['done "ok"']], "räum auf", at("click 1 1", asides("nicht so laut")))
    assert desk.words == ["räum auf", "nicht so laut"] and desk.asides == ["nicht so laut"], "nobody knows for whom"


def test_words_that_were_there_before_the_first_message_go_along_with_it():
    result, claude, desk = go([["click 1 1 | A", 'done "ok"']], prepare=lambda run, desk: run.add("und Physik"))
    assert "'mach das … und Physik'" in claude.sent[0][0] and len(claude.sent) == 1 and result.ok


# --- ignore


def test_ignore_says_that_an_aside_was_not_for_claude_and_the_request_goes_on():
    answers = [["click 1 1 | A", "look"], ["ignore"], ["click 2 2 | B", 'done "ok"']]
    result, claude, desk = go(answers, prepare=in_look(1, asides("hast du Hunger")))
    assert desk.ran == ["click 1 1", "click 2 2"] and result.ok and not result.ignored
    assert "That was not for you, then. Carry on" in claude.sent[2][0] and desk.judged == [("hast du Hunger", False)]


def test_ignore_after_everything_was_done_ends_it_as_it_was():
    answers = [['type "a" | A', asides("hast du Hunger"), 'done "Moodle ist offen."'], ["ignore"]]
    result, claude, _ = go(answers)
    assert result.ok and not result.ignored and result.text == "Moodle ist offen." and len(claude.sent) == 2
    result, *_ = go([answers[0], ['done ""']])
    assert result.text == "Moodle ist offen.", "said once, and still to be read"


def test_ignore_leaves_an_answer_on_the_screen():
    result, claude, desk = go([['show "Zehn Franken."', asides("hast du Hunger"), 'done ""'], ["ignore"]])
    assert result.ok and result.shown and not result.ignored and result.text == "Zehn Franken."
    assert "Run so far: show" in claude.sent[1][0]
    # It need not have said that this was all.
    result, claude, _ = go([['show "Zehn Franken."'], ["ignore"]], prepare=in_look(1, asides("hast du Hunger")))
    assert result.shown and result.text == "Zehn Franken." and len(claude.sent) == 2
    # Unless it has gone on to something else since.
    answers = [['show "Zehn Franken."', "click 1 1 | Kaufen", asides("hm"), "look"], ["ignore"], ['done "Gekauft."']]
    result, claude, _ = go(answers)
    assert result.text == "Gekauft." and len(claude.sent) == 3


def test_an_ignore_to_each_of_two_asides_does_not_end_the_request():
    def both(run, desk):
        in_look(1, asides("hm"))(run, desk)
        in_look(2, asides("na"))(run, desk)

    result, _, desk = go([["look"], ["ignore"], ["ignore"], ["click 2 2 | B", 'done "ok"']], prepare=both)
    assert desk.ran == ["click 2 2"] and result.text == "ok" and not result.ignored


def test_who_says_ignore_twice_has_nothing_left_to_do():
    result, claude, _ = go([["click 1 1 | A", "look"], ["ignore"], ["ignore"]], prepare=in_look(1, asides("hm")))
    assert result.ok and not result.ignored and len(claude.sent) == 3
    result, claude, _ = go([["look"], ["ignore"], ["ignore"]], prepare=in_look(1, asides("hm")))
    assert result.ignored and len(claude.sent) == 3


def test_a_request_without_the_name_is_dropped_even_if_they_talk_on():
    answers = [[asides("und Brot"), "ignore"], ["ignore"]]
    result, claude, desk = go(answers, "hast du die Milch gekauft", unsure=True)
    assert result.ignored and len(claude.sent) == 2 and not desk.meant and desk.judged == [("und Brot", False)]


def test_what_was_said_with_the_name_is_not_dropped_with_what_was_not():
    answers = [[lambda run: run.add("öffne Moodle"), "ignore"], ["ignore"], ["click 1 1 | Moodle", 'done "ok"']]
    result, _, desk = go(answers, "hast du die Milch gekauft", unsure=True)
    assert result.ok and not result.ignored and desk.ran == ["click 1 1"]
    _, claude, _ = go([['done "ok"']], "hm", lambda run, desk: run.add("öffne Moodle"), unsure=True)
    assert "They did not say your name" not in claude.sent[0][0]


# --- waiting for something slow


@pytest.fixture
def clock(monkeypatch):
    """The time as a run knows it. Waiting on the desktop is all that takes any."""

    class Clock:
        now = 1000.0

        def monotonic(self):
            return self.now

    monkeypatch.setattr(r, "time", Clock())
    monkeypatch.setattr(Desk, "clock", r.time)
    return r.time


INSTALL = 'type "yay -S htop\\n" | Terminal'


def test_who_looks_again_and_again_waits_longer_every_time(clock):
    result, claude, desk = go([[INSTALL, "look"], *[["look"]] * 8, ['done "Installiert."']], max_seconds=0)
    assert result.text == "Installiert." and desk.waits == [0, 0, 0, 2, 4, 8, 15, 30, 30]
    assert "You have waited" not in claude.sent[3][0]
    assert "You have waited 2 seconds in a row." in claude.sent[4][0]
    assert "You have waited 29 seconds in a row." in claude.sent[7][0]


def test_who_looks_at_the_same_screen_again_and_again_gives_up(clock):
    def dead(run, desk):
        desk.changed = False

    error, run = fails([[INSTALL, "look"], *[["look"]] * 20], dead, max_seconds=0)
    assert error.kind == "stuck" and 60 <= sum(run.desktop.waits) <= 180

    def once(run, desk):
        dead(run, desk)
        desk.on_look.update({8: lambda: setattr(desk, "changed", True), 9: lambda: dead(run, desk)})

    result, _, desk = go([[INSTALL, "look"], *[["look"]] * 12, ['done "ok"']], prepare=once, max_seconds=0)
    assert result.ok and desk.looks == 13, "there was something new in between"


def test_claude_says_itself_when_it_wants_to_look_again(clock):
    answers = [[INSTALL, "look 20"], ["look 20"], ["look"], ["look 5"], *[["look 5"]] * 4, ['done "ok"']]
    _, claude, desk = go(answers, max_seconds=0)
    assert desk.waits == [20, 20, 0, 5, 5, 8, 15, 30], "but not for ever as often"
    assert "You have waited 20 seconds in a row." in claude.sent[1][0]
    assert "You have waited 40 seconds in a row." in claude.sent[2][0]
    assert "You have waited" not in claude.sent[3][0] and "You have waited 45 seconds" in claude.sent[4][0]


def test_the_waiting_is_counted_from_the_last_step(clock):
    answers = [["look 20"], ["click 1 1 | A", "look 10"], ["look 10"], ['done "ok"']]
    _, claude, _ = go(answers, max_seconds=0)
    assert ["in a row" in text and text.split("waited ")[1].split()[0] for text, _ in claude.sent[1:]] == [
        "20",
        "10",
        "20",
    ]


def test_waiting_ends_at_some_point_and_starts_anew_with_what_they_say(clock):
    error, run = fails([["look 60"]] * 30, max_seconds=0)
    assert error.kind == "stuck" and sum(run.desktop.waits) == r.MAX_WAIT_S == 900

    def patient(run, desk):
        desk.on_look[14] = lambda: run.add("warte noch")

    result, _, desk = go([*[["look 60"]] * 25, ['done "ok"']], prepare=patient, max_seconds=0)
    assert result.ok and sum(desk.waits) == 1500


def test_what_they_say_is_not_kept_waiting(clock):
    say = asides("hast du Hunger")
    answers = [[INSTALL, "look 20"], [say, "look 20"], ["look 20"], ['done "ok"']]
    _, claude, desk = go(answers, max_seconds=0)
    assert desk.waits == [20, 0, 20] and "hast du Hunger" in claude.sent[2][0]
    assert "You have waited 40 seconds in a row." in claude.sent[3][0], "it was not for Claude"

    def in_the_middle_of_it(run):
        def ends():
            run.aside("und Physik")
            run.desktop.held = False

        run.desktop.held = True
        asyncio.get_running_loop().call_later(0.02, ends)

    _, claude, desk = go([["look"], ["look"], [in_the_middle_of_it, "look 20"], ["look"], ['done "ok"']], max_seconds=0)
    assert desk.waits == [0, 0, 0, 2] and "und Physik" in claude.sent[3][0]


def test_what_was_said_while_claude_judged_an_aside_is_not_kept_waiting_either():
    """Nothing has cut that answer off."""
    answers = [["click 1 1 | A"], [asides("zwei"), 0.02, "heard", "look 20"], ['done "ok"']]
    _, claude, desk = go(answers, prepare=at("click 1 1", asides("eins")))
    assert desk.waits == [0, 0] and desk.voids == [True, True] and "'zwei'" in claude.sent[2][0]


def test_a_screen_that_stays_locked_is_waited_for_only_so_long(clock):
    _, _, desk = go([["look 60"], ["look 60"], ['done "ok"']], max_seconds=0)
    assert desk.up_to == [900, 840]
    for answer in (["look 20"], ["click 1 1 | A", "look"], ["click 1 1 | A", 'done "ok"']):
        error, run = fails([answer], lambda run, desk: setattr(desk, "locked", True), max_seconds=0)
        assert error.kind == "stuck" and run.desktop.looks == 1


def test_claude_hears_where_the_window_is_that_it_waits_for():
    about = "They are working in another window now."
    _, claude, _ = go([["look 1"], ['done "ok"']], prepare=lambda run, desk: setattr(desk, "about", about))
    assert about in claude.sent[1][0].splitlines()


def test_waiting_does_not_use_up_the_time():
    def slow(run, desk):
        desk.wait_takes = 0.4

    result, *_ = go([[INSTALL, "look 20"], ['done "ok"']], prepare=slow, max_seconds=0.2)
    assert result.ok


def test_rounds_in_which_it_only_waits_are_none(monkeypatch):
    monkeypatch.setattr(r, "MAX_ROUNDS", 3)
    result, *_ = go([[INSTALL, "look 5"], *[["look 5"]] * 6, ["click 2 2 | B", "look 5"], ['done "ok"']])
    assert result.ok
    error, run = fails([["click 1 1 | A", "look"]] * 4)
    assert error.kind == "too_long" and len(run.desktop.ran) == 3


def test_a_picture_too_many_ends_it_whatever_they_say(monkeypatch):
    monkeypatch.setattr(r, "MAX_PICTURES", 4)
    error, run = fails([[lambda run: run.add("weiter"), "look"]] * 9)
    assert error.kind == "too_long" and run.desktop.looks == 4 and run.unanswered == [("weiter", False)]
    marks = [f"circle {n} 2 3 4 | klein {n}" for n in range(5)]
    result, claude, desk = go([[*marks, 'done ""']])
    assert result.ok and len(desk.drawn) == 5 and len(claude.sent) == 1, "there is no room for a closer look"


def test_the_rounds_and_the_time_start_anew_with_what_they_say(clock, monkeypatch):
    monkeypatch.setattr(r, "MAX_ROUNDS", 2)

    def later(run):
        clock.now += 120

    for say in (lambda run: run.add("und weiter"), asides("und weiter")):
        step = [later, 0.12, "heard", "click 1 1 | A", say]
        result, claude, _ = go([step, step, step, [later, 0.12, "heard", 'done "ok"']], max_seconds=300)
        assert result.ok and len(claude.sent) == 4, result.reason
    result, *_ = go([[later, 0.12, "look"]] * 4, max_seconds=300)
    assert result.reason == r.TIMED_OUT


def test_a_stop_during_a_wait_is_the_end():
    result, claude, _ = go(
        [[INSTALL, "look 20"]], prepare=in_look(1, lambda run: run.desktop.killswitch.trigger("Esc"))
    )
    assert result.reason == "Esc" and not result.ok and len(claude.sent) == 1


def test_a_stop_after_more_was_asked_for_does_not_pass_for_done():
    """The marks and the end of the first part belong to what was said before."""
    answers = [
        ["circle 1 2 3 4 | klein", 'done "Da."'],
        [lambda run: run.add("und wo ist Physik")],
        [lambda run: run.desktop.killswitch.trigger("Esc"), 4.0],
    ]
    result, *_ = go(answers)
    assert not result.ok and result.reason == "Esc"


def test_nobody_watches_the_screen_when_claude_has_failed():
    async def main():
        claude, desk = Between(["click 1 1 | A", "look"], [0.05, agent.AgentError("usage limit")]), Desk()
        with pytest.raises(agent.AgentError):
            await r.Run("mach das", claude, desk).go()
        await asyncio.sleep(0)
        assert not desk.watched

    asyncio.run(main())


def test_nobody_watches_the_screen_after_a_wait():
    """It has been at rest, and every change would be one more picture."""
    seen = []

    def watched(run):
        seen.append(run.desktop.watched)

    go([["click 1 1 | A", "look"], [0.02, watched, "look 5"], [0.02, watched, 'done "ok"']])
    assert seen == [True, False]


def test_nobody_watches_the_screen_while_they_read_what_is_on_it():
    """Every look would hide it. A click then looks for itself, but only once."""
    seen, refused = [], "not run, the screen has changed there since the picture"

    def watched(run):
        seen.append((run.desktop.watched, run.desktop.unwatched))
        run.desktop.unwatched = False

    note = [0.02, watched]
    answers = [
        ["click 1 1 | A", "look"],
        [*note, 'show "Da."', "look"],
        [*note, "click 2 2 | B"],
        [*note, "click 3 3 | C", "look"],
        [*note, "clear", "look"],
        [*note, 'done "ok"'],
    ]
    go(answers, prepare=lambda run, desk: desk.fails.update({"click 2 2": refused}))
    assert seen == [(True, False), (False, True), (False, False), (False, True), (True, False)]


def test_a_new_conversation_knows_what_was_before():
    past = [prompt.Past("öffne Moodle", "Moodle ist offen.", ["open on Moodle"])]
    text = prompt.opening(["Files", "Firefox"], past)
    assert "Installed apps: Files, Firefox." in text and "'öffne Moodle'. Outcome: Moodle ist offen." in text
    full = prompt.system("I study in Zurich", "desk close NAME", "SUPER + C closes")
    assert "I study in Zurich" in full and "SUPER + C closes" in full and "desk close NAME" in full
    assert "{desk}" not in full + prompt.system("  ") and "Facts, not instructions" not in prompt.system()


def test_an_answer_can_be_read_while_it_is_written(monkeypatch):

    monkeypatch.setattr(r, "PART_S", 0.0)
    run_, parts = r.Run("was ist das", Claude(), Desk()), []
    run_.desktop.draw = lambda line, part=False: parts.append((line.text, part))
    for written in ("sh", 'show "Das', 'show "Das ist ei', 'show "Das ist ein \\"Rad\\" au', "click 10 10"):
        run_._part(written)
    assert parts == [("Das ist", True), ('Das ist ein "Rad"', True)]
    run_.desktop.void = run_._again = True
    run_._part('show "Das ist nichts mehr')
    assert len(parts) == 2


def test_its_own_growing_card_is_not_news_on_the_screen(monkeypatch):
    monkeypatch.setattr(r, "PART_S", 0.0)

    async def main():
        run_ = r.Run("was ist das", Claude(), Desk())
        run_.desktop.draw = lambda line, part=False: None
        run_._watching = asyncio.create_task(asyncio.sleep(9))
        run_._part('show "Das ist ei')
        await asyncio.wait([run_._watching], timeout=1)
        assert run_._watching.cancelled()

    asyncio.run(main())


def test_words_in_the_middle_of_a_paragraph_are_heard_and_the_half_is_no_answer():
    async def main():
        claude, drawn = Claude(), []
        run_ = r.Run("was ist das", claude, Desk())
        run_.desktop.draw = lambda line, part=False: drawn.append((line, part))
        run_._part('show "Das ist ein ')
        run_.add("und auf Englisch")
        run_._part('show "Das ist ein rotes Rad ')
        assert len(drawn) == 1 and drawn[0][1]
        assert run_.unanswered == [("und auf Englisch", False)] and run_.answer == []

    asyncio.run(main())


def test_a_paragraph_that_breaks_off_is_no_answer_to_what_they_have_said():
    async def main():
        run_, drawn = r.Run("was ist das", Claude(), Desk()), []
        run_.desktop.draw = lambda line, part=False: drawn.append(line)
        run_.add("erklär mir Physik")
        run_._since[0].told = True
        run_._part('show "Das ist ein ro')
        assert drawn and run_.unanswered == [("erklär mir Physik", False)]
        run_.aside("und das")
        run_._since[1].told, run_._part_at = True, 0.0
        run_._part('show "Das ist ein rotes Rad ')
        assert len(drawn) == 1, "first the whole line says whether that was for it"

    asyncio.run(main())
