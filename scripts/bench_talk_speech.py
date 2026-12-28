"""What it costs `hyprfall talk` to listen all day, how fast it is and how well it hears.

    .venv/bin/python scripts/bench_talk_speech.py                  # everything, a minute per scene
    .venv/bin/python scripts/bench_talk_speech.py fan typing --seconds 30
    .venv/bin/python scripts/bench_talk_speech.py names            # only how often the name is understood
    PYTHONPATH=/other/checkout/src .venv/bin/python scripts/bench_talk_speech.py --label before

No microphone, no speakers, no network. The sound is made here (a room, a
fan, somebody typing, music) or spoken by espeak-ng, if that is installed, and
by the recordings in tests/fixtures/voice. It goes through the real ear
(talk/listen.py) and the real speech model (`parakeet:v3`, which has to be
installed), 30 ms at a time.

Two ways to run it:

  live   the scenes, as fast as in life, since a thread that waits by
         spinning costs only what it has the time to. Gives the processor
         time of this process, by thread, and what gets turned into text.
  names  many ways to call it, in quiet and in noise, faster than in life:
         the sound waits while something is turned into text, and the text
         arrives after as much sound as that took. Nothing else differs.

Clocks, from the last sound of the words to the ear's own reports:

  called  the name was understood (this one from the first sound of the name)
  early   all of the words are there, though they may go on
  said    it is sure that this was all

Every random choice comes from `--seed`, so two versions hear the same sound.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from freefall.audio import local_speech
from freefall.audio.utterance import is_stop
from freefall.talk import listen

ROOT = Path(__file__).resolve().parents[1]
RECORDED = ROOT / "tests" / "fixtures" / "voice"
RATE = 16_000
CHUNK_MS = 30
NAME = "Hyprfall"
VOICE_DB, ROOM_DB = -32.0, -74.0  # how loud somebody at the desk is, and a quiet room
PLAIN = ("scroll", "new tab", "stop")  # what would run at once, without waiting for more

# (espeak-ng voice, words a minute, pitch)
CALLERS = [
    ("en-us", 160, 45), ("en-us+f2", 150, 60), ("en-us+m3", 170, 40), ("en-us+f3", 165, 55),
    ("en-us+m7", 155, 35), ("en-gb-x-rp", 160, 50), ("en-gb-scotland", 165, 45), ("de+m3", 160, 45),
    ("de", 165, 50), ("de+f4", 170, 60),
]  # fmt: skip
SHORT = ["scroll down", "open Firefox", "new tab", "what time is it?", "close this window", "open the calendar"]
SHORT_DE = ["öffne Firefox", "wie spät ist es?", "mach das Fenster zu"]
LONG = [
    "go to the course page, log in with the saved password and open the second assignment",
    "answer Anna that I will be ten minutes late, and ask her to order a coffee for me",
    "look at this page and tell me when the next train to the city leaves, and how much it costs",
]
AROUND = [
    ("de", "Guten Abend, hier sind die Nachrichten. Morgen wird es im Norden regnen, im Süden bleibt es trocken."),
    ("fr", "Bonjour à tous. Aujourd'hui, nous allons parler de la cuisine, et surtout du pain et du fromage."),
    ("es", "La reunión empieza a las nueve. Después vamos a comer algo, si queda tiempo."),
    ("it", "Allora, domani andiamo al mare. Se fa bel tempo, restiamo fino a sera."),
    ("en-us", "And that is why the bridge was never finished. Nobody knows who paid for it, and nobody asked."),
    ("pl", "Dzień dobry. Dzisiaj będzie ciepło, ale wieczorem może padać deszcz."),
    ("nl", "We gaan straks naar de winkel. Heb je nog iets nodig, of heb je alles al?"),
    ("de+f4", "Das Buch lag auf dem Tisch. Von dort aus konnte man den Garten sehen, und dahinter den Fluss."),
]


# --- sound: arrays of numbers around -1 to 1


def db(value: float) -> float:
    return 10 ** (value / 20)


def loud(sound: np.ndarray) -> float:
    """How loud its loud moments are."""
    pieces = sound[: len(sound) // 160 * 160].reshape(-1, 160)
    return float(np.percentile(np.sqrt((pieces**2).mean(axis=1)), 90)) or 1e-9


def at_level(sound: np.ndarray, level_db: float) -> np.ndarray:
    return sound * (db(level_db) / loud(sound))


def shaped(rng, seconds: float, points: list[tuple[float, float]]) -> np.ndarray:
    """Noise with that spectrum: (Hz, dB) from low to high."""
    n = round(seconds * RATE)
    spectrum = np.fft.rfft(rng.normal(size=n))
    hz = np.fft.rfftfreq(n, 1 / RATE)
    spectrum *= 10 ** (np.interp(hz, [p[0] for p in points], [p[1] for p in points]) / 20)
    return np.fft.irfft(spectrum, n)


def room(rng, seconds: float) -> np.ndarray:
    """Nobody there: the microphone's own noise and a little hum."""
    noise = shaped(rng, seconds, [(0, -20), (80, 0), (1000, -6), (8000, -12)])
    t = np.arange(len(noise)) / RATE
    return at_level(noise + 0.4 * noise.std() * np.sin(2 * np.pi * 100 * t), ROOM_DB)


