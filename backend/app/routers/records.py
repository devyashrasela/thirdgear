import csv
import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Header, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select, text

from app.core_deps import DbSession
from app.models import (
    Booking,
    Course,
    Enquiry,
    Enrollment,
    Entry,
    Instructor,
    Learner,
    Notice,
    Vehicle,
    now,
    public,
)
from app.modules.finance.gst import included_gst, tax_summary
from app.modules.finance.ledger import refund_parts, settle
from app.modules.fleet.fines import fine_status
from app.modules.fleet.papers import REPEAT_BREAKDOWNS, entry_day
from app.modules.licences.cases import (
    attempts_on,
    booked_test_outside,
    current_case,
    lock_licence,
    passed_classes,
)
from app.modules.licences.rules import (
    compute_licence_dates,
    licence_reminder,
    merge_licence,
)
from app.modules.operational_reports.service import (
    first_try_results,
    instructor_pay_report,
    learner_balances,
    running_costs,
)
from app.modules.scheduling.preferences import instructor_gender
from app.modules.scheduling.service import (
    parse_slot_id,
    practice_vehicle_id,
    require_test_date,
    reserve_test,
    search_availability,
)
from app.parents import child_ids
from app.scheduling import ACTIVE, IST, once
from app.schemas import Charge, Licence, Payment, Refund
from app.security import Current, get, office, require

router = APIRouter(tags=["School records"])


def entries(db, kind, learner=None):
    stmt = (
        select(Entry)
        .where(Entry.kind == kind)
        .order_by(Entry.created_at.desc(), Entry.id.desc())
    )
    if learner:
        stmt = stmt.where(Entry.learner_id == learner)
    return list(db.scalars(stmt))


def record(db, user, kind, data, learner=None):
    row = Entry(kind=kind, data=data, learner_id=learner, author=user.id)
    db.add(row)
    db.flush()
    return row


def balance(db, learner):
    charges = entries(db, "charge", learner)
    payments = entries(db, "payment", learner)
    due = sum(c.data["amount_paise"] for c in charges)
    paid = sum(c.data["amount_paise"] for c in payments)
    return {
        "charges": [public(c) for c in charges],
        "payments": [public(p) for p in payments],
        "charged_paise": due,
        "paid_paise": paid,
        "due_paise": due - paid,
    }


@router.get("/learners/{learner_id}/billing")
def billing(learner_id: str, db: DbSession, user: Current):
    office(user)
    get(db, Learner, learner_id)
    return balance(db, learner_id)


@router.get("/me/billing")
def my_billing(db: DbSession, user: Current):
    require(user.role == "learner" and user.learner_id)
    return balance(db, user.learner_id)


@router.post("/charges", status_code=201)
def add_charge(
    body: Charge,
    request: Request,
    db: DbSession,
    user: Current,
    idempotency_key: str = Header(),
):
    office(user)

    def work():
        get(db, Learner, body.learner_id, True)
        require(
            body.government_paise <= body.amount_paise,
            422,
            "INVALID_AMOUNT",
            "Components exceed the total.",
        )
        data = body.model_dump(exclude={"enrollment_id"})
        rate = request.app.state.settings.gst_rate_percent
        _, cgst, sgst = included_gst(body.amount_paise - body.government_paise, rate)
        data["gst_paise"], data["gst_rate_percent"] = cgst + sgst, rate
        if body.enrollment_id:
            en = get(db, Enrollment, body.enrollment_id)
            require(
                en.learner_id == body.learner_id,
                422,
                "INVALID_ENROLLMENT",
                "That course belongs to another learner.",
            )
            data["enrollment_id"], data["course_id"] = en.id, en.course_id
        return public(record(db, user, "charge", data, body.learner_id))

    return once(db, user.id, idempotency_key, ["charge", body.model_dump()], work)


def require_new_reference(db, reference):
    """A card or UPI reference identifies one receipt, so it is recorded once."""
    db.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:s,0))"),
        {"s": "payment-ref:" + reference},
    )
    used = any(
        (p.data.get("reference") or "").strip().upper() == reference
        for p in entries(db, "payment")
    )
    require(
        not used,
        409,
        "DUPLICATE_REFERENCE",
        "A payment with this reference is already recorded.",
    )


