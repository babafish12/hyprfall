"""Two readings of a shell line that need more than a pattern: does it delete
the whole disk, a home folder or a system folder (`deletes_everything`), and
does it run a file it has just downloaded (`runs_downloaded_file`).

`runs_downloaded_file` is Freefall's own, from its versions after 0.3.2.
Freefall also refuses every `rm -r`; here only the targets nobody means count,
so that `rm -r build` still runs.

This reads text, it does not run a shell: variables, scripts in files and other
programs that delete get past it. It is plain Python with ASCII classes only,
so that the Rust gate (clients/brain/gate/src/shell_text.rs) reads the same.
Both take the output of gate.normalize_for_deny.
"""

import re

_BLANK = r"[ \t\n\r\f\v]"
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _last_part(word: str) -> str:
    return word.rsplit("/", 1)[-1]


# --- deleting everything ---------------------------------------------------

# Programs that run the command after them.
_RUNS_NEXT = frozenset(
    "env command builtin exec nohup nice ionice chrt setsid time timeout stdbuf unbuffer caffeinate arch flock "
    "parallel taskset unshare busybox toybox sudo doas su pkexec run0 xargs eval sh bash zsh dash ksh ash csh tcsh "
    "mksh yash fish".split()
)
_SHELLS = frozenset("sh bash zsh dash ksh ash csh tcsh mksh yash fish".split())
_KEYWORDS = frozenset("if then elif else while until do ! { }".split())
_DELETERS = frozenset(("rm", "unlink", "shred"))
_TOP = frozenset(
    "home users root bin boot dev etc lib lib32 lib64 libx32 mnt media opt proc run sbin srv sys usr var nix "
    "system library applications volumes private".split()
)
_UNDER = {
    "usr": frozenset("bin include lib lib32 lib64 libexec local sbin share src".split()),
    "var": frozenset(("lib",)),
    "private": frozenset(("etc", "var")),
}
_NARROWS = frozenset(
    "-mtime -mmin -ctime -cmin -atime -amin -size -empty -user -group -uid -gid -perm -links -inum -newer "
    "-regex -iregex -lname -ilname -samefile".split()
)
_NAMES = frozenset("-name -iname -path -ipath -wholename -iwholename".split())

_HIDDEN_NAME = re.compile(rf"\$\(+{_BLANK}*([\w./-]+){_BLANK}*\)+|`{_BLANK}*([\w./-]+){_BLANK}*`", re.A)
_SAID = re.compile(rf"\$\({_BLANK}*(?:echo|printf){_BLANK}+([^()`]*)\)|`{_BLANK}*(?:echo|printf){_BLANK}+([^()`]*)`")
_QUOTED_MARK = re.compile(r"""\\([();])|(['"])[();]['"]""")
_REDIRECTION = re.compile(rf"[0-9]{{0,2}}(?:>>?|<)&?{_BLANK}*[^ \t\n\r\f\v;&|()<>`]*")
_COMMAND_END = re.compile(r"[;&()`\r\n]+")
_WORDS = re.compile(r"[^ \t\n\r\f\v]+")
_BRACES = re.compile(r"\{([^{}]*,[^{}]*)\}")
_HOME = re.compile(r"\$HOME(?![A-Za-z0-9_])|\$\{HOME(?![A-Za-z0-9_])[^}]*\}")
_EVERY = re.compile(r"(?:[*?.]|\[[!^][^\]]*\])*\*(?:[*?.]|\[[!^][^\]]*\])*")
_RECURSIVE = re.compile(r"-[A-Za-z]*[rR][A-Za-z]*|--r(?:e(?:c(?:u(?:r(?:s(?:i(?:ve?)?)?)?)?)?)?)?")


def _name(word: str) -> str:
    return _last_part(word).translate(_ASCII_LOWER)


