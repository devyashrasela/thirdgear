"""Operational analytics and instructor pay services (B07)."""

from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Booking, Course, Entry, Instructor, Learner, Vehicle, now
from app.modules.finance.ledger import settle
from app.modules.fleet.papers import entry_day
from app.modules.scheduling.rules import IST
from app.security import get, require


def _validate_window(start: date, end: date) -> tuple[datetime, datetime]:
    require(start < end, 422, "INVALID_DATE", "Choose a valid reporting period.")
    return (
        datetime.combine(start, time.min, tzinfo=IST),
        datetime.combine(end, time.min, tzinfo=IST),
    )


BOOKING_KINDS = ("lesson", "extra", "test", "trial")


def _rate_order(entry: Entry) -> tuple[datetime, str]:
    return entry.created_at, entry.id


def save_pay_rate(db: Session, instructor_id: str, rate: int | None, author: str) -> None:
    """Start a new rate at save time, with concurrent saves serialized per instructor."""
    get(db, Instructor, instructor_id, lock=True)
    previous = max(
        db.scalars(select(Entry).where(Entry.kind == "pay_rate", Entry.instructor_id == instructor_id)),
        key=_rate_order,
        default=None,
    )
    if rate == (previous.data.get("hourly_rate_paise") if previous else None):
        return
    effective_at = now()
    if previous and effective_at <= previous.created_at:
        effective_at = previous.created_at + timedelta(microseconds=1)
    db.add(Entry(
        kind="pay_rate", instructor_id=instructor_id, author=author,
        created_at=effective_at, data={"hourly_rate_paise": rate},
    ))


