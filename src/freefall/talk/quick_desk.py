"""Plain sentences about windows and workspaces, as the `desk` line they mean.

A name only counts when an app is open that is called exactly so. Whatever
may be about something else than a window ("schliess die Datei") is nothing
here, and so is what sounds unfinished: these are asked for while somebody
still speaks.
"""

from __future__ import annotations

import re
from typing import Callable

from .open_windows import KINDS, Desktop, bare, kind_said

_FILLERS = re.compile(
    r"\b(?:wieder|gleich|sofort|einfach|eben|einmal|ganz|komplett|etwas|(?:ein )?(?:bisschen|wenig|stück)|mir|nun|also|"
    r"okay|ok|hey|again|a (?:bit|little)|me)\b"
)


def _table(text: str) -> dict[str, str]:
    """Every word there with the one it stands for."""
    lines = (line.split(": ") for line in text.strip().splitlines())
    return {word: meaning.strip() for meaning, words in lines for word in words.split()}


_COUNT = _table("""
    1: eins one
    2: zwei zwo two
    3: drei three
    4: vier four
    5: fünf five
    6: sechs six
    7: sieben seven
    8: acht eight
    9: neun nine
    10: zehn ten
""")
_ORDER = _table("""
    1: erste ersten first
    2: zweite zweiten second
    3: dritte dritten third
    4: vierte vierten fourth
    5: fünfte fünften fifth
    6: sechste sechsten sixth
    7: siebte siebten seventh
    8: achte achten eighth
    9: neunte neunten ninth
    10: zehnte zehnten tenth
""")
_TURN = _table("""
    left: links linke linken linkes left
    right: rechts rechte rechten rechtes right
    up: oben hoch rauf obere oberen oberes up
    down: unten runter untere unteren unteres down
""")
_NEXT = _table("""
    next: nächste nächsten nächster nächstes next
    previous: vorherige vorherigen vorige vorigen previous
    back: letzte letzten last
    empty: leere leeren neue neuen freie freien empty new free
""")
_OTHER = _table("""
    other: andere anderen anderer other
    next: nächste nächsten nächster next
""")
_SIZE = _table("""
    bigger: grösser bigger larger
    smaller: kleiner smaller
    wider: breiter wider
    narrower: schmaler schmäler narrower
    taller: höher taller higher
    shorter: niedriger shorter lower
""")
_MEANS = {**_COUNT, **_ORDER, **_TURN, **_NEXT, **_OTHER, **_SIZE}


def _any(name: str, *tables: dict[str, str]) -> str:
    return rf"(?P<{name}>{'|'.join(sorted({w for t in tables for w in t}, key=len, reverse=True))})"


_THE = r"(?:(?:die|den|das|der|dem|diese[nrsm]?|meine?[nrsm]?|eine?[nrsm]?|the|this|my|an?) )?"
_WINDOW = rf"{_THE}(?:(?:aktuelle|aktive|current|active) )?(?:fenster|window)"
_IT = r"(?:das|es|dies|dieses|das hier|it|this|that)"
_X = r"(?P<x>.+?)"
_SPACE = r"(?:arbeits ?flächen?|arbeits ?bereich|work ?spaces?|desktop|schreibtisch)"
_SCREEN = r"(?:monitor|bildschirm|screen|display)"
_N = rf"(?:nummer |nr |number )?(?:(?P<digits>\d{{1,2}})|{_any('n', _COUNT)})"
_NTH = rf"(?:(?P<digits>\d{{1,2}})|{_any('n', _ORDER)})"
_TO = r"(?:auf|zu|zur|zum|in|an|nach|to|on|onto)"
_VERB = r"(?:wechs(?:le|el|ele|eln)|gehe?|springe?|zeige?|öffne|bring|switch|go|jump|open|show|take)(?: mich)?(?: zurück| back)?"
_GO = rf"(?:{_VERB} )?(?:{_TO} )?{_THE}"
_THERE = rf"(?:{_TO} )?{_THE}"
_GOING = r"(?: (?:wechseln|gehen|springen|öffnen|zeigen|anzeigen|zurück|back))?"
_CLOSE, _CLOSING = r"(?:schliess(?:e|en|t)?|beende[nt]?|close|quit)", r"(?:schliessen|beenden|zumachen|zu machen)"
_PUT = r"(?:(?:(?:ver)?schieb|schick|beweg|bring|leg|setz|pack)(?:e|en)?|move|send|put)"
# Without the word "workspace": "setz Spotify auf 50" is about how loud it is.
_SEND, _TEN = _PUT.replace("|setz", ""), _N.replace(r"\d{1,2}", "[1-9]|10")
_FULL = r"(?:voll ?bild(?: ?modus)?|full ?screen(?: mode)?)"
_THING = rf"(?:{_SCREEN}|computer|rechner|pc|laptop|notebook|sitzung|session)"