def _spelled_out(word: str) -> list[str]:
    """`~/{*,.*}` as the words the shell makes of it, up to 64."""
    done, waiting = [], [word]
    while waiting and len(done) + len(waiting) <= 64:
        w = waiting.pop()
        m = _BRACES.search(w)
        if m is None:
            done.append(w)
        else:
            waiting += [w[: m.start()] + part + w[m.end() :] for part in m.group(1).split(",")]
    return done + waiting


def _place(word: str, here: list[str] | None) -> list[str] | None:
    """The folders of a path from the root on, a home folder as home and its
    name; None when it depends on a folder this text does not name."""
    m = _HOME.match(word)
    if m is not None:
        parts, rest = ["home"], "~" + word[m.end() :]
    elif word.startswith("~"):
        parts, rest = ["home"], word
    elif word.startswith("/"):
        parts, rest = [], word
    elif here is None:
        return None
    else:
        parts, rest = list(here), word
    for part in rest.split("/"):
        if part == "..":
            del parts[-1:]
        elif part not in ("", "."):
            parts.append(part.translate(_ASCII_LOWER))
    return parts


def _protected(place: list[str] | None, home_too: bool = True) -> bool:
    """The root, a home folder, all of them, or a folder of the system: the
    folder itself or everything in it."""
    if place is None:
        return False
    parts = list(place)
    while parts and _EVERY.fullmatch(parts[-1]):
        parts.pop()
    if not parts:
        return True
    if parts[0] in ("home", "users"):
        return home_too and len(parts) <= 2
    if len(parts) == 1:
        return parts[0] in _TOP or any(ch in "*?[" for ch in parts[0])
    return len(parts) == 2 and parts[1] in _UNDER.get(parts[0], ())


def _any_protected(words: list[str], here: list[str] | None, home_too: bool = True) -> bool:
    return any(_protected(_place(w, here), home_too) for word in words for w in _spelled_out(word))


def _rm_deletes(args: list[str], here: list[str] | None) -> bool:
    recursive, targets, options = False, [], True
    for a in args:
        if options and a == "--":
            options = False
        elif options and a.startswith("-") and a != "-":
            recursive = recursive or _RECURSIVE.fullmatch(a) is not None
        else:
            targets.append(a)
    if not recursive:  # `rm ~/*` still takes every file in it
        targets = [w for t in targets for w in _spelled_out(t) if _EVERY.fullmatch(_last_part(w))]
    return _any_protected(targets, here)


def _find_reaches(args: list[str], here: list[str] | None) -> bool:
    """Whether find walks all of a protected place. In a home folder a test
    such as -name '*.pyc' picks out files, and that is ordinary work."""
    i = 0
    while i < len(args) and args[i] in ("-H", "-L", "-P"):
        i += 1
    start = i
    while i < len(args) and not args[i].startswith("-") and args[i] != "!":
        i += 1
    paths = args[start:i] or ["."]
    narrow = False
    for k in range(i, len(args)):
        if k > 0 and args[k - 1] in ("!", "-not"):
            continue
        if args[k] in _NARROWS or args[k].startswith("-newer"):
            narrow = True
        elif args[k] in _NAMES and k + 1 < len(args) and not _EVERY.fullmatch(_last_part(args[k + 1])):
            narrow = True
    return _any_protected(paths, here, home_too=not narrow)


def _find_deletes(args: list[str]) -> bool:
    for k, a in enumerate(args):
        if a == "-delete":
            return True
        if a in ("-exec", "-execdir", "-ok", "-okdir"):
            runs, _ = _command(args[k + 1 :])
            return bool(runs) and _name(runs[0]) in _DELETERS
    return False


