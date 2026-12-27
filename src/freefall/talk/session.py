"""Ending the session, and only when they said so in as many words.

A word that was misheard or a wrong guess must not cost them what they have
open. So it is not up to Claude whether this is meant: their own sentence has
to be the whole command, for now and without an "if".
"""

from __future__ import annotations

import asyncio
import re
import shutil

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
        r"(?:beende|schliesse?) (?:die |meine |diese )?(?:sitzung|session)",
        r"(?:die |meine |diese )?(?:sitzung|session) beenden",
        rf"(?:log|sign) me (?:out|off) (?:of|from) {_IT}|(?:end|quit) (?:the|my|this) session",
    ),
}
WAYS = tuple(_SAID)
# These could be about a web page, so they have to be all that was said.
_ALONE = {"logout": (r"melde mich ab", r"mich abmelden", r"log me (?:out|off)")}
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
    r"schreib\w*|tipp\w*|diktier\w*|übersetz\w*|heisst|bedeutet|frag\w*|sag\w*|write|type|translate|means?|ask|say\w*|tell)\b"
)
_FORCED = (
    r"(?:erzwing\w*|erzwung\w*|zwing\w*|gewaltsam|gewalt|hart|kill\w*|gekillt|forc\w+|abschie(?:ss|ß)\w*|abwürg\w*|"
    r"(?:schie(?:ss|ß)|würg)e? .{1,30} ab)"
)
_GENTLY = re.compile(rf"(?i)\b(?:nicht|kein\w*|ohne|not|don'?t|without)(?: \w+){{0,2}} {_FORCED}\b")
_BY_FORCE = re.compile(rf"(?i)\b{_FORCED}\b")


def _clauses(said: str) -> list[str]:
    text = re.sub(r"['’-]", " ", said.lower().replace("ß", "ss"))
    clauses = (_POLITE.sub(" ", clause).split() for clause in re.split(r"[.,;:!?]|\b(?:und|and)\b", text))
    return [" ".join(words) for words in clauses if words]


def asks_for(what: str, said: str) -> bool:
    """Whether they said to end the session like this (one of WAYS)."""
    clauses = _clauses(said)
    if _BUT.search(" ; ".join(clauses)):
        return False
    if any(re.fullmatch(pattern, clause) for pattern in _SAID[what] for clause in clauses):
        return True
    return len(clauses) == 1 and any(re.fullmatch(pattern, clauses[0]) for pattern in _ALONE.get(what, ()))


def asks_for_menu(said: str) -> bool:
    """Whether they named the menu in which all of that can be chosen."""
    return any(_MENU.fullmatch(clause) for clause in _clauses(said))


def asks_for_force(said: str) -> bool:
    return bool(_BY_FORCE.search(said)) and not _GENTLY.search(said)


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
