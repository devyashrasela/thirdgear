from datetime import datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import (
    Action,
    Booking,
    Course,
    Enquiry,
    Enrollment,
    Entry,
    Instructor,
    Learner,
    Notice,
    Revoked,
    User,
    Vehicle,
)
from app.modules.resources.seed import seed_operations
from app.modules.scheduling.rules import IST
from app.scripts.seed import seed_catalogue
from app.security import passwords


class ListResult(list):
    def all(self) -> list[object]:
        return list(self)


class InMemorySession:
    """Minimal session double for D04 end-to-end HTTP journey tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Learner: {},
            Course: {},
            Enquiry: {},
            Enrollment: {},
            Instructor: {},
            Vehicle: {},
            Booking: {},
            Entry: {},
            Notice: {},
            Action: {},
            Revoked: {},
        }
        self.pending: list[object] = []

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", str(uuid4()))
        if getattr(obj, "created_at", None) is None:
            setattr(obj, "created_at", datetime.now(IST))
        if isinstance(obj, User) and obj.active is None:
            obj.active = True
        if isinstance(obj, Learner):
            obj.pickup = obj.pickup or ""
            obj.documents = obj.documents or {}
            if obj.licence_holder is None:
                obj.licence_holder = False
        if isinstance(obj, Enquiry):
            obj.stage = obj.stage or "new"
            obj.notes = obj.notes or ""
        if isinstance(obj, Vehicle) and obj.status is None:
            obj.status = "available"
        if isinstance(obj, Instructor):
            if obj.qualification is None:
                obj.qualification = "both"
            if obj.gender is None:
                obj.gender = "unspecified"
            if obj.shifts is None:
                obj.shifts = [["06:00", "12:00"], ["15:00", "20:00"]]
        if isinstance(obj, Booking):
            if obj.kind is None:
                obj.kind = "lesson"
            if obj.status is None:
                obj.status = "scheduled"
            if obj.version is None:
                obj.version = 1
            if obj.pickup_requested is None:
                obj.pickup_requested = False
            if obj.feedback is None:
                obj.feedback = {}
        if isinstance(obj, Notice) and obj.status is None:
            obj.status = "pending"
        self.pending.append(obj)

    def flush(self) -> None:
        for obj in self.pending:
            self.tables.setdefault(type(obj), {})[getattr(obj, "id")] = obj
        self.pending.clear()

    def commit(self) -> None:
        self.flush()

    def rollback(self) -> None:
        self.pending.clear()

    def delete(self, obj: object) -> None:
        self.flush()
        self.tables.get(type(obj), {}).pop(getattr(obj, "id"), None)

    def get(self, model: type, identifier: str, **_kwargs: object) -> object | None:
        self.flush()
        return self.tables.get(model, {}).get(identifier)

    def _matches(self, row: object, criteria: tuple[object, ...]) -> bool:
        for criterion in criteria:
            if not hasattr(criterion, "left") or not hasattr(criterion, "right"):
                continue
            col_name = criterion.left.name
            val = criterion.right.value
            op_name = getattr(criterion.operator, "__name__", "")
            row_val = getattr(row, col_name)
            if op_name == "gt":
                if not (row_val > val):
                    return False
            elif op_name == "lt":
                if not (row_val < val):
                    return False
            elif op_name == "ne":
                if not (row_val != val):
                    return False
            elif op_name == "in_op":
                if row_val not in val:
                    return False
            else:
                if row_val != val:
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


def test_core_http_journey_trial_conversion_booking_conflict_and_cancel():
    db = InMemorySession()
    seed_catalogue(db)
    seed_operations(db)
    desk = User(
        id=str(uuid4()),
        email="desk@firstgear.test",
        name="Reception",
        password_hash=passwords.hash("desk-pass-1234"),
        role="receptionist",
        active=True,
    )
    other_learner = Learner(
        id=str(uuid4()),
        name="Existing Learner",
        phone="+919820000001",
    )
    other_user = User(
        id=str(uuid4()),
        email="existing@firstgear.test",
        name="Existing Learner",
        password_hash=passwords.hash("learner-pass-1234"),
        role="learner",
        learner_id=other_learner.id,
        active=True,
    )
    db.add(desk)
    db.add(other_learner)
    db.add(other_user)
    db.commit()

    with make_client(db) as client:
        desk_headers = login_headers(client, "desk@firstgear.test", "desk-pass-1234")
        learner_headers = login_headers(
            client, "existing@firstgear.test", "learner-pass-1234"
        )

        # 1. Public catalogue
        courses = client.get("/api/v1/courses")
        assert courses.status_code == 200
        car_course = next(
            c for c in courses.json()["items"] if c["name"] == "Car Learner"
        )

        # 2. Create enquiry and verify role denial for learner trying to book trial
        lead = client.post(
            "/api/v1/enquiries",
            json={
                "name": "Kabir Mehta",
                "phone": "+919820077665",
                "course_id": car_course["id"],
                "pickup": "Viman Nagar, Pune",
                "consent": True,
            },
            headers={**desk_headers, "Idempotency-Key": "d04-lead-1"},
        )
        assert lead.status_code == 201
        enquiry_id = lead.json()["id"]

        # Pick a future morning slot for trial
        future_day = (datetime.now(IST) + timedelta(days=2)).date()
        instructor = next(
            i for i in db.tables[Instructor].values() if i.qualification in ("car", "both")
        )
        vehicle = next(
            v for v in db.tables[Vehicle].values() if v.vehicle_class == "car"
        )
        trial_start = datetime.combine(
            future_day, datetime.strptime("07:00", "%H:%M").time(), IST
        )
        trial_slot_id = f"{int(trial_start.timestamp())}.{instructor.id}.{vehicle.id}"

        denied_trial = client.post(
            f"/api/v1/enquiries/{enquiry_id}/trial",
            json={"slot_id": trial_slot_id, "pickup_requested": True},
            headers={**learner_headers, "Idempotency-Key": "d04-trial-denied"},
        )
        assert denied_trial.status_code == 403

        # 3. Reserve trial successfully
        trial_res = client.post(
            f"/api/v1/enquiries/{enquiry_id}/trial",
            json={"slot_id": trial_slot_id, "pickup_requested": True},
            headers={**desk_headers, "Idempotency-Key": "d04-trial-1"},
        )
        assert trial_res.status_code == 201
        assert trial_res.json()["stage"] == "trial"

        # 4. Conflicting trial on a second enquiry fails with 409 and leaves stage untouched
        lead2 = client.post(
            "/api/v1/enquiries",
            json={
                "name": "Neha Shah",
                "phone": "+919820077666",
                "course_id": car_course["id"],
                "consent": True,
            },
            headers={**desk_headers, "Idempotency-Key": "d04-lead-2"},
        )
        enq2_id = lead2.json()["id"]
        conflict_trial = client.post(
            f"/api/v1/enquiries/{enq2_id}/trial",
            json={"slot_id": trial_slot_id, "pickup_requested": False},
            headers={**desk_headers, "Idempotency-Key": "d04-trial-conflict"},
        )
        assert conflict_trial.status_code == 409
        assert conflict_trial.json()["error"]["code"] == "SLOT_UNAVAILABLE"
        assert db.get(Enquiry, enq2_id).stage == "new"

        # 5. Convert first enquiry -> enrollment + credit summary
        conv = client.post(
            f"/api/v1/enquiries/{enquiry_id}/convert", headers=desk_headers
        )
        assert conv.status_code == 200
        enrollment_id = conv.json()["id"]

        # 6. Search availability and book first lesson (plus idempotent retry)
        avail = client.get(
            "/api/v1/availability",
            params={
                "enrollment_id": enrollment_id,
                "date": future_day.isoformat(),
                "from": "06:00",
                "to": "12:00",
            },
            headers=desk_headers,
        )
        assert avail.status_code == 200
        slot_id = avail.json()["slots"][0]["slot_id"]

        book1 = client.post(
            "/api/v1/bookings",
            json={"enrollment_id": enrollment_id, "slot_id": slot_id},
            headers={**desk_headers, "Idempotency-Key": "d04-book-1"},
        )
        book_retry = client.post(
            "/api/v1/bookings",
            json={"enrollment_id": enrollment_id, "slot_id": slot_id},
            headers={**desk_headers, "Idempotency-Key": "d04-book-1"},
        )
        assert book1.status_code == 201
        assert book_retry.status_code == 201
        assert book1.json()["id"] == book_retry.json()["id"]
        booking_id = book1.json()["id"]

        # Second request with different key for the same slot returns 409 SLOT_UNAVAILABLE
        book_conflict = client.post(
            "/api/v1/bookings",
            json={"enrollment_id": enrollment_id, "slot_id": slot_id},
            headers={**desk_headers, "Idempotency-Key": "d04-book-conflict"},
        )
        assert book_conflict.status_code == 409
        assert book_conflict.json()["error"]["code"] == "SLOT_UNAVAILABLE"

        # 7. Credit summary reflects 1 reserved lesson
        en_detail = client.get(
            f"/api/v1/enrollments/{enrollment_id}", headers=desk_headers
        )
        assert en_detail.status_code == 200
        assert en_detail.json()["credit_summary"] == {
            "total": 20,
            "reserved": 1,
            "consumed": 0,
            "remaining_unreserved": 19,
        }

        # 8. Cancel booking outside penalty window -> credit released
        cancel = client.post(
            f"/api/v1/bookings/{booking_id}/cancel",
            json={"expected_version": 1, "accepted_credit_cost": 0},
            headers={**desk_headers, "Idempotency-Key": "d04-cancel-1"},
        )
        assert cancel.status_code == 200
        assert cancel.json()["status"] == "cancelled"

        en_after = client.get(
            f"/api/v1/enrollments/{enrollment_id}", headers=desk_headers
        )
        assert en_after.json()["credit_summary"]["remaining_unreserved"] == 20
