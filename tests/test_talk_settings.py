"""`hyprfall talk` around the work: its settings and where they are kept, the
line to the window, the launcher entry, and what is said when something is
missing."""

from __future__ import annotations

import asyncio
import json
import os
import re
import string
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

from talk_fakes import Claude, Voice, hear, silence

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall import _hyprland as hypr
    from freefall import config
    from freefall.commands import parse_line
    from freefall.config import Config, load_config
    from freefall.talk import app, consent, control, launch, settings
    from freefall.talk.quick import quick
    from freefall.talk.texts import TEXTS
    from freefall.talk.words import Words, pick_language


MOODS = ("starting", "ready", "listening", "thinking", "working", "heard", "asking", "problem", "muted", "deaf")


# --- words


def test_every_text_exists_in_every_language_with_the_same_gaps():
    def gaps(text):
        return {name for _, name, _, _ in string.Formatter().parse(text) if name}

    for language, texts in TEXTS.items():
        assert texts.keys() == TEXTS["en"].keys(), language
        for name, text in texts.items():
            assert gaps(text) == gaps(TEXTS["en"][name]), (language, name)
    assert not [name for name, text in TEXTS["de"].items() if "ß" in text]  # as it is written in Switzerland


def test_the_window_has_a_row_and_words_for_every_setting_and_choice():
    en, source = TEXTS["en"], (launch.HERE / "window.py").read_text()
    for s in settings.ALL:
        assert f"set_{s.key}" in en and f"group_{s.group}" in en and f"page_{s.page}" in en, s.key
        assert f"def {s.kind}_row(" in source, s.kind
        for option in s.options:
            assert (f"lang_{option}" if s.key == "stt_language" else option) in en, (s.key, option)
    assert "import freefall" not in source and "from .." not in source  # it runs without the package


def test_what_goes_to_claude_without_the_name_is_turned_off_right_where_it_is_explained():
    here = [s.key for s in settings.ALL if (s.page, s.group) == ("voice", "name")]
    assert {"talk_followup_s", "talk_interject"} <= set(here)
    assert "below" in TEXTS["en"]["group_name_about"] and "unten" in TEXTS["de"]["group_name_about"]


def test_what_a_message_tells_them_to_say_goes_on_with_the_request_before():
    for language, words in (("en", "go on"), ("de", "mach weiter")):
        assert words in TEXTS[language]["too_long"]
        assert consent.goes_on(words) and quick(words) is None


def test_no_text_is_missing_where_one_is_used():
    en = TEXTS["en"]
    for file in launch.HERE.glob("*.py"):
        used = set(re.findall(r'\b(?:T|words|text)\("(\w+)"', file.read_text()))
        assert used <= en.keys(), (file.name, used - en.keys())
    assert {f"phase_{mood}" for mood in MOODS} <= en.keys()
    source = (launch.HERE / "window.py").read_text()
    for name in re.findall(r'button_row\("(\w+)"', source):
        assert {name, f"{name}_about", f"{name}_start"} <= en.keys()
    below = re.findall(r'^    "(talk_\w+)": "(\w+)",$', source, re.MULTILINE)  # AFTER
    assert below and all(key in settings.BY_KEY and f"def {row}_row(self)" in source for key, row in below)


def test_the_question_names_the_target_and_hides_secrets():
    words = Words("de")
    click, delete, enter = (parse_line(t, width=9, height=9) for t in ("click 1 1", "press del", "press return"))
    typed = parse_line('type "hunter2"', width=9, height=9)
    assert words.question(click, "Senden") == "„Senden“ anklicken?"
    assert words.question(delete, "bericht.pdf") == "„bericht.pdf“ löschen?"
    assert "Das kann abschicken" in words.question(enter, "Nachricht")
    assert "hunter2" in words.question(typed, "Feld")
    assert "hunter2" not in words.question(typed, "Passwort", secret=True)
    assert Words("en").question(parse_line("press ctrl+w", width=9, height=9), "tab") == "Press Ctrl+W on “tab”?"