def allocate(account, amount):
    """Spread a payment over the oldest unpaid charges, in integer paise."""
    paid = {}
    for payment in account["payments"]:
        for part in payment["data"].get("allocations", []):
            paid[part.get("charge_id")] = (
                paid.get(part.get("charge_id"), 0) + part["amount_paise"]
            )
    reversed_ids = {c["data"].get("reverses") for c in account["charges"]}
    remaining = amount
    parts = []
    for charge in reversed(account["charges"]):
        line = charge["data"]
        total = line["amount_paise"]
        if total <= 0 or charge["id"] in reversed_ids:
            continue
        prior = min(total, paid.get(charge["id"], 0))
        take = min(total - prior, remaining)
        if take <= 0:
            continue
        gov = line.get("government_paise", 0)
        parts.append(
            {
                "charge_id": charge["id"],
                "course_id": line.get("course_id"),
                "amount_paise": take,
                "government_paise": (prior + take) * gov // total
                - prior * gov // total,
            }
        )
        remaining -= take
    return parts


@router.post("/payments", status_code=201)
def add_payment(
    body: Payment, db: DbSession, user: Current, idempotency_key: str = Header()
):
    office(user)

    def work():
        get(db, Learner, body.learner_id, True)
        account = balance(db, body.learner_id)
        data = body.model_dump()
        data["reference"] = (body.reference or "").strip().upper() or None
        if data["reference"]:
            require_new_reference(db, data["reference"])
        require(
            body.amount_paise <= account["due_paise"],
            409,
            "OVERPAYMENT",
            "Payment exceeds outstanding fees.",
        )
        data["allocations"] = allocate(account, body.amount_paise)
        data["government_paise"] = sum(
            x["government_paise"] for x in data["allocations"]
        )
        return public(record(db, user, "payment", data, body.learner_id))

    return once(db, user.id, idempotency_key, ["payment", body.model_dump()], work)


@router.post("/refunds", status_code=201, operation_id="createRefund")
def add_refund(
    body: Refund, db: DbSession, user: Current, idempotency_key: str = Header()
):
    """Record money staff handed back. No payment is made from here."""
    office(user)

    def work():
        get(db, Learner, body.learner_id, True)
        credit = -balance(db, body.learner_id)["due_paise"]
        require(
            body.amount_paise <= credit,
            409,
            "NO_CREDIT",
            "A refund cannot exceed the credit held for this learner.",
        )
        data = body.model_dump()
        data["reference"] = (body.reference or "").strip().upper() or None
        if data["reference"]:
            require_new_reference(db, data["reference"])
        parts = refund_parts(
            entries(db, "charge", body.learner_id),
            entries(db, "payment", body.learner_id),
            body.amount_paise,
        )
        data.update(
            amount_paise=-body.amount_paise,
            refund=True,
            allocations=parts,
            government_paise=sum(x["government_paise"] for x in parts),
        )
        return public(record(db, user, "payment", data, body.learner_id))

    return once(db, user.id, idempotency_key, ["refund", body.model_dump()], work)


def enrollment_account(db, en):
    """One course's bill: its charges and the share of each receipt that settled them."""
    charges = entries(db, "charge", en.learner_id)
    payments = entries(db, "payment", en.learner_id)
    _, owing, applied = settle(charges, payments)
    mine = [c for c in charges if c.data.get("enrollment_id") == en.id]
    ids = {c.id for c in mine}
    shares = {}
    receipts = {}
    for payment, charge_id, paise in applied:
        if charge_id in ids:
            receipts[payment.id] = payment
            shares[payment.id] = shares.get(payment.id, 0) + paise
    lines = []
    for identifier, payment in receipts.items():
        data = {
            k: v
            for k, v in payment.data.items()
            if k not in ("allocations", "government_paise")
        }
        lines.append(
            {
                **public(payment),
                "data": {
                    **data,
                    "amount_paise": shares[identifier],
                    "receipt_paise": payment.data["amount_paise"],
                },
            }
        )
    charged = sum(c.data["amount_paise"] for c in mine)
    due = sum(owing.get(i, 0) for i in ids)
    return {
        "charges": [public(c) for c in mine],
        "payments": lines,
        "charged_paise": charged,
        "paid_paise": charged - due,
        "due_paise": due,
    }


