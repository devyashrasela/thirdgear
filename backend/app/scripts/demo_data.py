"""Synthetic demo story: sign-ins, a learner part-way through a course and dates falling due.

Usage (development only, password from DEMO_LEARNER_PASSWORD, at least 10 characters):
    uv run python -m app.scripts.demo_data

Every date is relative to today, and running it again changes nothing.
"""

import os
from datetime import datetime, time, timedelta

from dotenv import dotenv_values
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import (
    Booking,
    Course,
    Enquiry,
    Enrollment,
    Entry,
    Instructor,
    Learner,
    User,
    Vehicle,
)
from app.modules.licences.rules import compute_licence_dates
from app.modules.scheduling.rules import IST
from app.scripts.seed import seed_demo_data
from app.security import passwords

PHONE = "+919820011223"
SKILLS = ("Clutch control", "Hill start", "Parking", "Lane changing")


def seed_story(db: Session, password: str) -> None:
    today = datetime.now(IST).date()
    learner = db.scalar(select(Learner).where(Learner.phone == PHONE))
    teacher = db.scalar(select(Instructor).where(Instructor.name == "Rohan Deshmukh"))
    car = db.scalar(select(Vehicle).where(Vehicle.label == "Car 7"))
    course = db.scalar(select(Course).where(Course.name == "Car + Licence"))

    def account(email: str, name: str, role: str, learner_id: str | None = None) -> User:
        row = db.scalar(select(User).where(User.email == email))
        if row is None:
            row = User(
                email=email,
                name=name,
                role=role,
                learner_id=learner_id,
                password_hash=passwords.hash(password),
            )
            db.add(row)
            db.flush()
        return row

    desk = account("desk@thirdgear.example", "Front Desk", "receptionist")
    instructor_login = account("rohan@thirdgear.example", teacher.name, "instructor")
    teacher.user_id = teacher.user_id or instructor_login.id
    account("aarav@thirdgear.example", learner.name, "learner", learner.id)
    account("parent@thirdgear.example", "Aarav's parent", "parent", learner.id)

    if db.scalar(select(Enrollment).where(Enrollment.learner_id == learner.id)):
        return

    enquiry = Enquiry(learner_id=learner.id, course_id=course.id, source="walk-in", stage="converted")
    db.add(enquiry)
    db.flush()
    enrollment = Enrollment(
        enquiry_id=enquiry.id, learner_id=learner.id, course_id=course.id, credits=course.lessons
    )
    db.add(enrollment)
    db.flush()

    def money(kind: str, data: dict[str, object]) -> None:
        db.add(Entry(kind=kind, learner_id=learner.id, author=desk.id, data=data))

    money(
        "charge",
        {
            "amount_paise": course.fee_paise,
            "government_paise": 100_000,
            "gst_paise": 0,
            "description": course.name,
            "course_id": course.id,
            "enrollment_id": enrollment.id,
        },
    )
    money(
        "payment",
        {
            "amount_paise": 500_000,
            "government_paise": 47_619,
            "gst_paise": 0,
            "description": "First instalment",
            "method": "upi",
            "allocations": [
                {"course_id": course.id, "amount_paise": 500_000, "government_paise": 47_619}
            ],
        },
    )
    # Twelve lessons already taken, one a day.
    for n in range(12):
        start = datetime.combine(today - timedelta(days=12 - n), time(7), tzinfo=IST)
        db.add(
            Booking(
                learner_id=learner.id,
                enrollment_id=enrollment.id,
                instructor_id=teacher.id,
                vehicle_id=car.id,
                starts_at=start,
                ends_at=start + timedelta(minutes=course.lesson_minutes),
                status="complete",
                version=2,
                feedback={
                    "skill": SKILLS[n % len(SKILLS)],
                    "level": min(5, 2 + n // 4),
                    "notes": "Smoother than last time.",
                },
            )
        )
    dates = compute_licence_dates(today - timedelta(days=40))
    money("licence", {**{k: str(v) for k, v in dates.items()}, "stage": "learner_licence"})

    # A second learner whose licence is about to lapse.
    other = Learner(name="Diya Shah", phone="+919820011224", pickup="Baner, Pune")
    db.add(other)
    db.flush()
    lapsing = compute_licence_dates(today - timedelta(days=178), today + timedelta(days=6))
    db.add(
        Entry(
            kind="licence",
            learner_id=other.id,
            author=desk.id,
            data={**{k: str(v) for k, v in lapsing.items()}, "stage": "learner_licence"},
        )
    )


def main() -> None:
    settings = Settings()
    if settings.app_env != "development":
        raise RuntimeError("Refusing to seed outside APP_ENV=development.")
    password = os.environ.get("DEMO_LEARNER_PASSWORD") or dotenv_values(".env").get(
        "DEMO_LEARNER_PASSWORD"
    )
    if not password or len(password) < 10:
        raise RuntimeError("Set DEMO_LEARNER_PASSWORD (10+ characters) for the demo sign-ins.")
    engine = create_engine(settings.database_url.get_secret_value(), hide_parameters=True)
    try:
        with Session(engine) as db:
            seed_demo_data(db, settings)
            db.flush()
            seed_story(db, password)
            db.commit()
        print("Demo story ready: desk@, rohan@, aarav@ and parent@thirdgear.example")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
