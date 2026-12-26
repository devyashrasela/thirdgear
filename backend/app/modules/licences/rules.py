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
    return {
        "issued_on": issued_on,
        "eligible_on": issued_on + timedelta(days=30),
        "expires_on": resolved_expiry,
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
