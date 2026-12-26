"""Idempotent development seed runner for ThirdGear."""

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import Course, Learner, User
from app.modules.resources.seed import seed_operations
from app.security import passwords

DEFAULT_COURSES = (
    {
        "name": "Two-Wheeler",
        "fee_paise": 350_000,
        "lesson_minutes": 30,
        "lessons": 10,
        "vehicle_class": "scooter",
        "description": "10 x 30 min scooter, road signs class",
    },
    {
        "name": "Car Learner",
        "fee_paise": 750_000,
        "lesson_minutes": 45,
        "lessons": 20,
        "vehicle_class": "car",
        "description": "20 x 45 min dual-control car, pickup, theory, 4 simulator sessions",
    },
    {
        "name": "Car + Licence",
        "fee_paise": 1_050_000,
        "lesson_minutes": 45,
        "lessons": 20,
        "vehicle_class": "car",
        "description": (
            "Car Learner plus licence assistance, RTO booking and practice car on test day"
        ),
    },
    {
        "name": "Refresher",
        "fee_paise": 70_000,
        "lesson_minutes": 60,
        "lessons": 1,
        "vehicle_class": "car",
        "description": "60 min, existing licence required",
    },
)


def seed_catalogue(session: Session) -> None:
    """Insert default courses idempotently."""
    for item in DEFAULT_COURSES:
        existing = session.scalar(select(Course).where(Course.name == item["name"]))
        if existing is None:
            session.add(Course(**item))


def seed_demo_data(session: Session, settings: Settings) -> None:
    """Insert default catalogue, operational resources, optional admin, and a synthetic learner."""
    seed_catalogue(session)
    seed_operations(session)

    if settings.seed_admin_email and settings.seed_admin_password:
        email = settings.seed_admin_email.strip().lower()
        existing_admin = session.scalar(select(User).where(User.email == email))
        if existing_admin is None:
            session.add(
                User(
                    email=email,
                    name="FirstGear Owner",
                    role="owner",
                    password_hash=passwords.hash(
                        settings.seed_admin_password.get_secret_value()
                    ),
                )
            )

    demo_phone = "+919820011223"
    if session.scalar(select(Learner).where(Learner.phone == demo_phone)) is None:
        session.add(
            Learner(
                name="Aarav Kulkarni",
                phone=demo_phone,
                pickup="Kothrud, Pune",
                licence_holder=False,
            )
        )


def main() -> None:
    settings = Settings()
    if settings.app_env != "development":
        raise RuntimeError("Refusing to seed outside APP_ENV=development.")
    if settings.database_url is None:
        raise RuntimeError("Set DATABASE_URL before running the seed script.")

    engine = create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        hide_parameters=True,
    )
    try:
        with Session(engine) as session:
            seed_demo_data(session, settings)
            session.commit()
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
