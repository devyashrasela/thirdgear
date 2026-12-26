"""GST carried inside GST-inclusive school prices. Government fees are never taxed."""


def included_gst(school_paise: int, rate_percent: int) -> tuple[int, int, int]:
    """Split a tax-inclusive amount into (taxable value, CGST, SGST) in integer paise.

    CGST and SGST are equal halves, rounded half up, and the three add back to the input.
    """
    whole = 100 + rate_percent
    half = (school_paise * rate_percent + whole) // (2 * whole)
    return school_paise - 2 * half, half, half


def line_gst(data: dict, rate_percent: int) -> int:
    """The GST a charge was raised with. Charges from before it was recorded are worked out."""
    stored = data.get("gst_paise")
    if stored or "gst_rate_percent" in data:
        return stored or 0
    school = data["amount_paise"] - data.get("government_paise", 0)
    _, cgst, sgst = included_gst(abs(school), rate_percent)
    return cgst + sgst if school >= 0 else -(cgst + sgst)


def tax_summary(charges: list[dict], *, rate_percent: int, gstin: str) -> dict:
    """Tax breakdown for the charge lines printed on one invoice.

    The totals are the sum of the lines, so a later rate change cannot re-tax old charges.
    The rate is None when the lines were not all taxed at one known rate.
    """
    lines, rates = [], set()
    school = government = total = 0
    for charge in charges:
        data = charge["data"]
        if not data.get("amount_paise"):
            continue
        fee = data.get("government_paise", 0)
        gst = line_gst(data, rate_percent)
        lines.append({"charge_id": charge.get("id"), "gst_paise": gst, "government_paise": fee})
        government += fee
        school += data["amount_paise"] - fee
        total += gst
        if data["amount_paise"] != fee:
            current = line_gst({**data, "gst_paise": None}, rate_percent)
            rates.add(data.get("gst_rate_percent", rate_percent if gst == current else None))
    cgst = total // 2
    return {
        "rate_percent": rates.pop() if len(rates) == 1 else None if rates else rate_percent,
        "gstin": gstin,
        "taxable_paise": school - total,
        "cgst_paise": cgst,
        "sgst_paise": total - cgst,
        "government_paise": government,
        "lines": lines,
    }