@router.post("/learners/{learner_id}/invoices", status_code=201)
def invoice(
    learner_id: str,
    request: Request,
    user: Current,
    db: DbSession,
    idempotency_key: str = Header(),
    enrollment_id: str | None = None,
):
    office(user)

    def work():
        learner = get(db, Learner, learner_id, True)
        from fastapi.encoders import jsonable_encoder

        scope = {}
        if enrollment_id:
            en = get(db, Enrollment, enrollment_id)
            require(
                en.learner_id == learner_id,
                422,
                "INVALID_ENROLLMENT",
                "That course belongs to another learner.",
            )
            scope = {
                "enrollment_id": en.id,
                "course": get(db, Course, en.course_id).name,
            }
            account = enrollment_account(db, en)
        else:
            account = balance(db, learner_id)
        require(
            account["charges"] or account["payments"],
            422,
            "NOTHING_TO_INVOICE",
            "There is nothing to bill yet.",
        )
        numbering = next_invoice_number(db)
        return public(
            record(
                db,
                user,
                "invoice",
                jsonable_encoder(
                    {
                        **numbering,
                        **scope,
                        "name": learner.name,
                        **account,
                        "tax": invoice_tax(request, account["charges"]),
                    }
                ),
                learner_id,
            )
        )

    return once(
        db,
        user.id,
        idempotency_key,
        ["invoice", learner_id, *([enrollment_id] if enrollment_id else [])],
        work,
    )


def next_invoice_number(db):
    """A running invoice number. The lock is held until commit, so two cannot share one."""
    db.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:s,0))"),
        {"s": "invoice-number"},
    )
    highest = db.scalar(
        select(func.max(Entry.data["sequence"].as_integer())).where(
            Entry.kind == "invoice"
        )
    )
    sequence = (highest or 0) + 1
    return {"sequence": sequence, "number": f"TG-{sequence:05d}"}


def invoice_tax(request, charges):
    settings = request.app.state.settings
    return tax_summary(
        charges, rate_percent=settings.gst_rate_percent, gstin=settings.school_gstin
    )


def invoice_list(db, learner_id):
    return {
        "items": [
            {
                "id": row.id,
                "number": row.data.get("number"),
                "created_at": row.created_at,
                "charged_paise": row.data.get("charged_paise"),
                "due_paise": row.data.get("due_paise"),
                "course": row.data.get("course"),
            }
            for row in entries(db, "invoice", learner_id)
        ]
    }


@router.get("/learners/{learner_id}/invoices", operation_id="listLearnerInvoices")
def learner_invoices(learner_id: str, db: DbSession, user: Current):
    office(user)
    get(db, Learner, learner_id)
    return invoice_list(db, learner_id)


@router.get("/me/invoices", operation_id="listMyInvoices")
def my_invoices(db: DbSession, user: Current):
    require(user.role == "learner" and user.learner_id)
    return invoice_list(db, user.learner_id)


@router.get("/invoices/{identifier}")
def read_invoice(identifier: str, request: Request, user: Current, db: DbSession):
    row = get(db, Entry, identifier)
    require(
        row.kind == "invoice"
        and (
            user.role in ("owner", "receptionist")
            or user.role == "learner"
            and user.learner_id == row.learner_id
        )
    )
    # Invoices issued before the tax breakdown was stored get it worked out on read.
    data = (
        row.data
        if "tax" in row.data
        else {**row.data, "tax": invoice_tax(request, row.data.get("charges", []))}
    )
    return {**public(row), "data": data}


@router.get("/licences")
def licences(db: DbSession, user: Current):
    office(user)
    today = now().astimezone(IST).date()
    items = []
    for case in entries(db, "licence"):
        learner = db.get(Learner, case.learner_id)
        # Offer the newest course whose vehicle class has not been passed.
        passed = passed_classes(db, case)
        enrolled = db.scalars(
            select(Enrollment)
            .where(Enrollment.learner_id == case.learner_id)
            .order_by(Enrollment.created_at.desc(), Enrollment.id.desc())
        )
        latest = (
            None
            if case.data.get("stage") == "passed" and not passed
            else next(
                (
                    e
                    for e in enrolled
                    if get(db, Course, e.course_id).vehicle_class not in passed
                ),
                None,
            )
        )
        mine = attempts_on(db, case)
        pending = next((a for a in mine if a.data["result"] == "pending"), None)
        booked = db.get(Booking, pending.data["booking_id"]) if pending else None
        enrollment = (
            db.get(Enrollment, booked.enrollment_id)
            if booked and booked.enrollment_id
            else latest
        )
        car = (
            practice_vehicle_id(
                db, case.learner_id, get(db, Course, enrollment.course_id).vehicle_class
            )
            if enrollment
            else None
        )
        items.append(
            {
                **public(case),
                **licence_reminder(case.data, today=today),
                "learner_name": learner.name if learner else "Learner",
                "practice_vehicle": get(db, Vehicle, car).label if car else None,
                "test_enrollment_id": latest.id if latest else None,
                "attempt_id": pending.id if pending else None,
                "test_at": booked.starts_at if booked else None,
                "test_ends_at": booked.ends_at if booked else None,
                "test_status": booked.status if booked else None,
                "failed_attempts": sum(a.data["result"] == "failed" for a in mine),
            }
        )
    return {"items": items}


