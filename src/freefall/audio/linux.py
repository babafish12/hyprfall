"""The microphone on Linux, through `parec` and `pactl`.

Both ship with PulseAudio and with PipeWire's stand-in for it. `Recorder`
makes one recording: a microphone the user has muted is switched on for it and
off again right after, also when freefall crashes in between. `Stream` hears
the microphone all the time and follows the user from one device to another.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import re
from dataclasses import dataclass
from typing import Callable

RATE = 16_000
TAIL_S = 0.15  # people let go of the key while the last word still sounds
TOOLS = ("parec", "pactl")
CLIENT = "freefall"
CHUNK_MS = 30
CHUNK = RATE // 1000 * CHUNK_MS * 2  # bytes
RETRY_S = 3.0
# Switches the microphone on, waits until freefall closes the pipe (or dies,
# which closes it too) and switches it off again.
_GUARD = 'trap \'\' TERM INT HUP; pactl set-source-mute "$1" 0; read -r _; pactl set-source-mute "$1" 1'


class MicError(RuntimeError):
    """No recording; the message says why. `kind`: none | in_call | failed"""

    def __init__(self, message: str, kind: str = "failed"):
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class Source:
    name: str
    label: str
    muted: bool
    listeners: tuple[str, ...] = ()  # programs recording from it right now
    recording: tuple[str, ...] = ()  # and from any microphone


def missing_tools() -> list[str]:
    return [t for t in TOOLS if shutil.which(t) is None]


async def _pactl(*args: str) -> str:
    process = await asyncio.create_subprocess_exec(
        "pactl", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await process.communicate()
    if process.returncode != 0:
        raise MicError(f"pactl failed: {err.decode('utf-8', 'replace').strip()[:200]}")
    return out.decode("utf-8", "replace")


async def _listing() -> tuple[str, list[dict], list[dict]]:
    name, sources, outputs = await asyncio.gather(
        _pactl("get-default-source"),
        _pactl("-f", "json", "list", "sources"),
        _pactl("-f", "json", "list", "source-outputs"),
    )
    return name.strip(), json.loads(sources or "[]"), json.loads(outputs or "[]")


async def pick_source(wanted: str = "") -> Source:
    """The microphone called `wanted`; for "", and while that one is not
    plugged in, whatever fits best."""
    default, sources, outputs = await _listing()
    there = wanted and any(s.get("name") == wanted for s in sources)
    return parse_source(wanted if there else _automatic(default, sources), sources, outputs)


async def microphones() -> list[tuple[str, str]]:
    """Every input that is there now, as (name, what the desktop calls it)."""
    _, sources, _ = await _listing()
    return [(s["name"], str(s.get("description") or s["name"])) for s in sources if _plugged_in(s)]


def _automatic(default: str, sources: list[dict]) -> str:
    """The system's default, unless that is a Bluetooth headset and there is
    another one: while a headset's microphone is on, all it plays sounds like
    a phone call, and freefall may listen all day."""
    if not any(s.get("name") == default and _bluetooth(s) for s in sources):
        return default
    others = [s for s in sources if _plugged_in(s) and not _bluetooth(s)]
    return max(others, key=_priority)["name"] if others else default


def _speakers(source: dict) -> bool:
    """What is playing can be recorded too, but it is no microphone."""
    return str(source.get("name") or "").endswith(".monitor")


def _plugged_in(source: dict) -> bool:
    ports = {p.get("name"): p.get("availability") for p in source.get("ports") or []}
    return (
        bool(source.get("name")) and not _speakers(source) and ports.get(source.get("active_port")) != "not available"
    )


def _bluetooth(source: dict) -> bool:
    return (source.get("properties") or {}).get("device.api") == "bluez5"


def _priority(source: dict) -> int:
    given = str((source.get("properties") or {}).get("priority.session"))
    return int(given) if given.isdecimal() else 0


def parse_source(name: str, sources: list[dict], outputs: list[dict]) -> Source:
    found = next((s for s in sources if s.get("name") == name), None)
    if found is None or name.endswith(".monitor"):
        raise MicError("no microphone is set as the default input", "none")
    speakers = {s.get("index") for s in sources if _speakers(s)}
    recording = [
        (o.get("source"), str((o.get("properties") or {}).get("application.name") or "?"))
        for o in outputs
        if o.get("source") not in speakers and not o.get("corked") and not _ours(o)
    ]
    return Source(
        name,
        str(found.get("description") or name),
        bool(found.get("mute")),
        tuple(program for source, program in recording if source == found.get("index")),
        tuple(program for _, program in recording),
    )


def _ours(output: dict) -> bool:
    """freefall itself, or a level meter that only shows how loud it is."""
    p = output.get("properties") or {}
    meter = "peak" in str(p.get("media.name") or "").lower() or p.get("resample.peaks") or p.get("stream.monitor")
    return p.get("application.name") == CLIENT or bool(meter)


async def _parec(source: str) -> asyncio.subprocess.Process:
    """Sound from now on, a CHUNK at a time. Asking for less (20 ms) brings a
    chunk not even a millisecond sooner and gives the sound server twice the work."""
    return await asyncio.create_subprocess_exec(
        "parec",
        f"--device={source}",
        "--format=s16le",
        f"--rate={RATE}",
        "--channels=1",
        f"--latency-msec={CHUNK_MS}",
        f"--client-name={CLIENT}",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )


class Recorder:
    """One recording: `start()`, then `stop()` for the sound."""

    def __init__(self, wanted: str = "", on_pcm: Callable[[bytes], None] = lambda pcm: None) -> None:
        self.wanted = wanted
        self.on_pcm = on_pcm  # every piece as it comes in
        self.source: Source | None = None
        self.first_sound_s: float | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task | None = None
        self._guard: asyncio.subprocess.Process | None = None
        self._pcm = bytearray()

    async def start(self) -> None:
        self.source = await pick_source(self.wanted)
        if self.source.muted and self.source.listeners:
            # Muted during a call: switching it on would let the call listen in.
            raise MicError(", ".join(dict.fromkeys(self.source.listeners)), "in_call")
        try:
            if self.source.muted:
                self._guard = await asyncio.create_subprocess_exec(
                    "sh", "-c", _GUARD, "sh", self.source.name, stdin=asyncio.subprocess.PIPE, start_new_session=True
                )
            self._process = await _parec(self.source.name)
        except OSError as exc:
            await self._mute_again()
            raise MicError(f"cannot record: {exc}") from None
        self._reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        t0, rest = asyncio.get_running_loop().time(), b""
        while chunk := await self._process.stdout.read(4096):
            if self.first_sound_s is None:
                self.first_sound_s = asyncio.get_running_loop().time() - t0
            data = rest + chunk
            whole = len(data) // 2 * 2
            rest = data[whole:]
            self._pcm += data[:whole]
            self.on_pcm(data[:whole])

    @property
    def pcm(self) -> bytes:
        """What was said so far, as 16-bit mono at RATE."""
        return bytes(self._pcm)

    async def stop(self, tail_s: float = TAIL_S) -> bytes:
        """All of it, as `pcm`."""
        try:
            if self._process is not None and self._process.returncode is None:
                await asyncio.sleep(tail_s)
                self._process.terminate()
            if self._reader is not None:
                await self._reader
        finally:
            await self._mute_again()
            if self._process is not None:
                await self._process.wait()
        return self.pcm

    async def _mute_again(self) -> None:
        guard, self._guard = self._guard, None
        if guard is not None:
            guard.stdin.close()
            await guard.wait()


class Stream:
    """The microphone for as long as `run()` runs, in pieces of 30 ms.

    `on_state(state, detail)`: on (which microphone), muted (which one),
    in_call (who records, from whichever microphone), none (why). A microphone that is muted when this starts
    is switched on, since the user wants to be heard. Muted later, it stays
    muted: that is their way to have some quiet."""

    def __init__(
        self,
        on_pcm: Callable[[bytes], None],
        on_state: Callable[[str, str], None],
        *,
        wanted: str = "",
        in_calls: bool = False,  # also while another program records
    ) -> None:
        self.wanted, self.in_calls = wanted, in_calls
        self._on_pcm, self._on_state = on_pcm, on_state
        self._source: Source | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._changed = asyncio.Event()

    def choose(self, wanted: str, in_calls: bool) -> None:
        self.wanted, self.in_calls = wanted, in_calls
        self._changed.set()

    async def run(self) -> None:
        watching = asyncio.create_task(self._watch())
        reading: asyncio.Task | None = None
        first = True
        try:
            while True:
                self._changed.clear()
                try:
                    source = await pick_source(self.wanted)
                    if first and source.muted and not source.listeners:
                        await _pactl("set-source-mute", source.name, "0")
                        source = await pick_source(self.wanted)
                    first = False
                    pause = bool(source.recording) and not self.in_calls
                    other = self._source is None or source.name != self._source.name
                    self._source = source
                    if reading is not None and (pause or other or reading.done()):
                        await self._stop(reading)
                        reading = None
                    if pause:
                        self._on_state("in_call", ", ".join(dict.fromkeys(source.recording)))
                    else:
                        self._on_state("muted" if source.muted else "on", source.label)
                        if reading is None:
                            self._process = await _parec(source.name)
                            reading = asyncio.create_task(self._read(self._process))
                except (MicError, OSError, ValueError) as exc:
                    self._on_state("none", str(exc))
                waiting = asyncio.create_task(self._changed.wait())
                try:  # without a word from pactl, look again now and then
                    await asyncio.wait(
                        [waiting, *([reading] if reading else [])],
                        timeout=None if reading and not watching.done() else RETRY_S,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                finally:
                    waiting.cancel()
                if reading is not None and reading.done():
                    await asyncio.sleep(0.5)  # unplugged: the system picks another one first
        finally:
            watching.cancel()
            await self._stop(reading)

    async def _stop(self, reading: asyncio.Task | None) -> None:
        process, self._process = self._process, None
        if process is not None and process.returncode is None:
            process.terminate()
        if reading is not None:
            await asyncio.wait([reading])
        if process is not None:
            await process.wait()

    async def _read(self, process: asyncio.subprocess.Process) -> None:
        try:
            while True:
                self._on_pcm(await process.stdout.readexactly(CHUNK))
        except asyncio.IncompleteReadError:
            pass

    async def _watch(self) -> None:
        """Another default device, one unplugged, muted, or somebody else
        recording: `pactl subscribe` says so the moment it happens. It ends
        with the sound server, and is there again when that is."""
        while True:
            process = await asyncio.create_subprocess_exec(
                "pactl", "subscribe", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            self._changed.set()  # by whatever happened before
            try:
                while line := await process.stdout.readline():
                    if re.search(rb" on (?:server|source|source-output|card)\b", line):
                        self._changed.set()
            finally:
                if process.returncode is None:
                    process.terminate()
                await process.wait()
            await asyncio.sleep(RETRY_S)
