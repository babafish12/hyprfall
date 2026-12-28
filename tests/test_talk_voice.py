"""`hyprfall talk`, what it hears: a voice in all the other sounds, the name,
the end of a sentence, and the requests that need no Claude."""

from __future__ import annotations

import array
import asyncio
import random
import sys
from types import SimpleNamespace

import pytest

from talk_fakes import CHUNK, RATE, Voice, buzz, hear, silence

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall.act.open_linux import App
    from freefall.talk import interject
    from freefall.talk import listen as listening
    from freefall.talk import quick as q
    from freefall.talk import voice
    from freefall.talk.listen import Ear, after_name, has_name, stop_by_name


NAMES = ["Hyprfall", "Hyperfall", "Freefall"]  # names.WAKE_WORDS


# --- the name


@pytest.mark.parametrize(
    "said",
    [
        "Hyprfall, öffne Firefox",
        "Free Fall öffne Firefox",
        "Freifall, öffne Firefox",
        "Free fall. Öffne Firefox",
        "Hey Hyprfall öffne Firefox",
        "Also, Frefall, öffne Firefox",
        "Friefoll, öffne Firefox",
        "Freeform öffne Firefox",
        "Three fall öffne Firefox",
    ],
)
def test_the_name_is_known_however_it_is_written(said):
    assert after_name(said, NAMES).lower() == "öffne firefox"
    assert after_name("Hyprfall?", NAMES) == ""


@pytest.mark.parametrize(
    "said",
    [
        "Freitag gehen wir einkaufen",
        "Das ist der freie Fall",
        "Auf jeden Fall",
        "Für den Fall dass",
        "Vielleicht morgen",
        "Fragen wir ihn",
        "Freiwillig mache ich das",
        "Er sagte Hyprfall",  # not at the beginning
        "",
    ],
)
def test_other_words_are_not_the_name(said):
    assert after_name(said, NAMES) is None


def test_the_name_is_found_wherever_it_stands():
    for said in (
        "Mach das andere, Hyprfall",
        "und dann, Free Fall, das linke",
        "Hyprfall?",
        "Das war gut, Friefall, danke",
    ):
        assert has_name(said, NAMES)
    for said in ("Auf jeden Fall", "Am Freitag vielleicht", "und dann das linke", ""):
        assert not has_name(said, NAMES)


def test_any_name_and_how_it_is_misheard():
    assert after_name("Jarwis mach Musik an", ["Jarvis"]) == "mach Musik an"
    assert after_name("Klod, hallo", ["Claude"]) is None
    assert after_name("Klod, hallo", ["Claude", "Klod"]) == "hallo"  # learned


@pytest.mark.parametrize(
    "said, stop",
    [
        ("Das ist falsch, Hyprfall, stopp!", "stopp!"),
        ("Das ist das falsche. Free fall, hör sofort auf.", "hör sofort auf."),
        ("Stopp, Hyprfall!", "Stopp"),
        ("Das ist falsch, hör auf, Friefall.", "hör auf"),
        ("Brich das ab Hyprfall", "Brich das ab"),
        ("Es reicht, three fall!", "Es reicht"),
        ("Stopp, danke, Hyprfall", ""),
        ("Stopp, jetzt sofort, Hyprfall", "Stopp jetzt sofort"),
        ("Stopp, hey Hyprfall", "Stopp"),
    ],
)
def test_a_stop_with_the_name_anywhere_is_found(said, stop):
    assert stop_by_name(said, NAMES) == stop


@pytest.mark.parametrize(
    "said",
    [
        "Vergiss es, Hyprfall, das andere",
        "Lass das Hyprfall machen",
        "Hör auf Hyprfall und mach Musik an",
        "Stopp den Timer, Hyprfall",
        "Mach das andere auf, Hyprfall",
        "Ich glaube, Hyprfall stoppt",
        "Stopp, der Freitag",
        "Stopp!",  # nobody said the name
        "",
    ],
)
def test_the_name_and_something_else_is_no_stop(said):
    assert stop_by_name(said, NAMES) == ""


# --- the ear


class Heard:
    """An ear and what it reported, in order."""

    def __init__(self, names=NAMES, **more):
        self.voice, self.log = Voice(), []
        self.ear = Ear(
            self.voice,
            names=list(names),
            rate=RATE,
            on_called=lambda: self.log.append("called"),
            on_pause=lambda: self.log.append("pause"),
            on_early=lambda words, named: self.log.append(("early", words, named)),
            on_said=lambda words, named: self.log.append(("said", words, named)),
            on_nothing=lambda: self.log.append("nothing"),
            on_aside=lambda words, crowded: self.log.append(("aside", words, crowded)),
            on_voice=lambda on: self.log.append(("voice", on)),
            **more,
        )

    async def hear(self, *parts):
        """Words, and pauses in ms."""
        await hear(self.ear.feed, *(silence(p) if isinstance(p, int) else self.voice.say(p) for p in parts))
        return self.log


def listen(*parts, opened=0.0, **more):
    async def go():
        h = Heard(**more)
        if opened:
            h.ear.open_for(opened)
        return await h.hear(300, *parts)

    return asyncio.run(go())


def seconds_written(h):
    """How much sound the ear has turned into text, each time it did."""
    seconds, write = [], h.voice.transcribe

    async def transcribe(pcm, rate):
        seconds.append(len(pcm) / 2 / rate)
        return await write(pcm, rate)

    h.voice.transcribe = transcribe
    return seconds