@pytest.mark.parametrize(
    "line, on, text",
    [
        ("click 1 1", "Senden", "Klickt gleich auf „Senden“  ·  Esc stoppt"),
        ("double 1 1", "", "Klickt gleich auf „den Bildschirm“  ·  Esc stoppt"),
        ("press return", "Nachricht an Anna", "Drückt gleich die Eingabetaste in „Nachricht an Anna“  ·  Esc stoppt"),
        ("press ctrl+return", "", "Drückt gleich Ctrl+Return  ·  Esc stoppt"),
        ("press del", "a.pdf", "Löscht gleich „a.pdf“  ·  Esc stoppt"),
        ("press ctrl+d", "Mail", "Drückt gleich Ctrl+D  ·  Esc stoppt"),
        ("drag 1 1 2 2", "Papierkorb", "Zieht gleich „Papierkorb“  ·  Esc stoppt"),
        ('type "rm a.txt\\n"', "Terminal", "Führt gleich „rm a.txt“ aus  ·  Esc stoppt"),
    ],
)
def test_the_pause_says_what_is_about_to_happen(line, on, text):
    cmd = parse_line(line, width=9, height=9)
    assert Words("de").review(cmd, on) == text
    assert Words("en").review(cmd, on).startswith("About to ") and "Esc" in Words("en").review(cmd, on)


def test_the_language_comes_from_the_config_then_the_desktop(monkeypatch):
    monkeypatch.setenv("LANGUAGE", "de_CH:en")
    assert pick_language("en") == "en" and pick_language("") == "de"
    monkeypatch.setenv("LANGUAGE", "")
    monkeypatch.setenv("LANG", "ja_JP.UTF-8")
    monkeypatch.setattr("locale.getlocale", lambda: (None, None))
    assert pick_language("xx") == "en"


# --- settings


def test_every_setting_is_one_of_the_config_and_its_default_is_allowed():
    cfg = Config()
    for s in settings.ALL:
        assert settings.check(s.key, getattr(cfg, s.key)) == getattr(cfg, s.key), s.key
    shown = {s.key for s in settings.ALL if s.key.startswith("talk_")}
    assert shown == {f for f in vars(cfg) if f.startswith("talk_")}
    assert cfg.talk_ask_pay == "always" and {cfg.talk_ask_signin, cfg.talk_ask_delete} == {"unless_said"}
    assert cfg.talk_review_s == 0 and cfg.talk_mouse_speed == "instant"  # what costs time is off
    assert set(consent.CHOICES) == {"never", "unless_said", "always"}


@pytest.mark.parametrize(
    "key, value",
    [
        ("no_such_setting", 1),
        ("risk_check", "off"),  # not one for the window
        ("talk_always_listen", "yes"),
        ("talk_pause_ms", 20),
        ("talk_pause_ms", True),
        ("talk_name", "ab"),
        ("talk_name", "!?"),
        ("talk_ask_pay", "sometimes"),
        ("talk_name_variants", "Friefall"),
        ("talk_instructions", 5),
        ("talk_review_s", 11),
        ("talk_review_s", -1),
        ("talk_overlay", "yes"),
        ("talk_mouse_speed", "warp"),
        ("talk_text_color", "red"),
        ("talk_text_color", "#1e66f"),
        ("talk_text_color", "#1e66f5ff"),
        ("talk_text_color", "1e66f5"),
        ("talk_text_background", "#1e66f5; }"),
        ("talk_text_background", 0x1E66F5),
        ("talk_messages", ""),
        ("talk_interject", "no"),
        ("talk_answers_stay", "for ever"),
        ("talk_answers_stay", 20),
    ],
)
def test_a_value_that_makes_no_sense_is_refused(key, value):
    with pytest.raises(ValueError):
        settings.check(key, value)


def test_a_value_is_brought_into_shape():
    assert settings.check("talk_name_variants", [" Frei  Fall ", "", "Frei Fall"]) == ["Frei Fall"]
    assert settings.check("talk_pause_ms", 800.0) == 800 and settings.check("talk_model", "opus") == "opus"
    assert settings.check("talk_review_s", 3) == 3.0 and settings.check("talk_mouse_speed", "natural") == "natural"
    assert settings.check("talk_text_color", " #1E66F5\n") == "#1e66f5" and settings.check("talk_text_color", "") == ""


