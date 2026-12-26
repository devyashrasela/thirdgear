from datetime import datetime

import pytest

from voice.language import (
    IST,
    PHRASES,
    confirmation_reply,
    speech_language,
    spoken_when,
)


@pytest.mark.parametrize("text", ["हाँ कर दो ना", "haan kar do na", "हाँ ना"])
def test_closing_na_after_agreement_is_a_yes(text):
    assert confirmation_reply(text) == "yes"


@pytest.mark.parametrize("text", ["ना", "नहीं ना", "मत करो ना"])
def test_refusals_stay_refusals(text):
    assert confirmation_reply(text) != "yes"


def test_hinglish_is_complete_and_uses_the_hindi_voice():
    assert PHRASES["mix"].keys() == PHRASES["hi"].keys()
    assert speech_language("mix") == "hi"
    when = spoken_when(datetime(2027, 1, 5, 10, 0, tzinfo=IST), "mix")
    assert when == "Tuesday 5 January, सुबह 10 बजे"
