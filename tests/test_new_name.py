"""The way from Freefall to Hyprfall: what comes over, what stays where it is,
and that the two never listen at the same time."""

import os
import socket
import tomllib
from pathlib import Path

import pytest

from freefall import cli, names
from freefall.config import Config, load_config
from freefall.safety.gate import starts_freefall_agent
from freefall.talk import app
from freefall.talk.listen import after_name, has_name

pytestmark = pytest.mark.skipif(not names.LINUX, reason="only the Linux version has the new name")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


@pytest.fixture
def before(home):
    """A Freefall that was in use."""
    config = home / ".config/freefall/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text('# mine\ntalk_name = "Freefall"  # called so\ntalk_name_variants = ["Friefall"]\n')
    config.chmod(0o600)
    model = home / ".freefall/models/parakeet"
    model.mkdir(parents=True)
    (model / "model.onnx").write_bytes(b"weights")
    (model / "vocab.txt").write_text("words")
    (home / ".freefall/app-notes.json").write_text("{}")
    (home / ".freefall/talk").mkdir()
    for name in ("acting.lock", "talk/lock", "control-8765.json"):
        (home / ".freefall" / name).touch()
    return home


def everything(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_settings_data_and_models_come_over_and_the_old_ones_stay(before):
    old = everything(before)

    assert len(names.bring_over()) == 2

    new = tomllib.loads((before / ".config/hyprfall/config.toml").read_text())
    assert new == {"talk_name": "Hyprfall", "talk_name_variants": ["Friefall"]}
    assert "# mine\n" in (before / ".config/hyprfall/config.toml").read_text()
    assert (before / ".config/hyprfall/config.toml").stat().st_mode & 0o777 == 0o600
    data = before / ".hyprfall"
    assert set(everything(data)) == {"models/parakeet/model.onnx", "models/parakeet/vocab.txt", "app-notes.json"}
    assert data.stat().st_mode & 0o777 == 0o700
    assert {k: v for k, v in everything(before).items() if k in old} == old


def test_a_model_takes_no_second_place_on_the_disk_and_outlives_the_old_folder(before):
    names.bring_over()
    old, new = (before / f / "models/parakeet/model.onnx" for f in (".freefall", ".hyprfall"))
    assert os.path.samefile(old, new)
    old.unlink()
    assert new.read_bytes() == b"weights"


def test_it_happens_once_and_never_over_something_new(before):
    names.bring_over()
    (before / ".config/hyprfall/config.toml").write_text("fps = 4\n")
    (before / ".freefall/later.json").touch()
    assert names.bring_over() == []
    assert (before / ".config/hyprfall/config.toml").read_text() == "fps = 4\n"
    assert not (before / ".hyprfall/later.json").exists()


def test_a_socket_is_left_behind(before, monkeypatch):
    monkeypatch.chdir(before / ".freefall")
    with socket.socket(socket.AF_UNIX) as s:
        s.bind("some.sock")
        names.bring_over()
    assert not (before / ".hyprfall/some.sock").exists() and (before / ".hyprfall/models").is_dir()


@pytest.mark.parametrize("asked", ["--help", "--version"])
def test_asking_what_it_is_copies_nothing(before, monkeypatch, asked):
    monkeypatch.setattr("sys.argv", ["hyprfall", asked])
    with pytest.raises(SystemExit):
        cli.entry()
    assert not (before / ".hyprfall").exists() and not (before / ".config/hyprfall").exists()


def test_without_an_old_one_nothing_is_made(home):
    assert names.bring_over() == [] and list(home.iterdir()) == []


def test_a_name_of_their_own_stays(before):
    (before / ".config/freefall/config.toml").write_text('talk_name = "Jarvis"\n')
    names.bring_over()
    assert tomllib.loads((before / ".config/hyprfall/config.toml").read_text()) == {"talk_name": "Jarvis"}


def test_what_cannot_be_copied_is_said_and_stops_nothing(before, monkeypatch):
    def full(*_, **__):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(names.shutil, "copytree", full)
    assert any("No space left" in line for line in names.bring_over())
    assert not (before / ".hyprfall").exists() and not list(before.glob(".hyprfall-*"))


def test_hyprfall_does_not_start_beside_a_freefall_nor_the_other_way_round(before):
    names.bring_over()
    old, new = before / ".freefall/talk", before / ".hyprfall/talk"
    with app._alone(old):
        with pytest.raises(app.SetupError, match="Freefall is still running"), app.only_one(new):
            pass
    with app.only_one(new):
        with pytest.raises(app.SetupError), app._alone(old):
            pass


def test_the_new_variables_count_and_go_first(home, monkeypatch):
    monkeypatch.setenv("FREEFALL_FPS", "1")
    monkeypatch.setenv("HYPRFALL_FPS", "3")
    names.environment()
    assert os.environ["FREEFALL_FPS"] == "3" and load_config().fps == 3


@pytest.mark.parametrize(
    "heard",
    ["Hyprfall", "Hyperfall", "Hyper fall", "Hyper-Fall", "Hyperfal", "Hyperval", "Hyper vol", "Freefall", "Free fall"],
)
def test_every_way_it_may_be_written_down_is_the_name(heard):
    assert after_name(f"{heard}, öffne Firefox", names.wake_words(Config().talk_name)) == "öffne Firefox"


@pytest.mark.parametrize(
    "heard",
    ["Super, danke", "Hyprland ist toll", "Hypertext ist alt", "Ein Unfall war das", "Wasserfall", "Der Zufall"],
)
def test_other_words_are_not(heard):
    assert after_name(heard, names.wake_words("Hyprfall")) is None


@pytest.mark.parametrize(
    "heard",
    ["Überfall", "Überfälle", "Ein Überfall", "Der Überfall", "Hey, Überfall", "Hypervisor", "Hyperfeld", "Hyper"]
    + ["Hyperschall", "Viper fall", "Frivol", "Friedvoll", "Trivial", "Vielfalt", "Verfall", "Reinfall", "Rivale"]
    + ["Liberal", "Firewall", "Rainfall", "Arrival", "Revival", "Hier soll", "Wie wollen", "Pro Fall", "Vier Fälle"]
    + ["Very well", "Free will", "Hi all"],
)
def test_an_ordinary_word_that_sounds_like_it_does_not_wake_it(heard):
    known = names.wake_words("Hyprfall")
    for said in (f"{heard} auf dem Bildschirm", f"{heard}, schliess das Fenster", heard):
        assert after_name(said, known) is None and not has_name(f"das war {said}", known)
    assert after_name("Überfall, öffne Firefox", [*known, "Überfall"]) == "öffne Firefox"  # they practised it so


def test_a_name_of_their_own_stands_alone():
    assert names.wake_words("Jarvis") == ["Jarvis"]


def test_typing_the_new_command_is_judged_like_the_old_one():
    for command in ("freefall", "hyprfall"):
        assert starts_freefall_agent(f"{command} run --live --yes-live") == "deny"
        assert starts_freefall_agent(f"{command} serve") == "confirm"


def test_both_commands_are_the_same():
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    assert project["scripts"]["hyprfall"] == project["scripts"]["freefall"] == "freefall.cli:entry"