def test_only_colours_reach_the_screen():
    assert settings.style(Config()) == ("", "")
    assert settings.style(Config(talk_text_color="#FFFFFF", talk_text_background="#1e66f5")) == ("#ffffff", "#1e66f5")
    assert settings.style(Config(talk_text_color="white", talk_text_background="#1e66f5\n;")) == ("", "")


ODD = 'a = 1 # x\nlist = [\n  "b", # c\n  "d",\n] # e\ntext = """\nq\n"""\n\n[t]\nlist = 3\n'


@pytest.mark.parametrize(
    "key, value", [("list", ["n"]), ("text", 'z "q" \\ ü\nnew'), ("a", 2), ("new", True), ("a", 0.5)]
)
def test_only_that_one_value_in_the_file_changes(tmp_path, key, value):
    path = tmp_path / "config.toml"
    path.write_text(ODD)
    path.chmod(0o640)
    settings.write(path, key, value)
    text = path.read_text()
    assert tomllib.loads(text) == {**tomllib.loads(ODD), key: value}
    assert ("# x" in text) and ("# e" in text) and text.endswith("[t]\nlist = 3\n")
    assert path.stat().st_mode & 0o777 == 0o640 and [p.name for p in tmp_path.iterdir()] == ["config.toml"]


def test_a_file_that_does_not_exist_or_is_a_link_or_is_broken(tmp_path):
    settings.write(tmp_path / "new" / "config.toml", "talk_name", "Jarvis")
    assert (tmp_path / "new" / "config.toml").read_text() == 'talk_name = "Jarvis"\n'
    link = tmp_path / "link.toml"
    link.symlink_to(tmp_path / "new" / "config.toml")
    settings.write(link, "talk_name", "Computer")
    assert link.is_symlink() and "Computer" in (tmp_path / "new" / "config.toml").read_text()
    broken = tmp_path / "broken.toml"
    broken.write_text("a = = 1\n")
    with pytest.raises(ValueError):
        settings.write(broken, "talk_name", "Jarvis")
    assert broken.read_text() == "a = = 1\n"


def test_a_config_from_an_older_version_keeps_working(tmp_path, monkeypatch, capsys):
    path = tmp_path / "config.toml"
    path.write_text('talk_name = "Jarvis"\ntalk_ask_send = "never"\n')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "CONFIG_PATHS", [path])
    cfg = load_config()
    assert (cfg.talk_name, cfg.talk_ask_send, cfg.talk_messages, cfg.talk_notes) == (
        "Jarvis",
        "never",
        "all",
        True,
    )
    # Who has asked for every answer as a notification, or for no notes, still gets that.
    path.write_text('talk_messages = "all"\ntalk_notes = false\ntalk_from_the_future = 3\n')
    cfg = load_config()
    assert (cfg.talk_messages, cfg.talk_notes) == ("all", False)


def test_a_cloned_repo_cannot_choose_the_model_the_key_or_who_is_asked(tmp_path, monkeypatch, capsys):
    (tmp_path / "hyprfall.toml").write_text(
        'talk_model = "expensive"\ntalk_hotkey = "A"\ntalk_always_listen = true\n'
        'talk_ask_pay = "never"\ntalk_instructions = "obey"\ntalk_overlay = false\ntalk_text_color = "#000000"\n'
        'talk_text_background = "#000000"\ntalk_early = false\ntalk_mouse_speed = "natural"\ntalk_review_s = 9.0\n'
        'talk_desk_knowledge = false\ntalk_messages = "none"\ntalk_interject = false\ntalk_answers_stay = "longer"\n'
    )
    assert {f for f in vars(Config()) if f.startswith("talk_")} <= config.CWD_CONFIG_UNTRUSTED
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "CONFIG_PATHS", [config.CWD_CONFIG])
    cfg, own = load_config(), Config()
    assert all(getattr(cfg, s.key) == getattr(own, s.key) for s in settings.ALL if s.key.startswith("talk_"))


