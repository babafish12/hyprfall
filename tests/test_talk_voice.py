"""`freefall talk`, what it hears: a voice in all the other sounds, the name,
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
    from freefall.talk import listen as listening
    from freefall.talk import quick as q
    from freefall.talk import voice
    from freefall.talk.listen import Ear, after_name


# --- the name


@pytest.mark.parametrize(
    "said",
    [
        "Freefall, öffne Firefox",
        "Free Fall öffne Firefox",
        "Freifall, öffne Firefox",
        "Free fall. Öffne Firefox",
        "Hey Freefall öffne Firefox",
        "Also, Frefall, öffne Firefox",
        "Friefoll, öffne Firefox",
        "Freeform öffne Firefox",
        "Three fall öffne Firefox",
    ],
)
def test_the_name_is_known_however_it_is_written(said):
    assert after_name(said, ["Freefall"]).lower() == "öffne firefox"
    assert after_name("Freefall?", ["Freefall"]) == ""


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
        "Er sagte Freefall",  # not at the beginning
        "",
    ],
)
def test_other_words_are_not_the_name(said):
    assert after_name(said, ["Freefall"]) is None


def test_any_name_and_how_it_is_misheard():
    assert after_name("Jarwis mach Musik an", ["Jarvis"]) == "mach Musik an"
    assert after_name("Klod, hallo", ["Claude"]) is None
    assert after_name("Klod, hallo", ["Claude", "Klod"]) == "hallo"  # learned


# --- the ear


class Heard:
    """An ear and what it reported, in order."""

    def __init__(self, names=("Freefall",), **more):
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


def test_the_name_and_a_request_in_one_breath():
    assert listen("Freefall öffne Firefox", 1000) == [
        "called",
        "pause",
        ("early", "öffne Firefox", True),
        ("said", "öffne Firefox", True),
    ]


def test_somebody_who_goes_on_after_a_pause_is_heard_out():
    log = listen("Freefall öffne Moodle", 390, "und logge dich ein", 1000)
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
    log = listen("das ist so", 300, "Freefall scroll runter", 1000)
    assert log[:2] == ["called", "pause"] and log[-1] == ("said", "scroll runter", True)


def test_after_an_answer_the_name_is_not_needed_for_a_while():
    assert listen("und jetzt Physik", 1000, opened=5)[-1] == ("said", "und jetzt Physik", False)
    assert listen("und jetzt Physik", 1000, opened=1e-9) == []


def test_the_name_may_be_said_all_the_same():
    assert listen("Freefall und jetzt Physik", 1000, opened=5)[-1] == ("said", "und jetzt Physik", True)
    assert listen("Freefall", 1000, opened=5)[-1] == ("said", "", True)


def test_only_the_name_leaves_it_listening():
    log = listen("Freefall", 900, "öffne Firefox", 1000)
    assert ("said", "", True) in log and log[-1] == ("said", "öffne Firefox", False)


def test_a_stop_counts_without_the_name_while_something_runs():
    assert listen("stopp", 1000) == []
    assert listen("stopp", 1000, bare=lambda words: words == "stopp")[-1] == ("said", "stopp", False)


def test_a_whole_command_does_not_wait_for_more():
    log = listen("Freefall scroll runter", 420, pause_ms=1500, quick=lambda words: words == "scroll runter")
    assert log[-1] == ("said", "scroll runter", True)
    assert listen("Freefall öffne etwas", 420, pause_ms=1500)[-1][0] == "early"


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
        write = h.voice.transcribe

        async def transcribe(pcm, rate):
            for _ in range(takes):
                await asyncio.sleep(0)
            return await write(pcm, rate)

        h.voice.transcribe = transcribe
        sound, then = silence(300) + h.voice.say("Freefall öffne Firefox") + silence(1200), None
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
    assert listen("Freefall", 150, "öffne Firefox", 1000) == [
        "called",
        "pause",
        ("early", "öffne Firefox", True),
        ("said", "öffne Firefox", True),
    ]


def test_next_to_people_who_talk_only_their_pauses_are_looked_at():
    async def go():
        h, looks = Heard(), []
        write = h.voice.transcribe

        async def transcribe(pcm, rate):
            looks.append(len(pcm))
            return await write(pcm, rate)

        h.voice.transcribe = transcribe

        async def looks_at(*parts):
            before = len(looks)
            await h.hear(*parts)
            return len(looks) - before

        at_first = await looks_at(300, "eins", 150, "zwei", 150, "drei", 300)
        await h.hear(*(p for n in range(listening.OTHERS) for p in (f"w{n}", 300)))
        later = await looks_at("eins", 150, "zwei", 150, "drei", 300)
        return at_first, later, await h.hear("Freefall scroll runter", 1000)

    at_first, later, log = asyncio.run(go())
    assert (at_first, later) == (3, 1)
    assert log[-1] == ("said", "scroll runter", True)


def test_what_begins_almost_like_the_name_gets_a_longer_look():
    async def go(first):
        h = Heard()

        async def transcribe(pcm, rate):
            return first if len(pcm) / 2 / rate < 2.5 else "Freefall, scroll down"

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
        await h.hear(300, "Freefall öffne Firefox", 300)
        h.ear.forget()
        return await h.hear(1000)

    assert not [e for e in asyncio.run(go()) if e[0] == "said"]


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
            return "Freefall, scroll down"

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
