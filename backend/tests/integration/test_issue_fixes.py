"""Regressions for the reported phone, billing and enquiry problems."""

import pytest
from pydantic import ValidationError

from app.routers.records import allocate
from app.schemas import Charge, LearnerCreate


@pytest.mark.parametrize(
    "typed", ["+91 9978675645", "99786 75645", "+91-99786-75645", "+919978675645"]
)
def test_phone_is_accepted_as_people_type_it(typed):
    assert LearnerCreate(name="Prashant Kalu", phone=typed).phone == "+919978675645"


def test_nonsense_phone_is_still_refused():
    with pytest.raises(ValidationError):
        LearnerCreate(name="X", phone="12345")


def test_a_charge_carries_no_payment_method():
    data = Charge(learner_id="l", amount_paise=100, description="d", method="cash")
    assert "method" not in data.model_dump()


def charge(cid, amount, **extra):
    return {"id": cid, "data": {"amount_paise": amount, **extra}}


def test_payment_skips_a_reversed_charge_and_keeps_earlier_allocations():
    account = {
        # Newest first, as entries are read.
        "charges": [
            charge("new", 500),
            charge("credit", -450, reverses="extra"),
            charge("extra", 450),
            charge("course", 1000),
        ],
        "payments": [{"data": {"allocations": [{"charge_id": "course", "amount_paise": 600}]}}],
    }
    parts = allocate(account, 700)
    assert [(p["charge_id"], p["amount_paise"]) for p in parts] == [("course", 400), ("new", 300)]
