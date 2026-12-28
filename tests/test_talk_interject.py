"""`hyprfall talk`, what somebody says while a request runs: that it stops, that
something is not right, or nothing that matters."""

from __future__ import annotations

import sys
import time

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

if sys.platform.startswith("linux"):
    from freefall.talk.interject import idle, stops, turns, waits


def lines(text):
    return [line.strip() for line in text.strip().splitlines()]


# --- it stops


@pytest.mark.parametrize(
    "said",
    lines("""
        Stopp!
        Stop.
        stopp mal
        Stopp mal bitte.
        nein stopp
        Nein, nein, stopp!
        Halt, stopp!
        stopp das
        Hör auf!
        hör auf damit
        Hör damit auf.
        hör sofort auf
        Hör jetzt endlich auf damit!
        brich ab
        brich das ab
        Brich den Auftrag ab.
        Abbruch!
        Bitte sofort abbrechen.
        Alles stoppen!
        Anhalten!
        Äh, stopp.
        Okay, hey, stopp jetzt.
        Kannst du bitte aufhören?
        Moment, stopp!
        Das ist falsch, stopp!
        Ich hab doch gesagt, du sollst aufhören!
        Stopp, hab ich gesagt!
        stop it now
        Stop doing that.
        No, stop!
        Stop right there.
        Please stop.
        Cancel everything.
        abort the task
        never mind
        Arrête !
        توقف
    """),
)
def test_a_stop_is_one_without_the_name_too(said):
    assert stops(said, named=False) and stops(said)


@pytest.mark.parametrize(
    "said",
    lines("""
        lass das
        Laß das!
        lass es
        Lass es gut sein.
        Lass mal.
        vergiss es
        Vergiß es.
        schluss
        Schluss jetzt!
        Jetzt ist aber Schluss.
        es reicht
        Jetzt reicht's.
        Okay, das reicht.
        genug
        Mach nicht weiter.
        Hört auf!
        That's enough.
        forget it
        Leave it alone.
        Let it go.
    """),
)
def test_what_can_be_said_to_anybody_is_a_stop_only_with_the_name(said):
    assert stops(said) and not stops(said, named=False)


@pytest.mark.parametrize(
    "said",
    lines("""
        stopp, mach lieber Physik auf
        Stopp den Timer.
        Stopp die Musik!
        Stoppuhr starten
        hör auf zu scrollen
        hör auf zu scrollen und öffne X
        brich den Download ab
        Nicht stoppen!
        Stopp nicht.
        Hör nicht auf.
        Don't stop.
        stop the timer
        Stop, go back.
        Stopp, nicht das.
        Das ist falsch.
        Nein.
        Halt mal.
        Lass das Fenster offen.
        Lass uns gehen.
        Vergiss nicht zu speichern.
        Es reicht, wenn du die Seite öffnest.
        Genug Platz ist da.
        Leave it open.
        Mach Schluss mit der Musik.
    """)
    + [""],
)
def test_who_wants_something_else_as_well_does_not_only_want_it_to_stop(said):
    assert not stops(said) and not stops(said, named=False)


@pytest.mark.parametrize("said", ["Bricht das ab?", "Bricht ab", "Bricht der Auftrag ab?"])
def test_a_question_about_it_is_no_stop(said):
    assert not stops(said) and not stops(said, named=False)
    assert stops("Kannst du aufhören?", named=False) and stops("Hör bitte auf damit", named=False)


# --- something is not right


@pytest.mark.parametrize(
    "said",
    lines("""
        Nein.
        Nein, nicht das.
        nee
        Nö, das andere.
        No, the other one.
        Nope.
        Warte.
        Wart mal.
        Moment!
        Einen kleinen Moment, bitte.
        halt
        Stopp den Timer.
        Falsch!
        Falsches Fenster.
        Das ist das falsche.
        Nicht das, das andere.
        Nicht löschen!
        Das nicht!
        So nicht.
        Quatsch.
        lass das
        Laß es.
        Vergiss es.
        Brich den Download ab.
        Hör auf zu scrollen.
        Hör sofort damit auf!
        Ich meinte das linke.
        Eigentlich wollte ich das andere.
        Eigentlich lieber das linke.
        Lieber das linke.
        Stattdessen Physik.
        Besser das andere.
        Anders!
        Andersrum.
        Doch nicht!
        Äh, nein.
        Okay, warte.
        Hey, du, warte mal!
        Aber nicht das.
        Oh nein!
        Ach, Quatsch.
        Sorry, nicht das.
        Ja, aber nicht so.
        Wait, not that one.
        Hold on.
        Just a second.
        Wrong window.
        Cancel that.
        Actually, not that one.
        Actually I meant the left one.
        I meant the left one.
        Instead open Firefox.
        Rather the left one.
        Don't click that.
        Nine.
        False.
        Shop.
    """),
)
def test_a_correction_and_a_call_to_wait_are_known_from_how_they_begin(said):
    assert turns(said) and turns(said.lower().rstrip(".!"))


