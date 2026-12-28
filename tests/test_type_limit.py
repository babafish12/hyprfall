"""A type line longer than the input backend takes is refused whole, and a key
held before a refused line is still let go."""

from __future__ import annotations


def test_key_descriptions_name_the_code_and_the_flags():
    from freefall.act import events
    from freefall.commands import parse_line

    chord = events.plan_events(parse_line("press cmd+return"), None, events.HeldState())
    assert [e.describe() for e in chord] == [
        "key_down(cmd=0x37) flags=0x100000",
        "key_down(return=0x24) flags=0x100000",
        "key_up(return=0x24) flags=0x100000",
        "key_up(cmd=0x37)",
    ]


def test_a_type_line_over_the_limit_types_nothing():
    import asyncio

    from freefall.act.executor import Executor
    from freefall.clock import SessionClock
    from freefall.commands import parse_line

    class Backend:
        max_type_chars = 1_000

        def __init__(self):
            self.posted = []

        def post(self, ev):
            self.posted.append(ev)

    b = Backend()
    ex = Executor(b, SessionClock(), live=True)
    res = asyncio.run(ex.execute(parse_line('type "' + "a" * 1_001 + '"'), None))
    assert b.posted == [] and res.error.startswith("type of 1001 characters refused")
    assert "Split the text into type lines of at most 1000 characters" in res.error
    res = asyncio.run(ex.execute(parse_line('type "' + "a" * 1_000 + '"'), None))
    assert res.error is None and "".join(e.text for e in b.posted if e.kind == "unicode") == "a" * 1_000


def test_a_long_type_line_is_refused_by_the_brain_and_the_run_goes_on(monkeypatch):
    # The executor's refusal stopped a live CLI run (stops_on_refused_line), so
    # the model could not split the text. The brain refuses it first, skips the
    # rest of that turn (a Return must not submit an empty field), tells the
    # model to split it, and the next turn types the parts.
    import asyncio

    from brain_host import as_brain_host
    from test_brain import make

    as_brain_host(monkeypatch, "windows")
    scripts = [
        'type "abcdefghijkl"\npress enter\ndone "typed"\n',
        'type "abcdef"\ntype "ghijkl"\npress enter\ndone "typed"\n',
    ]
    brain, provider, backend, _ = make(scripts, platform="windows", early_done_threshold=None, verify_done=False)
    brain.cfg.dry_run = False
    backend.max_type_chars = 10
    result = asyncio.run(brain.run("type the code and submit it"))

    assert not brain.killswitch.stopped
    # The fake screen never changes, so the done check reports "unverified";
    # what matters is that the second turn ran.
    assert result.status != "stopped" and result.turns >= 2
    typed = [e.text for e in backend.posted if e.kind == "unicode"]
    assert typed[:2] == ["abcdef", "ghijkl"]  # the long line never went out; the split ones did
    assert "abcdefghijkl" not in typed
    ctx2 = provider.calls[1]["messages"][1].content
    assert "type of 12 characters refused" in ctx2 and "Split the text" in ctx2
    assert "(skipped: an earlier line was refused)" in ctx2


def _held_after_turn_one(monkeypatch, script: str, **cfg):
    import asyncio

    from brain_host import as_brain_host
    from test_brain import make

    as_brain_host(monkeypatch, cfg.get("platform", "windows"))
    brain, provider, backend, _ = make(
        [script, 'done "ok"\n'], early_done_threshold=None, verify_done=False, max_turns=2, **cfg
    )
    brain.cfg.dry_run = False
    backend.max_type_chars = 10
    asyncio.run(brain.run("type it with shift held"))
    downs = [e.key for e in backend.posted if e.kind == "key_down"]
    ups = [e.key for e in backend.posted if e.kind == "key_up"]
    ctx2 = provider.calls[1]["messages"][1].content
    return downs, ups, ctx2, brain


def test_a_release_still_runs_after_a_refusal_skips_the_turn(monkeypatch):
    # hold shift; a refused long type line; release shift: the skip used to
    # take the release too, and shift stayed down into the next turn.
    downs, ups, ctx2, brain = _held_after_turn_one(
        monkeypatch, 'hold shift\ntype "abcdefghijkl"\npress enter\nrelease shift\ndone "typed"\n', platform="windows"
    )
    assert downs == ["shift"] and ups == ["shift"]  # Return skipped, shift let go
    # Let go in turn one, not only by the end-of-run release.
    assert "release shift (ok)" in ctx2 and "release shift (skipped" not in ctx2
    assert "type of 12 characters refused" in ctx2
    assert "press enter (skipped: an earlier line was refused)" in ctx2
    assert not brain.executor.held.keys


def test_a_release_still_runs_after_a_background_refusal(monkeypatch):
    # Same on main for Background mode: a global shortcut skips the rest of the turn.
    downs, ups, ctx2, brain = _held_after_turn_one(
        monkeypatch,
        'hold shift\npress alt+tab\nrelease shift\ndone "switched"\n',
        platform="windows",
        background=True,
        app_client=True,
        app_response_timeout_s=0.05,
    )
    assert downs == ["shift"] and ups == ["shift"]
    assert "release shift (ok)" in ctx2 and "release shift (skipped" not in ctx2
    assert "refused: in Background mode" in ctx2
    assert not brain.executor.held.keys