def slowly(h, takes):
    """Its words become text only after so many chunks of sound."""
    write = h.voice.transcribe

    async def transcribe(pcm, rate):
        for _ in range(takes):
            await asyncio.sleep(0)
        return await write(pcm, rate)

    h.voice.transcribe = transcribe


def test_the_name_and_a_request_in_one_breath():
    assert listen("Hyprfall öffne Firefox", 1000) == [
        "called",
        "pause",
        ("early", "öffne Firefox", True),
        ("said", "öffne Firefox", True),
    ]


def test_somebody_who_goes_on_after_a_pause_is_heard_out():
    log = listen("Hyprfall öffne Moodle", 390, "und logge dich ein", 1000)
    assert [e for e in log if e[0] == "early"] == [
        ("early", "öffne Moodle", True),
        ("early", "öffne Moodle und logge dich ein", True),
    ]
    assert [e for e in log if e[0] == "said"] == [("said", "öffne Moodle und logge dich ein", True)]


def test_talk_without_the_name_is_not_even_written_down():
    async def go():
        h = Heard()
        await h.hear(300, " ".join(f"w{n % 25}" for n in range(60)), 1000)  # 14 seconds
        return h

    h = asyncio.run(go())
    assert not h.log and h.voice.heard_s < 2


def test_the_name_after_other_talk_and_a_short_pause():
    log = listen("das ist so", 300, "Hyprfall scroll runter", 1000)
    assert log[:2] == ["called", "pause"] and log[-1] == ("said", "scroll runter", True)


def test_after_an_answer_the_name_is_not_needed_for_a_while():
    assert listen("und jetzt Physik", 1000, opened=5)[-1] == ("said", "und jetzt Physik", False)
    assert listen("und jetzt Physik", 1000, opened=1e-9) == []


def test_the_name_may_be_said_all_the_same():
    assert listen("Hyprfall und jetzt Physik", 1000, opened=5)[-1] == ("said", "und jetzt Physik", True)
    assert listen("Hyprfall", 1000, opened=5)[-1] == ("said", "", True)


def test_only_the_name_leaves_it_listening():
    log = listen("Hyprfall", 900, "öffne Firefox", 1000)
    assert ("said", "", True) in log and log[-1] == ("said", "öffne Firefox", False)


def test_a_stop_counts_without_the_name_while_something_runs():
    assert listen("stopp", 1000) == []
    assert listen("stopp", 1000, bare=lambda words: words == "stopp")[-1] == ("said", "stopp", False)


def test_a_whole_command_does_not_wait_for_more():
    log = listen("Hyprfall scroll runter", 420, pause_ms=1500, quick=lambda words: words == "scroll runter")
    assert log[-1] == ("said", "scroll runter", True)
    assert listen("Hyprfall öffne etwas", 420, pause_ms=1500)[-1][0] == "early"


@pytest.mark.parametrize("made_of_it", ["[cough]", "Yeah.", "Mm-hmm."])
def test_a_noise_is_nothing(made_of_it):
    """Nor may it answer a question: a bang has been written down as "Yeah."."""

    async def go(opened):
        h = Heard()
        h.ear.open_for(opened)

        async def transcribe(pcm, rate):
            return made_of_it

        h.voice.transcribe = transcribe
        return await h.hear(300, "x", 1000)

    assert asyncio.run(go(1e-9)) == [] and asyncio.run(go(5)) == ["called", "pause", "nothing"]


@pytest.mark.parametrize(
    "takes, at_the_pause",
    [(1, ["called", "pause", ("early", "öffne Firefox", True)]), (6, ["pause"])],  # 90 ms, and 240
)
def test_the_words_are_there_when_a_silence_has_become_a_pause(takes, at_the_pause):
    """Unless writing them down takes longer than that. Then they come after it."""

    async def go():
        h = Heard()
        slowly(h, takes)
        sound, then = silence(300) + h.voice.say("Hyprfall öffne Firefox") + silence(1200), None
        for i in range(0, len(sound), CHUNK):
            h.ear.feed(sound[i : i + CHUNK])
            if then is None and "pause" in h.log:
                then = list(h.log)
            await asyncio.sleep(0)
        return then, h.log

    then, log = asyncio.run(go())
    assert then == at_the_pause
    assert sorted(map(str, log[:3])) == sorted(["called", "pause", str(("early", "öffne Firefox", True))])
    assert log[3:] == [("said", "öffne Firefox", True)]


def test_a_breath_after_the_name_changes_nothing():
    assert listen("Hyprfall", 150, "öffne Firefox", 1000) == [
        "called",
        "pause",
        ("early", "öffne Firefox", True),
        ("said", "öffne Firefox", True),
    ]


def test_next_to_people_who_talk_only_their_pauses_are_looked_at():
    async def go():
        h = Heard()
        looks = seconds_written(h)

        async def looks_at(*parts):
            before = len(looks)
            await h.hear(*parts)
            return len(looks) - before

        at_first = await looks_at(300, "eins", 150, "zwei", 150, "drei", 300)
        await h.hear(*(p for n in range(listening.OTHERS) for p in (f"w{n}", 300)))
        later = await looks_at("eins", 150, "zwei", 150, "drei", 300)
        return at_first, later, await h.hear("Hyprfall scroll runter", 1000)

    at_first, later, log = asyncio.run(go())
    assert (at_first, later) == (3, 1)
    assert log[-1] == ("said", "scroll runter", True)


