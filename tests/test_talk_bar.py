"""Hyprfall in the bar of DMS: the plugin's files and the one entry in the
shell's settings, against a stand-in for the running shell."""

from __future__ import annotations

import json
import os
import re
import shutil
import string
import sys

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall.talk import bar

RIGHT = ["systemTray", {"id": "battery", "enabled": True, "size": 1.50}, {"id": "clock", "enabled": False}]


def settings(*bars: dict, **more) -> dict:
    return {"fontScale": 1.18, "name": 'Grün „{[,\\"“', **more, "barConfigs": list(bars), "last": [[], {}, None]}


def a_bar(name="default", enabled=True, right=RIGHT, **more) -> dict:
    lists = {"leftWidgets": ["launcherButton"], "centerWidgets": [], "rightWidgets": right}
    return {"id": name, "enabled": enabled, "screenPreferences": ["all"], **lists, **more}


def as_the_shell_writes(data) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


# --- the entry


@pytest.mark.parametrize(
    "write",
    [
        as_the_shell_writes,
        json.dumps,
        lambda data: json.dumps(data, separators=(",", ":")),
        lambda data: json.dumps(data, indent="\t", ensure_ascii=False).replace('": ', '" : ') + "\n\n",
    ],
)
@pytest.mark.parametrize("right", [RIGHT, ["clock"], []])
def test_one_entry_goes_in_and_out_and_every_other_byte_stays(write, right):
    before = settings(
        a_bar(right=right), a_bar("off", enabled=False), a_bar("second", right=right), a_bar("island", island=True)
    )
    text = write(before)

    after = bar._with_entry(text)

    assert bar._without_entry(after) == text
    got = json.loads(after)
    for n, there in enumerate([True, False, True, False]):
        assert (got["barConfigs"][n]["rightWidgets"].pop(0) == bar.ENTRY) if there else True
    assert got == before


def test_it_looks_as_if_the_shell_had_written_it():
    before = settings(a_bar())
    after = settings(a_bar(right=[bar.ENTRY, *RIGHT]))
    assert bar._with_entry(as_the_shell_writes(before)) == as_the_shell_writes(after)


def test_it_is_taken_out_wherever_it_was_put():
    ours = [bar.ID, {"id": bar.ID, "enabled": True, "minimumWidth": True}]
    bars = [a_bar(right=[*RIGHT, ours[0]], leftWidgets=[ours[1]]), a_bar("off", False, [ours[1], "clock", ours[1]])]
    text = bar._without_entry(as_the_shell_writes(settings(*bars)))
    assert text == as_the_shell_writes(settings(a_bar(leftWidgets=[]), a_bar("off", False, ["clock"])))


# --- the shell


