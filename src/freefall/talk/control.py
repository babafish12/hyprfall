"""The line between the running `hyprfall talk` and what shows it: the settings
window, the symbol in the top bar and the text on the screen.

A Unix socket in the user's runtime folder, for this user only. One JSON
object per line in both directions. The window and the bar ask for the state and
get every change of it; they set settings and can write a request instead of
saying it. One of them, `overlay`, draws what overlay.py sends it.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

LINE_LIMIT = 1 << 20
LEVEL_S = 0.1
SLOW = {"learn", "download", "bar"}
FROM_OVERLAY = {"hidden", "dismissed", "expired", "typing"}


def socket_path(env: dict[str, str] | None = None) -> Path:
    env = dict(os.environ) if env is None else env
    return Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "hyprfall" / "talk.sock"


class Control:
    def __init__(self, talk, path: Path | None = None):
        self._talk = talk
        self.path = path or socket_path()
        self._server: asyncio.Server | None = None
        self._watching: set[asyncio.StreamWriter] = set()
        self._bars: dict[asyncio.StreamWriter, dict] = {}  # the bar on each monitor, and what it was told last
        self._overlay: asyncio.StreamWriter | None = None
        self._levels: set[asyncio.StreamWriter] = set()
        self._metering: asyncio.Task | None = None
        self._slow: set[asyncio.Task] = set()  # answers that take a while
        self._pending = self._telling = False

    async def start(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        self.path.unlink(missing_ok=True)  # from a crash; app.only_one says nobody listens on it
        self._server = await asyncio.start_unix_server(self._client, str(self.path), limit=LINE_LIMIT)
        os.chmod(self.path, 0o600)

    async def stop(self) -> None:
        for task in [*self._slow, *([self._metering] if self._metering else [])]:
            task.cancel()
        if self._server is not None:
            self._server.close()
            for writer in [*self._watching, *self._bars, *([self._overlay] if self._overlay else [])]:
                writer.close()
            self.path.unlink(missing_ok=True)

    # --- to the window

    @property
    def in_bar(self) -> bool:
        """Whether a bar shows the state, so that nothing else has to."""
        return bool(self._bars)

    def to_overlay(self, message: dict) -> None:
        if self._overlay is not None:
            self._put(self._overlay, {"overlay": message})

    def changed(self) -> None:
        """Send the state soon; several changes at once go out as one."""
        loop = asyncio.get_running_loop()
        if self._bars and not self._telling:  # they show that somebody is heard while they still speak
            self._telling = True
            loop.call_soon(self._tell_bars)
        if self._watching and not self._pending:
            self._pending = True
            loop.call_later(0.02, self._send_state)

    def _tell_bars(self) -> None:
        """Where one request ends and the next begins at once, a bar must not
        hear of the moment between them: it would close what they have open."""
        self._telling = False
        brief = self._talk.brief()
        for writer, last in list(self._bars.items()):
            if last != brief:
                self._bars[writer] = brief
                self._put(writer, {"state": brief})

    def _send_state(self) -> None:
        self._pending = False
        if self._watching:
            state = {"state": self._talk.state()}
            for writer in list(self._watching):
                self._put(writer, state)

    def _put(self, writer: asyncio.StreamWriter, message: dict) -> None:
        if writer.is_closing():
            self._gone(writer)
            return
        writer.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")

    def _gone(self, writer: asyncio.StreamWriter) -> None:
        self._watching.discard(writer)
        self._levels.discard(writer)
        self._bars.pop(writer, None)
        if self._overlay is writer:
            self._overlay = None
            self._talk.overlay.detach()

    async def _meter(self) -> None:
        while self._levels:
            for writer in list(self._levels):
                self._put(writer, {"level": self._talk.level()})
            await asyncio.sleep(LEVEL_S)

    # --- from the window

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while line := await reader.readline():
                message = json.loads(line)
                if not isinstance(message, dict) or not isinstance(message.get("do"), str):
                    break
                if message.get("do") in SLOW:  # they can still press "stop" meanwhile
                    task = asyncio.create_task(self._reply(message, writer))
                    self._slow.add(task)
                    task.add_done_callback(self._slow.discard)
                else:
                    await self._reply(message, writer)
                await writer.drain()
        except (OSError, ValueError, RecursionError, asyncio.LimitOverrunError):
            pass
        finally:
            self._gone(writer)
            writer.close()

    async def _reply(self, message: dict, writer: asyncio.StreamWriter) -> None:
        try:
            answer = await self._do(message, writer)
        except (ValueError, KeyError, TypeError, OSError, RuntimeError, OverflowError) as exc:
            answer = {"error": str(exc) or type(exc).__name__}
        self._put(writer, {"answer": message.get("id"), **answer})

    async def _do(self, message: dict, writer: asyncio.StreamWriter) -> dict:
        talk, what = self._talk, message["do"]
        if what == "watch" and message.get("brief"):
            self._bars[writer] = talk.brief()
            return {"state": self._bars[writer]}
        if what == "overlay":  # a new one takes over from one that hangs
            self._overlay = writer
            talk.overlay.attach()
            return {}
        if what in FROM_OVERLAY:
            if writer is self._overlay:
                talk.overlay.received(message)
            return {}
        if what == "mute":
            talk.mute(bool(message["on"]))
            return {}
        if what == "input":
            talk.type_in()
            return {}
        if what == "reset":
            await talk.reset()
            return {}
        if what == "demo":
            talk.demo()
            return {}
        if what == "bar":
            return await talk.bar(str(message["action"]))
        if what == "watch":
            self._watching.add(writer)
            return {"state": talk.state()}
        if what == "levels":
            if message["on"]:
                self._levels.add(writer)
                if self._metering is None or self._metering.done():
                    self._metering = asyncio.create_task(self._meter())
            else:
                self._levels.discard(writer)
            return {}
        if what == "set":
            return {"value": await talk.set(str(message["key"]), message["value"])}
        if what == "choices":
            return {"choices": await talk.choices()}
        if what == "say":
            if not isinstance(message["text"], str):
                raise ValueError("text")
            talk.say(message["text"][:2000])
            return {}
        if what == "stop":
            await talk.stop("stopped")
            return {}
        if what == "answer":
            talk.answer(bool(message["yes"]))
            return {}
        if what == "learn":
            return {"heard": await talk.learn()}
        if what == "download":
            await talk.download(str(message["model"]))
            return {}
        if what == "forget":
            talk.history.clear()
            self.changed()
            return {}
        raise ValueError(f"unknown request {what!r}")