def test_what_begins_almost_like_the_name_gets_a_longer_look():
    async def go(first):
        h = Heard()

        async def transcribe(pcm, rate):
            return first if len(pcm) / 2 / rate < 2.5 else "Hyprfall, scroll down"

        h.voice.transcribe = transcribe
        return await h.hear(300, " ".join(f"w{n}" for n in range(16)), 1000)

    assert asyncio.run(go("Three for"))[-1] == ("said", "scroll down", True)
    assert asyncio.run(go("And that is why")) == []


def test_a_microphone_that_delivers_nothing_is_noticed_and_says_why(monkeypatch):
    now = SimpleNamespace(s=0.0)
    monkeypatch.setattr(listening, "time", SimpleNamespace(monotonic=lambda: now.s))
    pytest.importorskip("numpy")
    ear = Heard().ear

    def after(seconds, sound=None):
        for _ in range(round(seconds / 0.03)):
            now.s += 0.03
            if sound is not None:
                ear.feed(sound)
        return ear.deaf

    room, zeros = silence(30), bytes(CHUNK)
    assert after(10, room) == ""
    assert after(1.5, zeros) == "" and after(1, zeros) == "silent"  # muted, or unplugged
    assert after(0.03, room) == ""
    assert after(1.5) == "" and after(1) == "no sound"
    assert after(0.03, room) == ""


def test_with_the_key_every_word_counts():
    async def go():
        h = Heard()
        await h.hear(300)
        h.ear.record()
        await h.hear("öffne Firefox", 300, "und Moodle", 90)
        words = await h.ear.recorded()
        h.ear.record()
        await h.hear(600)
        return words, await h.ear.recorded(), h.log

    words, silent, log = asyncio.run(go())
    assert words == "öffne Firefox und Moodle" and silent == ""
    assert ("early", "öffne Firefox", True) in log and not [e for e in log if e[0] == "said"]


def test_what_is_dropped_is_never_reported():
    async def go():
        h = Heard()
        await h.hear(300, "Hyprfall öffne Firefox", 300)
        h.ear.forget()
        return await h.hear(1000)

    assert not [e for e in asyncio.run(go()) if e[0] == "said"]


# --- beside a request


def an_ear_beside_a_request(**more):
    usual = {
        "aside": lambda: True,
        "turns": interject.turns,
        "bare": lambda words: interject.stops(words, named=False),
    }
    return Heard(**usual | more)


def beside(*parts, crowd=False, opened=0.0, **more):
    """What the ear reports of somebody who speaks while a request runs."""

    async def go():
        h = an_ear_beside_a_request(**more)
        if crowd:
            h.ear.for_others()
        if opened:
            h.ear.open_for(opened)
        return await h.hear(300, *parts)

    return asyncio.run(go())


def without_the_voice(log):
    return [e for e in log if e[0] != "voice"]


HEARD, SILENT = ("voice", True), ("voice", False)


def test_what_is_said_beside_a_request_is_passed_on_when_they_are_silent():
    assert beside("das linke Fenster bitte", 600) == [HEARD]
    assert beside("das linke Fenster bitte", 1000) == [HEARD, ("aside", "das linke Fenster bitte", False), SILENT]


def test_all_of_it_is_passed_on_with_its_pauses_and_what_no_look_had_reached():
    long = " ".join(f"w{n}" for n in range(12))  # 2.9 seconds
    assert beside(long, 400, "und dann", 300, "das andere", 1000)[1] == ("aside", f"{long} und dann das andere", False)


@pytest.fixture
def no_first_look(monkeypatch):
    """The one at what has hardly begun."""
    monkeypatch.setattr(listening, "GLANCE_S", 99)


def test_every_part_gets_one_first_look():
    async def go(*parts, crowd=False, **more):
        h = an_ear_beside_a_request(**more)
        if crowd:
            h.ear.for_others()
        seconds = seconds_written(h)
        await h.hear(300, *parts, 1000)
        return [s for s in seconds if s < listening.GLANCE_S + 0.35]  # there is silence in front of it

    long = "das linke Fenster dort drüben neben dem anderen"
    assert len(asyncio.run(go(long))) == len(asyncio.run(go("das linke Fenster"))) == 1
    assert len(asyncio.run(go(long, 300, "und das rechte", 300, long))) == 3
    assert asyncio.run(go(long, aside=lambda: False)) == asyncio.run(go(long, crowd=True)) == []


def test_who_is_silent_already_gets_the_whole_look_at_once():
    async def go():
        h = an_ear_beside_a_request()
        seconds = seconds_written(h)
        await hear(h.ear.feed, silence(300), h.voice.say("stopp") + buzz(Voice.LOWEST_HZ) * 3, silence(180))
        return len(seconds), h.log[1]

    assert asyncio.run(go()) == (1, "called")


def test_a_short_one_becomes_text_only_once_and_a_long_one_once_as_a_whole(no_first_look):
    async def go(*parts):
        h = an_ear_beside_a_request()
        seconds = seconds_written(h)
        await h.hear(300, *parts, 1000)
        return seconds, h.log[1][1]

    seconds, words = asyncio.run(go("das linke Fenster"))
    assert len(seconds) == 1 and words == "das linke Fenster"
    seconds, words = asyncio.run(go("das linke", 300, "das ist", 300, "besser so"))
    assert len(seconds) == 4 and seconds[-1] > 2.5 and words == "das linke das ist besser so"


