from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import Action, Course, Enrollment, Entry, Learner, Revoked, User
from app.security import passwords


class ListResult(list):
    def all(self) -> list[object]:
        return list(self)


class InMemorySession:
    """Minimal session double for D06 finance, payment, and invoice tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Learner: {},
            Course: {},
            Enrollment: {},
            Entry: {},
            Action: {},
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
        if isinstance(obj, Learner):
            obj.pickup = obj.pickup or ""
            obj.documents = obj.documents or {}
            if obj.licence_holder is None:
                obj.licence_holder = False
        self.pending.append(obj)

    def flush(self) -> None:
        for obj in self.pending:
            self.tables.setdefault(type(obj), {})[getattr(obj, "id")] = obj
        self.pending.clear()

    def commit(self) -> None:
        self.flush()

    def rollback(self) -> None:
        self.pending.clear()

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
        column = stmt.column_descriptions[0]
        if column["entity"] and column["name"] != column["entity"].__name__:
            # The only aggregate asked of this double is the highest invoice number.
            return max((r.data.get("sequence", 0) for r in rows), default=None)
        return rows[0] if rows else None

    def scalars(self, stmt: object) -> ListResult:
        return ListResult(self._match(stmt))

    def execute(self, stmt: object, _params: object = None) -> list[object]:
        self.flush()
        return []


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


def test_charges_payments_overpayment_guard_balance_and_invoices():
    db = InMemorySession()
    learner = Learner(
        id=str(uuid4()),
        name="Aarav Kulkarni",
        phone="+919820011223",
    )
    course = Course(
        id=str(uuid4()),
        name="Car + Licence",
        fee_paise=1050000,
        lesson_minutes=45,
        lessons=20,
        vehicle_class="car",
        description="Car + Licence",
    )
    enrollment = Enrollment(
        id=str(uuid4()),
        enquiry_id=str(uuid4()),
        learner_id=learner.id,
        course_id=course.id,
        credits=20,
    )
    desk = User(
        id=str(uuid4()),
        email="desk@firstgear.test",
        name="Reception",
        password_hash=passwords.hash("desk-pass-1234"),
        role="receptionist",
        active=True,
    )
    learner_user = User(
        id=str(uuid4()),
        email="aarav@firstgear.test",
        name="Aarav",
        password_hash=passwords.hash("learner-pass-1234"),
        role="learner",
        learner_id=learner.id,
        active=True,
    )
    for row in (learner, course, enrollment, desk, learner_user):
        db.add(row)
    db.commit()

    with make_client(db) as client:
        desk_headers = login_headers(client, "desk@firstgear.test", "desk-pass-1234")
        learner_headers = login_headers(
            client, "aarav@firstgear.test", "learner-pass-1234"
        )

        # 1. Record course + government fee charge
        charge = client.post(
            "/api/v1/charges",
            json={
                "learner_id": learner.id,
                "amount_paise": 1050000,
                "government_paise": 200000,
                "gst_paise": 0,
                "description": "Car + Licence package",
                "enrollment_id": enrollment.id,
            },
            headers={**desk_headers, "Idempotency-Key": "chg-1"},
        )
        assert charge.status_code == 201

        # 2. Record partial UPI payment + verify idempotent replay
        pay_payload = {
            "learner_id": learner.id,
            "amount_paise": 525000,
            "description": "First installment",
            "method": "upi",
            "reference": "UPI-2026-001",
        }
        pay1 = client.post(
            "/api/v1/payments",
            json=pay_payload,
            headers={**desk_headers, "Idempotency-Key": "pay-1"},
        )
        pay_retry = client.post(
            "/api/v1/payments",
            json=pay_payload,
            headers={**desk_headers, "Idempotency-Key": "pay-1"},
        )
        assert pay1.status_code == 201
        assert pay1.json()["id"] == pay_retry.json()["id"]
        assert pay1.json()["data"]["government_paise"] == 100000

        # 3. Overpayment is rejected with 409 OVERPAYMENT
        overpay = client.post(
            "/api/v1/payments",
            json={
                "learner_id": learner.id,
                "amount_paise": 600000,
                "description": "Too much",
                "method": "cash",
            },
            headers={**desk_headers, "Idempotency-Key": "pay-over"},
        )
        assert overpay.status_code == 409
        assert overpay.json()["error"]["code"] == "OVERPAYMENT"

        # 4. Enrollment balance and learner /me/billing match
        bal = client.get(
            f"/api/v1/enrollments/{enrollment.id}/balance", headers=desk_headers
        )
        assert bal.status_code == 200
        assert bal.json()["charged_paise"] == 1050000
        assert bal.json()["paid_paise"] == 525000
        assert bal.json()["due_paise"] == 525000

        my_bill = client.get("/api/v1/me/billing", headers=learner_headers)
        assert my_bill.status_code == 200
        assert my_bill.json()["due_paise"] == 525000

        # 5. Issue invoice and verify learner can read it
        inv = client.post(
            f"/api/v1/learners/{learner.id}/invoices",
            headers={**desk_headers, "Idempotency-Key": "inv-1"},
        )
        assert inv.status_code == 201
        inv_id = inv.json()["id"]

        inv_read = client.get(f"/api/v1/invoices/{inv_id}", headers=learner_headers)
        assert inv_read.status_code == 200
        assert inv_read.json()["data"]["due_paise"] == 525000
