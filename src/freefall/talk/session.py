"""Ending the session, and only when they said so in as many words.

A word that was misheard or a wrong guess must not cost them what they have
open. So it is not up to Claude whether this is meant: their own sentence has
to be the whole command, for now and without an "if".
"""

from __future__ import annotations

import asyncio
import re
import shutil
from typing import Callable

from .. import _hyprland as hypr
from .open_windows import NotDone

IN_FULL = (
    "For that they have to say it in full, such as 'fahr den Computer herunter', 'starte den PC neu' or 'melde mich ab'"
)
_THING = r"(?:computer|rechner|pc|laptop|notebook|system|maschine|machine)"
_IT = rf"(?:(?:den|das|die|diesen|dieses|meinen|mein|the|this|my) )?{_THING}"
_SLEEP = (
    r"(?:in den |in |in the )?(?:ruhezustand|standby(?: modus)?|schlafmodus|schlaf|bereitschaftsmodus|energiesparmodus)"
)
_SAID = {
    "shutdown": (
        rf"fahr[et]? {_IT} (?:ganz |komplett )?(?:herunter|runter|hinunter)",
        rf"{_IT} (?:herunter|runter) ?fahren",
        rf"(?:schalte?|mache?) {_IT} (?:ganz |komplett )?(?:aus|ab)",
        rf"{_IT} (?:aus|ab) ?(?:schalten|machen)",
        rf"shut (?:down {_IT}|{_IT} down)|(?:shut|turn|switch|power) (?:off {_IT}|{_IT} off)",
    ),
    "reboot": (
        rf"(?:starte?|boote?) {_IT} (?:einmal )?neu",
        rf"{_IT} (?:neu ?starten|neu booten|rebooten)",
        rf"(?:reboot|restart) {_IT}",
    ),
    "suspend": (
        rf"(?:versetze?|schicke?|bringe?|setze?) {_IT} (?:{_SLEEP}|schlafen)",
        rf"lege? {_IT} schlafen",
        rf"{_IT} (?:{_SLEEP} (?:versetzen|schicken|bringen)|schlafen (?:legen|schicken))",
        rf"put {_IT} to sleep|suspend {_IT}",
    ),
    "logout": (
        rf"melde mich (?:vom|von dem|von meinem|am|aus dem) {_THING} ab",
        rf"mich (?:vom|von dem|am) {_THING} abmelden",
        rf"(?:log|sign) me (?:out|off) (?:of|from) {_IT}",
    ),
}
WAYS = tuple(_SAID)
# These could be about a web page, so they have to be all that was said.
_ALONE = {
    "logout": (
        r"melde mich ab|mich abmelden|log me (?:out|off)|(?:end|quit) (?:the|my|this) session",
        r"(?:beende|schliesse?) (?:die |meine |diese )?(?:sitzung|session)",
        r"(?:die |meine |diese )?(?:sitzung|session) beenden",
    )
}
_SCREEN = rf"(?:(?:den|das|die|meinen|the|my) )?(?:bildschirm|screen|display|sitzung|session|{_THING})"
_LOCK = re.compile(rf"(?:sperre?|lock) {_SCREEN}(?: ab)?|{_SCREEN} (?:ab)?(?:sperren|locken)|sperren|lock it|lock up")
_MENU = re.compile(
    r"(?:öffne|zeige?|open|show) (?:mir |me )?(?:das |the )?"
    r"(?:power|ausschalt|abmelde|sitzungs|session|logout|shutdown) ?(?:menü|menu)"
)
_POLITE = re.compile(
    r"\b(?:hey|hallo|ok|okay|so|also|bitte|mal|doch|jetzt|gleich|sofort|einfach|dann|danach|(?:du )?kannst(?: du)?|"
    r"könntest du|würdest du|please|now|right now|then|just|can you|could you|would you|for me|für mich|mir)\b"
)
# Not now, not for sure, or somebody else's words.
_BUT = re.compile(
    r"\b(?:nicht|nie|niemals|kein\w*|ohne|wenn|falls|sobald|bevor|nachdem|während|bis|ob|wie|warum|wieso|was|soll\w*|"
    r"morgen|später|nachher|heute|um|in \d+|in (?:einer|einem|zwei|drei|fünf|zehn|fünfzehn|zwanzig|dreissig)|"
    r"not|don ?t|never|no|if|when|once|unless|before|after|until|how|why|what|should|later|tomorrow|tonight|in an?|at \d+|"
    r"schreib\w*|tipp\w*|diktier\w*|übersetz\w*|heisst|bedeutet|frag\w*|sag\w*|write|type|translate|means?|ask|say\w*|tell|"
    r"wart\w*|wait\w*)\b"
)
_NO = r"(?:nicht|nichts|nie|niemals|kein\w*|ohne|not|don'?t|never|no|without|nein|stopp?|abbrechen|cancel)"
_REFUSE = r"nein|nee?|nö|no|nope|nicht|nichts|keinen|nie|niemals|never|not|dont|la(?:ss|ß)|stopp?|halt|abbrechen|cancel"
_ONLY_NO = re.compile(
    rf"(?=.*\b(?:{_REFUSE})\b)"
    rf"(?>(?:{_REFUSE}|ach|oh|ah|äh|ähm|also|doch|lieber|bitte|mal|das|es|so|da|jetzt|noch|auf|fall|mach|tu|sein|bleiben|"
    r"hyper ?fall|hyprfall|free ?fall|please|do|that|it|this|now|wait|warte?|moment)(?: |\Z))++"
)
_FORCED = (
    r"(?:erzwing\w*|erzwung\w*|zwing(?!end)\w*|gewaltsam|gewalt|hart|kill\w*|gekillt|forc\w+|abschie(?:ss|ß)\w*|abwürg\w*|"
    r"(?:schie(?:ss|ß)|würg)e? .{1,30} ab)"
)
_BY_FORCE = re.compile(rf"(?i)\b{_FORCED}\b")


