"""Which money settled which charge. Entries are the append-only charge and payment rows."""


def _oldest_first(rows):
    return sorted(rows, key=lambda row: (row.created_at, row.id))


def settle(charges, payments):
    """(live charges oldest first, paise still owing by charge, [(payment, charge id, paise)]).

    Money settles the charges it was recorded against, then the oldest still unpaid.
    A refund (a negative payment) comes out of money that is not settling anything.
    """
    # A cancelled charge and its reversal drop out together, freeing anything paid on it.
    reversed_ids = {c.data.get("reverses") for c in charges} - {None}
    live = [
        c for c in _oldest_first(charges)
        if c.id not in reversed_ids and not c.data.get("reverses")
    ]
    receipts = [p for p in _oldest_first(payments) if p.data["amount_paise"] > 0]
    owing = {c.id: c.data["amount_paise"] for c in live}
    left = {p.id: p.data["amount_paise"] for p in receipts}
    applied = []

    def apply(payment, charge_id, wanted):
        take = min(owing.get(charge_id, 0), left[payment.id], wanted)
        if take > 0:
            owing[charge_id] -= take
            left[payment.id] -= take
            applied.append((payment, charge_id, take))

    for payment in receipts:
        for part in payment.data.get("allocations", []):
            apply(payment, part.get("charge_id"), part["amount_paise"])
    refunded = -sum(min(0, p.data["amount_paise"]) for p in payments)
    for payment in reversed(receipts):
        take = min(left[payment.id], refunded)
        left[payment.id] -= take
        refunded -= take
    for charge in live:
        for payment in receipts:
            apply(payment, charge.id, owing[charge.id])
    return live, owing, applied


def refund_parts(charges, payments, amount_paise: int) -> list[dict]:
    """Take a refund back from the courses whose cancelled charges it was paid against."""
    reversed_ids = {c.data.get("reverses") for c in charges} - {None}
    held: dict[str, list] = {}
    for payment in _oldest_first(payments):
        for part in payment.data.get("allocations", []):
            if part.get("charge_id") not in reversed_ids:
                continue
            row = held.setdefault(part["charge_id"], [part.get("course_id"), 0, 0])
            row[1] += part["amount_paise"]
            row[2] += part.get("government_paise", 0)
    parts, remaining = [], amount_paise
    for charge_id, (course_id, paid, government) in held.items():
        take = min(paid, remaining)
        if take <= 0:
            continue
        parts.append(
            {
                "charge_id": charge_id,
                "course_id": course_id,
                "amount_paise": -take,
                "government_paise": -(government * take // paid),
            }
        )
        remaining -= take
    return parts
