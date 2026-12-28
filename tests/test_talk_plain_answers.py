"""The list of last requests has room for plain text only."""

from pathlib import Path

import pytest

from freefall.talk import texts


@pytest.mark.parametrize(
    ("answer", "shown"),
    [
        ("**144**", "144"),
        ("Das sind **12 mal 12**, also *144*.", "Das sind 12 mal 12, also 144."),
        ("## Ergebnis\n- **eins**\n* zwei", "Ergebnis\n• eins\n• zwei"),
        ("```sh\nls *.py\n```", "ls *.py"),
        ("Nimm `ls **` und `# so`", "Nimm ls ** und # so"),
        ("2 * 3 * 4 = 24, a*b*c, 2**3**2", "2 * 3 * 4 = 24, a*b*c, 2**3**2"),
        ("snake_case_name bleibt, #1 auch", "snake_case_name bleibt, #1 auch"),
        ("", ""),
    ],
)
def test_an_answer_is_shown_without_its_marks(answer, shown):
    assert texts.without_marks(answer) == shown


def test_the_window_uses_it_for_the_last_requests():
    window = (Path(texts.__file__).parent / "window.py").read_text()
    assert 'texts.without_marks(item["text"])' in window