def _clauses(said: str) -> list[str]:
    text = re.sub(r"['’-]", " ", said.lower().replace("ß", "ss"))
    clauses = (_POLITE.sub(" ", clause).split() for clause in re.split(r"[.,;:!?]|\b(?:und|and)\b", text))
    return [" ".join(words) for words in clauses if words]


def _is(patterns: tuple[str, ...], clause: str) -> bool:
    return any(re.fullmatch(pattern, clause) for pattern in patterns)


def takes_back(said: str) -> bool:
    return re.search(rf"(?i)\b{_NO}\b", said) is not None


def only_no(said: str) -> bool:
    """Nothing but a no: "nein, nicht", "lass das"."""
    return _ONLY_NO.fullmatch(" ".join(re.findall(r"\w+", re.sub(r"['’]", "", said.lower())))) is not None


def _orders(what: str, said: str) -> bool:
    """Whether this one utterance is the command, or ends with an "and" and
    the command. After any other comma it may be a quote, a condition, a joke."""
    clauses = _clauses(said)
    if not clauses or _BUT.search(" ; ".join(clauses)):
        return False
    if what == "lock":  # costs nothing, so it may stand anywhere
        return any(_LOCK.fullmatch(clause) for clause in clauses)
    if len(clauses) == 1:
        return _is(_SAID[what] + _ALONE.get(what, ()), clauses[0])
    rest = re.sub(r"(?i)\s*,?\s*\b(?:und|and)\b", " ", said).strip(" .!?")
    return _is(_SAID[what], clauses[-1]) and not re.search(r"[,.;:!?]", rest)


def _last_word(said: str, wants: Callable[[str], bool]) -> bool:
    """Each line is something they said. A later "no" takes it back."""
    asked = False
    for line in said.splitlines():
        asked = wants(line) or asked and not takes_back(line)
    return asked


def asks_for(what: str, said: str) -> bool:
    """Whether they said to end the session like this (one of WAYS), or to
    "lock" it."""
    return _last_word(said, lambda line: _orders(what, line))


def asks_for_menu(said: str) -> bool:
    """Whether they named the menu in which all of that can be chosen."""
    return any(_MENU.fullmatch(clause) for clause in _clauses(said))


def asks_for_force(said: str) -> bool:
    def wants(line: str) -> bool:
        parts = re.split(r"[.,;:!?]", line)
        return any(_BY_FORCE.search(part) and not takes_back(part) for part in parts)

    return _last_word(said, wants)


async def end(what: str) -> None:
    """Whoever calls this has made sure that it is meant."""
    if what == "logout":
        # The ways that let programs end by themselves come first.
        if shutil.which("hyprshutdown"):
            hypr.lua('hl.exec_cmd("hyprshutdown")')
        elif shutil.which("uwsm") and await program("uwsm", "check", "is-active") is None:
            hypr.lua('hl.exec_cmd("uwsm stop")')
        else:
            hypr.dispatch("exit()")
        return
    command = "poweroff" if what == "shutdown" else what
    if why := await program("systemctl", command):
        raise NotDone(f"systemctl {command}: {why}")


async def program(*argv: str) -> str | None:
    """Run it and tell what went wrong, or None."""
    null, pipe = asyncio.subprocess.DEVNULL, asyncio.subprocess.PIPE
    try:
        process = await asyncio.create_subprocess_exec(*argv, stdin=null, stdout=null, stderr=pipe)
        async with asyncio.timeout(5):
            _, err = await process.communicate()
    except TimeoutError:
        return None  # it is at it
    except OSError as exc:
        return str(exc)
    return None if process.returncode == 0 else err.decode("utf-8", "replace").strip()[:200] or "failed"