def fan(rng, seconds: float, level_db: float = -42.0) -> np.ndarray:
    """A laptop's fan, which is never quite steady and speeds up now and then."""
    rush = shaped(rng, seconds, [(0, -10), (120, 0), (600, -3), (2000, -12), (8000, -26)])
    t = np.arange(len(rush)) / RATE
    blades = sum(np.sin(2 * np.pi * hz * t + n) / (n + 1) for n, hz in enumerate((237, 474, 711)))
    knots = np.arange(0, seconds + 2, 0.5)
    sway = np.interp(t, knots, np.convolve(rng.normal(0, 1.6, len(knots) + 4), np.ones(5) / 5, "valid"))  # dB
    speed = 5 * (np.clip((t % 40) - 15, 0, 4) - np.clip((t % 40) - 30, 0, 4)) / 4  # 5 dB louder for a while
    return at_level(rush / rush.std() + 0.25 * blades, level_db) * 10 ** ((sway + speed) / 20)


def typing(rng, seconds: float, level_db: float = -30.0, keys: list[np.ndarray] = ()) -> np.ndarray:
    """Somebody types: each key goes down and comes up again, words have gaps."""
    out = np.zeros(round(seconds * RATE) + RATE)

    def click(length_ms, hz, sharp):
        n = RATE * length_ms // 1000
        t = np.arange(n) / RATE
        body = np.sin(2 * np.pi * hz * t + rng.uniform(0, 6)) * np.exp(-t * 1000 / (length_ms / 5))
        return body + sharp * rng.normal(size=n) * np.exp(-t * 1000 / (length_ms / 12))

    def add(at, sound):
        i = round(at * RATE)
        out[i : i + len(sound)] += sound[: max(0, len(out) - i)]

    now = 0.5
    while now < seconds:
        for _ in range(rng.integers(2, 11)):
            hard = db(rng.normal(0, 2.5))
            if keys:
                add(now, hard * keys[rng.integers(len(keys))])
            else:
                add(now, hard * click(45, rng.uniform(140, 420), 1.3))
                add(now + rng.uniform(0.06, 0.11), 0.35 * hard * click(25, rng.uniform(500, 1500), 1.0))
            now += max(0.05, rng.normal(0.155, 0.045))
        now += rng.choice([0.12, 0.25, 0.6, 1.8], p=[0.5, 0.3, 0.15, 0.05])
    return at_level(out[: round(seconds * RATE)], level_db)