@router.post("/licences")
def set_licence(body: Licence, db: DbSession, user: Current):
    office(user)
    get(db, Learner, body.learner_id)
    require(
        body.issued_on <= now().astimezone(IST).date(),
        422,
        "INVALID_DATE",
        "The licence issue date cannot be in the future.",
    )
    require(
        body.expires_on is None
        or body.expires_on >= body.issued_on + timedelta(days=30),
        422,
        "INVALID_DATE",
        "Expiry must be at least 30 days after the issue date, when tests open.",
    )
    dates = compute_licence_dates(body.issued_on, body.expires_on)
    row = current_case(db, body.learner_id)
    if row:
        require(
            row.data.get("stage") != "passed"
            or str(body.issued_on) > row.data.get("expires_on", ""),
            409,
            "TEST_PASSED",
            "This learner has passed. Only a newly issued licence can replace these dates.",
        )
        data = merge_licence(row.data, dates)
        blocked = booked_test_outside(db, row, data)
        require(
            blocked is None,
            409,
            "TEST_DATE",
            f"A test is booked on {blocked}, outside these dates. Move or cancel it first.",
        )
        row.data = data
    else:
        row = record(db, user, "licence", merge_licence(None, dates), body.learner_id)
    db.commit()
    return public(row)


def require_bookable(db, case, course):
    """One pending test at a time, and no second pass in the same vehicle class."""
    stage = case.data.get("stage")
    require(
        stage != "booked", 409, "TEST_STATUS", "This learner already has a booked test."
    )
    passed = passed_classes(db, case)
    require(
        course.vehicle_class not in passed and (stage != "passed" or passed),
        409,
        "TEST_STATUS",
        "This learner has already passed this test.",
    )


@router.get("/licences/{identifier}/slots")
def test_slots(
    identifier: str,
    enrollment_id: str,
    date: date,
    db: DbSession,
    user: Current,
    preference: str | None = None,
):
    office(user)
    case = get(db, Entry, identifier)
    en = get(db, Enrollment, enrollment_id)
    require(case.kind == "licence" and en.learner_id == case.learner_id)
    course = get(db, Course, en.course_id)
    require_bookable(db, case, course)
    require_test_date(case.data, date)
    car = practice_vehicle_id(db, en.learner_id, course.vehicle_class)
    label = get(db, Vehicle, car).label if car else None
    gender = instructor_gender(db, en.learner_id, preference)
    # Only the car the learner practised in, unless it is off road or blocked at that time.
    found = search_availability(
        db,
        learner_id=en.learner_id,
        course=course,
        day=date,
        practice_car_id=car,
        gender_preference=gender,
    )
    return {"slots": found, "practice_vehicle": label, "woman_only": gender == "female"}


class Attempt(BaseModel):
    enrollment_id: str
    slot_id: str


@router.post("/licences/{identifier}/attempts")
def book_test(
    identifier: str,
    body: Attempt,
    db: DbSession,
    user: Current,
    key: str = Header(alias="Idempotency-Key"),
):
    office(user)

    def work():
        case = get(db, Entry, identifier)
        require(case.kind == "licence")
        lock_licence(db, case.learner_id)
        case = get(db, Entry, identifier, True)
        en = get(db, Enrollment, body.enrollment_id, True)
        require(en.learner_id == case.learner_id)
        course = get(db, Course, en.course_id)
        require_bookable(db, case, course)
        require_test_date(case.data, parse_slot_id(body.slot_id)[0])
        row = reserve_test(
            db,
            enrollment=en,
            course=course,
            slot_id=body.slot_id,
            practice_car_id=practice_vehicle_id(
                db, en.learner_id, course.vehicle_class
            ),
        )
        case.data = {**case.data, "stage": "booked"}
        return public(
            record(
                db,
                user,
                "attempt",
                {
                    "licence_id": case.id,
                    "booking_id": row.id,
                    "result": "pending",
                    "renewal": len(case.data.get("history", [])),
                },
                en.learner_id,
            )
        )

    return once(db, user.id, key, ["test", identifier, body.model_dump()], work)