class Shell:
    """The running shell as bar.py sees it. It reads its settings again when
    somebody else writes the file, and finds plugins when it looks for them."""

    def __init__(self, folder):
        self.settings, self.plugin = folder / "settings.json", folder / "plugins" / bar.ID
        self.running, self.finds, self.error = True, True, ""
        self.known = self.enabled = False
        self.misses = 0  # changes of the file it does not notice
        self.asked = []
        self.read()

    def on_disk(self):
        there = self.settings.exists()
        return (self.settings.read_text("utf-8"), self.settings.stat().st_mtime_ns) if there else ("{}", 0)

    def read(self):
        self.seen = self.on_disk()
        self.bars, self.unsaved = json.loads(self.seen[0]).get("barConfigs", [a_bar()]), None

    def change(self, data):
        """In its own settings: it shows at once, and is on disk a moment later."""
        self.bars, self.unsaved = data["barConfigs"], data

    def ask(self, *words):
        self.asked.append(" ".join(words))
        if not self.running:
            return None
        match words:
            case ("settings", "get", "barConfigs"):
                if self.on_disk() != self.seen and self.misses:
                    self.misses, self.seen = self.misses - 1, self.on_disk()
                elif self.on_disk() != self.seen:
                    self.read()  # and forgets what it had not saved yet
                elif self.unsaved and self.asked.count(self.asked[-1]) > 2:
                    self.settings.write_text(as_the_shell_writes(self.unsaved), "utf-8")
                    self.read()
                return json.dumps(self.bars)
            case ("plugins", "status", _):
                if not self.known or not (self.plugin / "plugin.json").exists():
                    return f"PLUGIN_NOT_FOUND: {bar.ID}"
                return "loaded" if self.enabled and not self.error else "disabled"
            case ("plugins", "enable" | "disable", name) if name != bar.ID:
                pass
            case ("plugins", "enable" | "disable", _):
                self.enabled = words[1] == "enable"
            case ("plugin-scan", "scan" | "rescan", *_):
                self.known = self.finds and (self.plugin / "plugin.json").exists()
            case ("plugin-scan", "status", _):
                return f"unloaded\tcomposite\t{self.error}"
        return "ok"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """The shell's folder in a home of its own, with one bar."""
    source = tmp_path / "source"
    shutil.copytree(bar.SOURCE, source)
    (source / "HyprfallOverlay.qml").touch()
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/dms").touch(0o755)
    folder = tmp_path / "config/dms"
    folder.mkdir(parents=True)
    (folder / "settings.json").write_text(as_the_shell_writes(settings(a_bar())), "utf-8")
    os.utime(folder / "settings.json", (1, 1))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setattr(bar, "SOURCE", source)
    monkeypatch.setattr(bar, "PATIENCE_S", 0.5)
    return folder


@pytest.fixture
def shell(folder, monkeypatch):
    shell = Shell(folder)
    monkeypatch.setattr(bar, "_ask", shell.ask)
    return shell


def widgets(shell, section="rightWidgets"):
    return json.loads(shell.settings.read_text("utf-8"))["barConfigs"][0][section]


def backups(shell):
    return sorted(shell.settings.parent.glob("settings.json.hyprfall-*"))


def an_old_plugin(shell, **more):
    old = shell.plugin.with_name(bar.OLD_ID)
    old.mkdir(parents=True)
    (old / "plugin.json").write_text(json.dumps({"id": bar.OLD_ID, **more}))
    return old


def test_it_takes_the_place_it_had_under_its_old_name(shell):
    old = an_old_plugin(shell, command="/home/me/.local/bin/freefall")
    was = {"id": bar.OLD_ID, "enabled": True}
    shell.settings.write_text(as_the_shell_writes(settings(a_bar(right=[*RIGHT, was, "clock"]))), "utf-8")
    shell.read()

    bar.install()

    assert widgets(shell) == [*RIGHT, bar.ENTRY, "clock"]
    assert not old.exists() and f"plugins disable {bar.OLD_ID}" in shell.asked


def test_a_plugin_of_that_name_from_somebody_else_stays(shell):
    old = an_old_plugin(shell)
    bar.install()
    assert old.exists() and widgets(shell) == [bar.ENTRY, *RIGHT]


def test_install_and_remove_leave_the_settings_as_they_were(shell):
    before = shell.settings.read_bytes()
    assert bar.available() and not bar.installed()

    bar.install()

    assert bar.installed() and shell.enabled
    assert widgets(shell) == shell.bars[0]["rightWidgets"] == [bar.ENTRY, *RIGHT]
    manifest = json.loads((shell.plugin / "plugin.json").read_text())
    assert all((shell.plugin / path).is_file() for path in manifest["components"].values())
    assert [b.read_bytes() for b in backups(shell)] == [before]

    bar.remove()

    assert not bar.installed() and not shell.enabled
    assert shell.settings.read_bytes() == before and shell.bars == json.loads(before)["barConfigs"]
    assert not list(shell.plugin.parent.iterdir())


def test_a_second_install_changes_nothing(shell):
    bar.install()
    files = {p: p.stat().st_mtime_ns for p in shell.settings.parent.rglob("*")}
    bar.install()
    assert {p: p.stat().st_mtime_ns for p in shell.settings.parent.rglob("*")} == files