# What stands behind `desk`, and what they say for it. {x} is a window or an
# app, {it} the window in front if that is all they can mean.
_SAYINGS: tuple[tuple[str, ...], ...] = (
    ("workspace {n}", rf"(?:zurück |back )?{_GO}{_SPACE} {_N}{_GOING}", rf"{_GO}{_NTH} {_SPACE}{_GOING}"),
    ("workspace {way}", rf"{_GO}{_any('way', _NEXT)} {_SPACE}{_GOING}"),
    ("workspace next", rf"(?:eine |one )?{_SPACE} (?:weiter|vor|forward)"),
    ("workspace previous", rf"(?:eine |one )?{_SPACE} (?:zurück|back)"),
    ("workspace back", rf"(?:zurück|back) {_TO} {_THE}(?:letzten|vorherigen|vorigen|last|previous) {_SPACE}"),
    ("workspace special", rf"{_GO}scratch ?pad"),
    ("monitor {way}", rf"{_VERB} {_THERE}{_any('way', _TURN, _OTHER)} {_SCREEN}"),
    ("send {x} {n}", rf"{_PUT} {_X} {_THERE}{_SPACE} {_N}", rf"{_X} {_THERE}{_SPACE} {_N} {_PUT}"),
    ("send {x} {n}", rf"{_SEND} {_X} (?:auf|nach|zu|to|on) {_TEN}", rf"{_X} (?:auf|nach|zu) {_TEN} {_SEND}"),
    ("send {x} {n}", rf"{_PUT} {_X} {_THERE}{_NTH} {_SPACE}", rf"{_X} {_THERE}{_NTH} {_SPACE} {_PUT}"),
    ("send {x} {way}", rf"{_PUT} {_X} {_THERE}{_any('way', _NEXT)} {_SPACE}"),
    ("send {x} monitor {way}", rf"{_PUT} {_X} {_THERE}{_any('way', _TURN, _OTHER)} {_SCREEN}"),
    ("move {way} {x}", rf"{_PUT} {_X} (?:nach )?{_any('way', _TURN)}"),
    ("bring", rf"(?:hole?|bringe?) {_WINDOW} (?:zurück|back)"),
    ("bring {x}", rf"(?:hole?|bringe?) {_X} (?:her|hierher|hier her|hierhin|zu mir|here)"),
    ("fullscreen off", rf"{_FULL} (?:aus|beenden|verlassen|off)", rf"(?:beende|verlasse?|exit|leave) {_THE}{_FULL}"),
    ("fullscreen", _FULL),
    ("fullscreen on", rf"{_FULL} (?:an|ein|on)", rf"{_WINDOW} (?:auf |ins? |im )?{_FULL}(?: machen)?"),
    ("fullscreen on", rf"(?:mache?|make|go|wechsle)(?: (?:{_WINDOW}|{_IT}))? (?:auf |ins? |in den |im |to )?{_FULL}"),
    ("maximize on", rf"maximier(?:e|en)?(?: {_WINDOW})?", rf"{_WINDOW} maximieren", rf"mache? {_WINDOW} gross"),
    ("maximize on", rf"maximi[sz]e(?: {_WINDOW}| it)?"),
    ("maximize off", rf"mache? {_WINDOW} (?:normal|klein)", rf"{_WINDOW} wiederherstellen", rf"restore {_WINDOW}"),
    ("resize {way}", rf"(?:(?:mache?|make) )?{_WINDOW} {_any('way', _SIZE)}(?: machen)?"),
    ("resize bigger", rf"vergrösser(?:e|n)? {_WINDOW}", rf"{_WINDOW} vergrössern"),
    ("resize smaller", rf"verkleiner(?:e|n)? {_WINDOW}", rf"{_WINDOW} verkleinern"),
    ("float", rf"(?:lasse? )?{_WINDOW} (?:frei )?schweben(?: lassen)?", rf"mache? {_WINDOW} schwebend"),
    ("float", rf"float(?: {_WINDOW}| it)?"),
    ("tile", rf"kach(?:le|el|ele) {_WINDOW}", rf"{_WINDOW} kacheln", rf"tile(?: {_WINDOW}| it)?"),
    ("pin", rf"(?:pinne?|hefte?) {_WINDOW} (?:an|fest)", rf"{_WINDOW} (?:an|fest)(?:pinnen|heften)", rf"pin {_WINDOW}"),
    ("center", rf"zentrier(?:e|en)? {_WINDOW}", rf"{_WINDOW} (?:zentrieren|in die mitte)", rf"cent(?:er|re) {_WINDOW}"),
    ("group", rf"gruppier(?:e|en)? {_WINDOW}", rf"{_WINDOW} gruppieren", rf"group {_WINDOW}"),
    ("minimize", r"minimier(?:e|en)?", r"minimi[sz]e(?: it)?"),
    ("minimize {x}", rf"minimier(?:e|en)? {_X}", rf"{_X} minimieren", rf"minimi[sz]e {_X}"),
    (
        "focus {way}",
        rf"{_GO}{_any('way', _TURN)} (?:fenster|window)",
        rf"(?:fokus|focus)(?: nach)? {_any('way', _TURN)}",
    ),
    ("focus next", rf"{_GO}(?:nächste[ns]?|next) (?:fenster|window)"),
    ("focus last", rf"{_GO}(?:letzte[ns]?|vorherige[ns]?|andere[ns]?|last|previous|other) (?:fenster|window)"),
    ("focus last", rf"{_WINDOW} wechseln", rf"(?:wechsle|wechsel|switch) {_WINDOW}"),
    ("focus {x}", rf"(?:wechs(?:le|el|ele|eln)|gehe?|springe?) (?:zu|zur|zum) {_X}", rf"switch to {_X}"),
    ("focus {x}", rf"(?:fokussiere?|focus|fokus auf) {_X}"),
    ("lock", rf"(?:sperre?|lock) {_THE}{_THING}", rf"{_THE}{_THING} sperren"),
    ("close all {x}", rf"{_CLOSE} (?:alle|all) (?:(?:offenen|my|the|open) )?{_X}", rf"mache? alle {_X} zu"),
    ("close all {x}", rf"alle {_X} {_CLOSING}"),
    ("close {it}", rf"mache? {_IT} zu", rf"{_IT} (?:zumachen|zu machen)", r"close it"),
    ("close {x}", rf"{_CLOSE} {_X}", rf"mache? {_X} zu", rf"{_X} {_CLOSING}", rf"(?P<x>{_WINDOW}) zu"),
)
_PATTERNS = tuple((re.compile(rf"(?:{said})\Z"), line) for line, *sayings in _SAYINGS for said in sayings)