@router.patch("/attempts/{identifier}")
def test_result(identifier: str, result: str, db: DbSession, user: Current):
    office(user)
    require(
        result in ("passed", "failed"),
        422,
        "INVALID_INPUT",
        "The result is passed or failed.",
    )
    entry = get(db, Entry, identifier)
    require(entry.kind == "attempt", 404, "NOT_FOUND", "Test attempt not found.")
    # Booking, then licence: the same order as cancelling a test.
    booking = get(db, Booking, entry.data["booking_id"], True)
    lock_licence(db, entry.learner_id)
    case = get(db, Entry, entry.data["licence_id"], True)
    entry = get(db, Entry, identifier, True)
    if entry.data["result"] == result:
        return public(entry)
    require(
        entry.data["result"] == "pending"
        and booking.kind == "test"
        and booking.status in ("scheduled", "complete"),
        409,
        "TEST_STATUS",
        "Resolve the booking status before recording a test result.",
    )
    require(
        booking.ends_at <= now(), 409, "TEST_NOT_ENDED", "The test has not ended yet."
    )
    booking.status = "complete"
    booking.version += 1
    case.data = {**case.data, "stage": result}
    entry.data = {**entry.data, "result": result}
    message = (
        "Congratulations! Leave a review or ask about another course."
        if result == "passed"
        else "Reception can arrange extra practice and a new test date."
    )
    db.add(
        Notice(learner_id=entry.learner_id, dedupe="test-" + entry.id, message=message)
    )
    db.commit()
    return public(entry)


@router.get("/me/licence")
def my_licence(db: DbSession, user: Current):
    require(user.role == "learner" and user.learner_id)
    today = now().astimezone(IST).date()
    return {
        "items": [
            {**public(i), **licence_reminder(i.data, today=today)}
            for i in entries(db, "licence", user.learner_id)
        ]
    }


@router.get("/learners/{identifier}/progress")
def progress(identifier: str, db: DbSession, user: Current):
    rows = select(Booking).where(Booking.learner_id == identifier)
    if user.role not in ("owner", "receptionist", "instructor"):
        require(
            identifier in child_ids(db, user)
            if user.role == "parent"
            else user.role == "learner" and user.learner_id == identifier
        )
    names = {i.id: i.name for i in db.scalars(select(Instructor))}
    return {
        "items": [
            {**public(r), "instructor_name": names.get(r.instructor_id)}
            for r in db.scalars(
                rows.where(Booking.status == "complete").order_by(
                    Booking.starts_at.desc()
                )
            )
        ],
        "practice": [public(i) for i in entries(db, "quiz", identifier)],
    }


@router.get("/me/progress")
def my_progress(db: DbSession, user: Current):
    mine = user.learner_id or next(iter(child_ids(db, user)), None)
    require(mine)
    return progress(mine, db, user)


QUESTIONS = [
    (
        "What should you do at a stop sign?",
        ["Slow down", "Stop fully", "Sound the horn"],
        1,
    ),
    (
        "Before changing lanes, check…",
        ["Mirrors and blind spot", "Only the dashboard", "Only the road ahead"],
        0,
    ),
    (
        "An ambulance approaches with its siren on. What should you do?",
        ["Follow it", "Speed up", "Give way safely"],
        2,
    ),
    (
        "A flashing amber light means…",
        ["Proceed with caution", "Accelerate", "Park immediately"],
        0,
    ),
]


@router.get("/quizzes/current")
def quiz(user: Current):
    require(user.role == "learner")
    return {
        "id": "road-signs",
        "questions": [{"text": q, "options": opts} for q, opts, _ in QUESTIONS],
    }


@router.post("/quizzes/road-signs/attempts")
def grade(answers: list[int], db: DbSession, user: Current):
    require(
        user.role == "learner" and user.learner_id and len(answers) == len(QUESTIONS),
        422,
        "ANSWERS",
        "Answer all questions.",
    )
    score = sum(a == q[2] for a, q in zip(answers, QUESTIONS))
    row = record(
        db,
        user,
        "quiz",
        {"score": score, "total": len(QUESTIONS), "ready": score >= 3},
        user.learner_id,
    )
    db.commit()
    return public(row)


