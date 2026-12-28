"""What somebody says while hyprfall is at work: that it stops, that something
is not right, or nothing that matters. All the rest can wait until the step is
done.

The patterns are for words as `_norm` writes them: "hör" is "hor" there, and
"nö" is "no".
"""

from __future__ import annotations

import re

from ..audio.utterance import _norm, is_stop
from ..names import SPOKEN

# These change nothing, wherever they stand.
_SMALL = (
    r"[aeou]h+m?|um|[hm]+|hey|he|ey|hallo|hi|ok|okay|ja|jo|gut|du|also|so|und|aber|doch|dann|jetzt|mal|bitte|"
    r"just|now|please|and|but|well"
)


def _only(these: str) -> re.Pattern[str]:
    """One or several of them, and nothing else. The first one that fits is
    taken for good: speech-to-text can repeat itself a hundred times."""
    return re.compile(rf"(?>(?:{these})(?: |\Z))++")


# --- it stops

_AROUND = re.compile(
    r"\b(?:das (?:ist|war) falsch|falsch|wrong|nein|nee?|no|nope|halt|warte?|moment|wait|sofort|endlich|einfach|"
    r"hier|here|there|right|immediately|(?:kannst|konntest|wurdest) du|(?:can|could|would) you|du sollst|"
    rf"(?:ich habe?|habe? ich)(?: doch)? gesagt|i said|{SPOKEN}|{_SMALL})\b"
)
# What hyprfall is doing, and not something on the screen.
_WORK = (
    r"(?:das(?: ganze)?|es|dies|alles|damit|(?:den|diesen) (?:auftrag|vorgang|befehl|task|job)|"
    r"(?:die|diese) (?:aufgabe|aktion|anfrage)|it|that|this|everything|the (?:request|task|job))"
)
_STOP = (
    rf"stop doing {_WORK}|stopp?e?(?: {_WORK})?|hore? (?:damit )?auf(?: damit)?|br(?:ie?che?|eche?t?) (?:{_WORK} )?ab|"
    rf"(?:{_WORK} )?(?:stopp|stoppen|ab ?bruch|ab ?brechen|auf ?horen|an ?halten)|(?:cancel|abort)(?: {_WORK})?"
)
# To somebody else in the room these mean many things.
_LEAVE = (
    r"la(?:ss|ß)(?: das| es)?(?: (?:gut )?sein| bleiben)?|vergi(?:ss|ß) (?:das|es)|(?:mach |ist )?schluss(?: damit)?|"
    r"(?:(?:das|es|mir) )?reicht(?:'?s| es)?|(?:(?:das|es) )?(?:ist )?genug|(?:das )?genugt|(?:das )?hat sich erledigt|"
    r"(?:mach )?nicht weiter(?:machen)?|hort auf|forget (?:it|that|about it)|leave (?:it|that)(?: alone| be)?|"
    r"let it (?:be|go)|drop it|(?:that'?s |that is )?enough"
)
_STOPS, _STOPS_OR_LEAVES = _only(_STOP), _only(f"{_STOP}|{_LEAVE}")


def stops(words: str, named: bool = True) -> bool:
    """Whether all they want is that it stops. `named`: they said so to
    hyprfall. Without the name only what cannot mean anything else counts."""
    rest = " ".join(_AROUND.sub(" ", _norm(words)).split())
    return is_stop(words) or (_STOPS_OR_LEAVES if named else _STOPS).fullmatch(rest) is not None


# --- something is not right

