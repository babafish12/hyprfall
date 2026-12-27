"""Starting the settings window (window.py) and putting it into the launcher.

freefall usually lives in a Python of its own, without GTK. The window only
needs the system's Python with PyGObject, GTK 4 and libadwaita.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

APP_ID = "ai.freefall.Talk"
HERE = Path(__file__).parent
NEEDS = "import gi; gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1'); from gi.repository import Adw"
MISSING = (
    "the window needs GTK 4, libadwaita and PyGObject for the system's Python "
    "(Arch: pacman -S gtk4 libadwaita python-gobject)"
)


def python_with_gtk() -> str | None:
    for python in dict.fromkeys(["/usr/bin/python3", shutil.which("python3") or "", sys.executable]):
        if python and subprocess.run([python, "-I", "-c", NEEDS], capture_output=True, check=False).returncode == 0:
            return python
    return None


def own_command() -> str:
    """How this freefall is started, for the launcher entry."""
    found = Path(sys.argv[0])
    return (
        str(found.absolute()) if found.name == "freefall" and found.exists() else shutil.which("freefall") or "freefall"
    )


def install() -> Path:
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    icon = data / "icons/hicolor/scalable/apps" / f"{APP_ID}.svg"
    icon.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / "freefall.svg", icon)
    entry = data / "applications" / f"{APP_ID}.desktop"
    entry.parent.mkdir(parents=True, exist_ok=True)
    command = own_command().replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    entry.write_text(
        "[Desktop Entry]\nType=Application\nName=Freefall\n"
        "Comment=Say what to do: settings and history\nComment[de]=Sagen, was zu tun ist: Einstellungen und Verlauf\n"
        f'Exec="{command}" app\nIcon={APP_ID}\nTerminal=false\nCategories=Utility;\n'
        f"Keywords=voice;speech;Sprache;Claude;\nStartupWMClass={APP_ID}\n"
    )
    return entry


def window(*, install_only: bool = False) -> int:
    if install_only:
        print(install())
        return 0
    python = python_with_gtk()
    if python is None:
        raise RuntimeError(MISSING)
    os.execv(python, [python, "-I", str(HERE / "window.py"), APP_ID])
