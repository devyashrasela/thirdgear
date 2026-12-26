"""Idempotent operational seed data for ThirdGear (B02).

Seeds 12 dual-control cars (including Car 7), 6 scooters, and 10 instructors
with qualifications and IST shift windows. All dates are computed relative to
the current Asia/Kolkata date so demo data never goes stale.

Import path for Devyash's seed runner:
    from app.modules.resources.seed import seed_operations
"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Instructor, Vehicle
from app.modules.scheduling.rules import IST

DEFAULT_VEHICLES: tuple[dict[str, object], ...] = tuple(
    [
        {
            "label": f"Car {n}",
            "vehicle_class": "car",
            "status": "available",
            "insurance_offset_days": 14 if n == 7 else 90 + n * 5,
            "service_offset_days": 7 if n == 7 else 30 + n * 4,
        }
        for n in range(1, 13)
    ]
    + [
        {
            "label": f"Scooter {n}",
            "vehicle_class": "scooter",
            "status": "available",
            "insurance_offset_days": 75 + n * 10,
            "service_offset_days": 25 + n * 5,
        }
        for n in range(1, 7)
    ]
)

DEFAULT_INSTRUCTORS: tuple[dict[str, object], ...] = (
    {
        "name": "Rohan Deshmukh",
        "qualification": "both",
        "gender": "male",
        "shifts": [["06:00", "12:00"], ["15:00", "20:00"]],
    },
    {
        "name": "Meera Joshi",
        "qualification": "car",
        "gender": "female",
        "shifts": [["06:00", "13:00"]],
    },
    {
        "name": "Vikram Patil",
        "qualification": "car",
        "gender": "male",
        "shifts": [["07:00", "14:00"], ["16:00", "20:00"]],
    },
    {
        "name": "Sneha Kulkarni",
        "qualification": "both",
        "gender": "female",
        "shifts": [["08:00", "15:00"]],
    },
    {
        "name": "Arjun Nair",
        "qualification": "car",
        "gender": "male",
        "shifts": [["06:00", "12:00"], ["14:00", "19:00"]],
    },
    {
        "name": "Priya Gokhale",
        "qualification": "scooter",
        "gender": "female",
        "shifts": [["06:00", "13:00"]],
    },
    {
        "name": "Karan Shinde",
        "qualification": "car",
        "gender": "male",
        "shifts": [["12:00", "20:00"]],
    },
    {
        "name": "Ananya Bhosale",
        "qualification": "both",
        "gender": "female",
        "shifts": [["10:00", "18:00"]],
    },
    {
        "name": "Siddharth More",
        "qualification": "scooter",
        "gender": "male",
        "shifts": [["13:00", "20:00"]],
    },
    {
        "name": "Neha Pawar",
        "qualification": "car",
        "gender": "female",
        "shifts": [["07:00", "12:00"], ["15:00", "20:00"]],
    },
)


def seed_operations(session: Session) -> None:
    """Insert default vehicles and instructors idempotently.

    Does not commit; the caller owns the transaction boundary.
    """
    today_ist = datetime.now(IST).date()

    for item in DEFAULT_VEHICLES:
        label = str(item["label"])
        existing = session.scalar(select(Vehicle).where(Vehicle.label == label))
        if existing is None:
            session.add(
                Vehicle(
                    label=label,
                    vehicle_class=str(item["vehicle_class"]),
                    status=str(item["status"]),
                    insurance_due=today_ist
                    + timedelta(days=int(item["insurance_offset_days"])),
                    service_due=today_ist
                    + timedelta(days=int(item["service_offset_days"])),
                )
            )

    for item in DEFAULT_INSTRUCTORS:
        name = str(item["name"])
        existing = session.scalar(select(Instructor).where(Instructor.name == name))
        if existing is None:
            session.add(
                Instructor(
                    name=name,
                    qualification=str(item["qualification"]),
                    gender=str(item["gender"]),
                    shifts=list(item["shifts"]),
                )
            )