def test_an_update_gets_a_folder_of_its_own_because_the_shell_keeps_what_it_read(shell):
    bar.install()
    text, old = shell.settings.read_bytes(), {p.name for p in shell.plugin.iterdir() if p.is_dir()}
    (bar.SOURCE / "WidgetNew.qml").write_text("import QtQuick\nItem {}\n")
    shell.asked.clear()

    bar.install()

    (new,) = [p for p in shell.plugin.iterdir() if p.is_dir()]
    assert new.name not in old and (new / "WidgetNew.qml").is_file()
    assert f"./{new.name}/HyprfallWidget.qml" in (shell.plugin / "plugin.json").read_text()
    assert f"plugin-scan rescan {bar.ID}" in shell.asked and shell.settings.read_bytes() == text


def test_it_stays_where_they_moved_it(shell):
    bar.install()
    bars = [a_bar(leftWidgets=["launcherButton", bar.ENTRY])]
    shell.settings.write_text(as_the_shell_writes(settings(*bars)), "utf-8")
    bar.install()
    assert widgets(shell) == RIGHT and bar.installed()
    bar.remove()
    assert widgets(shell, "leftWidgets") == ["launcherButton"]


def test_turned_off_in_the_shell_it_is_not_in_the_bar(shell):
    bar.install()
    hidden = settings(a_bar(right=["clock", {"id": bar.ID, "enabled": False}]))
    shell.settings.write_text(as_the_shell_writes(hidden), "utf-8")
    assert not bar.installed()
    bar.install()
    assert bar.installed() and widgets(shell) == [bar.ENTRY, "clock"]


def test_a_dotfiles_repo_keeps_its_link(shell, tmp_path):
    real = tmp_path / "dotfiles.json"
    shell.settings.rename(real)
    real.chmod(0o640)
    shell.settings.symlink_to(real)
    bar.install()
    assert shell.settings.is_symlink() and bar.ID in real.read_text() and real.stat().st_mode & 0o777 == 0o640
    assert not [p for p in tmp_path.iterdir() if "hyprfall-" in p.name]


def test_a_change_made_in_the_shell_just_now_is_kept(shell):
    shell.change(settings(a_bar(right=["clock"], position=2), fontScale=1.3))
    bar.install()
    assert json.loads(shell.settings.read_text()) == settings(
        a_bar(right=[bar.ENTRY, "clock"], position=2), fontScale=1.3
    )


def test_a_change_the_shell_missed_is_written_once_more(shell):
    shell.misses = 1
    bar.install()
    assert shell.bars[0]["rightWidgets"][0] == bar.ENTRY and widgets(shell) == [bar.ENTRY, *RIGHT]


def test_the_bars_can_be_in_a_file_that_goes_over_the_settings(shell):
    before = shell.settings.read_bytes()
    over = shell.settings.parent / "config.d/20-bars.json"
    over.parent.mkdir()
    over.write_text(json.dumps({"barConfigs": [a_bar(right=["clock"])]}))
    (over.parent / "30-more.json").write_text('{"fontScale": 1}')
    shell.settings = over
    bar.install()
    assert widgets(shell) == [bar.ENTRY, "clock"] and bar.installed()
    assert (over.parent.parent / "settings.json").read_bytes() == before


@pytest.mark.parametrize("before", [None, {"fontScale": 1.18}])
def test_a_shell_whose_bar_was_never_changed_has_none_on_disk(shell, before):
    shell.settings.unlink() if before is None else shell.settings.write_text(as_the_shell_writes(before), "utf-8")
    shell.read()
    bar.install()
    wanted = {**(before or {}), "barConfigs": [a_bar(right=[bar.ENTRY, *RIGHT])]}
    assert shell.settings.read_text() == as_the_shell_writes(wanted)
    assert len(backups(shell)) == (before is not None)


def test_without_a_running_shell_it_can_still_be_removed(shell):
    before = shell.settings.read_bytes()
    bar.install()
    shell.running = False
    bar.remove()
    assert shell.settings.read_bytes() == before and not shell.plugin.exists()