@pytest.mark.parametrize(
    "said",
    lines("""
        Nochmal.
        Nochmal bitte.
        Noah ist da.
        Neun Uhr.
        Notiz schreiben.
        Anderswo ist es besser.
        Haltbar bis Mai.
        Haltestelle
        Stoppuhr starten
        Wartung läuft.
        Besserwisser!
        No one knows.
        No-one.
        Nobody.
        No problem.
        Und dann noch Physik.
        Mach das Fenster zu.
        Das linke, bitte.
        Ja.
        Now the other one.
        Shop öffnen
        Im Moment läuft es.
    """)
    + [""],
)
def test_other_words_are_no_correction(said):
    assert not turns(said)


@pytest.mark.parametrize(
    "said",
    lines("""
        Ich meine, das ist doch blöd.
        Eigentlich ist das schön.
        Doch, das stimmt.
        Sorry, was hast du gesagt?
        Lass uns gehen.
        Lass mich mal sehen.
        Nicht schlecht!
        Nicht so schlimm.
        Nicht dass ich wüsste.
        Halt so ein Ding.
        Besser so.
        Besser als gestern.
        Anders als gestern.
        Actually it is nice.
        Don't worry.
        Don't you think so?
        Not that I know.
    """),
)
def test_how_people_begin_to_talk_to_each_other_is_no_correction(said):
    assert not turns(said)


@pytest.mark.parametrize(
    "said",
    lines("""
        Schick das nicht ab.
        Schick die Mail jetzt bitte doch noch nicht ab.
        Lösch das nicht!
        Klick da nicht drauf.
        Mach das nicht.
        Auf keinen Fall!
        Bloß nicht!
        Du sollst nichts abschicken.
        Das ist nicht das richtige.
        Don't send it.
        Please do not send it.
        That's not it.
        Was machst du da, stopp!
        Oh Gott, hör auf!
        Bricht das ab?
        Vergiss nicht die Milch.
        Nichts.
    """),
)
def test_a_short_sentence_with_a_not_in_it_may_be_an_order(said):
    """If it is none, the request has waited for a moment."""
    assert turns(said) and turns(said.lower().rstrip(".!?"))


@pytest.mark.parametrize(
    "said",
    lines("""
        Ich glaube nicht, dass wir das heute noch alles schaffen.
        Da war gestern leider wieder keiner zu Hause, also bin ich gefahren.
        Und dann sagt der Mann neben mir auf einmal, stopp.
        Das ist kein Problem.
        Das macht nichts.
        Das ist gar nicht schlecht.
        Da habe ich nichts dagegen.
        Keine Ahnung.
        That's not bad.
    """),
)
def test_a_long_one_and_a_friendly_one_are_just_talk(said):
    assert not turns(said)


# --- nothing that matters


@pytest.mark.parametrize(
    "said",
    lines("""
        ja
        Ja, genau.
        jo
        Okay.
        Okay, super, danke!
        gut
        Sehr gut.
        Das ist gut so.
        Das sieht gut aus.
        perfekt
        Cool!
        Mhm.
        Hm, okay.
        Ähm.
        Aha.
        Ach so.
        Alles klar.
        Passt schon.
        Stimmt.
        Danke schön.
        Vielen Dank.
        Ja, danke, Hyprfall.
        Haha.
        Nice.
        That's great.
        Thanks a lot.
        Thank you very much.
        Yes.
        All right.
        ...
    """)
    + [""],
)
def test_agreement_thanks_and_sounds_are_nothing_to_act_on(said):
    assert idle(said)


@pytest.mark.parametrize(
    "said",
    lines("""
        nein
        stopp
        links
        Das andere.
        Ja, das linke.
        Ja, aber nicht so.
        Ja, mach das.
        Gut, dann öffne Firefox.
        Okay, weiter.
        Das ist nicht gut.
        Ist das gut?
        Das ist gut, aber zu klein.
        Stimmt nicht.
        Danke, das reicht.
        Genau das linke.
        Schreib danke.
        Right side.
    """),
)
def test_what_asks_for_something_matters(said):
    assert not idle(said)


@pytest.mark.parametrize(
    "said",
    lines("""
        Warte mal kurz.
        Warte.
        Moment mal!
        Einen kleinen Moment bitte.
        Noch eine Minute.
        Halt mal kurz.
        Wait a second, please.
        Hold on.
    """),
)
def test_a_call_to_wait(said):
    assert waits(said)


@pytest.mark.parametrize(
    "said",
    ["", "Okay.", "Kurz.", "Warte auf die Mail von Anna.", "Warte, das andere.", "Stell einen Timer auf eine Minute."],
)
def test_more_than_a_call_to_wait(said):
    assert not waits(said)


@pytest.mark.parametrize("again", ["so gut ", "gut so ", "ja so ", "stopp das abbrechen ", "nein ", "ich meine "])
def test_speech_to_text_that_repeats_itself_does_not_hold_anything_up(again):
    began = time.monotonic()
    for ask in (stops, turns, idle, waits):
        ask(again * 200 + "x")
    assert time.monotonic() - began < 1
