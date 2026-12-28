"""What this version is called, in one place, and the way over from its old name.

Hyprfall grew out of Freefall (github.com/walidboulanouar/freefall). On Linux
its command, folders and service have its own name. The Python package is still
`freefall`, and so is everything on macOS and Windows: that is the original's
code, and it stays easy to compare with and to update from.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

LINUX = sys.platform.startswith("linux")
APP = "Hyprfall" if LINUX else "Freefall"
COMMAND = APP.lower()
OLD = "freefall"

# --- what it listens for
#
# The first one is what the settings show. Speech-to-text knows no "Hyprfall":
# spoken, it is a "Hyperfall". All of them count as long as the name in the
# settings is one of them; a name of the user's own stands alone.
WAKE_WORDS = ("Hyprfall", "Hyperfall", "Freefall")
# The same in a pattern, for text in lower case.
SPOKEN = r"hyper ?fall|hyprfall|free ?fall"


# Ordinary words that sound nearly like one of them. The microphone is always
# on, so a sentence that begins with one of these must not wake it. Found by
# running German, English and French dictionaries through listen.after_name.
_ORDINARY = re.compile(
    r"(?:über|ueber|uber|hinüber)\w*"
    r"|hyper(?!(?:f|v|w|ph)[aeou]l+e?s?$)\w*"
    r"|(?:ab|an|aus|be|durch|ein|fort|her|not|rain|rein|un|ver|vor|wasser|wind|zer|zu)f[aä]ll\w*"
    r"|(?:frivol|friedvoll|wertvoll|weihevoll|wiewohl|liebevoll|reizvoll|heilvoll|trivial|rival|revival|arrival|liberal|libéral)\w*"
    r"|(?:vielf[aä]lt|heerfolge|friedewald|freient|fricktal|friesenwall|finnwal|reisswol|reißwol|werwolf|werwölf|timberwol)\w*"
    r"|(?:firewall|drywall|freewill|freewheel|freehold|freephone|threefold|sheepfold|hairball|airfoil|upheaval)\w*"
    r"|(?:hibernal|hypoderm|hypergol|perfoli|trifoli|vitriol|vivaldi|rivoli|farfalle|variol|varietal|variétal)\w*"
    r"|(?:viper|hipper|frail|frill|vial|viol|rial|riyal|phial|chiral|férial|vivo|fifo|frioul|hiervo[nr])\w*"
)
# Written as two words, both have to be halves of it: "Hyper fall" and "Frei
# Fall", but not "hier soll", "pro Fall" or "very well".
_HALVES = re.compile(r"(?:h[iy]pp?e?r?|three|fr(?:ee|ei|ie|ey|i|y)) (?:f|v|w|b|ph)[aou]l{1,2}s?")


def ordinary(said: str) -> bool:
    """Whether `said`, one or two words, is something else than the name."""
    words = re.findall(r"\w+", said.lower())
    if len(words) > 1 and not _HALVES.fullmatch(" ".join(words)):
        return True
    return bool(_ORDINARY.fullmatch("".join(words)))


def wake_words(name: str) -> list[str]:
    if name.casefold() in (w.casefold() for w in WAKE_WORDS):
        return list(dict.fromkeys([name, *WAKE_WORDS]))
    return [name]


# --- where its files are


def data_dir() -> Path:
    return Path.home() / f".{COMMAND}"


def old_data_dir() -> Path:
    return Path.home() / f".{OLD}"


def config_file(name: str = COMMAND) -> Path:
    return Path.home() / ".config" / name / "config.toml"


# --- from the old name


def _left_behind(folder: str, names: list[str]) -> set[str]:
    """What belongs to a running Freefall and not to its user."""
    return {
        n
        for n in names
        if n in ("lock", "acting.lock", "stop") or n.startswith("control-") or (Path(folder) / n).is_socket()
    }


def _link_or_copy(source: str, target: str) -> None:
    """A speech model has hundreds of megabytes and never changes: the new
    folder gets a second name for the same file. Everything else is copied."""
    if Path(source).suffix == ".onnx":
        try:
            os.link(source, target)
            return
        except OSError:
            pass  # another disk
    shutil.copy2(source, target)


def _bring_data() -> bool:
    old, new = old_data_dir(), data_dir()
    if new.exists() or not old.is_dir():
        return False
    making = Path(tempfile.mkdtemp(dir=new.parent, prefix=f".{COMMAND}-"))  # 0700
    try:
        shutil.copytree(
            old, making, symlinks=True, ignore=_left_behind, copy_function=_link_or_copy, dirs_exist_ok=True
        )
        making.chmod(0o700)
        making.rename(new)  # all of it or nothing
    except BaseException:
        shutil.rmtree(making, ignore_errors=True)
        if new.exists():  # somebody else was quicker
            return False
        raise
    return True


def _bring_config() -> bool:
    from .talk.settings import with_value

    old, new = config_file(OLD), config_file()
    if new.exists() or not old.is_file():
        return False
    text = old.read_text("utf-8-sig")
    try:
        if str(tomllib.loads(text).get("talk_name", "")).casefold() == OLD:
            text = with_value(text, "talk_name", WAKE_WORDS[0])
    except ValueError:
        pass  # it comes over as it is, and loading it says what is wrong with it
    new.parent.mkdir(parents=True, exist_ok=True)
    fd, making = tempfile.mkstemp(dir=new.parent, prefix=f".{COMMAND}-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    shutil.copymode(old, making)
    os.replace(making, new)
    return True


def bring_over() -> list[str]:
    """Copy settings, data and speech models of Freefall, once. The originals
    stay as they are. Returns what there is to say about it."""
    if not LINUX:
        return []
    said = []
    for what, bring, old, new in (
        ("settings", _bring_config, config_file(OLD), config_file()),
        ("data and speech models", _bring_data, old_data_dir(), data_dir()),
    ):
        try:
            if bring():
                said.append(f"{APP}: took over the {what} from {old} to {new}. The old ones are still there.")
        except OSError as exc:
            said.append(f"{APP}: could not take over the {what} from {old}: {exc.strerror or exc}")
    return said


_ENV = re.compile(rf"{COMMAND.upper()}_(\w+)")


def environment() -> None:
    """HYPRFALL_X means what FREEFALL_X does, and counts first."""
    if LINUX:
        for name, value in list(os.environ.items()):
            if m := _ENV.fullmatch(name):
                os.environ[f"FREEFALL_{m[1]}"] = value
