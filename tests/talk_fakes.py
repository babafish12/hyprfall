"""What the tests of `hyprfall talk` use in place of a voice, a microphone, a
screen and Claude."""

from __future__ import annotations

import array
import asyncio

import pytest

RATE = 16_000
CHUNK = 960  # bytes in 30 ms
QUIET = array.array("h", [2, -2] * (CHUNK // 4)).tobytes()


class Voice:
    """Speech in which every word has a pitch of its own, and a recogniser that
    reads the words back out of exactly the sound it is given."""

    WORD_CHUNKS = 8  # 240 ms
    LOWEST_HZ, STEP_HZ = 400, 50

    def __init__(self):
        self.known: list[str] = []
        self.heard_s = 0.0  # how much sound had to be turned into text
        self.closed = False

    def say(self, text: str) -> bytes:
        out = b""
        for word in text.split():
            if word not in self.known:
                self.known.append(word)
            hz = self.LOWEST_HZ + self.STEP_HZ * self.known.index(word)
            out += buzz(hz) * self.WORD_CHUNKS
        return out

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        self.heard_s += len(pcm) / 2 / rate
        await asyncio.sleep(0)
        samples, words, last = array.array("h", pcm), [], None
        loudest = max(map(abs, samples), default=0)
        for i in range(0, len(samples), CHUNK // 2):
            piece = samples[i : i + CHUNK // 2]
            turns = sum(a < 0 <= b or b < 0 <= a for a, b in zip(piece, piece[1:]))
            n = round((turns / 0.06 - self.LOWEST_HZ) / self.STEP_HZ)
            if max(map(abs, piece)) < loudest / 4 or not 0 <= n < len(self.known):
                n = None
            if n is not None and n != last:
                words.append(self.known[n])
            last = n
        return " ".join(words)

    async def warm(self) -> None:
        pass


def buzz(hz: float, level: int = 8000) -> bytes:
    """30 ms of a tone with overtones, as a voice has them."""
    return array.array("h", [level if i * hz * 2 // RATE % 2 else -level for i in range(CHUNK // 2)]).tobytes()


def silence(ms: float) -> bytes:
    return QUIET * round(ms / 30)


async def hear(feed, *sounds: bytes) -> None:
    """The microphone, faster than in life."""
    pytest.importorskip("numpy")  # comes with speech-to-text
    for i in range(0, len(pcm := b"".join(sounds)), CHUNK):
        feed(pcm[i : i + CHUNK])
        await asyncio.sleep(0)
    for _ in range(20):
        await asyncio.sleep(0)


class Claude:
    """A conversation whose answers are written beforehand. A number among the
    lines: it thinks that long. An event: until that is set. An error: it ends
    with that. `sent` is what it was asked."""

    def __init__(self, *answers):
        self.answers, self.sent, self.interrupts = list(answers), [], 0
        self.alive, self.messages, self.pictures, self.used_at = True, 0, 0, float("inf")
        self._nudged = asyncio.Event()

    async def start(self):
        pass

    async def close(self):
        self.alive = False

    async def ask(self, text, pictures=()):
        self.sent.append((text, len(pictures)))
        self.messages += 1
        self._nudged.clear()
        for line in self.answers.pop(0) if self.answers else ['done "ok"']:
            if isinstance(line, float):
                try:
                    await asyncio.wait_for(self._nudged.wait(), line)
                    yield ""
                except TimeoutError:
                    pass
                continue
            if isinstance(line, asyncio.Event):
                await line.wait()
                continue
            if isinstance(line, Exception):
                raise line
            yield line

    def nudge(self):
        self._nudged.set()

    async def interrupt(self):
        self.interrupts += 1