def test_a_noise_before_or_after_it_costs_nothing_more(no_first_look):
    async def go(*parts):
        h = an_ear_beside_a_request()
        seconds = seconds_written(h)
        sounds = {"knock": buzz(3000) * 4, "rustle": buzz(3000) * 10, "words": h.voice.say("das linke Fenster")}
        await hear(h.ear.feed, silence(300), *(sounds.get(p) or silence(p) for p in parts), silence(1000))
        return len(seconds), without_the_voice(h.log)

    said = [("aside", "das linke Fenster", False)]
    assert asyncio.run(go("knock", 300, "words")) == asyncio.run(go("words", 300, "knock")) == (1, said)
    assert asyncio.run(go("rustle", 300, "words")) == (2, said)  # what it was is known only from a look
    assert asyncio.run(go("knock")) == (0, [])


def test_soft_words_are_not_lost_though_each_of_them_is_too_short_for_a_look():
    async def go(*parts):
        h = an_ear_beside_a_request()

        async def transcribe(pcm, rate):
            return f"{len(pcm) / 2 / rate:.0f} s"

        h.voice.transcribe = transcribe
        sounds = {"soft": buzz(900) * 4, "clear": buzz(700) * 24}
        await hear(h.ear.feed, silence(300), *(sounds[p] + silence(300) for p in parts), silence(1000))
        return h.log

    assert asyncio.run(go("soft")) == []  # that was a knock
    assert asyncio.run(go("soft", "soft", "soft")) == [HEARD, ("aside", "2 s", False), SILENT]
    assert asyncio.run(go("clear")) == [HEARD, ("aside", "1 s", False), SILENT]
    assert asyncio.run(go("clear", "soft", "soft", "soft")) == [HEARD, ("aside", "3 s", False), SILENT]
    assert asyncio.run(go("soft", "soft", "soft", "clear")) == [HEARD, ("aside", "3 s", False), SILENT]


@pytest.mark.parametrize("said", ["Okay super danke", "ja", "Ja genau", "mhm okay"])
def test_agreement_goes_nowhere(said):
    assert without_the_voice(beside(said, 1000)) == []


def test_whoever_has_the_ear_can_want_agreement_too():
    assert beside("okay", 1000, idle=lambda words: False) == [("aside", "okay", False)]


@pytest.mark.parametrize("made_of_it", ["", "[cough]", "Mm-hmm."])
def test_a_noise_beside_a_request_is_nothing(made_of_it):
    async def go():
        h = an_ear_beside_a_request()

        async def transcribe(pcm, rate):
            return made_of_it

        h.voice.transcribe = transcribe
        return await h.hear(300, "x y z", 1000)

    assert asyncio.run(go()) == [HEARD, SILENT]


def test_with_the_name_everything_is_as_it_always_is_and_as_fast():
    for parts in (
        ("Hyprfall öffne Firefox", 1000),
        ("Hyprfall öffne Moodle", 390, "und logge dich ein", 1000),
        ("Hyprfall", 900, "öffne Firefox", 1000),
        ("Hyprfall scroll runter", 420),
    ):
        quick = {"quick": lambda words: words == "scroll runter", "pause_ms": 700}
        assert without_the_voice(beside(*parts, **quick)) == listen(*parts, **quick)


def test_who_has_called_is_no_voice_beside_the_request_any_more():
    assert beside("Hyprfall öffne Firefox", 300)[:3] == [HEARD, "called", SILENT]
    assert HEARD not in beside("und jetzt Physik", 1000, opened=5)  # for us from the first sound on


@pytest.mark.parametrize("before", ["das ist so", "danach öffnest du dann bitte noch die Physik"])
def test_what_came_before_the_name_is_passed_on_first(before):
    """It may have been to somebody else, or half of what they want."""
    log = beside(before, 300, "Hyprfall und dann Mathe", 1000)
    assert log[:3] == [HEARD, "called", SILENT]
    assert log[-2:] == [("aside", before, False), ("said", "und dann Mathe", True)]
    log = beside(before, 300, "Hyprfall und dann Mathe", 1000, aside=lambda: False)
    assert log[-1] == ("said", "und dann Mathe", True) and not [e for e in log if e[0] == "aside"]


@pytest.mark.parametrize("before", ["okay", "ja genau"])
def test_agreement_before_the_name_goes_nowhere_either(before):
    log = beside(before, 300, "Hyprfall und dann Mathe", 1000)
    assert log[-1] == ("said", "und dann Mathe", True) and not [e for e in log if e[0] == "aside"]


def test_what_came_before_the_name_costs_no_time():
    async def go(*parts):
        h = an_ear_beside_a_request()
        slowly(h, 6)
        return await h.hear(300, *parts)

    def silent_until_said(*parts):
        times = range(690, 1200, 30)
        return next(ms for ms in times if ("said", "und Mathe", True) in asyncio.run(go(*parts, ms)))

    before = "danach öffnest du dann bitte noch die Physik", 300
    assert silent_until_said(*before, "Hyprfall und Mathe") == silent_until_said("Hyprfall und Mathe")

    async def stop():
        h = an_ear_beside_a_request()
        write = h.voice.transcribe

        async def transcribe(pcm, rate):
            if len(pcm) / 2 / rate > 2:
                await asyncio.sleep(3600)
            return await write(pcm, rate)

        h.voice.transcribe = transcribe
        return (await h.hear(300, "das ist doch alles ganz falsch so wie das da", 300, "Hyprfall stopp", 420))[-1]

    assert asyncio.run(stop()) == ("said", "stopp", True)


def test_what_seemed_a_stop_and_is_none_takes_along_what_came_before_it():
    log = without_the_voice(beside("das linke Fenster", 300, "stopp", 180, "den Timer", 1000))
    assert log[0] == "called" and log[-2:] == ["nothing", ("aside", "das linke Fenster stopp den Timer", False)]


