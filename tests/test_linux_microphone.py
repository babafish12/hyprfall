"""The microphone on Linux: which one, that a muted one is muted
again however a recording ends, and how listening all the time follows the
user from one device to another."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import textwrap
import time

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall.audio import linux as mic


def source(name="mic", mute=False, index=1, **more) -> dict:
    return {"index": index, "name": name, "description": "Mic", "mute": mute, **more}


def test_the_default_input_and_who_else_listens():
    outputs = [
        {"source": 1, "corked": False, "properties": {"application.name": "Discord"}},
        {"source": 1, "corked": True, "properties": {"application.name": "Paused"}},
        {"source": 2, "corked": False, "properties": {"application.name": "Elsewhere"}},
        {"source": 3, "corked": False, "properties": {"application.name": "Screen recorder"}},
    ]
    sources = [source("other", index=2), source(mute=True), source("speakers.monitor", index=3)]
    s = mic.parse_source("mic", sources, outputs)
    assert s == mic.Source("mic", "Mic", True, ("Discord",), ("Discord", "Elsewhere"))


@pytest.mark.parametrize("name", ["", "gone", "speakers.monitor"])
def test_what_plays_on_the_speakers_is_no_microphone(name):
    with pytest.raises(mic.MicError) as exc:
        mic.parse_source(name, [source(), source("speakers.monitor")], [])
    assert exc.value.kind == "none"


@pytest.fixture
def sound(tmp_path, monkeypatch):
    """`pactl` and `parec` as scripts, with the mute switch in a file."""
    state = tmp_path / "mute"
    state.write_text("1")
    calls = tmp_path / "calls"
    listing = tmp_path / "sources.json"
    outputs = tmp_path / "outputs.json"
    listing.write_text(json.dumps([source(mute=True)]))
    outputs.write_text("[]")
    pactl = f"""\
        #!/bin/sh
        echo "$@" >> "{calls}"
        case "$*" in
          get-default-source) echo mic ;;
          "-f json list sources") cat "{listing}" ;;
          "-f json list source-outputs") cat "{outputs}" ;;
          "set-source-mute mic "*) echo "$3" > "{state}" ;;
        esac
        """
    parec = f"""\
        #!/bin/sh
        while [ "$(cat "{state}")" = 1 ]; do kill -0 $PPID || exit; sleep 0.01; done
        exec yes AB
        """
    for name, text in (("pactl", pactl), ("parec", parec)):
        (tmp_path / name).write_text(textwrap.dedent(text))
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")

    class Sound:
        def muted(self) -> bool:
            return state.read_text().strip() == "1"

        def wait_until(self, muted: bool) -> bool:
            deadline = time.monotonic() + 3
            while self.muted() != muted and time.monotonic() < deadline:
                time.sleep(0.02)
            return self.muted() == muted

    out = Sound()
    out.calls, out.listing, out.outputs = calls, listing, outputs
    return out


def test_a_muted_microphone_is_on_only_while_recording(sound):
    async def go():
        r = mic.Recorder()
        await r.start()
        assert await asyncio.to_thread(sound.wait_until, False)
        await asyncio.sleep(0.1)
        pcm = await r.stop(0)
        assert sound.muted() and pcm.startswith(b"AB")
        assert await r.stop(0) == pcm  # stopping twice is fine

    asyncio.run(go())


def test_a_microphone_that_was_on_is_left_alone(sound):
    sound.listing.write_text(json.dumps([source(mute=False)]))

    async def go():
        r = mic.Recorder()
        await r.start()
        await r.stop(0)

    asyncio.run(go())
    assert "set-source-mute" not in sound.calls.read_text()


def test_muted_during_a_call_it_stays_muted(sound):
    sound.outputs.write_text(json.dumps([{"source": 1, "corked": False, "properties": {"application.name": "Zoom"}}]))
    with pytest.raises(mic.MicError, match="Zoom") as exc:
        asyncio.run(mic.Recorder().start())
    assert exc.value.kind == "in_call" and sound.muted()


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL])
def test_a_crash_leaves_the_microphone_muted(sound, sig):
    code = "import asyncio\nfrom freefall.audio.linux import Recorder\n"
    code += "async def go():\n    await Recorder().start()\n    await asyncio.sleep(30)\nasyncio.run(go())"
    process = subprocess.Popen([sys.executable, "-c", code])
    try:
        assert sound.wait_until(False)
    finally:
        process.send_signal(sig)
        process.wait()
    assert sound.wait_until(True)


def test_the_microphone_they_chose_and_the_default_one_while_it_is_away(sound):
    sound.listing.write_text(json.dumps([source(), source("usb", index=2), source("speakers.monitor", index=3)]))
    assert asyncio.run(mic.pick_source("usb")).name == "usb"
    assert asyncio.run(mic.pick_source("headset")).name == asyncio.run(mic.pick_source()).name == "mic"
    assert asyncio.run(mic.microphones()) == [("mic", "Mic"), ("usb", "Mic")]


def test_a_bluetooth_headset_only_when_they_chose_it_or_there_is_nothing_else(sound):
    def made(name, index, priority, port="availability unknown", api="alsa"):
        ports = {"ports": [{"name": "in", "availability": port}], "active_port": "in"} if api == "alsa" else {}
        return source(name, index=index, properties={"device.api": api, "priority.session": priority}, **ports)

    headset = made("mic", 1, "2010", api="bluez5")  # "mic" is what the system has as its default
    jack = made("jack", 2, "2000", "not available")
    built_in, webcam = made("built-in", 3, "1648"), made("webcam", 4, "900")

    def picked(*sources, wanted=""):
        sound.listing.write_text(json.dumps([*sources, source("speakers.monitor", index=9)]))
        return asyncio.run(mic.pick_source(wanted)).name

    assert picked(headset, jack, webcam, built_in) == "built-in"
    assert picked(headset, built_in, wanted="mic") == "mic"
    assert picked(headset, jack) == "mic"
    sound.listing.write_text(json.dumps([headset, jack, built_in]))
    assert [name for name, _ in asyncio.run(mic.microphones())] == ["mic", "built-in"]


def test_a_level_meter_is_no_call():
    outputs = [
        {"source": 1, "properties": {"application.name": "pavucontrol", "media.name": "Peak detect"}},
        {"source": 1, "properties": {"application.name": "freefall"}},
    ]
    assert mic.parse_source("mic", [source()], outputs).listeners == ()


# --- all the time


@pytest.fixture
def stream(sound, tmp_path):
    """`listen(what_happens)`: the states a Stream went through. The mute
    switch, the devices and `pactl subscribe` are files."""
    events = tmp_path / "events"
    events.write_text("")
    pactl = f"""\
        #!/bin/sh
        echo "$@" >> "{sound.calls}"
        case "$*" in
          get-default-source) echo mic ;;
          "-f json list sources")
            [ "$(cat "{tmp_path}/mute")" = 1 ] && m=true || m=false
            sed 's/"mute": [a-z]*/"mute": '$m'/' "{sound.listing}" ;;
          "-f json list source-outputs") cat "{sound.outputs}" ;;
          "set-source-mute mic "*) echo "$3" > "{tmp_path}/mute" ;;
          subscribe) exec tail -n +1 -f "{events}" ;;
        esac
        """
    parec = """\
        #!/bin/sh
        echo "parec $1" >> "CALLS"
        while :; do printf '%0960d' 1; sleep 0.01; done
        """
    (tmp_path / "pactl").write_text(textwrap.dedent(pactl))
    (tmp_path / "parec").write_text(textwrap.dedent(parec).replace("CALLS", str(sound.calls)))

    class Listening:
        def __init__(self, **more):
            self.states, self.heard = [], 0
            self.stream = mic.Stream(self._pcm, lambda *state: self._state(state), **more)

        def _pcm(self, pcm):
            self.heard += len(pcm)

        def _state(self, state):
            if self.states[-1:] != [state]:
                self.states.append(state)

        def changed(self):
            with events.open("a") as f:
                f.write("Event 'change' on source #1\n")

        async def until(self, *state):
            async with asyncio.timeout(4):
                while self.states[-1:] != [state]:
                    await asyncio.sleep(0.01)

        async def more_sound(self):
            before = self.heard
            await asyncio.sleep(0.15)
            return self.heard > before

    def listen(happens, **more):
        async def go():
            listening = Listening(**more)
            running = asyncio.create_task(listening.stream.run())
            try:
                await happens(listening)
            finally:
                running.cancel()
                await asyncio.wait([running])
            return listening.states

        return asyncio.run(go())

    return listen


def test_listening_switches_the_microphone_on_once_and_respects_a_mute_later(stream, sound, tmp_path):
    async def happens(on):
        await on.until("on", "Mic")
        assert not sound.muted() and await on.more_sound()
        (tmp_path / "mute").write_text("1")
        on.changed()
        await on.until("muted", "Mic")
        (tmp_path / "mute").write_text("0")
        on.changed()
        await on.until("on", "Mic")

    assert len(stream(happens)) == 3
    assert sound.calls.read_text().count("set-source-mute") == 1


def test_listening_pauses_while_somebody_else_records(stream, sound):
    call = json.dumps([{"source": 1, "corked": False, "properties": {"application.name": "Zoom"}}])

    async def happens(on):
        await on.until("on", "Mic")
        sound.outputs.write_text(call)
        on.changed()
        await on.until("in_call", "Zoom")
        assert not await on.more_sound()
        on.stream.choose("", True)  # they allow it
        await on.until("on", "Mic")
        assert await on.more_sound()

    stream(happens)


def test_listening_pauses_for_a_call_through_another_microphone(stream, sound):
    sound.listing.write_text(json.dumps([source(), source("headset", index=2)]))

    async def happens(on):
        await on.until("on", "Mic")
        call = {"source": 2, "corked": False, "properties": {"application.name": "Zoom"}}
        sound.outputs.write_text(json.dumps([call]))
        on.changed()
        await on.until("in_call", "Zoom")

    stream(happens)


def test_listening_goes_on_after_the_sound_server_started_anew(stream, sound, tmp_path, monkeypatch):
    monkeypatch.setattr(mic, "RETRY_S", 0.05)

    async def happens(on):
        await on.until("on", "Mic")
        subprocess.run(["pkill", "-f", str(tmp_path / "events")], check=True)  # `pactl subscribe`
        await asyncio.sleep(0.3)
        (tmp_path / "mute").write_text("1")
        on.changed()
        await on.until("muted", "Mic")
        assert await on.more_sound()

    stream(happens)
    assert sound.calls.read_text().count("subscribe") == 2


def test_listening_follows_the_choice_and_survives_without_a_microphone(stream, sound):
    usb = {**source("usb", index=2), "description": "USB"}

    async def happens(on):
        await on.until("on", "Mic")
        sound.listing.write_text(json.dumps([source(), usb]))
        on.stream.choose("usb", False)
        await on.until("on", "USB")
        sound.listing.write_text("[]")
        on.changed()
        await on.until("none", "no microphone is set as the default input")
        sound.listing.write_text(json.dumps([source()]))
        on.changed()
        await on.until("on", "Mic")
        assert await on.more_sound()

    stream(happens)
    assert [c for c in sound.calls.read_text().splitlines() if c.startswith("parec")][:2] == [
        "parec --device=mic",
        "parec --device=usb",
    ]
