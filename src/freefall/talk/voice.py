"""Whether somebody speaks, also right next to a fan.

Loudness alone does not tell: a closed laptop hears its own fan louder than
somebody at the desk. But a steady sound has the same spectrum all the time,
and speech sticks out of it in some places. So the sound is split into bands,
each band remembers the quietest it has been lately, and what counts is how
far the strongest ones rise above that. It takes any level and gets used to a
new steady sound within three seconds. Keys being typed on are too short to
count.
"""

from __future__ import annotations

from collections import deque

FRAME_MS = 30
SPEAKS_DB = 4.2  # above that somebody speaks
SOUNDS_DB = 3.2  # a soft last word is only above this, and still part of what they say
_PIECES = 3  # a frame is looked at in pieces of 10 ms
_LATELY = 11  # pieces: a key being typed fills two or three of them, a syllable most
_EDGES = (150, 300, 450, 650, 900, 1200, 1600, 2100, 2800, 3700, 5000, 7000)  # Hz
_STRONGEST = 5  # of the 11 bands between those
_PAST = 100  # frames: nobody speaks that long without a gap in some band
_NOTHING = 1e-6  # what a band has at least: a microphone that sends plain zeros is no reference
_MOST_DB = 20.0
_FULL_SCALE = 32768.0
_USUAL_DB = -45.0  # how loud speech-to-text gets it, from every microphone
_MAX_CHANGE_DB = 60.0
_SILENCE_MS = 300


class Voice:
    """`voice(frame)`: how far the last moment stands out of the steady sound,
    in dB up to 20. A steady sound alone stays below SOUNDS_DB."""

    def __init__(self, rate: int):
        import numpy as np  # comes with speech-to-text (local-stt)

        self._np = np
        size = rate * FRAME_MS // 1000 // _PIECES
        self._window = np.hanning(size)
        self._fft = 2 ** (size - 1).bit_length()
        self._starts = np.array([round(hz * self._fft / rate) for hz in _EDGES])
        self._lately: deque = deque(maxlen=_LATELY)
        self._slow = np.zeros(len(_EDGES) - 1)
        self._past = np.empty((_PAST, len(_EDGES) - 1))
        self._count = 0

    def __call__(self, frame: bytes) -> float:
        np = self._np
        pieces = np.frombuffer(frame, "<i2").reshape(_PIECES, -1) / _FULL_SCALE
        power = np.abs(np.fft.rfft(pieces * self._window, self._fft)) ** 2
        bands = np.add.reduceat(power, self._starts, axis=1)[:, :-1] / np.diff(self._starts) + _NOTHING
        self._lately.extend(bands)
        self._count += 1
        self._slow += (bands.mean(axis=0) - self._slow) / min(self._count, 10)
        if self._count <= 10:  # one frame says little about how loud the room is
            self._past[:] = self._slow
        self._past[self._count % _PAST] = self._slow
        steady = self._past.min(axis=0)
        above = np.clip(10 * np.log10(np.median(self._lately, axis=0) / steady), 0, _MOST_DB)
        return float(np.sort(above)[-_STRONGEST:].mean())


def for_text(pcm: bytes, rate: int) -> bytes:
    """`pcm` the way Parakeet writes it down best: as loud as every other
    recording, whatever the microphone and its slider (one bang in it does not
    count), and with silence before it. Without that it gets the first word
    wrong, or writes nothing at all, about once in ten times."""
    import numpy as np

    samples = np.frombuffer(pcm[: len(pcm) // 2 * 2], "<i2").astype(float)
    size = rate * FRAME_MS // 1000
    if len(samples) < size:
        return pcm
    frames = samples[: len(samples) // size * size].reshape(-1, size)
    loud = float(np.percentile(np.sqrt((frames**2).mean(axis=1)), 95)) / _FULL_SCALE
    change = np.clip(_USUAL_DB - 20 * np.log10(max(loud, 1e-6)), -_MAX_CHANGE_DB, _MAX_CHANGE_DB)
    even = np.clip(np.rint(samples * 10 ** (change / 20)), -32768, 32767).astype("<i2").tobytes()
    return bytes(rate * _SILENCE_MS // 1000 * 2) + even