@router.get("/dashboard")
def dashboard(db: DbSession, user: Current):
    office(user)
    day = now().astimezone(IST).date()
    start = datetime.combine(day, time.min, IST)
    agenda = db.scalars(
        select(Booking)
        .where(
            Booking.starts_at >= start,
            Booking.starts_at < start + timedelta(days=1),
            Booking.status.in_(ACTIVE),
        )
        .order_by(Booking.starts_at)
    ).all()
    from app.scheduling import describe

    return {
        "today": str(day),
        "agenda": [describe(db, b) for b in agenda],
        "learners": db.scalar(select(func.count()).select_from(Learner)),
        "enquiries": db.scalar(
            select(func.count())
            .select_from(Enquiry)
            .where(
                Enquiry.stage.not_in(("converted", "lost")), Enquiry.source != "direct"
            )
        ),
        "available_vehicles": db.scalar(
            select(func.count())
            .select_from(Vehicle)
            .where(Vehicle.status == "available")
        ),
        "attention": db.scalar(
            select(func.count())
            .select_from(Booking)
            .where(Booking.status == "needs_reassignment")
        ),
        "follow_ups": [
            public(e)
            for e in db.scalars(
                select(Enquiry).where(
                    Enquiry.follow_up <= day,
                    Enquiry.stage.not_in(("converted", "lost")),
                    Enquiry.source != "direct",
                )
            )
        ],
        "expiring_licences": [
            public(e)
            for e in entries(db, "licence")
            if licence_reminder(e.data, today=day)["alert_level"]
        ],
        "fleet_due": [
            public(v)
            for v in db.scalars(select(Vehicle))
            if any(
                d and d <= day + timedelta(days=30)
                for d in (v.service_due, v.insurance_due)
            )
        ],
    }


@router.get("/reports/debtors", operation_id="getDebtorsReport")
def debtors_report(db: DbSession, user: Current):
    """Who to follow up, for the desk as well as the owner. No school totals."""
    office(user)
    today = now().astimezone(IST).date()
    debtors, credits = learner_balances(db, as_of=today)
    return {"as_of": str(today), "debtors": debtors, "learner_credits": credits}


def revenue_by_source(db, pays):
    """School share of receipts, credited to the channel of the learner's first enquiry."""
    channel = {}
    for e in sorted(db.scalars(select(Enquiry)), key=lambda e: (e.created_at, e.id)):
        if e.source != "direct":
            channel.setdefault(e.learner_id, e.source)
    totals = {}
    for p in pays:
        source = channel.get(p.learner_id, "direct")
        totals[source] = (
            totals.get(source, 0)
            + p.data["amount_paise"]
            - p.data.get("government_paise", 0)
        )
    return totals


def enquiry_funnel(db, enquiries, pays):
    # A learner gets one trial, so it is counted once, however many courses they asked about.
    booked = {
        b.learner_id
        for b in db.scalars(select(Booking).where(Booking.kind == "trial"))
        if b.status != "cancelled"
    }
    trialled = {
        e.learner_id for e in enquiries if e.stage == "trial" or e.learner_id in booked
    }
    converted = {e.learner_id for e in enquiries if e.stage == "converted"}
    empty = {
        "enquiries": 0,
        "trials": 0,
        "trials_ever": 0,
        "trial_conversions": 0,
        "learners": 0,
        "receipts_paise": 0,
    }
    funnel = {}
    counted = set()
    for e in sorted(enquiries, key=lambda e: (e.created_at, e.id)):
        row = funnel.setdefault(e.source, dict(empty))
        row["enquiries"] += 1
        row["trials"] += e.stage == "trial"
        row["learners"] += e.stage == "converted"
        if e.learner_id in trialled - counted:
            counted.add(e.learner_id)
            row["trials_ever"] += 1
            row["trial_conversions"] += e.learner_id in converted
    for source, paise in revenue_by_source(db, pays).items():
        funnel.setdefault(source, dict(empty))["receipts_paise"] = paise
    return dict(sorted(funnel.items()))


