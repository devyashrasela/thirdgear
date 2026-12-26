"""Pure licence eligibility and expiry rules (B07)."""

import calendar
from datetime import date, timedelta

EXPIRY_WARNING_THRESHOLDS: tuple[int, ...] = (30, 7, 1)


def add_months(value: date, months: int) -> date:
    """Add calendar months, clamping to the target month's last valid day."""
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def compute_licence_dates(
    issued_on: date,
    expires_on: date | None = None,
) -> dict[str, date]:
    """Compute eligible_on (+30 days) and expires_on (+6 calendar months default)."""
    resolved_expiry = expires_on if expires_on is not None else add_months(issued_on, 6)
    if resolved_expiry <= issued_on:
        raise ValueError("Expiry date must be after issue date.")
    eligible_on = issued_on + timedelta(days=30)
    if resolved_expiry < eligible_on:
        raise ValueError("Expiry date must be on or after the first day a test is allowed.")
    return {
        "issued_on": issued_on,
        "eligible_on": eligible_on,
        "expires_on": resolved_expiry,
    }


def merge_licence(existing: dict | None, dates: dict[str, date]) -> dict:
    """Licence case data with new dates, keeping the learner's place in the pipeline.

    A licence issued after the old one expired starts again, unless a test is booked.
    The old dates and stage are kept in ``history``.
    """
    fresh = {key: str(value) for key, value in dates.items()}
    old = existing or {}
    stage = old.get("stage", "learner_licence")
    expired_on = old.get("expires_on")
    merged = {**old, **fresh, "stage": stage}
    if expired_on and stage != "booked" and fresh["issued_on"] > expired_on:
        past = {key: old.get(key) for key in ("issued_on", "eligible_on", "expires_on")}
        merged["history"] = [*old.get("history", []), {**past, "stage": stage}]
        merged["stage"] = "learner_licence"
    return merged


def licence_reminder(data: dict, *, today: date) -> dict[str, object]:
    """Days left and alert level for a licence case. A passed learner gets no alert."""
    raw = data.get("expires_on")
    if not raw or data.get("stage") == "passed":
        return {"days_remaining": None, "alert_level": None}
    expires_on = date.fromisoformat(str(raw))
    return {
        "days_remaining": (expires_on - today).days,
        "alert_level": expiry_alert_level(expires_on, today=today),
    }


def expiry_alert_level(expires_on: date, *, today: date) -> str | None:
    """Return 'expired', '1d', '7d', '30d', or None based on days remaining."""
    days_remaining = (expires_on - today).days
    if days_remaining < 0:
        return "expired"
    if days_remaining <= 1:
        return "1d"
    if days_remaining <= 7:
        return "7d"
    if days_remaining <= 30:
        return "30d"
    return None
