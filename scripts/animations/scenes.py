"""Plays the scenes and records them. Real here: the service, the bar, the
card, the circle, the mouse and the keys, and Hyprland. Made up: the voice (a
tone for every word), Claude's answers, which are written below, and the
window. scenes.py window: a picture of `hyprfall app` instead."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

from talk_fakes import CHUNK, Claude, Voice, silence

from freefall.config import Config
from freefall.talk import agent, app

OUT = Path("/stage/out")


class Monitor:
    """There is no keyboard and no mouse whose user could step in."""

    error, user_events, on_user_input = None, 0, None

    def __init__(self, kill):
        pass

    def start(self):
        return self

    def stop(self):
        pass

    def idle_for(self):
        return float("inf")


# What Claude answers. A number: it thinks that long.
EXTEND = [
    [1.0, "click 1148 226 | Extend, The Quiet Harbour", 0.5, "click 1148 400 | Extend, Bread at Home", "look"],
    [0.9, 'done "Both books are extended."'],
]
EXPLAIN = [
    [
        1.0,
        'show "**Rivers of Ice** is the one about glaciers."',
        0.9,
        'show "It explains how ice shaped the valleys of the Alps. You have it for another three weeks."',
        0.8,
        "circle 68 283 262 62 | this one",
        'done ""',
    ]
]
CORRECT = [
    [0.9, "click 500 509 | message", 'type "I will bring the books back on Tuesday morning." | message', 9.0, "look"],
    [0.8, "press ctrl+a | message", 'type "I will bring the books back on Thursday morning." | message', "look"],
    [0.7, 'done "It says Thursday now. Nothing is sent."'],
]
ASK = [
    [
        0.9,
        "click 500 509 | message",
        'type "Is there a German edition of Rivers of Ice?" | message',
        0.8,
        "click 1176 509 | Send",
    ],
    [0.8, 'done "The message is written, but not sent."'],
    [0.8, 'done "The message is written, but not sent."'],
]
# What the person says: how long after the last words, and the words.
SCENES = {
    "work": (EXTEND, [(0.8, "Hyprfall, extend the two books that are due on Friday")]),
    "explain": (EXPLAIN, [(0.8, "Hyprfall, which of these is about glaciers?")]),
    "correct": (
        CORRECT,
        [
            (0.8, "Hyprfall, write that I will bring the books back on Tuesday"),
            (3.6, "Hyprfall, no, make that Thursday"),
        ],
    ),
    "ask": (ASK, [(0.8, "Hyprfall, put into the field: Is there a German edition of Rivers of Ice?"), (6.5, "No")]),
}
# What the bar can show, for one after the other.
STATES = {
    "ready": "Ready, listens for its name",
    "listening": "Hears you",
    "thinking": "Has understood",
    "working": "At work",
    "heard": "What you added has arrived",
    "asking": "Needs a yes or no",
    "muted": "Muted by you",
    "deaf": "Cannot hear",
    "problem": "Something is missing",
}


class Stage:
    def __init__(self, answers):
        cfg = Config(
            data_dir=str(Path.home() / ".hyprfall"),
            stt_language="en",
            talk_always_listen=True,
            talk_messages="all",
            talk_mouse_speed="natural",
            talk_hotkey="",
        )
        self.voice, self.answers = Voice(), list(answers)
        agent.find_claude = lambda: "/usr/bin/true"
        self.talk = app.Talk(
            cfg,
            speech=self.voice,
            make_monitor=Monitor,
            make_conversation=self.conversation,
            trace=lambda line: print(line, flush=True),
            config_path=Path.home() / ".config/hyprfall/config.toml",
        )
        self.talk._load_speech = self.nothing
        self.talk._listen_as_set = lambda: None
        self.talk._stream, self.talk._mic = object(), ("on", "Microphone")
        self.saying: list[bytes] = []

    def conversation(self):
        claude = Claude()
        claude.answers = self.answers
        return claude

    async def nothing(self):
        pass

    async def microphone(self):
        """In real time, and quiet unless something is being said."""
        due = time.monotonic()
        while True:
            self.talk._from_stream(self.saying.pop(0) if self.saying else silence(30))
            due += CHUNK / 2 / 16_000
            await asyncio.sleep(max(0, due - time.monotonic()))

    async def say(self, words):
        sound = self.voice.say(words)
        self.saying += [sound[i : i + CHUNK] for i in range(0, len(sound), CHUNK)]
        while self.saying:
            await asyncio.sleep(0.02)


async def program(*argv, **kw):
    return await asyncio.create_subprocess_exec(*argv, **kw)


async def play(name):
    answers, lines = SCENES.get(name, ([], []))
    stage = Stage(answers)
    talk = stage.talk
    service, mic = asyncio.create_task(talk.serve()), asyncio.create_task(stage.microphone())
    async with asyncio.timeout(20):
        while not talk.overlay.connected:
            await asyncio.sleep(0.1)
    await (await program("hyprctl", "dispatch", "hl.dsp.cursor.move({ x = 900, y = 580 })")).wait()
    await asyncio.sleep(2.5)
    video = OUT / f"{name}.mkv"
    recorder = await program(
        *"wf-recorder -y -c libx264rgb -p crf=0 -p preset=ultrafast -r 30 -D -f".split(), str(video)
    )
    await asyncio.sleep(1)
    began, said = time.monotonic(), []
    if name == "states":
        for state, words in STATES.items():
            talk._demo_shows = state
            talk.control.changed()
            start = time.monotonic() - began
            await asyncio.sleep(1.8)
            said.append((round(start, 2), round(time.monotonic() - began, 2), words))
    for wait, words in lines:
        await asyncio.sleep(wait)
        start = time.monotonic() - began
        await stage.say(words)
        said.append((round(start, 2), round(time.monotonic() - began, 2), words))
    await asyncio.sleep(1.5 if lines else 0)
    end = time.monotonic() + 25
    while talk._job is not None:
        if time.monotonic() > end:
            for task in asyncio.all_tasks():
                task.print_stack(file=sys.stdout)
            sys.exit(f"{name} does not come to an end")
        await asyncio.sleep(0.05)
    await asyncio.sleep({"explain": 4.5, "states": 0}.get(name, 3))
    length = time.monotonic() - began
    recorder.send_signal(2)
    await recorder.wait()
    (OUT / f"{name}.json").write_text(json.dumps({"length": round(length, 2), "said": said}))
    for task in (mic, service):
        task.cancel()
    await asyncio.gather(mic, service, return_exceptions=True)


async def window():
    """The window of Hyprfall itself, after one request."""
    stage = Stage(EXTEND)
    service, mic = asyncio.create_task(stage.talk.serve()), asyncio.create_task(stage.microphone())
    await asyncio.sleep(3)
    await stage.say("Hyprfall, extend the two books that are due on Friday")
    await asyncio.sleep(6)
    shown = await program(sys.executable, "-m", "freefall.cli", "app")
    await asyncio.sleep(6)
    await (await program("grim", str(OUT / "window.png"))).wait()
    shown.terminate()
    for task in (mic, service):
        task.cancel()
    await asyncio.gather(mic, service, return_exceptions=True)


async def main():
    for name in sys.argv[1:]:
        await (window() if name == "window" else play(name))


asyncio.run(main())
