"""Answers people really send that must not reach the office as they are."""

import pytest

from shared.tools.leads import InvalidPhoneError, normalize_phone


@pytest.mark.parametrize("raw", ["0000000000", "1234567890", "+91 12345678", "+91" + "9" * 12])
def test_impossible_indian_numbers_are_refused(raw):
    with pytest.raises(InvalidPhoneError):
        normalize_phone(raw)


def test_hindi_numerals_become_a_callable_number():
    assert normalize_phone("९८७६५ ४३२१०") == "+919876543210"


def test_numbers_from_other_countries_still_work():
    assert normalize_phone("+1 415 555 0123") == "+14155550123"