def test_whether_what_is_being_said_has_the_name_in_it():
    async def go(*parts):
        h = an_ear_beside_a_request()
        await h.hear(300, *parts)
        return h.ear.named

    assert asyncio.run(go("Hyprfall das linke und dann noch das rechte bitte"))  # without a pause
    assert asyncio.run(go("nein Hyprfall das andere", 180))
    assert asyncio.run(go("das linke", 300, "mach das Hyprfall", 300, "und dann noch", 180))
    assert not asyncio.run(go("nein das linke", 180))
    assert not asyncio.run(go("Hyprfall das linke", 1000))  # that is over


def test_a_correction_counts_at_once():
    log = beside("nein nicht das andere", 300)
    assert log[:3] == [HEARD, "called", SILENT]
    assert beside("nein nicht das andere", 1000)[-1] == ("said", "nein nicht das andere", False)


def test_a_correction_holds_with_its_first_word_even_if_they_go_on_and_on():
    at_once = "nein um", 60, "neun"  # 0.8 seconds, and there is more to come
    assert beside(*at_once) == [HEARD, "called", SILENT]
    assert beside("das linke Fenster", 300, *at_once)[-2:] == ["called", SILENT]
    assert beside("Hyprfall um", 60, "neun") == [HEARD, "called", SILENT]
    assert beside("und dann um", 60, "neun") == [HEARD]
    assert beside(*at_once, crowd=True) == beside(*at_once, aside=lambda: False) == []
    long = "nein um neun Uhr ist es doch wirklich viel besser als um zehn"
    assert without_the_voice(beside(long, 1000)) == ["called", "pause", ("early", long, False), ("said", long, False)]


@pytest.mark.parametrize("half", ["No.", "Free fall", "Stop"])
@pytest.mark.parametrize("words", ["w1 w2 w3 w4 w5 w6 w7 w8 w9", "w1 w2 w3"])
def test_half_a_word_holds_only_until_more_is_known(half, words):
    async def go():
        h = an_ear_beside_a_request()
        looks = iter([half])

        async def transcribe(pcm, rate):
            return next(looks, "Nobody knows where that is")

        h.voice.transcribe = transcribe
        log = list(await h.hear(300, words, 180))
        return log, await h.hear(1000), h.ear.named

    log, all_of_it, named = asyncio.run(go())
    assert log == [HEARD, "called", SILENT, "nothing", HEARD] and not named
    assert all_of_it[5:] == [("aside", "Nobody knows where that is", False), SILENT]


def test_who_must_not_be_heard_now_is_dropped_with_the_first_word():
    async def go():
        h = an_ear_beside_a_request()
        h.ear._on_called = h.ear.forget  # the screen is locked
        return await h.hear(300, "nein um", 60, "neun")

    assert asyncio.run(go()) == [HEARD, SILENT]


def test_a_correction_after_a_pause_takes_what_came_before_with_it():
    log = without_the_voice(beside("das linke Fenster", 300, "nein das rechte", 1000))
    assert log[0] == "called" and log[-1] == ("said", "das linke Fenster nein das rechte", False)
    log = beside("das linke Fenster", 300, "nein das rechte", 1000, aside=lambda: False)
    assert log[-1] == ("said", "nein das rechte", False)


def test_a_correction_that_becomes_text_only_after_its_end_is_one_too():
    async def go():
        h = an_ear_beside_a_request()
        await h.hear(300, "das linke Fenster", 300)
        slowly(h, 40)
        return await h.hear("nein das rechte", 3000)

    assert asyncio.run(go()) == [HEARD, ("said", "das linke Fenster nein das rechte", False), SILENT]


def test_a_stop_after_something_else_is_only_a_stop():
    assert beside("das ist so", 300, "stopp", 1000)[-1] == ("said", "stopp", False)
    assert beside("nein, das nicht.", 300, "stopp", 420, pause_ms=1500)[-1] == ("said", "stopp", False)
    assert beside("was machst du da, stopp", 420, pause_ms=1500)[-1] == ("said", "stopp", False)
    assert beside("und dann sagt der Mann neben mir auf einmal, stopp", 1000)[1][0] == "aside"


@pytest.mark.parametrize(
    "parts, stop",
    [
        (["das ist falsch, Hyprfall, stopp"], "stopp"),
        (["stopp, Hyprfall!"], "stopp"),
        (["es reicht, Friefall"], "es reicht"),
        (["wir machen dann doch lieber das andere Fenster, Hyprfall, stopp"], "stopp"),  # after the first look
        (["es reicht jetzt", 300, "Hyprfall"], "es reicht jetzt"),
        (["Hyprfall, mach das zu, nein, Hyprfall, stopp"], "stopp"),
    ],
)
def test_a_stop_with_the_name_somewhere_else_is_said_to_hyprfall(parts, stop):
    log = beside(*parts, 1100)
    assert log[-1] == ("said", stop, True) or log[-2:] == [("said", stop, True), SILENT]
    assert not [e for e in log if e[0] == "aside"]


def test_the_name_in_the_middle_of_something_else_changes_nothing():
    said = "mach es, Hyprfall, das andere"
    assert beside(said, 1000) == [HEARD, ("aside", said, False), SILENT]