# "Ich meine", "eigentlich", "doch" and "sorry" begin all kinds of talk. What comes after them tells.
# From a single word speech-to-text cannot tell the language: "nein" is "nine" then, "falsch" is "false" and
# "stopp" is "shop".
_BEFORE = (
    rf"(?:(?:{_SMALL}|ach|na|naja|eigentlich|actually|ich meine?|i mean|sorry|entschuldigung|ups|oops|mist|shit|"
    r"schei(?:ss|ß)e) )*"
)
# "Nicht schlecht" and "don't worry" take nothing back.
_NOT = (
    r"nicht(?! (?:schlecht|ubel|wahr|wirklich|unbedingt|dass|so (?:schlimm|schlecht|wichtig|wild))\b)|"
    r"(?:don'?t|do not)(?! (?:worry|know|think|care|mind|you)\b)"
)
_TURN = (
    r"nein?|nee?|nine|nope|no(?![ -](?:one|body|problem|idea|way|worries)\b)|falsch(?:e[nrs]?)?|false|wrong|quatsch|"
    r"das (?:ist|war)(?: \w+){0,2} falsch(?:e[nrs]?)?|that(?:'?s| is) wrong|(?:das|den|die|so|da|hier) nicht\Z|"
    rf"{_NOT}|not (?:that(?! i\b)|this|there|here|the|like|yet)|"
    r"wart(?:en?)?|(?:eine?n? |kleinen )*(?:moment|augenblick|sekunde)|wait|hold (?:on|up|it)|hang on|"
    r"(?:a|one) (?:moment|second)|"
    r"halt(?! (?:so|eben|nur|einfach|irgend\w*|eine?\w?)\b)|stopp?(?:en?)?|shop\Z|"
    r"ab ?bruch|ab ?brechen|auf ?horen|an ?halten|br(?:ie?|e)ch[et]?|hor[et]?(?: \w+){0,2} auf|cancel|abort|"
    r"la(?:ss|ß)(?: (?:das|es|gut|sein)|\Z)|vergi(?:ss|ß)(?! nicht\b)|forget (?:it|that)|ich meinte|i meant|"
    r"eigentlich (?:will|wollte|mochte|meinte|sollte?st)|actually i (?:want|need|meant)|lieber|stattdessen|instead|"
    r"rather|anders(?:rum|herum)?(?! (?:als|gesagt)\b)|besser(?= )(?! (?:so|als|gesagt)\b)"
)
_TURNS = re.compile(rf"{_BEFORE}(?:{_TURN})\b")
# Wherever they stand in a short sentence: "schick das nicht ab", "oh Gott, stopp".
_NONE = (
    r"(?<!macht )nichts(?! dagegen\b)|kein(?:e[nmrs]?)?(?! (?:problem|thema|stress|ahnung)\b)|not(?! (?:bad|that i)\b)"
)
_SHORT_TURNS = re.compile(rf"\b(?:(?:{_NOT}|{_NONE})\b|(?:{_STOP})(?: (?:{_SMALL}))*\Z)")
_FILLERS = re.compile(rf"\b(?:{_SMALL})\b")
_SHORT = 6  # words, without the small ones


def turns(words: str) -> bool:
    """Whether this begins like a correction or a call to wait, or is a short
    sentence with a "not" in it. Then nothing more may happen until they have
    finished. Better once too often: what was sent cannot be taken back."""
    text = _norm(words)
    short = len(_FILLERS.sub(" ", text).split()) <= _SHORT
    return _TURNS.match(text) is not None or short and _SHORT_TURNS.search(text) is not None


_WAITS = _only(
    r"wart(?:e|en|et)?|halt|(?:eine?n? |kleinen |kurzen )*(?:moment|augenblick|sekunde|minute)|noch|kurz|eben|schnell|"
    rf"wait|hold on|hang on|(?:for )?(?:a|one) (?:moment|second|sec|minute)|{_SMALL}"
)
_WAIT = re.compile(r"\b(?:wart(?:e|en|et)?|halt|moment|augenblick|sekunde|minute|wait|hold|hang|second|sec)\b")


def waits(words: str) -> bool:
    """Nothing but a call to wait: "warte mal kurz"."""
    text = _norm(words)
    return _WAIT.search(text) is not None and _WAITS.fullmatch(text) is not None


# --- nothing that matters

_GOOD = (
    r"gut|super|perfekt|prima|toll|klasse|cool|geil|krass|stark|top|spitze|schon|wunderbar|hervorragend|mega|richtig|"
    r"korrekt|good|great|nice|fine|perfect|awesome|amazing|excellent|right|correct"
)
_IDLE = _only(
    r"(?:(?:(?:das|es|so|that|it) )?(?:ist|war|sieht|klingt|is|was|looks|sounds) |(?:that|it)'s |so )?"
    rf"(?:(?:sehr|echt|wirklich|ganz|so|very|really) )*(?:{_GOOD})(?: aus| so| gemacht)?|"
    r"ja+|jaja|jo+|joa|jap|jup|jep|jawohl|yes|yeah|yep|yup|sure|ok|okay|oki|genau|exactly|klar|alles (?:klar|gut)|"
    r"einverstanden|(?:das )?(?:passt|stimmt)(?: so| schon)?|(?:es )?lauft|weiter so|got it|i see|all? ?right|"
    r"well done|good job|(?:danke|merci)(?: ?schon| sehr| dir| vielmals?)?|(?:vielen|besten) dank|"
    r"thanks|thank you|(?:very|so) much|a lot|bitte|please|gerne?|"
    r"aha+|ach(?: ?so)?|so+|also|na(?: ?ja)?|eben|wow|uff|puh|[aeou]h+m?|um|[hm]+|(?:ha|he|hi){2,}|" + SPOKEN
)


def idle(words: str) -> bool:
    """Nothing but agreement, thanks or a sound."""
    text = _norm(words)
    return not text or _IDLE.fullmatch(text) is not None
