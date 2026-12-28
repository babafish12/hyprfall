"""Hyprfall in the bar of DMS (Dux Modular Shell, before that DankMaterialShell):
puts the plugin (shell/hyprfall) into the shell's folder, turns it on and gives
it a place, or takes all of that away again.

The shell has commands for plugins, but none for what is in a bar. That is in
its settings.json, which it reads again when the file changes. So one entry is
written into the file, and every other byte of it stays.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from .. import __version__
from .launch import own_command
from .words import pick_language

ID = "hyprfall"
OLD_ID = "freefall"  # its name until 0.7
SOURCE = Path(__file__).parent / "shell" / ID
ENTRY = {"id": ID, "enabled": True}  # as the shell writes one itself
SECTIONS = ("leftWidgets", "centerWidgets", "rightWidgets")
PATIENCE_S = 3.0  # for the shell to do what it was told; it takes a tenth of that

TEXTS = {
    "en": {
        "no_shell": "DMS (Dux Modular Shell, before that DankMaterialShell) is not installed here.",
        "not_running": "DMS is not running. Start it and try again.",
        "not_seen": "DMS does not see the plugin. Are your own plugins turned off there?",
        "not_loaded": "DMS could not load the plugin. {why}",
        "no_bar": "No bar is turned on in DMS.",
        "not_taken": "DMS did not take the change to its bar. "
        "Add “Hyprfall” to the bar's widgets in the settings of DMS.",
        "failed": "That did not work: {why}",
    },
    "de": {
        "no_shell": "DMS (Dux Modular Shell, früher DankMaterialShell) ist hier nicht installiert.",
        "not_running": "DMS läuft nicht. Starte es und versuche es noch einmal.",
        "not_seen": "DMS sieht das Plugin nicht. Sind eigene Plugins dort ausgeschaltet?",
        "not_loaded": "DMS konnte das Plugin nicht laden. {why}",
        "no_bar": "In DMS ist keine Leiste eingeschaltet.",
        "not_taken": "DMS hat die Änderung an der Leiste nicht übernommen. "
        "Füge „Hyprfall“ in den Einstellungen von DMS zu den Widgets der Leiste hinzu.",
        "failed": "Das hat nicht geklappt: {why}",
    },
}


class _Problem(Exception):
    def __init__(self, name: str, why: str = ""):
        super().__init__(name)
        self.name, self.why = name, why


def available() -> bool:
    """Whether the shell is on this computer. Only looks at files."""
    return shutil.which("dms") is not None and _folder() is not None


def installed() -> bool:
    """Whether a bar shows Hyprfall. Only looks at files."""
    folder = _folder()
    try:
        return folder is not None and (_plugin(folder) / "plugin.json").is_file() and _shown(_bars(_settings(folder)))
    except (OSError, ValueError):
        return False


def install(language: str = "") -> None:
    """Hyprfall first on the right of every bar that is on. If it is in one of
    them already it keeps its place there, and only the plugin is brought up to
    date. Takes a second, or RuntimeError with what to tell the user."""
    with _told(language):
        if not available():
            raise _Problem("no_shell")
        if _ask("plugins", "list") is None:
            raise _Problem("not_running")
        folder = _folder()
        new = not _plugin(folder).exists()
        changed = _put_files(_plugin(folder))
        try:
            _turn_on(changed and not new)
        except _Problem:
            if new:  # else the shell would complain at every start
                _drop(_plugin(folder))
            raise
        _tidy(_plugin(folder))
        if not _shown(_bars_now()):
            _change(folder, _with_entry)
        if _is_old(_plugin(folder, OLD_ID)):  # the bar would show both
            _drop(_plugin(folder, OLD_ID), OLD_ID)


def remove(language: str = "") -> None:
    """Take the entry, and only that, out of the bars, and the plugin away."""
    with _told(language):
        if (folder := _folder()) is None:
            return
        if _places(_bars(_settings(folder))) or _places(_bars_now()):
            _change(folder, _without_entry)
        if os.path.lexists(_plugin(folder)):
            _drop(_plugin(folder))


@contextlib.contextmanager
def _told(language: str) -> Iterator[None]:
    """What went wrong, in the user's language."""
    texts = TEXTS[pick_language(language)]
    try:
        yield
    except _Problem as exc:
        raise RuntimeError(texts[exc.name].format(why=exc.why).strip()) from exc
    except Exception as exc:  # a file that may not be written, or that nobody could have made sense of
        raise RuntimeError(texts["failed"].format(why=exc)) from exc


# --- the shell


def _folder() -> Path | None:
    """The shell's folder for settings, by its new name or the old one."""
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return next((p for p in (config / "dms", config / "DankMaterialShell") if p.is_dir()), None)