@pytest.mark.parametrize("before", ["das andere Fenster", "danach öffnest du dann bitte noch die Physik"])
@pytest.mark.parametrize("after", [["Hyprfall"], ["Hyprfall bitte"], ["Hyprfall", 300, "bitte danke"]])
def test_what_they_want_may_come_before_the_name(before, after):
    """Then the name does not make it surely theirs: they may have spoken to
    somebody else and call hyprfall now."""
    log = beside(before, 300, *after, 1000)
    every = " ".join([before, *(p for p in after if isinstance(p, str))])
    assert log[-2:] == ["nothing", ("aside", every, False)] and not [e for e in log if e[0] == "early"]
    assert beside(*after, 1000)[-1] == ("said", " ".join(every.split()[len(before.split()) + 1 :]), True)


def test_whoever_only_wants_it_to_stop_does_not_wait_long():
    slow = {"pause_ms": 1500}
    assert beside("hör sofort auf", 420, **slow)[-1] == ("said", "hör sofort auf", False)
    assert beside("Hyprfall es reicht", 420, **slow)[-1] == ("said", "es reicht", True)
    assert beside("das ist falsch, Hyprfall, stopp", 420, **slow)[-1] == ("said", "stopp", True)
    assert beside("hör sofort auf", 420, aside=lambda: False, **slow)[-1][0] == "said"  # there is a question to answer
    assert beside("lass das", 420, **slow)[-1][0] == "early"  # without the name that may be anything
    assert listen("Hyprfall es reicht", 420, **slow)[-1][0] == "early"  # and there is nothing to stop


def test_an_aside_starts_nothing_ahead_even_if_text_takes_long():
    async def go():
        h = an_ear_beside_a_request()
        slowly(h, 6)  # 240 ms of silence are over before that
        return await h.hear(300, "das linke Fenster", 330, "und dann noch eins", 1000)

    assert not [e for e in asyncio.run(go()) if e == "pause" or e[0] == "early"]


def test_whether_it_is_wanted_is_asked_when_somebody_begins_to_speak():
    runs = iter([True, False])  # the request ends while they speak
    log = beside("das linke Fenster", 300, "und das rechte", 1000, "noch etwas", 1000, aside=lambda: next(runs))
    assert log == [HEARD, ("aside", "das linke Fenster und das rechte", False), SILENT]


# --- beside a request, among other people


def test_among_people_who_talk_a_correction_may_be_anybodys():
    assert beside("nein nicht das", 1000, crowd=True) == [("aside", "nein nicht das", True)]
    assert beside("stopp mal", 1000, crowd=True)[-1] == ("said", "stopp mal", False)
    assert beside("Hyprfall nein", 1000, crowd=True)[-1] == ("said", "nein", True)


def test_among_people_who_talk_what_came_before_the_name_may_be_anybodys(monkeypatch):
    before = ("aside", "das linke Fenster", True)
    assert beside("das linke Fenster", 300, "Hyprfall", 1000, crowd=True)[-2:] == [before, ("said", "", True)]
    assert beside("das linke Fenster", 300, "Hyprfall bitte", 1000, crowd=True)[-2:] == [
        before,
        ("said", "bitte", True),
    ]
    assert beside("es reicht", 300, "Hyprfall", 1000, crowd=True)[-1] == ("said", "es reicht", True)
    monkeypatch.setattr(listening, "TALK_S", 1.5)
    log = beside("und so geht der Film immer weiter", 300, "Hyprfall das linke", 1000, crowd=True)
    assert log[-1] == ("said", "das linke", True) and not [e for e in log if e[0] == "aside"]


def test_somebody_who_adds_things_is_no_crowd():
    async def go():
        h = an_ear_beside_a_request()
        for n in range(listening.OTHERS + 2):
            await h.hear(300, f"und w{n}", 300, f"mit w{n}", 1000)
        asides = [e for e in h.log if e[0] == "aside"]
        h.ear.for_others()  # Claude says so
        await h.hear("das war so", 1000)
        h.ear.for_us()
        return asides, await h.hear("das linke", 1000)

    asides, log = asyncio.run(go())
    assert len(asides) == listening.OTHERS + 2 and not any(crowded for _, _, crowded in asides)
    assert log[-4:] == [("aside", "das war so", True), HEARD, ("aside", "das linke", False), SILENT]


def test_a_film_beside_a_request_is_not_written_down(monkeypatch):
    now = SimpleNamespace(s=0.0)
    monkeypatch.setattr(listening, "time", SimpleNamespace(monotonic=lambda: now.s))
    monkeypatch.setattr(listening, "TALK_S", 2.5)
    film = " ".join(f"w{n % 25}" for n in range(40))  # 10 seconds

    async def go():
        h = an_ear_beside_a_request()
        seconds = seconds_written(h)
        h.ear.for_others()
        for now.s in (30, 60, 90, 120):  # so it stays a crowd for as long as it runs
            await h.hear(300, film, 1000)
        assert not h.log and max(seconds) < 2.5
        await h.hear("das linke", 1000)
        now.s = 200
        return await h.hear(film, 1000)

    assert asyncio.run(go()) == [("aside", "das linke", True), HEARD, ("aside", film, False), SILENT]


# --- beside a request, and something comes in between


def test_a_voice_that_is_dropped_is_over():
    async def go(drop, *parts):
        h = an_ear_beside_a_request()
        await h.hear(300, "das linke Fenster", *parts)
        drop(h.ear)
        return await h.hear(1500)

    assert asyncio.run(go(Ear.forget)) == asyncio.run(go(Ear.forget, 400)) == [HEARD, SILENT]
    assert asyncio.run(go(Ear.record)) == [HEARD, SILENT]