def desk_line(text: str, open_now: Callable[[], Desktop]) -> str:
    """`text` in lower case and without punctuation. "" if it is none of these."""
    text = " ".join(_FILLERS.sub(" ", text.replace("ß", "ss")).split())
    desktop = None
    for pattern, line in _PATTERNS:
        if not (match := pattern.match(text)):
            continue
        said = match.groupdict()
        words = {"n": said.get("digits") or _MEANS.get(said.get("n")), "way": _MEANS.get(said.get("way"))}
        if "{x}" in line or "{it}" in line:
            desktop = desktop or open_now()
            words["x"] = words["it"] = _window(said["x"], line, desktop) if "{x}" in line else _only_the_window(desktop)
            if words["x"] is None:
                continue
        return " ".join(line.format(**words).split())
    return ""


def _only_the_window(desktop: Desktop) -> str | None:
    """ "" unless "it" could also be a tab or a file."""
    front = str((desktop.front or {}).get("class") or "")
    return None if KINDS["browser"].search(front) or KINDS["editor"].search(front) else ""


def _window(said: str, line: str, desktop: Desktop) -> str | None:
    """How to write it: "" for the window in front, else the name of an app
    that is open. None if it is neither."""
    said = re.sub(r"^(?:fenster|windows) (?:von|of) ", "", said)
    if re.fullmatch(rf"{_WINDOW}|{_IT}", said):
        unclear = line == "close all {x}" or line == "close {x}" and re.fullmatch(_IT, said)
        return None if unclear else ""
    if not desktop.knows(name := bare(said)):
        return None
    front = str((desktop.front or {}).get("class") or "")
    if line.startswith("close") and kind_said(name) in ("terminal", "files") and KINDS["editor"].search(front):
        return None  # an editor has these, too
    one = line == "close {x}" and re.search(r"(?:fenster|window)$", said)
    return f'{"window " if one else ""}"{name}"'
