"""When freefall asks before a step, and when their own words were the yes.

The safety gate says which steps are worth a question. Whoever says "log in
there" has answered it already, so such a step just runs. A step nobody asked
for (a "Delete" on the way to something else) still comes up as a question.
Each kind has its own setting: never | unless_said | always.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable

from .session import only_no

KINDS = ("signin", "send", "delete", "pay", "close", "terminal", "system", "other")
CHOICES = ("never", "unless_said", "always")

# How a request says so: whole words or their beginnings, German and English.
_SAID = {
    "signin": r"log\w*|einlog\w*|angemeldet|anmeld\w*|melde?|sign|einwähl\w*|passw\w*|kennwort\w*|account|konto|login\w*",
    "send": r"send\w*|sende\w*|schick\w*|abschick\w*|absend\w*|verschick\w*|gesendet|geschickt|antwort\w*|reply|answer|"
    r"post\w*|veröffentlich\w*|publish\w*|teil\w*|share\w*|submit\w*|einreich\w*|abgeb\w*|gib|bestätig\w*|confirm\w*|"
    r"schreib\w*|write|tell|mail\w*|weiterleit\w*|forward\w*|kommentier\w*|comment\w*|lad\w*|invite\w*",
    "delete": r"lösch\w*|gelöscht|entfern\w*|weg|raus|papierkorb|delete\w*|remove\w*|trash\w*|leer\w*|empty|clear\w*|"
    r"deinstallier\w*|uninstall\w*|kündig\w*|cancel\w*|formatier\w*|zurücksetz\w*|reset\w*|ersetz\w*|überschreib\w*|"
    r"replace\w*|overwrite\w*",
    "pay": r"kauf\w*|bestell\w*|bezahl\w*|zahl\w*|überweis\w*|buch\w*|pay\w*|buy\w*|order\w*|purchas\w*|book\w*|"
    r"checkout|abonnier\w*|subscrib\w*|spend\w*|donat\w*",
    "close": r"schlie(?:ss|ß)\w*|geschlossen|(?:mach|klapp)\w*(?: \w+){1,5} zu|zumach\w*|beend\w*|close\w*|quit\w*|exit\w*|weg",
    "discard": r"verw[ei]rf\w*|verworfen|discard\w*|ohne|nicht|without|not|dont",
    "terminal": r"terminal\w*|konsole\w*|shell|befehl\w*|kommando\w*|command\w*|führ\w*|run|execut\w*|install\w*|"
    r"updat\w*|upgrad\w*|aktualisier\w*|start\w*|script\w*|skript\w*|tipp\w*|type|commit\w*|push\w*",
    "system": r"sperr\w*|lock\w*|herunterfahr\w*|fahr\w*|shut\w*|neustart\w*|start\w*|restart\w*|reboot\w*|"
    r"abmeld\w*|melde?|ausschalt\w*|schalt\w*|schlaf\w*|standby|sleep\w*|suspend\w*|log\w*|ruhezustand|beend\w*|kill\w*",
}
# "schreib einen Entwurf, aber schick ihn nicht ab": then sending is a question again.
_HOLDS_BACK = re.compile(r"\b(?:entwurf|entwürfe|drafts?|vorerst|nur vorbereiten|don ?t send|not send)\b")
_NOT = r"nichts?|kein\w*|nie|niemals|ohne|not|dont|never|without|no"
_NOTHING = r"nichts?|kein\w*|nie|niemals|not|nothing|never|no"  # "schick es ohne Anhang ab" is a yes
# "Schreib Anna, dass ich nicht komme": after this it is what the message says.
_THAT = r"dass|daß|weil|because|whether|ob|that (?:im|ive|ill|i|you|he|she|its?|we|they|there|theres|my|the|this)"
# Short words that say "go on" and leave open with what.
_GO_ON = re.compile(
    r"^(?:(?:ja+|jo|jap|ok(?:ay)?|gerne?|bitte|genau|klar|mach|tu|das|es|weiter|sicher|einfach|yes|yeah|yep|sure|please|"
    r"do|it|go|on|ahead|continue|super|gut|passt)\s*)+$"
)

_TARGETS = (
    ("terminal", r"terminal|konsole|shell|\bbash\b|\bzsh\b|\bfish\b|kitty|alacritty|ghostty|foot\b|command line|befehlszeile"),
    ("pay", r"zahl|\bpay|kauf|\bbuy|bestell|\border\b|place order|purchas|checkout|überweis|\bbuch(?:en|ung)|\bbook\b|"
     r"abonnier|subscrib|kreditkart|credit card|card number|\bcvv\b|\bcvc\b|\biban\b|kontonummer"),
    ("delete", r"lösch|delet|remov|entfern|trash|papierkorb|kündig|deinstall|uninstall|zurücksetz|\breset|leeren|\bempty|"
     r"\berase|formatier|\bwipe|überschreib|overwrite|ersetz|\breplace"),
    ("signin", r"log ?in|anmeld|sign ?in|sign ?on|einlog|passw|kennwort|passcode|\bpin\b|\bsso\b|edu-?id|account|konto|"
     r"benutzername|username|authenti"),
    ("discard", r"verw[ei]rf|discard|(?:don.?t|without|not) sav|(?:nicht|ohne)\b.{0,12}speicher"),
    ("send", r"send|sende|schick|\bpost|veröffentlich|publish|teilen|\bshare|submit|einreich|abgeben|antwort|reply|"
     r"nachricht|message|\bmail|kommentar|comment|\bchat|weiterleit|forward|bestätig|confirm"),
    ("close", r"schlie(?:ss|ß)|\bclose|beenden|\bquit|\bexit"),
)  # fmt: skip
_TARGETS = tuple((kind, re.compile(rf"(?i){pattern}")) for kind, pattern in _TARGETS)
_REASONS = (
    ("terminal", re.compile(r"(?i)shell text|escape codes|multiline text presses return|another freefall agent")),
    ("system", re.compile(r"(?i)locks|sleeps|logs out|restarts|shuts down|force quits")),
    ("delete", re.compile(r"(?i)^deletes")),
    ("close", re.compile(r"(?i)^quits or closes")),
    ("send", re.compile(r"(?i)^sends")),
    ("pay", re.compile(r"(?i)payment|signature")),
    ("signin", re.compile(r"(?i)credentials")),
)


_SHELL_DELETES = re.compile(
    r"\b(?:rm|rmdir|unlink|shred|truncate|gio\s+trash|git\s+(?:clean|push))\s|\bfind\b[^;|]*\s-delete\b"
)


def is_final(kind: str, typed: str | None = None) -> bool:
    """Whether a step of this kind is the one that sends, posts or deletes.
    `typed`: what a `type` writes, or the line in a terminal that Return runs.
    Writing sends nothing, the Return after it is a step of its own; a command
    in a terminal is judged by what it says."""
    if typed is not None:
        return kind == "terminal" and bool(_SHELL_DELETES.search(typed))
    return kind in ("send", "delete")


def _plain(text: str) -> str:
    """Lower case, one space between words, no punctuation."""
    text = unicodedata.normalize("NFC", text.lower()).replace("'", "").replace("’", "")
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def kind_of(on: str, reason: str, words: Iterable[str] = ()) -> str:
    """What sort of step the gate wants to ask about. "discard" (throwing
    away unsaved work) has the setting of "close" but needs its own words.

    "risk 0.9 >= 0.6" says nothing about the step: the gate has read the
    request, which speaks of sending or paying, and cannot tell from the
    target whether this is the step that does it. "as_said" is such a step
    whose target has a name of its own; without one the request decides."""
    system = _REASONS[1]
    if system[1].search(reason):
        return system[0]
    for kind, pattern in _TARGETS:
        if pattern.search(on):
            return kind
    if reason.startswith("risk ") and words:
        if on:
            return "as_said"
        words = list(words)
        return next((kind for kind in ("pay", "delete", "send", "signin", "system") if said(kind, "", words)), "other")
    return next((kind for kind, pattern in _REASONS if pattern.search(reason)), "other")


def said(kind: str, on: str, words: Iterable[str]) -> bool:
    """Whether what the person has said asks for such a step. `words`: their
    sentences, the newest last."""
    sentences = [_plain(w) for w in words]
    if not sentences:
        return False
    if kind == "discard":
        text = " ".join(sentences)
        return bool(re.search(_word(r"verw[ei]rf\w*|verworfen|discard\w*"), text)) or bool(
            re.search(r"\b(?:ohne|nicht|without|not|dont)\b(?: \w+){0,3} (?:speicher\w*|sav\w*)", text)
            or re.search(r"\b(?:speicher\w*|sav\w*)(?: \w+){0,4} (?:nicht|not)\b", text)
        )
    if kind == "send" and any(_HOLDS_BACK.search(s) for s in sentences):
        return False
    named = _named(on, sentences)
    if (pattern := _SAID.get(kind)) is None:
        return named
    found = False
    for sentence in sentences:  # a later "aber nicht löschen" takes an earlier word back
        if only_no(sentence) or _refuses(pattern, sentence):
            found = named = False
        elif re.search(_word(pattern), sentence):
            found = True
    return found or named


def _word(pattern: str) -> str:
    return rf"\b(?:{pattern})\b"


def _refuses(pattern: str, sentence: str) -> bool:
    """ "Nichts löschen", "lösch nichts", "mach das nicht zu", "warte mit dem Löschen"."""
    return (
        re.search(rf"{_word(_NOT)}(?: \w+){{0,3}} (?:{pattern})\b", sentence) is not None
        or re.search(rf"{_word(pattern)}(?: (?!(?:{_THAT})\b)\w+){{0,4}} (?:{_NOTHING})\b", sentence) is not None
        or re.search(rf"\b(?:warte?|wait|hold off)(?: \w+)? (?:mit|with|on)(?: \w+)? (?:{pattern})\b", sentence)
        is not None
        or any(re.search(_word(_NOTHING), found[0]) for found in re.finditer(_word(pattern), sentence))
    )


def _named(on: str, sentences: list[str]) -> bool:
    """They said the target's own name: "klick auf Weiter", and not "klick
    nicht auf Weiter"."""
    name = [w for w in _plain(on).split() if len(w) > 3 or w.isdigit()][:4]
    text = f" {' '.join(sentences)} "
    if not name or not all(f" {w} " in text for w in name):
        return False
    last = next((s for s in reversed(sentences) if re.search(_word(name[0]), s)), "")
    return not re.search(
        rf"{_word('nicht|nie|niemals|not|dont|never')}(?: (?!(?:sondern|but)\b)\w+){{0,3}} {name[0]}\b", last
    )


def goes_on(text: str) -> bool:
    """ "ja, mach das": only makes sense with what was said before."""
    return bool(_GO_ON.match(_plain(text)))


def must_ask(setting: str, kind: str, on: str, words: Iterable[str]) -> bool:
    if setting == "never" or kind == "as_said":
        return False
    return setting == "always" or not said(kind, on, words)