@pytest.mark.parametrize("chunks_later", range(4))
def test_a_voice_that_is_dropped_right_after_its_last_word_is_over_too(chunks_later):
    """Its words were just about to become text."""

    async def go():
        h = an_ear_beside_a_request()
        slowly(h, 3)
        await h.hear(300, "das linke Fenster", 300, "und das rechte", 600)
        while h.ear._now is not None:
            h.ear.feed(silence(30))
        for _ in range(chunks_later):
            await asyncio.sleep(0)
        h.ear.forget()
        return await h.hear(300)

    assert asyncio.run(go()) == [HEARD, SILENT]


@pytest.mark.parametrize("said, called", [("das linke", False), ("nein das linke", True), ("Hyprfall das linke", True)])
def test_speech_to_text_that_fails_leaves_nothing_hanging(said, called):
    async def go(works):
        h = an_ear_beside_a_request()
        write, times = h.voice.transcribe, iter(range(works))

        async def transcribe(pcm, rate):
            if next(times, None) is None:
                raise RuntimeError("no memory")
            return await write(pcm, rate)

        h.voice.transcribe = transcribe
        return await h.hear(300, said, 180, "und noch viel mehr", 1000)

    assert asyncio.run(go(works=0)) == [HEARD, "nothing", SILENT]
    assert asyncio.run(go(works=1)) == ([HEARD, "called", SILENT, "nothing"] if called else [HEARD, "nothing", SILENT])
    then = [HEARD, "called", SILENT, "pause", "nothing"] if called else [HEARD, "nothing", SILENT]
    assert asyncio.run(go(works=2)) == then


def test_what_came_before_the_name_and_cannot_become_text_leaves_nothing_hanging():
    async def go(drop):
        h = an_ear_beside_a_request()
        write = h.voice.transcribe

        async def transcribe(pcm, rate):
            if len(pcm) / 2 / rate > 2:
                if not drop:
                    raise RuntimeError("no memory")
                await asyncio.sleep(3600)
            return await write(pcm, rate)

        h.voice.transcribe = transcribe
        await h.hear(300, "danach öffnest du dann bitte noch die Physik", 300, "Hyprfall und Mathe", 1000)
        if drop:
            h.ear.forget()
        await h.hear(300)
        return h.log[-1], len(h.ear._tasks)

    assert asyncio.run(go(drop=False)) == ("nothing", 0)
    assert asyncio.run(go(drop=True)) == (("early", "und Mathe", True), 0)


def test_somebody_who_goes_on_while_the_last_words_become_text_is_one_voice():
    async def go():
        h = an_ear_beside_a_request()
        slowly(h, 40)  # 1.2 seconds
        return await h.hear(300, "das linke Fenster bitte", 750, "und das rechte auch", 3000)

    assert asyncio.run(go()) == [
        HEARD,
        ("aside", "das linke Fenster bitte", False),
        ("aside", "und das rechte auch", False),
        SILENT,
    ]


@pytest.mark.parametrize("seed", range(6))
def test_whatever_happens_every_call_has_an_end_and_every_voice(seed):
    """Else a request would be on hold for ever, or the bar would go on
    looking as if somebody spoke."""
    pytest.importorskip("numpy")
    rng = random.Random(seed)
    sayings = (
        "Hyprfall",
        "Hyprfall das linke",
        "nein das rechte",
        "und Physik",
        "stopp, Hyprfall",
        "stopp",
        "okay",
        "",
    )

    async def go():
        h = an_ear_beside_a_request(aside=lambda: rng.random() < 0.8)

        async def transcribe(pcm, rate):
            for _ in range(rng.choice((0, 2, 8, 30))):
                await asyncio.sleep(0)
            if rng.random() < 0.1:
                raise RuntimeError("no memory")
            return rng.choice(sayings)

        h.voice.transcribe = transcribe
        for _ in range(40):
            await h.hear(rng.choice(("eins", "eins zwei drei", 60, 150, 270, 400, 800)))
            if (what := rng.random()) < 0.08:
                h.ear.forget()
                h.log.append("forget")
            elif what < 0.16:
                h.ear.open_for(5)
            elif what < 0.2:
                h.ear.for_others()
            elif what < 0.25:
                h.ear.for_us()
        return await h.hear(3000)

    log, on_hold = asyncio.run(go()), 0
    for e in log:
        if e == "called":
            on_hold += 1
        elif e == "forget":
            on_hold = 0
        elif e == "nothing" or e[0] == "said":
            on_hold = max(0, on_hold - 1)
    assert not on_hold and "called" in log
    assert [e for e in log if e in (HEARD, SILENT)] == [HEARD, SILENT] * log.count(HEARD)


# --- a voice, or something else