def _command(words: list[str], wrapped: bool = False) -> tuple[list[str], bool]:
    """A command without what only starts it (`env A=1`, `sh -c`), and
    whether xargs hands it more arguments."""
    i = 0
    while i < len(words) and (words[i] in _KEYWORDS or _assigns(words[i])):
        i += 1
    words = words[i:]
    if not words or not (wrapped or _name(words[0]) in _RUNS_NEXT):
        return words, False
    for k, w in enumerate(words):
        if _name(w) in ("rm", "find"):
            return words[k:], any(_name(x) in ("xargs", "parallel") for x in words[:k])
        if _name(w) == "cd":
            return words[k:], False
    return words, False


def _assigns(word: str) -> bool:
    name, eq, _ = word.partition("=")
    return bool(eq) and bool(name) and all(c == "_" or (c.isascii() and c.isalnum()) for c in name)


def deletes_everything(text: str) -> bool:
    """True for a line that deletes the root, a home folder, a system folder
    or everything in one: `rm -r -f ~`, `find / -delete`, `cd / && rm -r *`."""
    text = _QUOTED_MARK.sub(" ", text)
    text = text.replace("'", "").replace('"', "").replace("\\", "").replace("<<<", " ")
    text = _SAID.sub(lambda m: m.group(1) or m.group(2) or "", text)
    text = _HIDDEN_NAME.sub(lambda m: m.group(1) or m.group(2), text)
    text = _REDIRECTION.sub(" ", text)
    here: list[str] | None = None
    for command in _COMMAND_END.split(text):
        stages = [_WORDS.findall(stage) for stage in command.split("|")]
        for words in stages:
            for k, w in enumerate(words):
                if w.startswith("#"):
                    del words[k:]
                    break
        last_shell = max((n for n, words in enumerate(stages) if words and _name(words[0]) in _SHELLS), default=-1)
        given = False  # an earlier stage lists a protected place for xargs
        for n, words in enumerate(stages):
            words, more = _command(words, wrapped=n < last_shell)
            if not words:
                continue
            name, args = _name(words[0]), words[1:]
            if name == "rm" and (_rm_deletes(args, here) or (more and given)):
                return True
            if name == "find":
                reaches = _find_reaches(args, here)
                if reaches and _find_deletes(args):
                    return True
                given = given or reaches
            elif name in ("echo", "printf", "ls"):
                given = given or _any_protected([a for a in args if not a.startswith("-")], here)
            elif name in ("cd", "pushd"):
                to = [a for a in args if not a.startswith("-")]
                here = _place(to[0] if to else "~", here)
    return False


# --- downloading a file and running it --------------------------------------

# Download, then run the file in a later command: `curl -o a.sh x; bash a.sh`,
# `wget -O a.sh x && sh a.sh`, `curl -O x/a.sh && chmod +x a.sh && ./a.sh`.
# Only the places a download is saved to count as saved names, in a command
# with curl or wget in it: the -o/-O target (also `-oa.sh`, `-fsSLo a.sh`,
# `--output-document=a.sh`), a `> a.sh` or `| tee a.sh` target, and the last
# part of a URL path in the curl or wget stage, which curl -O and wget save
# to. A later command runs one when a pipeline stage starts (after wrappers
# such as env, nohup or timeout 5) with a shell, python, perl, ruby, node,
# php, osascript, source or `.` whose first argument is that file, or with
# the file as a path (`./a.sh`, `/tmp/a.sh`). Reading the file (`cat
# file.json`), running a local script on it (`python3 parse.py file.json`)
# or prose that names curl (`curl is great; python is better`) is not
# denied. The check stops at a line break, as the pipe scan in DENY_TEXT
# does. Names compare by their last path part, ASCII letters folded.
# Plain Python, not one more regex: matching a saved name against a later
# command needs a backreference, which can go quadratic at the
# 2,000-character `type` cap. One pass, so the cost is linear. ASCII
# classes only, so the Rust gate (clients/brain/gate/src/shell_text.rs) reads words the same way.
_LINE_SPLIT = re.compile(r"[\r\n]+")
_COMMAND_LIST_SPLIT = re.compile(r"[;&]+")
_WORD = re.compile(r"""[^ \t\n\r\f\v'"<>|]+""")
_SAVE_TOKEN = re.compile(r"""[^ \t\n\r\f\v'"<>|]+|>""")
_FETCH_NAMES = frozenset({"curl", "wget"})
_OUTPUT_OPTION = re.compile(r"-[A-Za-z0-9]*[oO]|--output|--output-document")
_ATTACHED_OUTPUT = re.compile(r"--(?:output|output-document)=(.+)|-[A-Za-z0-9]*?[oO](.+)")
_RUNNER_NAME = re.compile(
    r"(?:(?:ba|z|da|k|a|c|tc|mk|ya)?sh|fish|python[0-9.]*|perl[0-9.]*|ruby|node(?:js)?|php[0-9.]*|osascript|source|\.)",
    re.I | re.A,
)
_WRAP_NAME = re.compile(
    r"(?:env|command|exec|nohup|xargs|busybox|nice|setsid|time|stdbuf|timeout|sudo|doas|"
    r"caffeinate|unbuffer|arch|ionice|chrt|flock|parallel|taskset|unshare)",
    re.I | re.A,
)
_WRAP_ARG = re.compile(r"[A-Za-z0-9_]+=.*|[0-9][0-9.]*[smhdSMHD]?")