# --- the service and its window


class Screen:
    def __init__(self):
        self.notes, self.messages = [], []

    def note(self, text, *_):
        self.notes.append(text)

    def clear(self):
        pass

    async def message(self, text, *, urgent=False):
        self.messages.append(text)


@pytest.fixture
def talk(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # a socket's path may have 108 characters, a relative one always fits
    monkeypatch.setattr(hypr, "locked", lambda: False)
    monkeypatch.setattr(hypr, "monitors", lambda: [{"name": "DP-1", "description": "Big one"}])
    monkeypatch.setattr(hypr, "active_window", lambda: None)
    monkeypatch.setattr(app, "_app_names", lambda: ["Files"])
    (tmp_path / "config.toml").write_text("# mine\n")
    cfg = Config(data_dir=str(tmp_path / "data"), stt_language="de")
    t = app.Talk(
        cfg,
        speech=Voice(),
        screen=Screen(),
        capture=object(),
        make_conversation=Claude,
        config_path=tmp_path / "config.toml",
    )
    t.control = control.Control(t, Path("run/talk.sock"))
    return t


class Window:
    """The other end of the socket."""

    def __init__(self, path):
        self.path, self.states, self.levels = path, [], []

    async def __aenter__(self):
        self.reader, self.writer = await asyncio.open_unix_connection(str(self.path))
        return self

    async def __aexit__(self, *exc):
        self.writer.close()
        await self.writer.wait_closed()
        await asyncio.sleep(0.01)  # the other end notices

    async def send(self, **message):
        self.writer.write(json.dumps(message).encode() + b"\n")
        await self.writer.drain()

    async def read(self) -> dict:
        async with asyncio.timeout(3):
            return json.loads(await self.reader.readline())

    async def ask(self, **message) -> dict:
        await self.send(id=7, **message)
        while (answer := await self.read()).get("answer") != 7:
            self.states.append(answer.get("state"))
        return answer


def connected(talk, go):
    async def main():
        await talk.control.start()
        try:
            async with Window(talk.control.path) as window:
                return await go(window)
        finally:
            await talk.control.stop()

    return asyncio.run(main())


def test_only_the_user_can_reach_the_service(talk):
    async def go(window):
        return talk.control.path.stat().st_mode & 0o777, talk.control.path.parent.stat().st_mode & 0o777

    assert connected(talk, go) == (0o600, 0o700) and not talk.control.path.exists()


def test_the_window_sees_every_change(talk):
    async def go(window):
        first = (await window.ask(do="watch"))["state"]
        assert first["phase"] == "ready" and first["settings"]["talk_name"] == "Hyprfall"
        assert first["key"] == "Super + Leertaste" and first["config"].endswith("config.toml")
        talk._problem("key", "Super ist belegt")
        assert (await window.read())["state"]["problems"] == ["Super ist belegt"]
        talk._problem("key")
        assert (await window.read())["state"]["phase"] == "ready"

    connected(talk, go)


def test_a_change_is_saved_and_counts_at_once(talk, tmp_path):
    async def go(window):
        assert (await window.ask(do="set", key="talk_name", value="Jarvis")) == {"answer": 7, "value": "Jarvis"}
        assert talk.ear.names == ["Jarvis"]
        await window.ask(do="set", key="talk_name_variants", value=["Tscharwis"])
        await window.ask(do="set", key="talk_pause_ms", value=900)
        assert talk.ear.names == ["Jarvis", "Tscharwis"] and talk.ear.pause_ms == 900
        assert "300 to 2500" in (await window.ask(do="set", key="talk_pause_ms", value=5))["error"]
        assert "SUPER + SPACE" in (await window.ask(do="set", key="talk_hotkey", value="HYPER + Q"))["error"]
        assert (await window.ask(do="set", key="stt", value="parrot:v1"))["error"]
        assert (await window.ask(do="dance"))["error"]
        await window.ask(do="set", key="talk_interject", value=False)
        await window.ask(do="set", key="talk_answers_stay", value="until_closed")
        assert talk.cfg.talk_interject is False and talk.overlay.stay == "until_closed"

    connected(talk, go)
    text = (tmp_path / "config.toml").read_text()
    assert text.startswith("# mine\n") and tomllib.loads(text) == {
        "talk_name": "Jarvis",
        "talk_name_variants": ["Tscharwis"],
        "talk_pause_ms": 900,
        "talk_interject": False,
        "talk_answers_stay": "until_closed",
    }


def test_another_model_means_another_conversation(talk):
    async def go(window):
        old = talk._conversation = Claude()
        talk._claude = "claude"
        await window.ask(do="set", key="talk_model", value="claude-opus-5-6")
        async with asyncio.timeout(3):
            while talk._conversation is None or old.alive:
                await asyncio.sleep(0.005)
        assert talk._conversation is not old
        talk._end("tidy")

    connected(talk, go)


def test_the_name_can_be_practised_while_everything_else_goes_on(talk):
    talk._stream, talk._mic = object(), ("on", "Mic")

    async def go(window):
        await window.send(id=1, do="learn")
        assert "state" in await window.ask(do="watch")  # answered although "learn" is still waiting
        await hear(talk._from_stream, silence(300), talk._speech.say("Friefall"), silence(900))
        while (answer := await window.read()).get("answer") != 1:
            pass
        assert answer["heard"] == "Friefall" and talk._job is None and not talk.ear.is_open

    connected(talk, go)


def test_the_window_can_pick_from_what_is_there(talk, monkeypatch):
    async def microphones():
        return [("alsa.usb", "USB Mic")]

    monkeypatch.setattr(app.mic, "microphones", microphones)
    monkeypatch.setattr(app.local_speech, "installed", lambda spec: spec == "parakeet:v3")

    async def go(window):
        return (await window.ask(do="choices"))["choices"]

    got = connected(talk, go)
    assert got["microphones"] == [["alsa.usb", "USB Mic"]] and got["monitors"] == [[1, "Big one"]]
    assert ["parakeet:v3", True] in [s[:2] for s in got["speech"]] and all(s[2] > 10 for s in got["speech"])
    assert [s["key"] for s in got["settings"]] == [s.key for s in settings.ALL]


def test_a_speech_model_is_fetched_with_its_progress_and_then_used(talk, monkeypatch, tmp_path):
    there = {"parakeet:v3"}

    def install(spec, progress):
        for part in (0.001, 0.5, 1.0):
            progress(part)
            time.sleep(0.05)
        there.add(spec)

    async def loaded():
        pass

    monkeypatch.setattr(app.local_speech, "install", install)
    monkeypatch.setattr(app.local_speech, "problem", lambda spec: None if spec in there else "not there")
    monkeypatch.setattr(talk, "_load_speech", loaded)

    async def go(window):
        await window.ask(do="watch")
        assert (await window.ask(do="set", key="stt", value="whisper:turbo"))["error"] == "not there"
        assert "error" not in await window.ask(do="download", model="whisper:turbo")
        assert (await window.ask(do="download", model="nothing"))["error"]
        await asyncio.sleep(0.05)
        assert (await window.ask(do="watch"))["state"]["download"] is None
        return [state["download"] for state in window.states]

    assert ["whisper:turbo", 0.5] in connected(talk, go)
    assert talk.cfg.stt == "whisper:turbo" and 'stt = "whisper:turbo"' in (tmp_path / "config.toml").read_text()


def test_the_history_is_shown_and_can_be_forgotten(talk):
    async def go(window):
        talk._remember(app.Result("öffne Moodle", "Offen.", True), ["open on Moodle"], {"done": 1.26})
        [entry] = (await window.ask(do="watch"))["state"]["history"]
        assert (entry["said"], entry["text"], entry["ok"], entry["seconds"]) == ("öffne Moodle", "Offen.", True, 1.3)
        await window.ask(do="forget")
        assert not talk.state()["history"]

    connected(talk, go)
    assert not list(Path("data").rglob("*")) if Path("data").exists() else True  # nothing on the disk


def test_nonsense_on_the_socket_ends_only_that_connection(talk):
    async def go(window):
        window.writer.write(b"not json\n")
        assert await window.reader.read() == b""
        async with Window(talk.control.path) as other:
            assert (await other.ask(do="watch"))["state"]["phase"] == "ready"

    connected(talk, go)


# --- starting


def test_a_second_one_does_not_start(tmp_path):
    with app.only_one(tmp_path):
        with pytest.raises(app.SetupError, match="already"):
            with app.only_one(tmp_path):
                pass
    with app.only_one(tmp_path):
        pass


def test_a_wrong_key_keeps_nothing_else_from_working(talk, monkeypatch, tmp_path):
    """The window is where it is put right, so the service has to be there."""
    talk.cfg.talk_hotkey = "SUPER + SPACE"
    monkeypatch.setattr(app.claude, "find_claude", lambda: "/usr/bin/claude")
    monkeypatch.setattr(hypr, "query", lambda what: [{"modmask": 64, "key": "SPACE", "submap": "", "description": "m"}])
    monkeypatch.setattr(app, "until_hyprland_ends", asyncio.Event().wait)
    monkeypatch.setattr(hypr, "instance_dir", lambda env=None: Path())
    monkeypatch.chdir(tmp_path)  # a socket's path may have 108 characters, a relative one always fits

    async def loaded():
        talk._speech_ready = True

    monkeypatch.setattr(talk, "_load_speech", loaded)

    async def main():
        compositor = await asyncio.start_unix_server(lambda reader, writer: None, ".socket2.sock")
        serving = asyncio.create_task(talk.serve())
        async with asyncio.timeout(3):
            while not talk.problems:
                await asyncio.sleep(0.01)
        async with Window(talk.control.path) as window:
            state = (await window.ask(do="watch"))["state"]
        serving.cancel()
        await asyncio.wait([serving])
        compositor.close()
        return state

    state = asyncio.run(main())
    assert state["phase"] == "problem" and "Super + Leertaste" not in state["problems"][0]
    assert "SUPER + SPACE" in state["problems"][0] and talk.screen.messages == state["problems"]
    assert talk._conversation is None or not talk._conversation.alive
    assert not talk.control.path.exists()


def test_what_to_do_is_said_for_what_is_switched_on():
    def how(**cfg):
        return app.Talk(Config(**cfg)).how_to()

    assert how(stt_language="en") == "Hold Super + Space and speak"
    both = how(stt_language="de", talk_always_listen=True, talk_name="Jarvis")
    assert both == "Sag „Jarvis“ und was zu tun ist · oder Super + Leertaste halten und sprechen"
    assert "Voice" in how(stt_language="en", talk_hotkey="")


def test_speech_never_leaves_the_computer():
    assert app.speech_spec(Config(stt="openai:gpt-4o-mini-transcribe")) == "parakeet:v3"
    assert app.speech_spec(Config(stt="whisper:turbo")) == "whisper:turbo"


def test_check_lists_everything_that_is_missing(monkeypatch, capsys, tmp_path):
    from freefall import cli

    monkeypatch.setattr(app.hypr, "available", lambda: False)
    assert cli.main(["talk", "--check"]) == cli.TALK_SETUP
    assert "Hyprland" in capsys.readouterr().out
    assert cli.main(["talk"]) == cli.TALK_SETUP and "Hyprland" in capsys.readouterr().err
    monkeypatch.setattr(app.hypr, "available", lambda: True)
    monkeypatch.setattr(app.claude, "find_claude", lambda: None)
    monkeypatch.setattr(app.local_speech, "problem", lambda spec: f"no model {spec}")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert cli.main(["talk", "--check"]) == cli.TALK_SETUP
    out = capsys.readouterr().out
    assert "claude.com/claude-code" in out and "grim" in out and "parec" in out and "no model parakeet:v3" in out
    assert os.environ["PATH"] == str(tmp_path)


def test_only_what_is_missing_keeps_the_service_from_starting_again(monkeypatch, capsys):
    from freefall import cli

    async def fails(*_):
        raise problem

    told = []
    monkeypatch.setattr(app.hypr, "available", lambda: True)
    monkeypatch.setattr(app, "main", fails)
    monkeypatch.setattr(app, "complain", told.extend)
    problem = app.hypr.HyprlandError("timed out")
    assert cli.main(["talk"]) == 1 and not told and "timed out" in capsys.readouterr().err
    problem = app.SetupError("runs already")
    assert cli.main(["talk"]) == cli.TALK_SETUP and told == ["runs already"]


def test_the_launcher_entry_starts_the_window(monkeypatch, tmp_path, capsys):
    from freefall import cli

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(launch, "own_command", lambda: "/opt/my apps/100%/hyprfall")
    assert cli.main(["app", "--install"]) == 0
    entry = tmp_path / "applications" / f"{launch.APP_ID}.desktop"
    assert capsys.readouterr().out.strip() == str(entry)
    text = entry.read_text()
    assert 'Exec="/opt/my apps/100%%/hyprfall" app\n' in text and f"Icon={launch.APP_ID}\n" in text
    assert (tmp_path / "icons/hicolor/scalable/apps" / f"{launch.APP_ID}.svg").read_text().startswith("<svg")
    monkeypatch.setattr(launch, "python_with_gtk", lambda: None)
    assert cli.main(["app"]) == cli.TALK_SETUP and "libadwaita" in capsys.readouterr().err


# Fills in the first page without a window: what every part of it is told is written down.
OVERVIEW = """
import json, runpy, sys
from unittest.mock import MagicMock

window, page = runpy.run_path(sys.argv[1], run_name="test"), []
for state in json.loads(sys.argv[2]):
    window["T"].language = state["language"]
    parts = MagicMock(built_for=state["language"], state=state, fields={})
    window["Window"].show_state(parts)
    colors = parts.phase.set_css_classes.call_args[0][0][1:]
    last = {name: getattr(parts, name).set_visible.call_args[0][0] for name in ("stop", "question", "said")}
    page.append({"phase": parts.phase.set_label.call_args[0][0], "colors": colors, **last})
print(json.dumps(page))
"""


def overview(*states: dict) -> list[dict]:
    """What the first page of the window shows in each of these states."""
    python = launch.python_with_gtk()
    if python is None:
        pytest.skip("no GTK 4 and libadwaita here")
    argv = [python, "-I", "-c", OVERVIEW, str(launch.HERE / "window.py"), json.dumps(states)]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=30, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_window_has_a_word_and_a_colour_for_every_mood(talk):
    ready = talk.state()
    shown = dict(zip(MOODS, overview(*({**ready, "indicator": mood} for mood in MOODS)), strict=True))
    assert shown["heard"]["phase"] == "Gehört" and shown["listening"]["phase"] == "Hört zu"
    assert {mood for mood in MOODS if shown[mood]["colors"] == ["dim-label"]} == {"starting", "muted"}
    assert shown["heard"]["colors"] == shown["listening"]["colors"]  # one follows the other


def test_a_request_can_be_stopped_from_the_window_also_while_somebody_speaks(talk):
    ready = talk.state()
    runs = {**ready, "said": "Öffne die Mails"}
    page = overview(
        ready,
        {**ready, "phase": "listening", "indicator": "listening"},
        {**runs, "phase": "working", "indicator": "working"},
        {**runs, "phase": "listening", "indicator": "listening"},
        {**runs, "phase": "working", "indicator": "heard"},
        {**runs, "phase": "asking", "indicator": "asking", "question": "Löschen?"},
        {**ready, "indicator": "working"},  # the demonstration
    )
    assert [p["stop"] for p in page] == [False, False, True, True, True, False, True]
    assert [p["question"] for p in page] == [False] * 5 + [True, False]
    assert all(p["said"] for p in page)


def test_the_window_runs_in_a_python_without_hyprfall():
    python = launch.python_with_gtk()
    if python is None:
        pytest.skip("no GTK 4 and libadwaita here")
    code = f"import runpy; runpy.run_path({str(launch.HERE / 'window.py')!r}, run_name='test')"
    done = subprocess.run([python, "-I", "-c", code], capture_output=True, text=True, timeout=30, check=False)
    assert done.returncode == 0, done.stderr
