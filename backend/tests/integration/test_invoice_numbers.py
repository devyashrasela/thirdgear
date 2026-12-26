"""Invoices are numbered in order."""

from app.routers import records


class Session:
    def __init__(self, highest):
        self.highest = highest

    def execute(self, *args, **kwargs):
        return None

    def scalar(self, stmt):
        assert "max(" in str(stmt).lower()
        return self.highest


def test_the_next_number_follows_the_highest_issued():
    assert records.next_invoice_number(Session(7)) == {"sequence": 8, "number": "TG-00008"}


def test_the_first_invoice_is_number_one():
    assert records.next_invoice_number(Session(None))["number"] == "TG-00001"