def music(rng, seconds: float, level_db: float = -36.0) -> np.ndarray:
    """Chords, a tune and a beat."""
    n = round(seconds * RATE)
    out, t = np.zeros(n + 2 * RATE), np.arange(2 * RATE) / RATE

    def note(hz, long):
        wave_ = sum(np.sin(2 * np.pi * hz * k * t + 4 * np.sin(2 * np.pi * 5 * t) / k) / k**1.4 for k in range(1, 9))
        return wave_ * np.minimum(1, t / 0.01) * np.exp(-t / long)

    chords = [(220, 262, 330), (175, 220, 262), (131, 165, 196), (196, 247, 294)]
    beat = 60 / 104
    for b in range(int(seconds / beat)):
        i = round(b * beat * RATE)
        if b % 4 == 0:
            for hz in chords[b // 4 % 4]:
                out[i : i + len(t)] += 0.5 * note(hz, 1.2)
        out[i : i + len(t)] += 0.8 * note(rng.choice([440, 494, 523, 587, 659]), 0.25)
        kick = np.sin(2 * np.pi * 55 * t) * np.exp(-t / 0.09)
        hat = rng.normal(size=len(t)) * np.exp(-t / 0.02)
        out[i : i + len(t)] += 1.6 * kick if b % 2 == 0 else 0.6 * hat
    return at_level(out[:n], level_db)


def in_a_room(rng, sound: np.ndarray) -> np.ndarray:
    """The same words from half a metre away: a soft echo, gone within 0.3 s."""
    n = RATE * 3 // 10
    echo = rng.normal(size=n) * np.exp(-np.arange(n) / RATE / 0.045) * 0.02
    echo[0] = 1.0
    size = 2 ** (len(sound) + n).bit_length()
    return np.fft.irfft(np.fft.rfft(sound, size) * np.fft.rfft(echo, size), size)[: len(sound) + n]


def at_rate(sound: np.ndarray, rate: int) -> np.ndarray:
    n = round(len(sound) * RATE / rate)
    return np.fft.irfft(np.fft.rfft(sound)[: n // 2 + 1], n) * n / len(sound)


def recorded(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2:
            raise SystemExit(f"{path}: wanted 16 bit")
        sound = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels()).mean(axis=1) / 32768
        return sound if w.getframerate() == RATE else at_rate(sound, w.getframerate())


def recorded_keys(folder: Path) -> list[np.ndarray]:
    """One key per file, all of them equally loud."""
    keys = [recorded(path) for path in sorted(folder.glob("*.wav"))]
    return [key / np.abs(key).max() for key in keys if len(key) and np.abs(key).max() > 1e-3]


class Espeak:
    """Words as sound, from espeak-ng (the program itself, never the speakers)."""

    def __init__(self) -> None:
        self.program = os.environ.get("ESPEAK_NG") or shutil.which("espeak-ng")
        self._folder = Path(tempfile.gettempdir()) / f"bench-talk-speech-{os.getuid()}"

    def __call__(self, voice: str, speed: int, pitch: int, text: str) -> np.ndarray:
        self._folder.mkdir(mode=0o700, exist_ok=True)
        kept = self._folder / (re.sub(r"\W+", "_", f"{voice}_{speed}_{pitch}_{text}")[:180] + ".npy")
        if kept.exists():
            return np.load(kept)
        argv = [self.program, "-v", voice, "-s", str(speed), "-p", str(pitch), "--stdout", text]
        raw = subprocess.run(argv, capture_output=True, check=True).stdout
        rate, at = int.from_bytes(raw[24:28], "little"), raw.index(b"data") + 8
        sound = at_rate(np.frombuffer(raw[at : at + (len(raw) - at) // 2 * 2], "<i2") / 32768, rate)
        voiced = np.flatnonzero(np.abs(sound) > 0.02 * np.abs(sound).max())
        sound = sound[voiced[0] : voiced[-1] + 1]
        np.save(kept, sound)
        return sound


# --- a scene: sound, and what is said to hyprfall in it


@dataclass
class Said:
    words: str  # after the name
    begins: float  # seconds into the scene
    ends: float


@dataclass
class Scene:
    sound: np.ndarray
    said: list[Said] = field(default_factory=list)

    def add(self, at: float, sound: np.ndarray) -> None:
        i = round(at * RATE)
        self.sound[i : i + len(sound)] += sound[: max(0, len(self.sound) - i)]

    def pcm(self) -> bytes:
        return np.clip(np.rint(self.sound * 32768), -32768, 32767).astype("<i2").tobytes()


def talk(rng, espeak, seconds: float, level_db: float) -> np.ndarray:
    """People who talk to each other, or a film: never the name."""
    out, now = np.zeros(round(seconds * RATE) + RATE), 0.3
    clips = [recorded(RECORDED / f"{n}.wav") for n in ("fr_open_type", "en_open_type", "ar_open_type", "en_fast")]
    if espeak.program:
        clips += [espeak(voice, int(rng.integers(145, 190)), 50, text) for voice, text in AROUND]
    order: list[int] = []
    while now < seconds:
        order = order or list(rng.permutation(len(clips)))
        sound = at_level(in_a_room(rng, clips[order.pop()]), level_db + rng.normal(0, 2))
        i = round(now * RATE)
        out[i : i + len(sound)] += sound[: max(0, len(out) - i)]
        now += len(sound) / RATE + rng.choice([0.1, 0.4, 0.9, 2.0])
    return out[: round(seconds * RATE)]


def calls(rng, espeak, scene: Scene, requests: list[tuple[tuple, str]], every: float | None = None) -> None:
    """The name and a request, again and again, for as long as the scene has room."""
    now = 1.5
    for (voice, speed, pitch), words in requests:
        sound = espeak(voice, speed, pitch, f"{NAME}, {words}")
        long = len(sound) / RATE
        if now + long + 2 > len(scene.sound) / RATE:
            return
        scene.add(now, at_level(in_a_room(rng, sound), VOICE_DB))
        scene.said.append(Said(words, now, now + long))
        now += long + (every or rng.uniform(2.2, 3.4))


def some_requests(rng, count: int) -> list[tuple[tuple, str]]:
    out = []
    for n in range(count):
        caller = CALLERS[n % len(CALLERS)]
        words = LONG[n // 4 % len(LONG)] if n % 4 == 3 else SHORT[int(rng.integers(len(SHORT)))]
        if caller[0].startswith("de"):
            words = SHORT_DE[int(rng.integers(len(SHORT_DE)))]
        out.append((caller, words))
    return out


SCENES = ("silence", "fan", "typing", "music", "talk", "requests", "requests+fan")


def make(name: str, seconds: float, seed: int, espeak: Espeak, keys: list[np.ndarray]) -> Scene:
    rng = np.random.default_rng([seed, SCENES.index(name)])
    scene = Scene(room(rng, seconds))
    if "fan" in name:
        scene.sound += fan(rng, seconds, -48.0 if "requests" in name else -42.0)
    if name == "typing":
        scene.sound += typing(rng, seconds, keys=keys)
    if name == "music":
        scene.sound += music(rng, seconds)
    if name == "talk":
        scene.sound += talk(rng, espeak, seconds, VOICE_DB - 8)
    if "requests" in name:
        calls(rng, espeak, scene, some_requests(rng, 40))
    return scene


# --- listening to it


class Listening:
    """The ear and the model, and what happened when. `at` is in seconds of sound."""

    def __init__(self, speech):
        self.speech = speech
        self.now = 0.0
        self.reports: list[tuple[float, str, str]] = []
        self.written: list[tuple[float, float, float]] = []  # when, how much sound, how long it took
        self._live = True
        self._running = 0
        self._due: list[tuple[float, asyncio.Event]] = []
        self.ear = listen.Ear(
            self,
            names=[NAME],
            rate=RATE,
            on_called=lambda: self._report("called"),
            on_early=lambda words, named: self._report("early", words),
            on_said=lambda words, named: self._report("said", words),
            on_nothing=lambda: self._report("nothing"),
            quick=lambda words: words.lower().startswith(PLAIN),
            bare=is_stop,
        )

    def _report(self, what: str, words: str = "") -> None:
        self.reports.append((self.now, what, words))

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        self._running += 1
        at, began = self.now, time.perf_counter()
        try:
            return await self.speech.transcribe(pcm, rate)
        finally:
            took = time.perf_counter() - began
            self.written.append((at, len(pcm) / 2 / rate, took))
            self._running -= 1
            if not self._live:  # it arrives after as much sound as it took
                arrived = asyncio.Event()
                self._due.append((at + took, arrived))
                await arrived.wait()

    async def live(self, pcm: bytes) -> None:
        size, began = RATE * CHUNK_MS // 1000 * 2, time.monotonic()
        for i in range(0, len(pcm) - size + 1, size):
            await asyncio.sleep(began + (i / size + 1) * CHUNK_MS / 1000 - time.monotonic())
            self.now = time.monotonic() - began
            self.ear.feed(pcm[i : i + size])

    async def fast(self, pcm: bytes) -> None:
        self._live, size = False, RATE * CHUNK_MS // 1000 * 2
        real, listen.time = listen.time, SimpleNamespace(monotonic=lambda: self.now)
        try:
            for i in range(0, len(pcm) - size + 1, size):
                self.now = (i / size + 1) * CHUNK_MS / 1000
                self.ear.feed(pcm[i : i + size])
                await _settle()
                while self._running:
                    await asyncio.sleep(0.001)
                for due, arrived in [d for d in self._due if d[0] <= self.now]:
                    self._due.remove((due, arrived))
                    exactly, self.now = self.now, due
                    arrived.set()
                    await _settle()
                    self.now = exactly
        finally:
            listen.time = real


async def _settle() -> None:
    for _ in range(12):
        await asyncio.sleep(0)


# --- the numbers


def threads() -> dict[int, float]:
    """Processor seconds of every thread so far."""
    out = {}
    for tid in os.listdir("/proc/self/task"):
        try:
            out[int(tid)] = int(Path(f"/proc/self/task/{tid}/schedstat").read_text().split()[0]) / 1e9
        except OSError:  # it ended just now
            pass
    return out


def memory_mb() -> int:
    return int(re.search(r"VmRSS:\s+(\d+)", Path("/proc/self/status").read_text())[1]) // 1024


def plain(words: str) -> list[str]:
    return re.sub(r"[^\w\s]", "", words.lower()).split()


def wrong(said: str, meant: str) -> int:
    """How many words are wrong, missing or too many."""
    a, b = plain(said), plain(meant)
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        before, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            before, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, before + (x != y))
    return row[-1]


def judge(scene: Scene, reports: list[tuple[float, str, str]]) -> dict:
    """What was understood, and how long after the words."""
    out = {"asked": len(scene.said), "named": 0, "words": 0, "wrong": 0, "called": [], "early": [], "said": []}
    ours = set()
    for n, one in enumerate(scene.said):
        until = scene.said[n + 1].begins if n + 1 < len(scene.said) else float("inf")
        mine = [r for r in reports if one.begins <= r[0] < until]
        ours.update(mine)
        out["words"] += len(plain(one.words))
        if not (called := [at for at, what, _ in mine if what == "called"]):
            out["wrong"] += len(plain(one.words))
            continue
        out["named"] += 1
        out["called"].append(called[0] - one.begins)
        done = [(at, words) for at, what, words in mine if what == "said" and words]
        out["wrong"] += wrong(" ".join(words for _, words in done), one.words)
        if done:
            early = [at for at, what, _ in mine if what == "early" and at <= done[-1][0]]
            out["early"] += [early[-1] - one.ends] if early else []
            out["said"].append(done[-1][0] - one.ends)
    out["false"] = sum(what == "called" for at, what, words in reports if (at, what, words) not in ours)
    return out


def spread(values: list[float]) -> str:
    """The middle one and the slowest of twenty, in ms."""
    if not values:
        return "-"
    values = sorted(values)
    slow = values[min(len(values) - 1, round(0.95 * (len(values) - 1)))]
    return f"{statistics.median(values) * 1000:.0f} / {slow * 1000:.0f}"


async def cost(name: str, scene: Scene, speech, pools: dict[int, str]) -> dict:
    """One scene as in life."""
    hearing = Listening(speech)
    before, main = threads(), threading.get_native_id()
    await hearing.live(scene.pcm())
    await asyncio.sleep(1.0)
    seconds, spent = len(scene.sound) / RATE, {"ear": 0.0, "numpy": 0.0, "model": 0.0, "call": 0.0}
    for tid, now in threads().items():
        spent["ear" if tid == main else pools.get(tid, "call")] += now - before.get(tid, 0.0)
    result = {"scene": name, "seconds": seconds, "cpu": sum(spent.values()) / seconds}
    result |= {f"cpu_{k}": v / seconds for k, v in spent.items()}
    result |= {"per_minute": len(hearing.written) * 60 / seconds, "memory_mb": memory_mb()}
    result |= {"written_s_per_minute": sum(w[1] for w in hearing.written) * 60 / seconds}
    result |= judge(scene, hearing.reports)
    return result


def show_costs(results: list[dict]) -> None:
    print("\n| scene | CPU, % of a core | ear + numpy + model + call | texts a minute | seconds of sound in them |")
    print("|---|---:|---:|---:|---:|")
    for r in results:
        parts = " + ".join(f"{100 * r[f'cpu_{k}']:.1f}" for k in ("ear", "numpy", "model", "call"))
        print(
            f"| {r['scene']} | {100 * r['cpu']:.1f} | {parts} | {r['per_minute']:.1f} | {r['written_s_per_minute']:.0f} |"
        )
    if any(r["asked"] for r in results):
        print("\n| scene | named | wrong words | called, ms (median / p95) | early | said |")
        print("|---|---:|---:|---:|---:|---:|")
        for r in (r for r in results if r["asked"]):
            print(
                f"| {r['scene']} | {r['named']} of {r['asked']} | {r['wrong']} of {r['words']} | {spread(r['called'])} "
                f"| {spread(r['early'])} | {spread(r['said'])} |"
            )
    if false := {r["scene"]: r["false"] for r in results if r["false"]}:
        print("\ncalled by nobody:", ", ".join(f"{scene} {n}×" for scene, n in false.items()))


NOISES = ("quiet", "fan", "loud fan", "typing", "talk", "music")


async def names(espeak: Espeak, speech, seed: int, keys: list[np.ndarray], count: int) -> list[dict]:
    """The same requests in different noise."""
    results = []
    for noise in NOISES:
        rng = np.random.default_rng([seed, 99])  # the same requests at the same moments
        requests = some_requests(rng, count)
        seconds = 6.5 * count + 10
        scene = Scene(room(rng, seconds))
        calls(rng, espeak, scene, requests)
        rng = np.random.default_rng([seed, 100, NOISES.index(noise)])
        if "fan" in noise:
            scene.sound += fan(rng, seconds, -56.0 if noise == "loud fan" else -62.0)
        elif noise == "typing":
            scene.sound += typing(rng, seconds, -44.0, keys)
        elif noise == "talk":
            scene.sound += talk(rng, espeak, seconds, VOICE_DB - 24)
        elif noise == "music":
            scene.sound += music(rng, seconds, VOICE_DB - 24)
        hearing = Listening(speech)
        await hearing.fast(scene.pcm())
        results.append({"scene": noise, "texts": len(hearing.written)} | judge(scene, hearing.reports))
        r = results[-1]
        print(
            f"| {noise} | {r['named']} of {r['asked']} | {r['wrong']} of {r['words']} | {spread(r['called'])} "
            f"| {spread(r['early'])} | {spread(r['said'])} | {r['texts']} | {r['false']} |",
            flush=True,
        )
    return results


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("what", nargs="*", help=f"scenes ({', '.join(SCENES)}) and names; all of them by default")
    parser.add_argument("--seconds", type=float, default=60, help="how long each scene is")
    parser.add_argument("--count", type=int, default=60, help="names: how many requests in each noise")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--keys", type=Path, help="a folder with recordings of single keys (.wav)")
    parser.add_argument("--json", type=Path, help="write all numbers there too")
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    if unknown := set(args.what) - {*SCENES, "names"}:
        parser.error(f"no such scene: {', '.join(unknown)}")
    if why := local_speech.problem("parakeet:v3"):
        print(why, file=sys.stderr)
        return 2
    espeak, wanted = Espeak(), args.what or [*SCENES, "names"]
    if not espeak.program:
        print("espeak-ng is not installed: nobody can say the name, so only the other scenes run", file=sys.stderr)
        wanted = [w for w in wanted if "requests" not in w and w != "names"]
    keys = recorded_keys(args.keys) if args.keys else []

    known = set(threads())  # before the model is there: this thread, and those NumPy started
    pools = {tid: "numpy" for tid in known - {threading.get_native_id()}}
    speech = local_speech.LocalTranscription("parakeet:v3")
    await speech.warm()
    python = {t.native_id for t in threading.enumerate()}
    pools |= {tid: "model" for tid in set(threads()) - known - python}
    await speech.transcribe(bytes(RATE * 2 * 2), RATE)
    print(f"{args.label or 'this version'}: {len(threads())} threads, {memory_mb()} MB with the model loaded")

    results = {"label": args.label, "scenes": [], "names": []}
    for name in (w for w in wanted if w != "names"):
        await asyncio.sleep(1.0)
        scene = make(name, args.seconds, args.seed, espeak, keys)
        results["scenes"].append(await cost(name, scene, speech, pools))
        print(f"  {name}: {100 * results['scenes'][-1]['cpu']:.1f}% of a core", flush=True)
    if results["scenes"]:
        show_costs(results["scenes"])
    if "names" in wanted:
        print("\n| noise | named | wrong words | called, ms (median / p95) | early | said | texts | called by nobody |")
        print("|---|---:|---:|---:|---:|---:|---:|---:|")
        results["names"] = await names(espeak, speech, args.seed, keys, args.count)
    print(f"\n{memory_mb()} MB at the end")
    if args.json:
        args.json.write_text(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
