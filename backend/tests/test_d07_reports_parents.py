from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import (
    Booking,
    Course,
    Enquiry,
    Entry,
    Instructor,
    Learner,
    Revoked,
    User,
    Vehicle,
)
from app.scheduling import IST
from app.security import passwords


class ListResult(list):
    def all(self) -> list[object]:
        return list(self)


class InMemorySession:
    """Minimal session double for D07 reports and linked parent tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Learner: {},
            Course: {},
            Enquiry: {},
            Instructor: {},
            Vehicle: {},
            Booking: {},
            Entry: {},
            Revoked: {},
        }
        self.pending: list[object] = []

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", str(uuid4()))
        if getattr(obj, "created_at", None) is None:
            setattr(obj, "created_at", datetime.now(timezone.utc))
        if isinstance(obj, User) and obj.active is None:
            obj.active = True
        self.pending.append(obj)

    def flush(self) -> None:
        for obj in self.pending:
            self.tables.setdefault(type(obj), {})[getattr(obj, "id")] = obj
        self.pending.clear()

    def commit(self) -> None:
        self.flush()

    def get(self, model: type, identifier: str, **_kwargs: object) -> object | None:
        self.flush()
        return self.tables.get(model, {}).get(identifier)

    def _matches(self, row: object, criteria: tuple[object, ...]) -> bool:
        for criterion in criteria:
            if not hasattr(criterion, "left") or not hasattr(criterion, "right"):
                continue
            col_name = criterion.left.name
            val = criterion.right.value
            if getattr(row, col_name) != val:
                return False
        return True

    def _match(self, stmt: object) -> list[object]:
        self.flush()
        model = stmt.column_descriptions[0]["entity"]
        rows = list(self.tables.get(model, {}).values())
        criteria = getattr(stmt, "_where_criteria", ())
        return [r for r in rows if self._matches(r, criteria)]

    def scalar(self, stmt: object) -> object | None:
        rows = self._match(stmt)
        return rows[0] if rows else None

    def scalars(self, stmt: object) -> ListResult:
        return ListResult(self._match(stmt))


def make_client(db: InMemorySession) -> TestClient:
    settings = Settings(
        database_url=None,
        jwt_secret="test-jwt-secret-that-is-at-least-32-chars",
    )
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_owner_reports_summary_and_csv_export():
    db = InMemorySession()
    owner = User(
        id=str(uuid4()),
        email="owner@firstgear.test",
        name="Owner",
        password_hash=passwords.hash("owner-pass-1234"),
        role="owner",
        active=True,
    )
    desk = User(
        id=str(uuid4()),
        email="desk@firstgear.test",
        name="Desk",
        password_hash=passwords.hash("desk-pass-1234"),
        role="receptionist",
        active=True,
    )
    course = Course(
        id=str(uuid4()),
        name="Car Learner",
        fee_paise=750000,
        lesson_minutes=45,
        lessons=20,
        vehicle_class="car",
        description="Car Learner",
    )
    learner = Learner(id=str(uuid4()), name="Aarav", phone="+919820011223")
    enq = Enquiry(
        id=str(uuid4()),
        learner_id=learner.id,
        course_id=course.id,
        source="phone",
        stage="converted",
    )
    charge = Entry(
        id=str(uuid4()),
        kind="charge",
        learner_id=learner.id,
        author=owner.id,
        data={"amount_paise": 750000, "government_paise": 0},
    )
    payment = Entry(
        id=str(uuid4()),
        kind="payment",
        learner_id=learner.id,
        author=owner.id,
        data={
            "amount_paise": 350000,
            "government_paise": 50000,
            "allocations": [
                {
                    "course_id": course.id,
                    "amount_paise": 350000,
                    "government_paise": 50000,
                }
            ],
        },
    )
    for row in (owner, desk, course, learner, enq, charge, payment):
        db.add(row)
    db.commit()

    with make_client(db) as client:
        owner_headers = login_headers(client, "owner@firstgear.test", "owner-pass-1234")
        desk_headers = login_headers(client, "desk@firstgear.test", "desk-pass-1234")

        assert client.get("/api/v1/reports/summary", headers=desk_headers).status_code == 403

        summary = client.get("/api/v1/reports/summary", headers=owner_headers)
        assert summary.status_code == 200
        body = summary.json()
        assert body["school_receipts_paise"] == 300000
        assert body["government_paise"] == 50000
        assert body["outstanding_paise"] == 400000
        assert body["income_by_course"]["Car Learner"] == 300000
        assert body["enquiries"] == 1
        assert body["converted"] == 1

        csv_res = client.get("/api/v1/reports/export", headers=owner_headers)
        assert csv_res.status_code == 200
        assert "text/csv" in csv_res.headers["content-type"]
        assert "school_receipts,,3000.00,INR" in csv_res.text
        assert "period_start,," in csv_res.text and "period_end,," in csv_res.text

        # 500 government, then 18% GST inside the remaining 3,000 rupees.
        assert body["gross_collections_paise"] == 350000
        assert body["gst_paise"] == 45762
        assert body["taxable_paise"] + body["gst_paise"] == body["school_receipts_paise"]
        assert body["net_earnings_paise"] == body["taxable_paise"]


def test_net_earnings_reconcile_with_costs_pay_and_unallocated_government_fees():
    db = InMemorySession()
    owner = User(id=str(uuid4()), email="owner@firstgear.test", name="Owner", password_hash=passwords.hash("owner-pass-1234"), role="owner", active=True)
    car = Vehicle(id=str(uuid4()), label="Car 1", vehicle_class="car", status="available")
    teacher = Instructor(id=str(uuid4()), name="Priya")
    learner = Learner(id=str(uuid4()), name="Aarav", phone="+919820011223")
    start = datetime.now(IST).replace(hour=9, minute=0)
    lesson = Booking(id=str(uuid4()), learner_id=learner.id, instructor_id=teacher.id, vehicle_id=car.id, starts_at=start, ends_at=start + timedelta(minutes=60), status="complete", kind="lesson")
    # A receipt with a government share that no charge line accounts for.
    payment = Entry(id=str(uuid4()), kind="payment", learner_id=learner.id, author=owner.id, data={"amount_paise": 118000, "government_paise": 18000})
    cost = Entry(id=str(uuid4()), kind="costs", vehicle_id=car.id, author=owner.id, data={"amount_paise": 5050})
    for row in (owner, car, teacher, learner, lesson, payment, cost):
        db.add(row)
    db.commit()
    today = start.date()

    with make_client(db) as client:
        headers = login_headers(client, "owner@firstgear.test", "owner-pass-1234")
        window = f"start={today}&end={today}&hourly_rate_paise=40000"
        body = client.get(f"/api/v1/reports/summary?{window}", headers=headers).json()
        assert sum(body["income_by_course"].values()) == body["school_receipts_paise"] == 100000
        assert (body["taxable_paise"], body["gst_paise"]) == (84746, 15254)
        assert (body["vehicle_costs_total_paise"], body["instructor_pay_paise"]) == (5050, 40000)
        assert body["net_earnings_paise"] == 84746 - 5050 - 40000
        assert body["credit_paise"] == 118000
        # One day means the same thing to the pay report.
        pay = client.get(f"/api/v1/reports/instructor-pay?{window}", headers=headers)
        assert pay.json()["total_earnings_paise"] == 40000
        csv_text = client.get(f"/api/v1/reports/export?{window}", headers=headers).text
        assert "net_earnings,,396.96,INR" in csv_text
        assert f"period_start,,{today}," in csv_text


def test_parent_grant_allows_only_linked_learner_progress():
    db = InMemorySession()
    desk = User(
        id=str(uuid4()),
        email="desk@firstgear.test",
        name="Desk",
        password_hash=passwords.hash("desk-pass-1234"),
        role="receptionist",
        active=True,
    )
    child = Learner(id=str(uuid4()), name="Kabir", phone="+919820011224")
    other = Learner(id=str(uuid4()), name="Other", phone="+919820011225")
    quiz = Entry(
        id=str(uuid4()),
        kind="quiz",
        learner_id=child.id,
        author=child.id,
        data={"score": 4, "total": 4, "ready": True},
    )
    for row in (desk, child, other, quiz):
        db.add(row)
    db.commit()

    with make_client(db) as client:
        desk_headers = login_headers(client, "desk@firstgear.test", "desk-pass-1234")
        grant = client.post(
            f"/api/v1/learners/{child.id}/parents",
            json={
                "email": "parent@firstgear.test",
                "name": "Meera Parent",
                "password": "parent-pass-1234",
            },
            headers=desk_headers,
        )
        assert grant.status_code == 201
        assert grant.json()["role"] == "parent"

        parent_headers = login_headers(
            client, "parent@firstgear.test", "parent-pass-1234"
        )
        own_progress = client.get(
            f"/api/v1/learners/{child.id}/progress", headers=parent_headers
        )
        assert own_progress.status_code == 200
        assert len(own_progress.json()["practice"]) == 1

        other_progress = client.get(
            f"/api/v1/learners/{other.id}/progress", headers=parent_headers
        )
        assert other_progress.status_code == 403
        assert client.get("/api/v1/learners", headers=parent_headers).status_code == 403


def _balances_and_channels(db: InMemorySession) -> dict[str, str]:
    """Two owing learners, one in credit, three payment methods and three channels."""
    now_utc = datetime.now(timezone.utc)
    ids = {}
    for role in ("owner", "receptionist", "instructor", "learner", "parent"):
        db.add(User(id=str(uuid4()), email=f"{role}@firstgear.test", name=role, password_hash=passwords.hash("staff-pass-1234"), role=role, active=True))
    course = Course(id=str(uuid4()), name="Car Learner", fee_paise=750000, lesson_minutes=45, lessons=20, vehicle_class="car", description="Car")
    db.add(course)
    for key, name in (("asha", "Asha"), ("bela", "Bela"), ("chirag", "Chirag")):
        ids[key] = str(uuid4())
        db.add(Learner(id=ids[key], name=name, phone=f"+91982001122{len(ids)}"))

    def money(kind: str, who: str, days_ago: int, **data: object) -> str:
        identifier = str(uuid4())
        db.add(Entry(id=identifier, kind=kind, learner_id=ids[who], author="desk", created_at=now_utc - timedelta(days=days_ago), data=data))
        return identifier

    first = money("charge", "asha", 40, amount_paise=500000, government_paise=50000, course_id=course.id, enrollment_id="en-1")
    money("charge", "asha", 10, amount_paise=100000)
    cancelled = money("charge", "asha", 9, amount_paise=70000, course_id=course.id)
    money("charge", "asha", 8, amount_paise=-70000, course_id=course.id, reverses=cancelled)
    money("payment", "asha", 2, amount_paise=200000, government_paise=20000, method="upi", allocations=[{"charge_id": first, "course_id": course.id, "amount_paise": 200000, "government_paise": 20000}])
    money("charge", "bela", 5, amount_paise=300000, course_id=course.id, enrollment_id="en-2")
    money("payment", "bela", 1, amount_paise=300000, method="cash")
    money("charge", "bela", 1, amount_paise=40000)
    money("payment", "chirag", 1, amount_paise=60000, method="card")

    for who, source, stage in (("asha", "phone", "converted"), ("bela", "telegram", "trial")):
        db.add(Enquiry(id=str(uuid4()), learner_id=ids[who], course_id=course.id, source=source, stage=stage))
    db.add(Booking(id=str(uuid4()), learner_id=ids["asha"], instructor_id="i", vehicle_id="v", starts_at=now_utc, ends_at=now_utc + timedelta(hours=1), status="scheduled", kind="trial"))
    db.commit()
    return ids


def test_desk_sees_who_owes_and_who_holds_credit_but_no_school_totals():
    db = InMemorySession()
    ids = _balances_and_channels(db)

    with make_client(db) as client:
        for role in ("instructor", "learner", "parent"):
            headers = login_headers(client, f"{role}@firstgear.test", "staff-pass-1234")
            assert client.get("/api/v1/reports/debtors", headers=headers).status_code == 403
        assert client.get("/api/v1/reports/debtors").status_code == 401

        desk = login_headers(client, "receptionist@firstgear.test", "staff-pass-1234")
        assert client.get("/api/v1/reports/summary", headers=desk).status_code == 403
        assert client.get("/api/v1/reports/export", headers=desk).status_code == 403
        response = client.get("/api/v1/reports/debtors", headers=desk)
        assert response.status_code == 200
        body = response.json()

    assert set(body) == {"as_of", "debtors", "learner_credits"}
    asha, bela = body["debtors"]
    assert (asha["learner_id"], asha["due_paise"], bela["due_paise"]) == (ids["asha"], 400000, 40000)
    assert asha["phone"] and asha["last_payment_at"]
    assert asha["days_unpaid"] == 40
    # The cancelled charge is gone and each course adds up to the balance.
    assert [(c["course"], c["enrollment_id"], c["due_paise"]) for c in asha["courses"]] == [("Car Learner", "en-1", 300000), ("Other fees", None, 100000)]
    # Bela's first charge is settled, so only the new one ages.
    assert bela["days_unpaid"] == 1
    assert [(c["learner_id"], c["credit_paise"]) for c in body["learner_credits"]] == [(ids["chirag"], 60000)]


def test_owner_report_methods_channels_and_csv_reconcile():
    db = InMemorySession()
    ids = _balances_and_channels(db)
    today = datetime.now(IST).date()
    window = f"start={today - timedelta(days=60)}&end={today}"

    with make_client(db) as client:
        headers = login_headers(client, "owner@firstgear.test", "staff-pass-1234")
        body = client.get(f"/api/v1/reports/summary?{window}", headers=headers).json()
        csv_text = client.get(f"/api/v1/reports/export?{window}", headers=headers).text

    assert body["outstanding_paise"] == sum(d["due_paise"] for d in body["debtors"]) == 440000
    assert body["credit_paise"] == sum(c["credit_paise"] for c in body["learner_credits"]) == 60000
    assert list(body["receipts_by_method"].items()) == [("card", 60000), ("cash", 300000), ("upi", 200000)]
    assert sum(body["receipts_by_method"].values()) == body["gross_collections_paise"]

    sources = body["enquiry_sources"]
    assert list(sources) == ["direct", "phone", "telegram"]
    assert sum(s["receipts_paise"] for s in sources.values()) == body["school_receipts_paise"]
    assert sources["phone"] == {"enquiries": 1, "trials": 0, "trials_ever": 1, "trial_conversions": 1, "learners": 1, "receipts_paise": 180000}
    assert sources["telegram"] == {"enquiries": 1, "trials": 1, "trials_ever": 1, "trial_conversions": 0, "learners": 0, "receipts_paise": 300000}
    assert sources["direct"]["receipts_paise"] == 60000

    assert f"debtors,Asha,4000.00,INR,{ids['asha']},+919820011221" in csv_text
    assert f"learner_credits,Chirag,600.00,INR,{ids['chirag']}," in csv_text
    assert "enquiry_sources,phone receipts,1800.00,INR" in csv_text
