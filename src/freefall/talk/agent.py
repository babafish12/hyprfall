"""One conversation with the user's own Claude Code.

Claude Code runs unmodified and signed in as the user left it; hyprfall never
reads or passes on that sign-in. It gets no tools at all: no shell, no files,
none of the user's hooks, plugins, memory or MCP servers, and nothing is saved
as a session. What it can do is write lines, and hyprfall runs those
(run.py). Its environment is trimmed, so an API key in it is not used by
accident.

One process stays up for a whole conversation. Starting it takes over a second
and every request refers to the one before ("and now log in"), so both the
program and what was said stay there. Its lines come out while it still writes:
the first one runs long before the last one exists.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import signal
import time
from pathlib import Path
from typing import AsyncIterator, Callable, Sequence

from ..providers.chatgpt import _candidate_dirs, _path_dirs, trusted_executable

ENV_KEEP = {"HOME", "USER", "LOGNAME", "LANG", "TZ", "TMPDIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"}
ENV_KEEP |= {"CLAUDE_CONFIG_DIR", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS"}
ENV_KEEP |= {n for p in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY") for n in (p, p.lower())}
ENV_SET = {
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "DISABLE_AUTOUPDATER": "1",
}
LINE_LIMIT = 64 << 20  # one JSON line can hold several screenshots
INTERRUPT_S = 3.0
FINISH_S = 1.5  # for the end of an answer whose last line has been read
NOT_FOUND = "Claude Code is not installed: https://claude.com/claude-code"
NOT_SIGNED_IN = re.compile(
    r"(?i)not logged in|/login|invalid api key|oauth token (?:has )?expired|authentication_error"
)


class AgentError(RuntimeError):
    """Claude Code could not be run or gave up; the message is for the user."""

    def __init__(self, message: str, kind: str = "failed"):
        super().__init__(message)
        self.kind = kind  # failed | gone | signed_out, and of a request (run.py) stuck | too_long


def find_claude(env: dict[str, str] | None = None) -> str | None:
    env = dict(os.environ) if env is None else env
    for folder in dict.fromkeys([*_candidate_dirs(Path.home()), *_path_dirs(env)]):
        if found := trusted_executable(Path(folder) / "claude"):
            return found
    return None


def command(claude: str, *, model: str, effort: str, system: str) -> list[str]:
    argv = [claude, "-p", "--restricted", "--strict-mcp-config", "--tools", "", "--disable-slash-commands"]
    argv += ["--no-session-persistence", "--system-prompt", system, "--model", model]
    argv += ["--effort", effort] if effort else []
    argv += ["--include-partial-messages", "--input-format", "stream-json", "--output-format", "stream-json"]
    return [*argv, "--verbose"]


def child_env(claude: str, env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ) if env is None else env
    keep = {k: v for k, v in env.items() if k in ENV_KEEP or k.startswith("LC_")}
    path = os.pathsep.join(dict.fromkeys([os.path.dirname(claude), "/usr/local/bin", "/usr/bin", "/bin"]))
    return {**keep, **ENV_SET, "PATH": path}


class Conversation:
    def __init__(self, argv: Sequence[str], env: dict[str, str], cwd: str):
        self._argv, self._env, self._cwd = list(argv), env, cwd
        self._process: asyncio.subprocess.Process | None = None
        self._events: asyncio.Queue[dict | None] = asyncio.Queue()
        self._tasks: list[asyncio.Task] = []
        self._errors = bytearray()
        self._answering = False
        self._begun = False  # Claude Code has taken up the last message
        self._nudged = False
        self.on_part: Callable[[str], None] | None = None  # the line that is being written, as far as it is there
        self._starting = asyncio.Lock()
        self._interrupts = 0
        self.closed = False
        self.started_at = self.used_at = time.monotonic()
        self.messages = self.pictures = 0  # sent so far

    @property
    def alive(self) -> bool:
        return self._process is not None and self._process.returncode is None and not self.closed

    async def start(self) -> None:
        async with self._starting:  # it may be made ready while the next request comes in
            await self._start()

    async def _start(self) -> None:
        if self._process is not None:
            return
        try:
            self._process = await asyncio.create_subprocess_exec(
                *self._argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=self._env,
                cwd=self._cwd,
                limit=LINE_LIMIT,
                start_new_session=True,
            )
        except OSError as exc:
            raise AgentError(f"Claude Code could not be started: {exc}") from None
        if self.closed:  # meanwhile
            await self.close()
            return
        self._tasks = [asyncio.create_task(self._read()), asyncio.create_task(self._read_errors())]

    async def _read(self) -> None:
        try:
            while line := await self._process.stdout.readline():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    self._begun = self._begun or event.get("subtype") == "init" or event.get("type") == "stream_event"
                    self._events.put_nowait(event)
        finally:
            self._events.put_nowait(None)

    async def _read_errors(self) -> None:
        while chunk := await self._process.stderr.read(4096):
            self._errors += chunk
            del self._errors[:-4000]

    async def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]:
        """Say something; its answer, line by line as it is written. An empty
        line is a nudge(). Leaving the loop early is fine: with the last line
        read, the next `ask()` picks up the rest, else `interrupt()` it."""
        self._nudged = False  # that was for the answer before
        await self.start()
        if self._answering and not await self._finished(FINISH_S):
            await self.interrupt()
        if self._nudged:  # since then. This message goes out all the same: it may hold what they said before
            self._events.put_nowait({"type": "nudge"})
        content = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()},
            }
            for jpeg in pictures
        ]
        content.append({"type": "text", "text": text})
        self._answering, self._begun = True, False
        self.messages, self.pictures, self.used_at = self.messages + 1, self.pictures + len(pictures), time.monotonic()
        await self._send({"type": "user", "message": {"role": "user", "content": content}})
        rest = ""
        while True:
            event = await self._events.get()
            if event is None:
                self._events.put_nowait(None)  # whoever asks next hears of it too
                self._answering = False
                raise self._why(self._errors.decode("utf-8", "replace").strip()[-400:], gone=True)
            if event.get("type") == "nudge":
                if self._nudged:
                    self._nudged = False
                    yield ""
            elif event.get("type") == "stream_event":
                rest, ready = _written(event.get("event") or {}, rest)
                for line in ready:
                    yield line
                if rest and self.on_part is not None:
                    self.on_part(rest)
            elif event.get("type") == "result":
                self._answering, self.used_at = False, time.monotonic()
                if event.get("is_error") or event.get("subtype") not in (None, "success"):
                    raise self._why(str(event.get("result") or event.get("subtype") or "").strip())
                if rest.strip():
                    yield rest
                return

    def nudge(self) -> None:
        """Wake up whoever waits for the next line: they get an empty one."""
        self._nudged = True
        self._events.put_nowait({"type": "nudge"})

    async def interrupt(self) -> None:
        """End the answer that is being written, if there is one. What it has
        said so far stays part of the conversation, and so does that it was
        cut short: Claude may well ask what is wrong then."""
        if not self._answering or await self._finished(0):
            return
        deadline = time.monotonic() + INTERRUPT_S
        while not self._begun and time.monotonic() < deadline:  # until then Claude Code does not hear it
            if await self._finished(0.02):
                return
        self._interrupts += 1
        request = {"type": "control_request", "request_id": f"stop-{self._interrupts}"}
        await self._send({**request, "request": {"subtype": "interrupt"}})
        if not await self._finished(INTERRUPT_S):
            await self.close()

    async def _finished(self, wait_s: float) -> bool:
        """Skip what is left of the answer. False if there is still more to
        come after `wait_s`."""
        deadline = time.monotonic() + wait_s
        while True:
            try:
                async with asyncio.timeout(max(0.0, deadline - time.monotonic())):
                    event = await self._events.get()
            except TimeoutError:
                if self._events.empty():
                    return False
                event = self._events.get_nowait()
            if self._over(event):
                return True

    def _over(self, event: dict | None) -> bool:
        if event is None:
            self._events.put_nowait(None)
        elif event.get("type") != "result":
            return False
        self._answering = False
        return True

    async def _send(self, message: dict) -> None:
        try:
            self._process.stdin.write(json.dumps(message).encode() + b"\n")
            await self._process.stdin.drain()
        except (OSError, RuntimeError):
            pass  # it is gone; what it printed says why

    @staticmethod
    def _why(said: str, gone: bool = False) -> AgentError:
        if NOT_SIGNED_IN.search(said):
            return AgentError(said, "signed_out")
        return AgentError(said or "Claude Code ended without an answer", "gone" if gone else "failed")

    async def close(self) -> None:
        """End it and everything it started. Safe to call twice."""
        self.closed, process = True, self._process
        if process is None:
            return
        for sig, wait in ((signal.SIGTERM, 1.0), (signal.SIGKILL, 2.0)):
            if process.returncode is not None:
                break
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                break
            try:
                async with asyncio.timeout(wait):
                    await process.wait()
            except TimeoutError:
                continue
        for task in self._tasks:
            task.cancel()
        if self._events.empty():
            self._events.put_nowait(None)


def _written(event: dict, rest: str) -> tuple[str, list[str]]:
    """Take in one streamed event: (what of the last line is there, the lines
    that are complete now)."""
    if event.get("type") == "content_block_delta" and (event.get("delta") or {}).get("type") == "text_delta":
        *ready, rest = (rest + str(event["delta"].get("text") or "")).split("\n")
        return rest, [line for line in ready if line.strip()]
    if event.get("type") in ("content_block_stop", "message_stop") and rest.strip():
        return "", [rest]
    return rest, []
