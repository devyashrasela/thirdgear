"""School records. Currency values are integer paise and all instants include a zone."""
from datetime import date, datetime, timezone
from uuid import uuid4
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base

def now():
    return datetime.now(timezone.utc)

def fk(table, nullable=False):
    return mapped_column(ForeignKey(table + ".id"), nullable=nullable, index=True)

class Record(Base):
    __abstract__ = True
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class User(Record):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    password_hash: Mapped[str]
    role: Mapped[str]
    active: Mapped[bool] = mapped_column(default=True)
    learner_id: Mapped[str | None] = fk("learners", True)

class Learner(Record):
    __tablename__ = "learners"
    name: Mapped[str]
    phone: Mapped[str]
    pickup: Mapped[str] = mapped_column(default="")
    documents: Mapped[dict] = mapped_column(JSONB, default=dict)
    licence_holder: Mapped[bool] = mapped_column(default=False)

class Course(Record):
    __tablename__ = "courses"
    name: Mapped[str] = mapped_column(unique=True)
    fee_paise: Mapped[int]
    lesson_minutes: Mapped[int]
    lessons: Mapped[int]
    vehicle_class: Mapped[str]
    description: Mapped[str]

class Enquiry(Record):
    __tablename__ = "enquiries"
    learner_id: Mapped[str] = fk("learners")
    course_id: Mapped[str] = fk("courses")
    source: Mapped[str]
    stage: Mapped[str] = mapped_column(default="new")
    notes: Mapped[str] = mapped_column(default="")
    follow_up: Mapped[date | None]

class Enrollment(Record):
    __tablename__ = "enrollments"
    enquiry_id: Mapped[str] = mapped_column(ForeignKey("enquiries.id"), unique=True)
    learner_id: Mapped[str] = fk("learners")
    course_id: Mapped[str] = fk("courses")
    credits: Mapped[int]
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class Instructor(Record):
    __tablename__ = "instructors"
    name: Mapped[str]
    user_id: Mapped[str | None] = fk("users", True)
    qualification: Mapped[str] = mapped_column(default="both")
    gender: Mapped[str] = mapped_column(default="unspecified")
    shifts: Mapped[list] = mapped_column(JSONB, default=lambda:[["06:00","12:00"],["15:00","20:00"]])

class Vehicle(Record):
    __tablename__ = "vehicles"
    label: Mapped[str] = mapped_column(unique=True)
    vehicle_class: Mapped[str]
    status: Mapped[str] = mapped_column(default="available")
    insurance_due: Mapped[date | None]
    service_due: Mapped[date | None]

class Booking(Record):
    __tablename__ = "bookings"
    learner_id: Mapped[str] = fk("learners")
    enrollment_id: Mapped[str | None] = fk("enrollments", True)
    instructor_id: Mapped[str] = fk("instructors")
    vehicle_id: Mapped[str] = fk("vehicles")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(default="lesson")
    status: Mapped[str] = mapped_column(default="scheduled")
    version: Mapped[int] = mapped_column(default=1)
    pickup_requested: Mapped[bool] = mapped_column(default=False)
    feedback: Mapped[dict] = mapped_column(JSONB, default=dict)

class Entry(Record):
    """Operational events, payment ledger and licence attempts with immutable authorship."""
    __tablename__ = "entries"
    kind: Mapped[str] = mapped_column(index=True)
    learner_id: Mapped[str | None] = fk("learners", True)
    vehicle_id: Mapped[str | None] = fk("vehicles", True)
    instructor_id: Mapped[str | None] = fk("instructors", True)
    author: Mapped[str]
    data: Mapped[dict] = mapped_column(JSONB)

class Action(Record):
    __tablename__ = "actions"
    scope: Mapped[str] = mapped_column(unique=True)
    digest: Mapped[str]
    result: Mapped[dict] = mapped_column(JSONB)

class Notice(Record):
    __tablename__ = "notifications"
    learner_id: Mapped[str] = fk("learners")
    dedupe: Mapped[str] = mapped_column(unique=True)
    message: Mapped[str]
    status: Mapped[str] = mapped_column(default="pending")
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class Link(Record):
    __tablename__ = "channel_links"
    __table_args__ = (UniqueConstraint("channel","external"),)
    channel: Mapped[str]
    external: Mapped[str]
    user_id: Mapped[str] = fk("users")

class Code(Record):
    __tablename__ = "link_codes"
    digest: Mapped[str] = mapped_column(unique=True)
    user_id: Mapped[str] = fk("users")
    channel: Mapped[str]
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True))

class Revoked(Record):
    __tablename__ = "revoked"
    token_id: Mapped[str] = mapped_column(unique=True)

def public(row):
    return {c.name:getattr(row,c.name) for c in row.__table__.columns if c.name not in {"password_hash","digest"}}
