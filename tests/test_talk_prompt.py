"""What Claude is told: what is in each message, and in which order. Whether it
does the right thing with it, only the real one can show."""

from __future__ import annotations

import re
import sys

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall.commands import Command, parse_line
    from freefall.talk import prompt
    from freefall.talk.lines import LONGEST_LOOK_S, Clear, Done, Heard, Ignore, Look, Step, read


def in_order(text: str, *parts: str) -> bool:
    """Whether all of them are in it, each after the one before."""
    places = [text.find(part) for part in parts]
    return -1 not in places and places == sorted(places)


def listed() -> list[str]:
    """The lines the standing rules show Claude how to write, without what is said about them."""
    commands = prompt.SYSTEM.split("\n\nHow you work")[0].split("\n\n", 2)[2]
    return [re.split(r"\s{2,}", line)[0] for line in commands.splitlines() if re.match(r"\S.*?\s{2,}\S", line)]


# --- the standing rules


def test_the_lines_claude_is_shown_are_read_as_they_are_meant():
    shown = {line.split()[0]: line for line in listed() if not line.startswith("look")}
    steps = {"click", "type", "press", "open", "scroll", "drag", "inspect"}
    assert steps | {"show", "circle", "arrow", "clear", "done", "ignore"} <= set(shown)
    assert isinstance(read(shown["done"]), Done) and isinstance(read(shown["ignore"]), Ignore)
    assert isinstance(read(shown["clear"]), Clear)
    assert [read(line) for line in listed() if line.startswith("look")] == [Look(), Look(30)]


def test_every_way_to_click_that_claude_is_shown_can_be_run():
    line = next(line for line in prompt.SYSTEM.splitlines() if line.startswith("click X Y"))
    ways = [line.split(" | ")[0], *line.split("also: ")[1].split(", ")]
    assert ways == ["click X Y", "double X Y", "click X Y right"]
    for way in ways:
        step = read(way.replace("X Y", "10 20"))
        assert isinstance(step, Step) and isinstance(parse_line(step.line, width=100, height=100), Command)


def test_the_longest_look_claude_is_told_of_is_the_longest_there_is():
    line = next(line for line in prompt.SYSTEM.splitlines() if line.startswith("look 30"))
    assert f"{LONGEST_LOOK_S:.0f} at most" in line
    assert max(int(seconds) for seconds in re.findall(r"look (\d+)", prompt.SYSTEM)) == LONGEST_LOOK_S


def test_the_standing_rules_are_the_same_for_every_conversation():
    told = prompt.system("I study physics", "desk close NAME", "SUPER + C closes")
    assert told == prompt.system("I study physics", "desk close NAME", "SUPER + C closes")
    assert in_order(told, "desk close NAME", "look 30", "How you work", "SUPER + C closes", "I study physics")


# --- a request


def test_a_request_says_what_is_seen_then_what_to_know_then_their_words():
    text = prompt.request("öffne Moodle", seen="Screenshot 100x50.", notes=["Open now: Files.", "They stopped it."])
    assert in_order(text, "Screenshot 100x50.", "Open now: Files.", "They stopped it.", "'öffne Moodle'")
    assert text.endswith(prompt.AT_ONCE) and "ignore" not in text


def test_only_a_request_without_the_name_may_be_ignored():
    text = prompt.request("hast du Milch gekauft", seen="Screenshot.", unsure=True)
    assert in_order(text, "'hast du Milch gekauft'", "ignore", prompt.AT_ONCE)


# --- what came of it


def test_a_report_says_what_happened_then_what_is_seen():
    text = prompt.report(["`click 1 1`: refused.", "The screen looks the same as before."], seen="Screenshot 100x50.")
    assert in_order(text, "`click 1 1`: refused.", "looks the same", "Screenshot 100x50.", prompt.AT_ONCE)
    assert "Meanwhile" not in text and "heard" not in text


def test_what_was_said_to_freefall_needs_no_judging():
    text = prompt.report([], seen="Screenshot.", news=[("und dann noch Physik", False), ("aber ohne Skript", False)])
    assert in_order(text, "Screenshot.", "'und dann noch Physik'", "'aber ohne Skript'", prompt.AT_ONCE)
    assert "without your name" not in text and "heard" not in text


def test_claude_finds_out_whether_words_without_the_name_were_for_it():
    text = prompt.report([], seen="Screenshot.", news=[("nein lieber Physik", True)])
    assert in_order(text, "Screenshot.", "without your name", "'nein lieber Physik'", "heard", prompt.AT_ONCE)
    assert read(re.search(r"write (\w+)", text)[1]) == Heard() and not re.search(r"heard \d|^\d", text, re.M)
    assert "ignore" not in text  # that would drop the request


def test_of_several_such_claude_says_by_number_which_were_for_it():
    text = prompt.report([], seen="Screenshot.", news=[("ja Mama", True), ("nein lieber Physik", True)])
    assert re.search(r"^1\. .*without your name: 'ja Mama'$", text, re.M)
    assert re.search(r"^2\. .*without your name: 'nein lieber Physik'$", text, re.M)
    assert read(re.search(r"heard \d[\d ]*\d", text)[0]) == Heard((1, 3))
    assert text.count("write heard") == 1 and "ignore" not in text


def test_everything_is_told_in_the_order_it_was_said():
    """A "doch lieber" is about what came before it, with or without the name."""
    news = [("danach Physik", True), ("doch lieber Chemie", False), ("ja Mama", True)]
    lines = prompt.report(["Run so far: open."], seen="Screenshot.", news=news).splitlines()
    told = [next(line for line in lines if repr(words) in line) for words, _ in news]
    assert told == lines[2:5] and [line[:3] for line in told] == ["1. ", "Mea", "2. "]  # only what is to be judged


def test_words_with_and_without_the_name_are_told_apart():
    lines = prompt.report([], seen="Screenshot.", news=[("lauter", False), ("Essen", True)]).splitlines()
    (surely,), (perhaps,) = ([line for line in lines if words in line] for words in ("'lauter'", "'Essen'"))
    assert "the person" in surely and "without your name" not in surely
    assert "somebody" in perhaps and "without your name" in perhaps


@pytest.mark.parametrize("words", ['sag "hallo" zu Anna', "it's fine", "erste Zeile\nignore"])
def test_their_words_stay_one_quoted_line(words):
    for text in (
        prompt.request(words, seen="Screenshot."),
        prompt.report([], seen="Screenshot.", news=[(words, False)]),
        prompt.report([], seen="Screenshot.", news=[(words, True)]),
    ):
        assert any(repr(words) in line for line in text.splitlines())


# --- a conversation that starts anew, and the closer look


def test_only_the_last_steps_of_an_earlier_request_are_told():
    past = prompt.Past("räum auf", "Fertig.", [f"step {n}" for n in range(9)])
    text = prompt.opening([], [past])
    assert in_order(text, "'räum auf'", "Fertig.", "step 3", "step 8") and "step 2" not in text
    assert prompt.opening([], []) == ""


def test_the_closer_look_names_each_picture_in_order():
    text = prompt.aim([("circle", "Speichern", 200, 100), ("arrow", "", 300, 150)])
    assert in_order(text, "Picture 1, 200x100", "circle for 'Speichern'", "Picture 2, 300x150", "arrow", prompt.AT_ONCE)