@router.get("/reports/summary")
def report(
    request: Request,
    db: DbSession,
    user: Current,
    start: date | None = None,
    end: date | None = None,
    hourly_rate_paise: int = Query(default=30_000, gt=0, le=500_000),
):
    require(user.role == "owner")
    today = now().astimezone(IST).date()
    start = start or today.replace(day=1)
    end = end or today
    require(start <= end, 422, "INVALID_DATE", "Choose a valid reporting period.")

    def within(row):
        return start <= row.created_at.astimezone(IST).date() <= end

    pays = [e for e in entries(db, "payment") if within(e)]
    fees = sum(e.data["amount_paise"] for e in pays)
    gov = sum(e.data.get("government_paise", 0) for e in pays)
    enquiries = [
        e for e in db.scalars(select(Enquiry)) if e.source != "direct" and within(e)
    ]
    costs = {}
    income = {}
    for e in entries(db, "costs"):
        if not e.data.get("voided_at") and start <= entry_day(e) <= end:
            label = get(db, Vehicle, e.vehicle_id).label
            costs[label] = costs.get(label, 0) + e.data["amount_paise"]
    for e in pays:
        for a in e.data.get("allocations", []):
            label = (
                get(db, Course, a["course_id"]).name
                if a.get("course_id")
                else "Other fees"
            )
            income[label] = (
                income.get(label, 0) + a["amount_paise"] - a.get("government_paise", 0)
            )
        # Money not tied to a charge still counts, so the breakdown adds up to receipts.
        parts = e.data.get("allocations", [])
        loose = e.data["amount_paise"] - sum(a["amount_paise"] for a in parts)
        loose -= e.data.get("government_paise", 0) - sum(
            a.get("government_paise", 0) for a in parts
        )
        if loose:
            income["Other fees"] = income.get("Other fees", 0) + loose
    methods = {}
    for e in pays:
        method = e.data.get("method", "cash")
        methods[method] = methods.get(method, 0) + e.data["amount_paise"]
    fines = {"count": 0, "total_paise": 0, "unassigned": 0, "by_vehicle": {}}
    for e in entries(db, "fines"):
        if start <= entry_day(e) <= end:
            label = get(db, Vehicle, e.vehicle_id).label
            amount = e.data["amount_paise"]
            fines["count"] += 1
            fines["total_paise"] += amount
            fines["unassigned"] += fine_status(e) == "unassigned"
            fines["by_vehicle"][label] = fines["by_vehicle"].get(label, 0) + amount
    breakdowns = {}
    for e in entries(db, "incident"):
        if start <= entry_day(e) <= end:
            breakdowns[e.vehicle_id] = breakdowns.get(e.vehicle_id, 0) + 1
    taught = {}
    for b in db.scalars(select(Booking).where(Booking.status == "complete")):
        if start <= b.starts_at.astimezone(IST).date() <= end:
            taught[b.vehicle_id] = taught.get(b.vehicle_id, 0) + 1
    breakdown_stats = sorted(
        (
            {
                "vehicle": get(db, Vehicle, car).label,
                "breakdowns": n,
                "completed_lessons": taught.get(car, 0),
                "per_100_lessons": round(n * 100 / taught[car], 1)
                if taught.get(car)
                else None,
                "repeat": n >= REPEAT_BREAKDOWNS,
            }
            for car, n in breakdowns.items()
        ),
        key=lambda row: (-row["breakdowns"], row["vehicle"]),
    )
    breakdowns = {row["vehicle"]: row["breakdowns"] for row in breakdown_stats}
    debtors, credits = learner_balances(db, as_of=end)
    results = first_try_results(db, start=start, end=end)
    # Cash basis. GST is taken out of the receipts at the current rate. Pay is estimated at
    # each instructor's own rate, or the rate asked for when they have none.
    taxable, cgst, sgst = included_gst(
        fees - gov, request.app.state.settings.gst_rate_percent
    )
    spent = sum(costs.values())
    payroll = instructor_pay_report(
        db, start=start, end=end, hourly_rate_paise=hourly_rate_paise
    )
    hours = {}
    for row in payroll["items"]:
        name = row["instructor_name"]
        hours[name] = hours.get(name, 0) + row["taught_minutes"]
    pay = payroll["total_earnings_paise"]
    return {
        "period_start": str(start),
        "period_end": str(end),
        "gross_collections_paise": fees,
        "taxable_paise": taxable,
        "gst_paise": cgst + sgst,
        "vehicle_costs_total_paise": spent,
        "instructor_pay_paise": pay,
        "hourly_rate_paise": hourly_rate_paise,
        "net_earnings_paise": taxable - spent - pay,
        "school_receipts_paise": fees - gov,
        "government_paise": gov,
        "outstanding_paise": sum(x["due_paise"] for x in debtors),
        "credit_paise": sum(x["credit_paise"] for x in credits),
        "income_by_course": income,
        "vehicle_costs": costs,
        "fines": fines,
        "instructor_minutes": hours,
        "pay_by_instructor": payroll["items"],
        "instructor_rates": payroll["rates"],
        "enquiries": len(enquiries),
        "converted": sum(e.stage == "converted" for e in enquiries),
        "first_attempts": len(results),
        "first_passes": results.count("passed"),
        "receipts_by_method": dict(sorted(methods.items())),
        "enquiry_sources": enquiry_funnel(db, enquiries, pays),
        "running_costs": running_costs(db, start=start, end=end),
        "breakdowns": breakdowns,
        "breakdown_stats": breakdown_stats,
        "debtors": debtors,
        "learner_credits": credits,
    }


def rupees(paise):
    return f"{Decimal(paise) / 100:.2f}"


MONEY_GROUPS = ("income_by_course", "vehicle_costs", "receipts_by_method")
NET_EARNINGS = "Cash received, less government fees, less GST included, less vehicle costs, less instructor pay estimated at each instructor's hourly rate. Traffic fines are not deducted."