def instructor_pay_report(
    db: Session,
    *,
    start: date,
    end: date,
    hourly_rate_paise: int,
) -> dict[str, object]:
    """Pay for completed booked time, both dates included.

    Each instructor is paid at their own rate, or at hourly_rate_paise if they have none.
    """
    require(hourly_rate_paise > 0, 422, "INVALID_RATE", "Hourly rate must be positive.")
    require(start <= end, 422, "INVALID_DATE", "Choose a valid reporting period.")
    window_start, window_end = _validate_window(start, end + timedelta(days=1))

    instructors = {row.id: row.name for row in db.scalars(select(Instructor))}
    history: dict[str, list[Entry]] = defaultdict(list)
    for entry in sorted(db.scalars(select(Entry).where(Entry.kind == "pay_rate")), key=_rate_order):
        history[entry.instructor_id].append(entry)

    graded_tests = {
        entry.data.get("booking_id")
        for entry in db.scalars(select(Entry).where(Entry.kind == "attempt"))
        if entry.data.get("result") in ("passed", "failed")
    }
    current = now()
    elapsed: dict[str, Counter] = defaultdict(Counter)
    weighted_time: Counter = Counter()
    lessons: Counter = Counter()
    rates_used: dict[str, set[int]] = defaultdict(set)

    for booking in db.scalars(select(Booking).where(Booking.status == "complete")):
        if not (window_start <= booking.starts_at < window_end):
            continue
        if booking.kind == "test" and (booking.ends_at > current or booking.id not in graded_tests):
            continue
        inst_id = booking.instructor_id
        changes = history.get(inst_id, [])
        index = bisect_right(changes, booking.starts_at, key=lambda entry: entry.created_at)
        saved_rate = changes[index - 1].data.get("hourly_rate_paise") if index else None
        rate = saved_rate if saved_rate is not None else hourly_rate_paise
        duration = (booking.ends_at - booking.starts_at) // timedelta(microseconds=1)
        elapsed[inst_id][booking.kind or "lesson"] += duration
        weighted_time[inst_id] += duration * rate
        rates_used[inst_id].add(rate)
        lessons[inst_id] += 1

    minute = 60_000_000
    hour = 60 * minute
    items = []
    for inst_id, by_kind in elapsed.items():
        rates = sorted(rates_used[inst_id])
        items.append(
            {
                "instructor_id": inst_id,
                "instructor_name": instructors.get(inst_id, "Unknown"),
                "lessons_completed": lessons[inst_id],
                "taught_minutes": round(sum(by_kind.values()) / minute, 2),
                "minutes_by_kind": {
                    kind: round(by_kind[kind] / minute, 2) for kind in BOOKING_KINDS
                },
                "hourly_rate_paise": rates[0] if len(rates) == 1 else None,
                "hourly_rates_paise": rates,
                "earnings_paise": (weighted_time[inst_id] + hour // 2) // hour,
            }
        )
    items.sort(key=lambda row: (row["instructor_name"], row["instructor_id"]))

    return {
        "start": str(start),
        "end": str(end),
        "hourly_rate_paise": hourly_rate_paise,
        "items": items,
        "rates": [
            {"instructor_id": i, "instructor_name": name, "hourly_rate_paise": history[i][-1].data.get("hourly_rate_paise") if history.get(i) else None}
            for i, name in sorted(instructors.items(), key=lambda pair: (pair[1], pair[0]))
        ],
        "total_earnings_paise": sum(row["earnings_paise"] for row in items),
    }


def first_try_results(db: Session, *, start: date, end: date) -> list[str]:
    """Results of first tests taken in the period, both dates included.

    "First" is per learner, licence (each renewal counts afresh) and vehicle class, ordered by when the test was.
    Cancelled tests do not count as a try.
    """
    attempts = []
    for attempt in db.scalars(select(Entry).where(Entry.kind == "attempt")):
        booking_id = attempt.data.get("booking_id")
        booking = db.get(Booking, booking_id) if booking_id else None
        if attempt.data.get("result") == "cancelled" or (booking and booking.status == "cancelled"):
            continue
        car = db.get(Vehicle, booking.vehicle_id) if booking else None
        taken = booking.starts_at if booking else attempt.created_at
        key = (attempt.learner_id, attempt.data.get("licence_id"), attempt.data.get("renewal", 0), car.vehicle_class if car else None)
        attempts.append((taken, attempt.created_at, attempt.id, key, attempt.data.get("result")))

    first: dict[tuple, tuple] = {}
    for taken, _, _, key, result in sorted(attempts, key=lambda row: row[:3]):
        first.setdefault(key, (taken, result))
    return [
        result
        for taken, result in first.values()
        if result in ("passed", "failed") and start <= taken.astimezone(IST).date() <= end
    ]


COST_CATEGORIES = ("fuel", "service", "repair", "insurance", "other")


def running_costs(db: Session, *, start: date, end: date) -> dict[str, object]:
    """What each vehicle cost to run, fines included, per completed booking and hour."""
    window_start, window_end = _validate_window(start, end + timedelta(days=1))
    rows: dict[str, Counter] = {}
    for kind in ("costs", "fines"):
        for entry in db.scalars(select(Entry).where(Entry.kind == kind)):
            if entry.data.get("voided_at") or not start <= entry_day(entry) <= end:
                continue
            category = "fines"
            if kind == "costs":
                category = entry.data.get("category")
                category = category if category in COST_CATEGORIES else "other"
            rows.setdefault(entry.vehicle_id, Counter())[category] += entry.data["amount_paise"]
    for booking in db.scalars(select(Booking).where(Booking.status == "complete")):
        if window_start <= booking.starts_at < window_end:
            row = rows.setdefault(booking.vehicle_id, Counter())
            row["lessons"] += 1
            row["minutes"] += int((booking.ends_at - booking.starts_at).total_seconds() // 60)

    def figures(row: Counter) -> dict[str, object]:
        money = {name: row[name] for name in (*COST_CATEGORIES, "fines")}
        total, lessons, minutes = sum(money.values()), row["lessons"], row["minutes"]
        return {
            **{f"{name}_paise": paise for name, paise in money.items()},
            "total_paise": total,
            "completed_lessons": lessons,
            "taught_minutes": minutes,
            "per_lesson_paise": (2 * total + lessons) // (2 * lessons) if lessons else None,
            "per_hour_paise": (120 * total + minutes) // (2 * minutes) if minutes else None,
        }

    def label(vehicle_id: str) -> str:
        car = db.get(Vehicle, vehicle_id)
        return car.label if car else "Unknown"

    vehicles = [{"vehicle": label(i), **figures(row)} for i, row in rows.items()]
    vehicles.sort(key=lambda row: (-row["total_paise"], row["vehicle"]))
    return {"vehicles": vehicles, "fleet": figures(sum(rows.values(), Counter()))}


def operational_metrics(
    db: Session,
    *,
    start: date,
    end: date,
) -> dict[str, object]:
    """Operational metrics for dashboard/reports for IST dates, both included."""
    require(start <= end, 422, "INVALID_DATE", "Choose a valid reporting period.")
    window_start, window_end = _validate_window(start, end + timedelta(days=1))

    completed_lessons = 0
    taught_minutes = 0
    for booking in db.scalars(select(Booking).where(Booking.status == "complete")):
        if window_start <= booking.starts_at < window_end:
            completed_lessons += 1
            taught_minutes += int((booking.ends_at - booking.starts_at).total_seconds() // 60)

    stranded_bookings = len(
        list(db.scalars(select(Booking).where(Booking.status == "needs_reassignment")))
    )
    incidents = [
        entry
        for entry in db.scalars(select(Entry).where(Entry.kind == "incident"))
        if start <= entry_day(entry) <= end
    ]
    active_incidents = sum(1 for entry in incidents if entry.data.get("status") == "open")
    by_vehicle = Counter(entry.vehicle_id for entry in incidents)

    results = first_try_results(db, start=start, end=end)
    first_attempts = len(results)
    first_passes = results.count("passed")

    return {
        "start": str(start),
        "end": str(end),
        "completed_lessons": completed_lessons,
        "taught_minutes": taught_minutes,
        "active_incidents": active_incidents,
        "breakdowns_by_vehicle": dict(by_vehicle.most_common()),
        "stranded_bookings": stranded_bookings,
        "first_attempts": first_attempts,
        "first_passes": first_passes,
        "first_pass_rate": (
            round(first_passes / first_attempts, 4) if first_attempts > 0 else None
        ),
    }


def learner_balances(db: Session, *, as_of: date) -> tuple[list[dict], list[dict]]:
    """Who owes and who holds credit at the end of a day: (debtors, credits).

    Money settles the charges it was recorded against, then the oldest still unpaid,
    so each debtor's courses and age add up to the balance.
    """
    ledger: dict[str, dict[str, list[Entry]]] = {}
    for kind in ("charge", "payment"):
        for entry in db.scalars(select(Entry).where(Entry.kind == kind)):
            if entry.created_at.astimezone(IST).date() <= as_of:
                account = ledger.setdefault(entry.learner_id, {"charge": [], "payment": []})
                account[kind].append(entry)

    debtors, credits = [], []
    for learner_id, account in ledger.items():
        charges = sorted(account["charge"], key=lambda e: (e.created_at, e.id))
        payments = account["payment"]
        paid = sum(e.data["amount_paise"] for e in payments)
        due = sum(e.data["amount_paise"] for e in charges) - paid
        if not due:
            continue
        learner = get(db, Learner, learner_id)
        row = {
            "learner_id": learner_id,
            "name": learner.name,
            "phone": learner.phone,
            "last_payment_at": max(
                (e.created_at for e in payments if e.data["amount_paise"] > 0), default=None
            ),
        }
        if due < 0:
            credits.append({**row, "credit_paise": -due})
            continue
        oldest, courses = _unpaid_charges(db, charges, payments)
        since = oldest.astimezone(IST).date()
        debtors.append(
            {
                **row,
                "due_paise": due,
                "unpaid_since": str(since),
                "days_unpaid": (as_of - since).days,
                "courses": courses,
            }
        )
    debtors.sort(key=lambda r: (-r["due_paise"], r["name"], r["learner_id"]))
    credits.sort(key=lambda r: (-r["credit_paise"], r["name"], r["learner_id"]))
    return debtors, credits


def _unpaid_charges(
    db: Session, charges: list[Entry], payments: list[Entry]
) -> tuple[datetime, list[dict]]:
    """The oldest unpaid charge date and the unpaid amount for each enrolment."""
    live, owing, _ = settle(charges, payments)

    groups: dict[tuple, int] = {}
    unpaid = [c for c in live if owing[c.id] > 0]
    for charge in unpaid:
        key = (charge.data.get("enrollment_id"), charge.data.get("course_id"))
        groups[key] = groups.get(key, 0) + owing[charge.id]
    courses = [
        {
            "enrollment_id": enrollment_id,
            "course_id": course_id,
            "course": get(db, Course, course_id).name if course_id else "Other fees",
            "due_paise": amount,
        }
        for (enrollment_id, course_id), amount in groups.items()
    ]
    return unpaid[0].created_at, courses