def fan(ms, level=3000, seed=1):
    """A steady rush, strongest in the low tones, as a closed laptop hears itself."""
    rng, out, low = random.Random(seed), array.array("h"), 0.0
    for _ in range(RATE * ms // 1000):
        low = 0.7 * low + 0.3 * rng.gauss(0, 1)
        out.append(round(max(-32768, min(32767, low * level * 2.38))))
    return out.tobytes()


def over(sound, other, at_ms=0):
    """Both at once, `other` beginning at `at_ms`."""
    out, start = array.array("h", sound), RATE * at_ms // 1000
    for i, v in enumerate(array.array("h", other)):
        out[start + i] = max(-32768, min(32767, out[start + i] + v))
    return out.tobytes()


def clatter(ms):
    """Somebody types, about seven keys a second."""
    rng, out = random.Random(2), array.array("h", bytes(RATE * ms // 1000 * 2))
    for start in range(300, ms - 100, 140):
        for i in range(RATE // 100):
            out[RATE * start // 1000 + i] = round(rng.gauss(0, 1) * 9000 * 0.97**i)
    return out.tobytes()


def stands_out(pcm):
    pytest.importorskip("numpy")
    v = voice.Voice(RATE)
    return [v(pcm[i : i + CHUNK]) for i in range(0, len(pcm) - CHUNK + 1, CHUNK)]


def heard_in(pcm):
    """What an ear in that room makes of it, and the seconds it had written down."""

    async def go():
        h = Heard()

        async def transcribe(sound, rate):
            h.voice.heard_s += len(sound) / 2 / rate
            return "Hyprfall, scroll down"

        h.voice.transcribe = transcribe
        await hear(h.ear.feed, pcm)
        return h

    h = asyncio.run(go())
    return h.log, h.voice.heard_s


def test_a_voice_no_louder_than_the_fan_is_heard_and_its_end_too():
    spoken = b"".join(buzz(hz, 3000) * 8 for hz in (300, 520, 410, 700, 350))  # 1.2 s
    log, _ = heard_in(over(fan(6000), spoken, 3000))
    assert log[-1] == ("said", "scroll down", True) and log.count("called") == 1


def test_a_fan_and_somebody_typing_are_nobody():
    assert all(heard_in(fan(3000, seed=n)) == ([], 0) for n in range(12))  # nor when it is switched on
    assert heard_in(over(fan(8000, 300), clatter(7000), 500)) == ([], 0)


def test_a_new_steady_sound_soon_belongs_to_the_room():
    above = stands_out(fan(1500, 200) + fan(6000, 4000, seed=3))
    assert max(above[52:60]) > voice.SPEAKS_DB and max(above[-60:]) < voice.SOUNDS_DB


def test_a_microphone_that_sends_zeros_between_words_is_fine():
    above = stands_out(bytes(CHUNK) * 40 + buzz(400) * 8 + bytes(CHUNK) * 40)
    assert max(above[:40] + above[-30:]) == 0 and min(above[42:47]) > 10


def test_every_microphone_comes_out_equally_loud_after_a_moment_of_silence():
    pytest.importorskip("numpy")

    def loudness(pcm):
        pcm = voice.for_text(pcm, RATE)
        assert not any(pcm[: CHUNK * 10])
        samples = array.array("h", pcm[CHUNK * 10 :][: CHUNK * 40])
        return (sum(v * v for v in samples) / len(samples)) ** 0.5

    soft = loudness(buzz(400, 60) * 40)
    assert loudness(buzz(400, 20_000) * 40) == pytest.approx(soft, rel=0.03)
    assert loudness(buzz(400, 60) * 40 + buzz(900, 30_000)) == pytest.approx(soft, rel=0.03)  # one bang
    assert voice.for_text(b"\1\0", RATE) == b"\1\0"


# --- at once


@pytest.fixture
def desk(monkeypatch):
    front = {"class": "helium"}
    apps = {
        "helium": App("helium", "Helium", ("helium",)),
        "discord": App("discord", "Discord", ("discord",)),
        "firefox": App("firefox", "Firefox", ("firefox", "webbrowser")),
    }
    monkeypatch.setattr(q, "_front_class", lambda: front["class"])
    monkeypatch.setattr(q, "installed_apps", lambda: apps)
    monkeypatch.setattr(q, "folder_of", lambda name: name if name == "downloads" else None)
    monkeypatch.setattr(q.shutil, "which", lambda name: name if name == "wpctl" else None)
    return front


@pytest.mark.parametrize(
    "said, runs",
    [
        ("Öffne Firefox.", 'open "Firefox"'),
        ("Öffne bitte Discord!", 'open "Discord"'),
        ("Mach Discord auf", 'open "Discord"'),
        ("öffne die Downloads", 'open "downloads"'),
        ("Geh auf youtube.com", 'open "youtube.com"'),
        ("Scroll ein bisschen nach unten.", "down"),
        ("scroll up", "up"),
        ("Neuer Tab", "press ctrl+t"),
        ("Zurück", "press alt+left"),
        ("Kannst du das kopieren?", None),
        ("Kopieren", "press ctrl+c"),
        ("lauter", "wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 8%+"),
        ("Musik pausieren", None),  # nothing here that could do it: Claude finds the button
        ("Öffne die Rechnung von gestern", None),
        ("Öffne Firefox und geh auf Google", None),
        ("Geh auf die Moodle-Seite und logge dich ein", None),
        ("Öffne den Browser", None),
        ("", None),
    ],
)
def test_plain_requests_run_at_once_and_all_others_go_to_claude(desk, said, runs):
    found = q.quick(said)
    assert (found.what if found else None) == runs


def test_browser_keys_are_not_for_other_windows(desk):
    desk["class"] = "kitty"
    assert q.quick("zurück") is None and q.quick("kopieren") is None  # Ctrl+C would end a program there
    assert q.quick("scroll runter").what == "down"


def test_a_well_known_page_opens_at_once_unless_there_is_an_app_of_that_name(desk):
    assert (
        q.quick("Öffne YouTube").what == 'open "youtube.com"' and q.quick("geh auf GitHub").what == 'open "github.com"'
    )
    assert q.quick("öffne das YouTube Video") is None and q.quick("suche auf YouTube nach Katzen") is None
    assert all(q.quick(said) is None for said in ("wechsle zu YouTube", "zeig mir GitHub", "switch to YouTube"))