def csv_rows(key, value):
    """(metric, category, value, unit) rows for one summary figure, with money in rupees."""
    if key.endswith("_paise"):
        yield key.removesuffix("_paise"), "", rupees(value), "INR"
    elif key in ("debtors", "learner_credits"):
        amount = "due_paise" if key == "debtors" else "credit_paise"
        for d in value:
            yield key, d["name"], rupees(d[amount]), "INR", d["learner_id"], d["phone"]
    elif key in MONEY_GROUPS:
        for label, paise in value.items():
            yield key, label, rupees(paise), "INR"
    elif key == "fines":
        yield key, "count", value["count"], "count"
        yield key, "unassigned", value["unassigned"], "count"
        yield key, "total", rupees(value["total_paise"]), "INR"
        for label, paise in value["by_vehicle"].items():
            yield key, label, rupees(paise), "INR"
    elif key == "pay_by_instructor":
        for row in value:
            name = row["instructor_name"]
            identity = ("", "", row["instructor_id"])
            yield (
                key,
                f"{name} taught_minutes",
                row["taught_minutes"],
                "minutes",
                *identity,
            )
            yield (
                key,
                f"{name} lessons_completed",
                row["lessons_completed"],
                "count",
                *identity,
            )
            for kind, minutes in row["minutes_by_kind"].items():
                yield key, f"{name} {kind}_minutes", minutes, "minutes", *identity
            for rate in row["hourly_rates_paise"]:
                yield (
                    key,
                    f"{name} hourly_rate",
                    rupees(rate),
                    "INR per hour",
                    *identity,
                )
            yield (
                key,
                f"{name} earnings",
                rupees(row["earnings_paise"]),
                "INR",
                *identity,
            )
    elif key == "running_costs":
        for row in [*value["vehicles"], {"vehicle": "Fleet", **value["fleet"]}]:
            for field, number in row.items():
                if field == "vehicle":
                    continue
                label = f"{row['vehicle']} {field.removesuffix('_paise')}"
                if field.endswith("_paise"):
                    yield key, label, "" if number is None else rupees(number), "INR"
                else:
                    yield (
                        key,
                        label,
                        number,
                        "minutes" if field == "taught_minutes" else "count",
                    )
    elif key == "breakdown_stats":
        for row in value:
            for field in (
                "breakdowns",
                "completed_lessons",
                "per_100_lessons",
                "repeat",
            ):
                yield key, f"{row['vehicle']} {field}", row[field], ""
    elif isinstance(value, dict):
        unit = "minutes" if key == "instructor_minutes" else "count"
        for label, item in value.items():
            if isinstance(item, dict):
                for name, number in item.items():
                    if name.endswith("_paise"):
                        yield (
                            key,
                            f"{label} {name.removesuffix('_paise')}",
                            rupees(number),
                            "INR",
                        )
                    else:
                        yield key, f"{label} {name}", number, unit
            else:
                yield key, label, item, unit
    else:
        yield key, "", value, "count"


@router.get("/reports/export")
def export(
    request: Request,
    db: DbSession,
    user: Current,
    start: date | None = None,
    end: date | None = None,
    hourly_rate_paise: int = Query(default=30_000, gt=0, le=500_000),
):
    data = report(request, db, user, start, end, hourly_rate_paise)
    first, last = data.pop("period_start"), data.pop("period_end")
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        ["metric", "category", "value", "unit", "learner_id", "phone", "instructor_id"]
    )
    writer.writerow(["period_start", "", first, "IST date, included"])
    writer.writerow(["period_end", "", last, "IST date, included"])
    writer.writerow(
        [
            "instructor_hourly_rate",
            "",
            rupees(data.pop("hourly_rate_paise")),
            "INR per hour, for instructors without their own rate",
        ]
    )
    writer.writerow(["net_earnings_definition", "", NET_EARNINGS, ""])
    writer.writerow(["balances_as_of", "", last, "outstanding, credit and debtors"])
    writer.writerow(
        [
            "receipts_by_method_basis",
            "",
            "Gross collections, government fees included",
            "",
        ]
    )
    data.pop("instructor_rates")
    data.pop("instructor_minutes")
    for row in data["pay_by_instructor"]:
        writer.writerow(
            [
                "instructor_minutes",
                row["instructor_name"],
                row["taught_minutes"],
                "minutes",
                "",
                "",
                row["instructor_id"],
            ]
        )
    for key, value in data.items():
        writer.writerows(
            [*row, *([""] * (7 - len(row)))] for row in csv_rows(key, value)
        )
    return Response(
        out.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=thirdgear-report-{first}-to-{last}.csv"
        },
    )
