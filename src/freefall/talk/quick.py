"""Requests so plain that nobody has to think about them.

"Öffne Firefox", "scroll runter", "schliess das Fenster": when the whole
sentence is one of these, it runs at once and without Claude. Anything more
than that ("öffne Firefox und …") goes to Claude, which knows from the next
message what ran.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass

from .. import _hyprland as hypr
from ..act.open_linux import LINK, find_app, folder_of, installed_apps
from .lines import Step
from .open_windows import KINDS, Desktop
from .desk import kind
from .quick_desk import desk_line

BROWSERS, TERMINALS = KINDS["browser"], KINDS["terminal"]
# Asked for by name, and meant as a page: their own app of that name comes first.
SITES = {
    "youtube": "youtube.com",
    "you tube": "youtube.com",
    "google": "google.com",
    "gmail": "mail.google.com",
    "google maps": "maps.google.com",
    "github": "github.com",
    "wikipedia": "wikipedia.org",
    "chatgpt": "chatgpt.com",
    "netflix": "netflix.com",
    "reddit": "reddit.com",
}
_POLITE = re.compile(
    r"\b(?:bitte|mal|doch|jetzt|gerade|schnell|kurz|für mich|please|now|quickly|just|kannst du|könntest du|"
    r"can you|could you)\b"
)
_AND = re.compile(r"\b(?:und|and|dann|then|danach|sowie|oder|or)\b")
_WEB = re.compile(
    r"(?:www\.)?(?:[a-z0-9äöü-]+\.)+(?:com|org|net|ch|de|at|io|eu|dev|app|edu|gov|info|tv|ai|uk|fr|it)(?:/\S*)?\Z"
)

_OPEN = (
    r"(?:öffne|öffnen|starte|start|open|launch|zeig(?:e)?(?: mir)?|show(?: me)?|geh(?:e)?(?: auf| zu| zur| zum)?|"
    r"go to|wechsle? (?:zu|zur|zum)|switch to) (?:die |den |das |der |dem |the |my |meine? |meinen )?(?P<what>.+?)"
    r"(?: auf| app| öffnen)?",
    r"mach(?:e)? (?:die |den |das )?(?P<what>.+?) auf",
    r"(?P<what>.+?) (?:öffnen|starten)",
)
# "Wechsle zu YouTube" means the tab that is open already: Claude sees it.
_NEW = re.compile(r"\A(?:öffnen?|starte?|open|launch|mache?|gehe? auf)\b|\b(?:öffnen|starten)\Z")
_DOWN, _UP = r"(?:runter|nach unten|herunter|weiter|down)", r"(?:hoch|nach oben|rauf|hinauf|zurück|up)"
_SCROLL = r"(?:scroll(?:e|en|t)?|blätter(?:e|n)?|geh(?:e)?)"
_LITTLE = r"(?: (?:ein|a) (?:bisschen|wenig|stück|bit|little))?"
_SOUND_VERB = r"(?:(?:mach|schalt|stell|dreh)(?:e)? (?:den |das )?)?"
_OF_PC = r"(?: (?:auf|an|von|vom|am) (?:dem |meinem )?(?:computer|pc|laptop))?"
# what they say -> (where it works, what runs)
_SAYINGS = (
    (r"(?:geh(?:e)? |eine seite )?zurück|(?:go )?back", "browser", "press alt+left"),
    (rf"{_SCROLL}{_LITTLE} {_DOWN}{_LITTLE}|{_DOWN} scrollen|weiter (?:runter|nach unten)", "any", "down"),
    (rf"{_SCROLL}{_LITTLE} {_UP}{_LITTLE}|{_UP} scrollen|weiter (?:hoch|nach oben)", "any", "up"),
    (r"(?:scroll(?:e)? |geh(?:e)? )?ganz nach unten|scroll to the (?:bottom|end)|ans ende(?: der seite)?", "any", "press ctrl+end"),
    (r"(?:scroll(?:e)? |geh(?:e)? )?ganz nach oben|scroll to the top|an den anfang(?: der seite)?", "any", "press ctrl+home"),
    (r"(?:öffne |mach(?:e)? )?(?:einen )?neue(?:r|n) tab(?: auf)?|(?:open )?(?:a )?new tab", "browser", "press ctrl+t"),
    (r"(?:schlie(?:ss|ß)(?:e)? (?:den |diesen )?|mach(?:e)? (?:den |diesen ))tab(?: zu)?|tab schlie(?:ss|ß)en|close (?:the |this )?tab",
     "browser", "press ctrl+w"),
    (r"(?:nächster|zum nächsten) tab|next tab", "browser", "press ctrl+tab"),
    (r"(?:vorheriger|voriger|letzter|zum vorherigen) tab|previous tab", "browser", "press ctrl+shift+tab"),
    (r"(?:letzten |geschlossenen )?tab wieder öffnen|reopen (?:the )?(?:last |closed )?tab", "browser", "press ctrl+shift+t"),
    (r"(?:geh(?:e)? )?vorwärts|(?:go )?forward", "browser", "press alt+right"),
    (r"(?:seite )?(?:neu laden|aktualisieren)|(?:lade|aktualisiere) die seite(?: neu)?|(?:reload|refresh)(?: the page)?",
     "browser", "press f5"),
    (r"rückgängig(?: machen)?|mach(?:e)? (?:das |es )?rückgängig|undo(?: that)?", "text", "press ctrl+z"),
    (r"wiederholen|redo", "text", "press ctrl+shift+z"),
    (r"alles (?:markieren|auswählen)|markiere alles|select all", "text", "press ctrl+a"),
    (r"kopieren|kopiere? (?:das|es)|copy(?: that| it)?", "text", "press ctrl+c"),
    (r"einfügen|füge? (?:das |es )?ein|paste(?: that| it)?", "text", "press ctrl+v"),
    (r"(?:mach(?:e)? )?lauter|volume up|louder", "sound", "wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 8%+"),
    (r"(?:mach(?:e)? )?leiser|volume down|quieter", "sound", "wpctl set-volume @DEFAULT_AUDIO_SINK@ 8%-"),
    (rf"{_SOUND_VERB}ton{_OF_PC} (?:an|ein)|unmute(?: the sound)?", "sound", "wpctl set-mute @DEFAULT_AUDIO_SINK@ 0"),
    (rf"{_SOUND_VERB}ton{_OF_PC} (?:aus|ab|stumm)|mute(?: the sound)?", "sound", "wpctl set-mute @DEFAULT_AUDIO_SINK@ 1"),
    (r"(?:musik|video|lied|song|wiedergabe) (?:pausieren|anhalten|stoppen|weiter|fortsetzen)|"
     r"(?:pausiere|stoppe?) (?:die |das |den )?(?:musik|video|lied|song|wiedergabe)|pause (?:the )?(?:music|video|song)|"
     r"spiel(?:e)? (?:die musik )?weiter|resume (?:the )?(?:music|video|song)", "sound", "playerctl play-pause"),
    (r"(?:nächstes|nächster|überspring(?:e)?(?: das| dieses| den)?) (?:lied|song|titel)|next (?:song|track)|skip(?: this)?(?: song| track)",
     "sound", "playerctl next"),
    (r"(?:vorheriges|voriges|letztes|vorheriger) (?:lied|song|titel)|previous (?:song|track)", "sound", "playerctl previous"),
)  # fmt: skip
_SAYINGS = tuple((re.compile(rf"(?:{said})\Z"), where, what) for said, where, what in _SAYINGS)
_OPEN = tuple(re.compile(rf"{p}\Z") for p in _OPEN)


@dataclass(frozen=True)
class Quick:
    """One of the three."""

    step: Step | None = None
    program: tuple[str, ...] = ()
    desk: str = ""  # for desk.run

    @property
    def harmless(self) -> bool:
        """Can be undone, so it need not wait for the rest of a long sentence."""
        return not kind(self.desk) if self.desk else self.step is None or self.step.line != "press ctrl+w"

    @property
    def what(self) -> str:
        if self.desk:
            return f"desk {self.desk}"
        return self.step.line if self.step else " ".join(self.program)


def plain(said: str) -> str:
    text = re.sub(r"[,!?;:]|\.(?=\s|$)", " ", said.lower())
    return " ".join(_POLITE.sub(" ", text).split())


def quick(said: str) -> Quick | None:
    """What `said` stands for if it is one of these and nothing else."""
    text = plain(said)
    if not text or len(text) > 60:
        return None
    for pattern, where, what in _SAYINGS:
        if pattern.match(text):
            return _fits(where, what)
    if _AND.search(text):
        return None
    if line := _desk_line(text):
        return Quick(desk=line)
    for pattern in _OPEN:
        if (match := pattern.match(text)) and (name := _openable(match["what"].strip(), _NEW.search(text) is not None)):
            return Quick(Step(f'open "{name}"', name))
    return None


def _fits(where: str, what: str) -> Quick | None:
    if where == "sound":
        program = tuple(what.split())
        return Quick(program=program) if shutil.which(program[0]) else None
    front = _front_class()
    if where == "browser" and not BROWSERS.search(front) or where == "text" and TERMINALS.search(front):
        return None
    return Quick(Step(what, "page"))


def _desk_line(text: str) -> str:
    try:
        return desk_line(text, lambda: Desktop(installed_apps()))
    except hypr.HyprlandError:
        return ""


def _front_class() -> str:
    try:
        return str((hypr.active_window() or {}).get("class") or "")
    except hypr.HyprlandError:
        return ""


def _openable(name: str, new: bool = True) -> str | None:
    """An app by its own name, one of their folders or an address. "Die
    Rechnung von gestern" is none of these."""
    if _WEB.match(name) or LINK.match(name):
        return name
    if name in ("browser", "internet"):
        return None  # Claude sees which one is there already
    if folder_of(name):
        return name
    if new and name in SITES and not find_app(name, installed_apps()):
        return SITES[name]
    apps = installed_apps()
    app = find_app(name, {k: a for k, a in apps.items() if name in a.names or name == a.name.lower()})
    return app.name if app else None


def run_program(program: tuple[str, ...]) -> str | None:
    """What went wrong, or None."""
    try:
        done = subprocess.run(program, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    return None if done.returncode == 0 else (done.stderr or done.stdout).strip()[:200] or "failed"
