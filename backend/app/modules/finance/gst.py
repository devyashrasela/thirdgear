"""GST carried inside GST-inclusive school prices. Government fees are never taxed."""


def included_gst(school_paise: int, rate_percent: int) -> tuple[int, int, int]:
    """Split a tax-inclusive amount into (taxable value, CGST, SGST) in integer paise.

    CGST and SGST are equal halves, rounded half up, and the three add back to the input.
    """
    whole = 100 + rate_percent
    half = (school_paise * rate_percent + whole) // (2 * whole)
    return school_paise - 2 * half, half, half


def tax_summary(charges: list[dict], *, rate_percent: int, gstin: str) -> dict:
    """Tax breakdown for the charge lines printed on one invoice."""
    billed = [line["data"] for line in charges if line["data"].get("amount_paise")]
    government = sum(line.get("government_paise", 0) for line in billed)
    school = sum(line["amount_paise"] for line in billed) - government
    taxable, cgst, sgst = included_gst(school, rate_percent)
    return {
        "rate_percent": rate_percent,
        "gstin": gstin,
        "taxable_paise": taxable,
        "cgst_paise": cgst,
        "sgst_paise": sgst,
        "government_paise": government,
    }
