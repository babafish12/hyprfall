"""The keys they have bound in Hyprland, and what each of them does.

The running Hyprland decides which keys there are, and still knows the command
behind most of them. For the rest there is the recording of the config.

What a key does is told to Claude, so it may not give away anything: of a
command only the program and plainly harmless words are left. Whether a key
ends the session is looked up in the whole of it.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import _hyprland as hypr
from .hotkey import MODIFIERS

_NAMES = {**MODIFIERS, "MOD1": 8, "CAPS": 2, "MOD2": 16, "MOD3": 32, "MOD5": 128, "META": 64, "CMD": 64, "WINDOWS": 64}
_NAMES |= {"STRG": 4, "UMSCHALT": 1}
_ORDER = {64: "SUPER", 4: "CTRL", 8: "ALT", 1: "SHIFT", 2: "CAPS", 16: "MOD2", 32: "MOD3", 128: "MOD5"}
_KEYS = dict(
    pair.split("=")
    for pair in "enter=return eingabe=return leertaste=space esc=escape entf=delete del=delete links=left rechts=right "
    "hoch=up runter=down page_up=prior pageup=prior page_down=next pagedown=next rücktaste=backspace druck=print "
    ",=comma .=period -=minus".split()
)
_DIGITS = {f"code:{9 + n}": str(n % 10) for n in range(1, 11)}  # the row of numbers, whatever the keyboard layout


@dataclass(frozen=True)
class Bind:
    """`effect`, for those that are not like the others: "session" (it ends, or
    the computer goes off), "menu" (offers that), "kill", "close", "lock" or
    "unknown" (a function nobody can look into)."""

    mask: int
    key: str
    shown: str  # the key as it stands in the config
    submap: str = ""
    does: str = ""
    program: str = ""
    effect: str = ""
    ref: str = ""  # where the running Hyprland keeps what it runs
    mouse: bool = False  # only makes sense with the mouse

    @property
    def keys(self) -> str:
        return " + ".join([*modifiers(self.mask), self.shown])


def combo(text: str) -> tuple[int, str]:
    """("SUPER + Q") -> (64, "q"), however they or Claude write it."""
    parts = [p for p in re.split(r"\s*\+\s*|\s+", re.sub(r"\+\s*$", "plus", text.strip())) if p]
    mask = 0
    while len(parts) > 1 and parts[0].upper() in _NAMES:
        mask |= _NAMES[parts.pop(0).upper()]
    key = " ".join(parts).lower()
    return mask, _DIGITS.get(key) or _KEYS.get(key, key)


def modifiers(mask: int) -> list[str]:
    return [name for bit, name in _ORDER.items() if mask & bit]


_recorded: list[dict] = []


def remember(recorded: list[dict]) -> None:
    """What the config was found to bind, for `bound()`."""
    global _recorded
    _recorded = recorded


def bound() -> list[Bind]:
    """The keys that are bound right now."""
    live = [
        b
        for b in hypr.query("binds")
        if not b.get("catch_all") and not str(b.get("description")).startswith("freefall")
    ]
    config: dict[tuple[int, str, str], list[dict]] = {}
    for item in _recorded:
        if not item.get("off"):
            config.setdefault((*combo(item["keys"]), item.get("submap") or ""), []).append(item)
    out = []
    for b, details in zip(live, _details([str(b.get("arg") or 0) for b in live])):
        shown = str(b.get("key") or f"code:{b.get('keycode')}")
        mask, key, submap = int(b.get("modmask") or 0), combo(shown)[1], str(b.get("submap") or "")
        name = re.sub(r"^HL\.Dispatcher\((.*)\)$", r"\1", str(b.get("dispatcher"))).split(":")[0]
        same = config.get((mask, key, submap), [])
        item = next((r for r in same if str(r.get("does")).rsplit(".", 1)[-1] == name), {})
        if item:
            same.remove(item)  # a second one on this key is another line of the config
        does, program, effect = _meaning(name, details, item)
        if said := " ".join(str(b.get("description") or "").split()):
            does = clean(said)[:60]
        shown = shown.upper() if len(shown) == 1 else shown
        out.append(Bind(mask, key, shown, submap, does, program, effect, str(b.get("arg") or ""), bool(b.get("mouse"))))
    return out


# What a dispatcher was given, or where a function stands.
_ASK = r"""(function()
  local registry, out = debug.getregistry(), {}
  for ref in ("%s"):gmatch("%%d+") do
    local run, words = registry[tonumber(ref)], {}
    local about = type(run) == "function" and debug.getinfo(run, "S")
    if about and about.what == "Lua" then
      words = { about.source, about.linedefined, about.lastlinedefined }
    elseif about then
      for i = 1, 8 do
        local name, value = debug.getupvalue(run, i)
        if not name then break end
        words[i] = tostring(value)
      end
    end
    out[#out + 1] = table.concat(words, "\x1f")
  end
  return table.concat(out, "\x1e")
end)()"""


def _details(refs: list[str]) -> list[list[str]]:
    try:
        reply = hypr.value(_ASK % " ".join(ref if ref.isdigit() else "0" for ref in refs))
    except hypr.HyprlandError:
        reply = ""
    details = [one.split("\x1f") for one in reply.split("\x1e")]
    return details if len(details) == len(refs) else [[""] for _ in refs]


def _meaning(name: str, details: list[str], item: dict) -> tuple[str, str, str]:
    """(what it does, program, effect)"""
    first = (item.get("args") or [None])[0]
    if name == "function":
        source = _lines(details)
        effects = [(str(e.get("does")), (e.get("args") or [None])[0]) for e in item.get("effects") or ()]
        kinds = [_effect(does, str(what)) for does, what in effects] + [_effect("", source) if source else "unknown"]
        does = ", ".join(dict.fromkeys(action(does, what) for does, what in effects))
        effect = next((e for e in ("session", "menu", "kill", "unknown", "close", "lock") if e in kinds), "")
        return does[:80] or "a function of their own", "", effect
    if name in ("exec_cmd", "exec_raw"):
        line = details[0] or str(first or "")
        return command(line) or "a command", program(line), _effect(name, line) if line else "unknown"
    effect = _effect(name, " ".join([*details, str(first or "")]))
    if item:
        return action(str(item.get("does")), first), "", effect
    known = [d for d in details if d and d != "nil" and not re.match(r"(?:table|function|userdata): ", d)]
    return clean(" ".join([name.replace("_", " "), *known]))[:40], "", effect


def _lines(details: list[str]) -> str:
    """The lines of a function in the config. "" if they are not to be had."""
    try:
        path, first, last = details[0].removeprefix("@"), int(details[1]), int(details[2])
        return "\n".join(Path(path).read_text("utf-8", "replace").splitlines()[first - 1 : last])
    except (IndexError, ValueError, OSError):
        return ""


def press(b: Bind) -> None:
    """Run exactly what Hyprland runs when that key is pressed."""
    if not b.ref.isdigit():
        raise hypr.HyprlandError(f"{b.keys} cannot be run from here")
    hypr.lua(f"hl.dispatch(debug.getregistry()[{b.ref}])")


# --- what ends the session

_ENDS = re.compile(
    r"(?i)\b(?:power-?off|reboot|shutdown|halt|hibernate|suspend|hybrid-sleep|kexec|log-?out|hyprshutdown)\b"
    r"|\b(?:terminate|kill)-(?:session|user|seat)\b|\buwsm\s+stop\b|\bdispatch\s+exit\b|\bdsp\.exit\b"
    r"|\bsystemctl\b[^;|&\n]*\b(?:exit|sleep|stop\s+\S*(?:session|wayland|hyprland))"
    r"|\b(?:init|telinit)\s+[06]\b|\brtcwake\b|\bkill\s+(?:-\S+\s+)?-1\b"
    r"|\b(?:pkill|killall|kill)\b[^;|&\n]*(?:hyprland|wayland-wm|\$USER|\$UID)"
)
_MENU = re.compile(
    r"(?i)power-?_?menu|\bwlogout\b|\bwleave\b|\bnwg-bar\b|(?:session|logout|exit|leave)-?_?(?:menu|screen)"
)
_KILLS = re.compile(
    r"(?i)\bhyprctl\s+kill\b|\bwindow\.kill\b|\bdispatch\s+(?:forcekill|kill(?!active)|signal)\w*|"
    r"\bkill\b[^;|&\n]*\bactivewindow\b"
)
_CLOSES = re.compile(r"(?i)\bdispatch\s+(?:killactive|closewindow)\b|\bwindow\.close\b")
_LOCKS = re.compile(r"(?i)\b(?:hypr|sway|gtk|way|i3|s)?lock\b|\block-?(?:session|screen)\b")


def _effect(name: str, text: str) -> str:
    if name == "exit":
        return "session"
    if (what := name.rsplit(".", 1)[-1]) in ("kill", "signal", "close"):
        return "close" if what == "close" else "kill"
    for part in (text, _script(text)):
        for effect, pattern in (("menu", _MENU), ("session", _ENDS), ("kill", _KILLS), ("close", _CLOSES)):
            if part and pattern.search(part):
                return effect
    return "lock" if name in ("exec_cmd", "exec_raw", "global") and _LOCKS.search(text) else ""


def _script(line: str) -> str:
    """What stands in the script of theirs that a command runs. The menu to
    switch the computer off often is one, under any name."""
    for word in (word for part in _parts(line) for word in part[:2]):
        path = Path(os.path.expandvars(os.path.expanduser(word)))
        if "/" not in word:
            path = Path(shutil.which(word) or path)
        try:
            if (
                not re.match(r"/(?:usr/(?!local/)|s?bin/)", str(path))
                and path.is_absolute()
                and path.stat().st_size < 65536
            ):
                text = path.read_bytes()
                if text.startswith(b"#!"):
                    return text.decode("utf-8", "replace")
        except (OSError, RuntimeError, ValueError):
            pass
    return ""


# --- in words

_WAYS = {"l": "left", "r": "right", "u": "up", "d": "down", "t": "up", "b": "down"}
_SWITCH = {"enable": "on", "on": "on", "disable": "off", "off": "off"}  # any other word switches


def place(spec: dict) -> str:
    """Where a window or the focus goes, in words."""
    if (way := spec.get("direction")) is not None:
        return _WAYS.get(str(way), str(way))
    if (workspace := spec.get("workspace")) is not None:
        name = clean(str(workspace)).removesuffix(" silent")
        if name.startswith("special"):
            return f"scratchpad {name[8:]}".strip()
        if step := re.fullmatch(r"[erm]?([+-])1", name):
            return "next workspace" if step[1] == "+" else "previous workspace"
        return {"previous": "last workspace", "empty": "empty workspace"}.get(name, f"workspace {name}")
    if (monitor := spec.get("monitor")) is not None:
        return f"monitor {_WAYS.get(str(monitor), clean(str(monitor)))}"
    return ""


def action(name: str, first: Any = None) -> str:
    """One of `hl.dsp`'s actions with what it was given, in few words."""
    spec = first if isinstance(first, dict) else {}
    word = clean(str(first)) if isinstance(first, (str, int, float)) else ""
    where, how = place(spec), _SWITCH.get(str(spec.get("action")), "on/off")
    match name:
        case "exec_cmd" | "exec_raw":
            return command(str(first or "")) or "a command"
        case "focus" if where:
            return where if "workspace" in where or "scratchpad" in where else f"focus {where}"
        case "focus":
            return (
                "focus the last window" if spec.get("last") else f"focus {clean(str(spec.get('window') or 'a window'))}"
            )
        case "window.move" if where:
            stays = " and stay" if spec.get("follow") is False else ""
            return f"move window {where}" if "direction" in spec else f"send window to {where}{stays}"
        case "window.resize":
            return f"resize window {spec.get('x', 0)},{spec.get('y', 0)}" if spec else "resize window"
        case "window.float" | "window.pin":
            return f"{name[7:]} window {how}"
        case "window.fullscreen":
            return "maximize" if spec.get("mode") == "maximized" else "fullscreen"
        case "workspace.toggle_special":
            return f"scratchpad {word}".strip()
        case "group.toggle":
            return "group on/off"
        case "exit":
            return "leave Hyprland"
        case "dpms":
            return f"screens {how}"
        case "submap":
            return "leave this mode" if word == "reset" else f"mode {word}"
        case "send_shortcut" | "send_key_state":
            return "sends a key"
    words = name.replace("_", " ").split(".")  # window.close -> close window
    return " ".join(w for w in (*reversed(words), where or word) if w)[:40]


# Programs whose arguments are nobody's business: they type, send or unlock something.
_HUSH = set(
    "wtype ydotool xdotool dotool echo printf curl wget http https xh ssh sshpass mosh scp sftp rsync mysql psql mariadb "
    "redis-cli pass gopass op bw rbw keepassxc-cli secret-tool gpg openssl notify-send wl-copy xclip xsel docker podman "
    "kubectl aws gcloud az gh glab restic borg rclone hass-cli nmcli iwctl wpa_cli mosquitto_pub cat tee sed awk jq".split()
)
_WRAPPERS = set("exec env nohup setsid uwsm uwsm-app app2unit systemd-run sudo doas time nice ionice".split())
_SHELLS = set("sh bash zsh fish dash ash".split())
_RUNNERS = _SHELLS | set("python python3 node lua luajit perl ruby bun deno".split())
_KEYWORDS = set("then do else ! {".split())
_ASIDE = set(  # what a line of shell does around the program it is about
    "command which type test [ [[ pidof pgrep sleep if elif fi for in done while until case esac true false wait cd "
    "export set unset local read trap return exit eval source . }".split()
)
_REDIRECT = re.compile(r"(?:\d|&)?>{1,2}\s*&?\s*[^\s;&|)]+|<{1,3}\s*[^\s;&|)]+")
_SECRET = re.compile(
    r"(?i)pass|secret|token|key|auth|bearer|cred|pwd|otp|pin\b|user|login|cookie|header|session|account|code"
)
_LETS_IN = re.compile(r"(?i)login|vpn|passw|secret|unlock|decrypt|mount")  # a program called so gets some
_TELLS = re.compile(r"(?i)passw|passphrase|secret|token|api-?key|bearer|credential|\bpwd\b|\botp\b|\bpin\b")
_TAKES_VALUE = re.compile(r"-[pPuUkKHWdF]")
_PLAIN = re.compile(
    r"[^\W\d](?:[^\W\d]|[.:+-]){0,23}|[-+]?\d{1,5}(?:[.:x]\d{1,5})?[%+-]?[a-z]{0,2}[+-]?|@[A-Z_]{1,24}@|--?[A-Za-z][A-Za-z-]{1,23}"
)
_FILLERS = {"ipc", "call"}  # "dms ipc call spotlight toggle"


def _parts(line: str) -> list[list[str]]:
    """The programs in a line of shell with their arguments, without what only
    wraps them or looks whether they are there."""
    line = _REDIRECT.sub(" ", line).replace("\n", " ; ")
    try:
        reader = shlex.shlex(line, posix=True, punctuation_chars=";&|()`")
        reader.whitespace_split, reader.commenters = True, ""
        words = list(reader)
    except ValueError:  # a quote that never ends
        words = re.sub(r"[;&|()`\"']+", " ; ", line).split()
    parts: list[list[str]] = [[]]
    for word in words:
        if word.strip(";&|()`"):
            parts[-1].append(word)
        elif word:
            parts.append([])
    out = []
    for part in parts:
        while part and (part[0] in _WRAPPERS | _KEYWORDS or re.match(r"\w+=", part[0])):
            if (wrapper := part.pop(0)) in _WRAPPERS:
                part = _without_options(part[1:] if wrapper == "uwsm" and part[:1] == ["app"] else part)
        if part and os.path.basename(part[0]) in _SHELLS and "-c" in part[:-1]:
            out += _parts(part[part.index("-c") + 1])
        elif part and part[0] not in _ASIDE and re.match(r"[\w~/.$]", part[0]):
            out.append(part)
    # "pkill rofi || rofi": it is about the second
    return [p for p in out if os.path.basename(p[0]) not in ("pkill", "killall", "kill")] or out


def _without_options(part: list[str]) -> list[str]:
    """What a wrapper runs: "-u anna -- kitty" -> "kitty"."""
    if "--" in part:
        return part[part.index("--") + 1 :]
    while part and part[0].startswith("-"):
        part = part[2 if re.fullmatch(r"-[ugnpast]", part[0]) else 1 :]
    return part


def _called(part: list[str]) -> tuple[str, list[str]]:
    """(name, arguments) of a program, or of the script it runs."""
    name, rest = os.path.basename(part[0]), part[1:]
    if name in _RUNNERS and {"-c", "-e"} & set(rest):
        return name, []
    if name in _RUNNERS and (script := next((w for w in rest if not w.startswith("-")), "")):
        return os.path.basename(script), []
    return name, rest


def program(line: str) -> str:
    parts = _parts(line)
    return clean(_called(parts[0])[0])[:32] if parts else ""


def command(line: str) -> str:
    """What a line of shell runs, in words that may be passed on."""
    told = []
    for name, rest in map(_called, _parts(line)[:3]):
        words, skip = [clean(name)[:32]], False
        for word in rest if name not in _HUSH and not _LETS_IN.search(name) else ():
            if skip:
                skip = False
            elif re.match(r"-[pP]\w", word):
                continue  # mysql -pPASSWORD
            elif link := re.match(r"(?i)https?://(?:[^/@\s]*@)?([a-z0-9.-]+)", word):
                words.append(link[1])
            elif word.startswith("-") and _SECRET.search(word) or _TAKES_VALUE.fullmatch(word):
                skip = "=" not in word
            elif _PLAIN.fullmatch(word) and word not in _FILLERS:
                words.append(word)
                skip = bool(_TELLS.search(word))
        while len(words) > 1 and len(" ".join(words)) > 48:
            words.pop()
        told.append(" ".join(words))
    return ", ".join(dict.fromkeys(told))


# The last look at everything that goes out, wherever it comes from.
_NEVER = tuple(
    (re.compile(pattern), instead)
    for pattern, instead in (
        (r"\b[A-Za-z][\w+.-]*://[^\s/@]*@", ""),
        (r"/(?:home|Users)/[^/\s\"']+", "~"),
        (r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "…"),
        (r"\b(?:sk|pk|rk|gh[a-z]|github_pat|glpat|xox[a-z]|hf|AKIA|ASIA|AIza|eyJ|ya29)[-_.]?[\w-]{8,}[\w.-]*", "…"),
        (r"(?i)((?:passw|passphrase|secret|token|api[-_]?key|pwd)[\w-]*\s*[=:]\s*|bearer\s+)[^\s,;]+", r"\1…"),
        (r"(?i)(\s--?[\w-]*(?:pass|secret|token|key)[\w-]*[ =])[^\s,;]+", r"\1…"),
        (r"\b(?!XF86)(?=\w*\d)(?=\w*[A-Za-z])\w{20,}\b", "…"),
        (r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4,12}){3,4}\b|\b\d{9,}\b", "…"),
    )
)


def clean(text: str) -> str:
    for pattern, instead in _NEVER:
        text = pattern.sub(instead, text)
    return text