# --- what they are told


def no_shell(shell):
    shutil.rmtree(shell.settings.parent)


def not_running(shell):
    shell.running = False


def not_seen(shell):
    shell.finds = False


def not_loaded(shell):
    shell.error = "Type Pill unavailable"


def no_bar(shell):
    shell.settings.write_text(as_the_shell_writes(settings(a_bar(enabled=False))), "utf-8")


def not_taken(shell):
    shell.misses = 99


def failed(shell):
    shell.settings.write_text("{ broken", "utf-8")


@pytest.mark.parametrize("wrong", [no_shell, not_running, not_seen, not_loaded, no_bar, not_taken, failed])
def test_what_went_wrong_is_said_in_their_language(shell, wrong, monkeypatch):
    monkeypatch.setattr(bar, "PATIENCE_S", 0.1)
    wrong(shell)
    for language in ("de", "en"):
        said = bar.TEXTS[language][wrong.__name__].split("{")[0]
        with pytest.raises(RuntimeError, match=re.escape(said)) as raised:
            bar.install(language)
        assert shell.error in str(raised.value)
    if wrong in (not_seen, not_loaded):  # a plugin that does not work is not left behind
        assert not list(shell.plugin.parent.iterdir())
    if wrong is not not_taken:
        assert not bar.installed() and not backups(shell)


def test_it_asks_the_shell_with_its_own_command(folder):
    dms = folder.parent.parent / "bin/dms"
    dms.write_text('#!/bin/sh\necho "INFO of no use" >&2\necho "$@"\n[ "$4" != nobody ]\n')
    assert bar._ask("plugins", "status", bar.ID) == f"ipc call plugins status {bar.ID}"
    assert bar._ask("plugins", "nobody") is None
    dms.unlink()
    assert bar._ask("plugins", "list") is None and not bar.available()


def test_every_text_exists_in_both_languages_with_the_same_gaps():
    def gaps(text):
        return {name for _, name, _, _ in string.Formatter().parse(text) if name}

    assert {k: gaps(t) for k, t in bar.TEXTS["de"].items()} == {k: gaps(t) for k, t in bar.TEXTS["en"].items()}

    # The same for the words of the plugin: without its strings one language reads like the other.
    words = (bar.SOURCE / "WidgetWords.js").read_text("utf-8")
    de, en = re.findall(r"^var \w+ = (\{.*?^\});", words, re.M | re.S)
    keys = [re.sub(r'"[^"]*"|\s*//.*', "", language) for language in (de, en)]
    assert keys[0] == keys[1]
    assert [sorted(re.findall(r"\{\w+\}", text)) for text in re.findall(r'"[^"]*"', de)] == [
        sorted(re.findall(r"\{\w+\}", text)) for text in re.findall(r'"[^"]*"', en)
    ]


def test_the_bar_has_a_word_for_every_mood():
    moods = {
        "off",
        "starting",
        "ready",
        "open",
        "listening",
        "thinking",
        "working",
        "heard",
        "asking",
        "problem",
        "muted",
    }
    words = (bar.SOURCE / "WidgetWords.js").read_text("utf-8")
    said = [set(re.findall(r"(\w+):", block)) for block in re.findall(r"^    word: \{(.*?)\}", words, re.M | re.S)]
    assert said == [moods, moods]  # why it is "deaf" is said by the microphone


def test_that_they_were_heard_looks_like_part_of_the_work():
    """A pill of another width would jump, and a popout that closes takes "stop" away from under the mouse."""
    source = {name: (bar.SOURCE / name).read_text("utf-8") for name in ("HyprfallWidget.qml", "WidgetPill.qml")}
    lists = [found for text in source.values() for found in re.findall(r'\["\w+"(?:, "\w+")*\]', text)]
    assert [('"heard"' in moods) for moods in lists if '"working"' in moods] == [True] * 3
    assert "opens: busy ||" in source["HyprfallWidget.qml"]
    assert 'case "heard":' in (bar.SOURCE / "WidgetSign.qml").read_text("utf-8")