def _file_name(word: str) -> str:
    return _last_part(word.rstrip("/")).translate(_ASCII_LOWER)


def _is_fetch(word: str) -> bool:
    return _last_part(word).translate(_ASCII_LOWER) in _FETCH_NAMES


def _add_name(names: set[str], word: str) -> None:
    name = _file_name(word)
    if name and name != "-":
        names.add(name)


def _saved_names(command: str) -> set[str]:
    """Where the curl or wget in this command saves: -o/-O and > targets,
    tee arguments, and URL path ends in the curl or wget stage."""
    names: set[str] = set()
    for stage in command.split("|"):
        tokens = _SAVE_TOKEN.findall(stage)
        fetch = any(_is_fetch(t) for t in tokens)
        tee = bool(tokens) and _file_name(tokens[0]) == "tee"
        take = False
        for i, t in enumerate(tokens):
            if t == ">":
                take = True
                continue
            if take:
                # The target; a URL after -O also counts by its path below.
                take = False
                _add_name(names, t)
            elif t.startswith("-"):
                if _OUTPUT_OPTION.fullmatch(t):
                    take = True
                elif m := _ATTACHED_OUTPUT.fullmatch(t):
                    _add_name(names, m.group(1) or m.group(2))
                continue
            if tee and i > 0:
                _add_name(names, t)
            elif fetch and "/" in t and not _is_fetch(t):
                _add_name(names, re.split(r"[?#]", t, maxsplit=1)[0])
    return names


def _runs_saved(words: list[str], saved: set[str]) -> bool:
    i = 0
    while i < len(words) and (_WRAP_NAME.fullmatch(_last_part(words[i])) or _WRAP_ARG.fullmatch(words[i])):
        i += 1
        while i < len(words) and words[i].startswith("-"):
            i += 1
    if i == len(words):
        return False
    if "/" in words[i] and _file_name(words[i]) in saved:
        return True
    if _RUNNER_NAME.fullmatch(_last_part(words[i])):
        args = [w for w in words[i + 1 :] if not w.startswith("-")]
        return bool(args) and _file_name(args[0]) in saved
    return False


def runs_downloaded_file(text: str) -> bool:
    """True when a later command on the same line runs a file an earlier
    curl or wget on it saved."""
    for line in _LINE_SPLIT.split(text):
        saved: set[str] = set()
        for command in _COMMAND_LIST_SPLIT.split(line):
            if saved and any(_runs_saved(_WORD.findall(stage), saved) for stage in command.split("|")):
                return True
            if any(_is_fetch(w) for w in _WORD.findall(command)):
                saved |= _saved_names(command)
    return False
