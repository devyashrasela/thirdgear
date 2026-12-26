"""Invoices are numbered in order."""

from types import SimpleNamespace

from app.routers import records


class Session:
    def execute(self, *args, **kwargs):
        return None


def test_the_next_number_follows_the_highest_issued(monkeypatch):
    issued = [SimpleNamespace(data={}), SimpleNamespace(data={"sequence": 7})]
    monkeypatch.setattr(records, "entries", lambda db, kind: issued)
    assert records.next_invoice_number(Session()) == {"sequence": 8, "number": "TG-00008"}


def test_the_first_invoice_is_number_one(monkeypatch):
    monkeypatch.setattr(records, "entries", lambda db, kind: [])
    assert records.next_invoice_number(Session())["number"] == "TG-00001"