def _ask(*words: str) -> str | None:
    """What the running shell answers. None if none is running."""
    try:
        done = subprocess.run(["dms", "ipc", "call", *words], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _until(true: Callable[[], bool]) -> bool:
    end = time.monotonic() + PATIENCE_S
    while not (done := true()) and time.monotonic() < end:
        time.sleep(0.1)
    return done


# --- the plugin


def _plugin(folder: Path, name: str = ID) -> Path:
    return folder / "plugins" / name


def _is_old(plugin: Path) -> bool:
    """Whether `freefall bar install` put it there, and not somebody else."""
    try:
        manifest = json.loads((plugin / "plugin.json").read_text("utf-8"))
        return not plugin.is_symlink() and manifest["id"] == OLD_ID and "command" in manifest
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _put_files(plugin: Path) -> bool:
    """Copy the plugin to `plugin`. False if it is there already.

    The shell keeps every QML file it has once read until it is started again.
    So the files of each version go into a folder of their own, named after
    what is in them, and plugin.json says which one it is.
    """
    files = {p.relative_to(SOURCE).as_posix(): p.read_bytes() for p in sorted(SOURCE.rglob("*")) if p.is_file()}
    manifest = json.loads(files.pop("plugin.json"))
    version = hashlib.sha256(repr(files).encode()).hexdigest()[:12]
    components = {part: f"./{version}/{path.removeprefix('./')}" for part, path in manifest["components"].items()}
    manifest |= {"version": __version__, "components": components, "command": own_command()}
    files = {f"{version}/{name}": data for name, data in files.items()}
    files["plugin.json"] = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()
    if not plugin.is_symlink() and all((plugin / f).is_file() and (plugin / f).read_bytes() == files[f] for f in files):
        return False

    if plugin.is_symlink():
        plugin.unlink()  # to somebody's own copy, which stays as it is
    plugin.parent.mkdir(parents=True, exist_ok=True)
    # Made next to it and moved, because the shell reads a folder the moment it is there.
    making = Path(tempfile.mkdtemp(dir=plugin.parent, prefix=f".{ID}-"))
    try:
        for name, data in files.items():
            (making / name).parent.mkdir(parents=True, exist_ok=True)
            (making / name).write_bytes(data)
        making.chmod(0o755)
        if plugin.exists():
            shutil.rmtree(plugin / version, ignore_errors=True)
            os.replace(making / version, plugin / version)
            os.replace(making / "plugin.json", plugin / "plugin.json")
        else:
            os.replace(making, plugin)
    finally:
        shutil.rmtree(making, ignore_errors=True)
    return True


def _tidy(plugin: Path) -> None:
    """Older versions, once the shell has the new one."""
    used = json.loads((plugin / "plugin.json").read_text("utf-8"))["components"].values()
    for path in plugin.iterdir():
        if path.is_dir() and not any(Path(u).parts[0] == path.name for u in used):
            shutil.rmtree(path, ignore_errors=True)


def _drop(plugin: Path, name: str = ID) -> None:
    _ask("plugins", "disable", name)
    if plugin.is_symlink():
        plugin.unlink()
    else:
        shutil.rmtree(plugin)


def _turn_on(again: bool) -> None:
    """Have the shell load the plugin. `again`: it knows an older one."""

    def known() -> bool:
        return _ask("plugins", "status", ID) in ("loaded", "disabled")

    def loaded() -> bool:
        return _ask("plugins", "status", ID) == "loaded"

    if not known():
        _ask("plugin-scan", "scan")
        if not _until(known):
            raise _Problem("not_seen")
    if again:
        _ask("plugin-scan", "rescan", ID)
        _until(known)
    if not loaded():
        _ask("plugins", "enable", ID)
        if not _until(loaded):
            raise _Problem("not_loaded", (_ask("plugin-scan", "status", ID) or "").rpartition("\t")[2])


# --- its place in the bar


def _settings(folder: Path) -> Path:
    """The file the bars are in. What is in config.d goes over settings.json,
    and the last one counts."""
    files = [folder / "settings.json", *sorted((folder / "config.d").glob("*.json"))]
    return next((f for f in reversed(files) if f.exists() and _bars(f) is not None), files[0])


def _bars(settings: Path) -> list | None:
    return json.loads(settings.read_text("utf-8") or "{}").get("barConfigs") if settings.exists() else None


def _is_on(bar: dict) -> bool:
    """The shell keeps its island and its dot in the list of the bars too."""
    return bool(bar.get("enabled")) and not bar.get("island") and not bar.get("dot")


def _places(bars: list | None, name: str = ID) -> list[tuple]:
    """Where Hyprfall is, and whether it is on there."""
    return [
        (n, section, m, _is_on(bar) and (isinstance(widget, str) or widget.get("enabled") is not False))
        for n, bar in enumerate(bars or [])
        for section in SECTIONS
        for m, widget in enumerate(bar.get(section) or [])
        if (widget if isinstance(widget, str) else widget.get("id")) == name
    ]


def _shown(bars: list | None) -> bool:
    return any(on for *_, on in _places(bars))


def _change(folder: Path, change: Callable[[str], str]) -> None:
    """Change the file with the bars, and see that the shell takes it over.

    A change made in the shell itself is on disk a moment later. Writing in
    that moment would lose it, so the file has to be quiet first. The shell
    can also take our change for one of its own and miss it; then it is
    written once more.
    """
    path = _settings(folder)
    running = _bars_now() is not None
    backup = path.with_name(f"{path.name}.{ID}-{time.strftime('%Y%m%d-%H%M%S')}")
    for _ in range(3):
        there = path.exists()  # not before something was changed in the shell for the first time
        if there and running:
            _until(lambda: time.time() - path.stat().st_mtime > 0.3 and _bars(path) in (None, _bars_now()))
        text = change(path.read_bytes().decode() if there else "{}")
        places = _places(json.loads(text)["barConfigs"])
        if there and not backup.exists():
            shutil.copy2(path, backup)
        _write(path, text)
        if not running or _until(lambda places=places: _places(_bars_now()) == places):
            return
    raise _Problem("not_taken")


def _bars_now() -> list | None:
    """The bars as the running shell has them."""
    said = _ask("settings", "get", "barConfigs")
    try:
        return json.loads(said) if said else None
    except ValueError:
        return None


def _write(path: Path, text: str) -> None:
    target = path.resolve()  # a dotfiles repo keeps its link
    fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{ID}-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if target.exists():
            shutil.copymode(target, temporary)
        os.replace(temporary, target)
    except BaseException:
        os.unlink(temporary)
        raise


def _with_entry(text: str) -> str:
    """`text` with Hyprfall first on the right of every bar that is on, or
    where it was under its old name."""
    data = json.loads(text)
    if "barConfigs" not in data:  # nobody has changed a bar yet, so the shell has not written any down
        data["barConfigs"] = _bars_now() or []
        text = json.dumps(data, indent=2, ensure_ascii=False)
    if not any(map(_is_on, data["barConfigs"])):
        raise _Problem("no_bar")
    text = _without_entry(text)  # it can be there and turned off
    for n, section, m, _ in reversed(_places(data["barConfigs"], OLD_ID)):
        _, start, end = _parse(text)[0]["barConfigs"][0][n][0][section][0][m]
        text = text[:start] + text[start:end].replace(json.dumps(OLD_ID), json.dumps(ID)) + text[end:]
    data = json.loads(text)
    if _shown(data["barConfigs"]):
        return text
    text = _without_entry(text)
    bars = _parse(text)[0]["barConfigs"][0]
    for n, bar in reversed(list(enumerate(data["barConfigs"]))):  # from the end, so the others stay where they are
        if not _is_on(bar):
            continue
        widgets, start, _ = bars[n][0]["rightWidgets"]
        at = widgets[0][1] if widgets else start + 1
        gap = text[start + 1 : at]
        entry = json.dumps(ENTRY, indent=2).replace("\n", gap) if "\n" in gap else json.dumps(ENTRY)
        text = text[:at] + entry + ("," + gap if widgets else "") + text[at:]
    return text


def _without_entry(text: str) -> str:
    for n, section, m, _ in _places(json.loads(text)["barConfigs"]):
        widgets, start, end = _parse(text)[0]["barConfigs"][0][n][0][section]
        if m + 1 < len(widgets):
            cut = widgets[m][1], widgets[m + 1][1]
        elif m:
            cut = widgets[m - 1][2], widgets[m][2]
        else:
            cut = start + 1, end - 1
        return _without_entry(text[: cut[0]] + text[cut[1] :])
    return text


_SPACE = re.compile(r"[ \t\r\n]*")


def _parse(text: str, at: int = 0) -> tuple:
    """The (valid) JSON at `at`, where it starts and where it ends. What is in
    a list or an object comes the same way, so that one thing can be put in or
    taken out and the rest stays byte for byte."""
    start = _SPACE.match(text, at).end()
    if text[start] not in "[{":
        value, end = json.JSONDecoder().raw_decode(text, start)
        return value, start, end
    keys, items = [], []
    at = _SPACE.match(text, start + 1).end()
    while text[at] not in "]}":
        if text[start] == "{":
            key, at = json.JSONDecoder().raw_decode(text, at)
            keys.append(key)
            at = text.index(":", at) + 1
        items.append(_parse(text, at))
        at = _SPACE.match(text, items[-1][2]).end()
        if text[at] == ",":
            at = _SPACE.match(text, at + 1).end()
    return (dict(zip(keys, items)) if text[start] == "{" else items), start, at + 1
