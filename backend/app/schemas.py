import re
from datetime import date
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    Field,
    StringConstraints,
    field_validator,
)

from app.modules.scheduling.preferences import LessonPreferences

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)
]
def _clean_phone(value: object) -> object:
    """Accept numbers as people type them: spaces, dashes, or no +91."""
    if not isinstance(value, str):
        return value
    compact = re.sub(r"[\s().-]", "", value)
    # 98..., 098... and 9198... are all the same Indian mobile.
    mobile = re.fullmatch(r"(?:0|91)?([6-9]\d{9})", compact)
    return f"+91{mobile[1]}" if mobile else compact


Phone = Annotated[
    str,
    BeforeValidator(_clean_phone),
    StringConstraints(pattern=r"^\+[1-9]\d{7,14}$"),
]
RoleName = Literal["learner", "instructor", "owner", "parent", "receptionist"]


class Login(BaseModel):
    email: Text
    password: str


class Account(Login):
    name: Text
    role: RoleName
    learner_id: str | None = None
    instructor_id: str | None = None
    password: str = Field(min_length=10, max_length=200)


class UserUpdate(BaseModel):
    name: Text | None = None
    role: RoleName | None = None
    active: bool | None = None
    learner_id: str | None = None
    instructor_id: str | None = None


class CourseCreate(BaseModel):
    name: Text
    fee_paise: int = Field(gt=0, le=100_000_000)
    lesson_minutes: int = Field(ge=15, le=180)
    lessons: int = Field(ge=1, le=100)
    vehicle_class: Literal["car", "scooter"]
    description: str = Field(default="", max_length=1000)
    extra_lesson_paise: int | None = Field(default=None, gt=0, le=100_000_000)


class CourseUpdate(BaseModel):
    name: Text | None = None
    fee_paise: int | None = Field(default=None, gt=0, le=100_000_000)
    lesson_minutes: int | None = Field(default=None, ge=15, le=180)
    lessons: int | None = Field(default=None, ge=1, le=100)
    vehicle_class: Literal["car", "scooter"] | None = None
    description: str | None = Field(default=None, max_length=1000)
    # Null goes back to the standard fee.
    extra_lesson_paise: int | None = Field(default=None, gt=0, le=100_000_000)

    @field_validator("name", "fee_paise", "lesson_minutes", "lessons", "vehicle_class", "description")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("Omit this field to leave it unchanged.")
        return value


class LearnerCreate(BaseModel):
    name: Text
    phone: Phone
    pickup: str = Field(default="", max_length=250)
    licence_holder: bool = False


class LearnerUpdate(BaseModel):
    name: Text | None = None
    phone: Phone | None = None
    pickup: str | None = Field(default=None, max_length=250)
    licence_holder: bool | None = None

    @field_validator("name", "phone", "pickup", "licence_holder")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("Omit this field to leave it unchanged.")
        return value


class ParentGrant(BaseModel):
    email: Text
    name: Text
    password: str = Field(min_length=10, max_length=200)


class Lead(BaseModel):
    name: Text
    phone: Phone
    course_id: str
    pickup: str = Field(default="", max_length=250)
    notes: str = Field(default="", max_length=1000)
    source: Literal["phone", "telegram", "walk-in", "whatsapp", "web"] = "walk-in"
    licence_holder: bool = False
    learner_licence_issued_on: date | None = None
    preferences: LessonPreferences | None = None
    consent: Literal[True]


class LearnerAccount(BaseModel):
    email: Text
    password: str = Field(min_length=10, max_length=200)


class EnrolRequest(BaseModel):
    course_id: str


class Signature(BaseModel):
    name: Text
    signature: str | None = Field(default=None, max_length=200_000)
    version: str | None = Field(default=None, max_length=64)


class SigningToken(BaseModel):
    token: str = Field(min_length=1, max_length=2000)


class LinkSignature(SigningToken):
    name: Text
    signature: str = Field(min_length=1, max_length=200_000)
    version: str = Field(min_length=1, max_length=64)


class Follow(BaseModel):
    notes: Text
    due: date


class EnquiryUpdate(BaseModel):
    stage: Literal["new", "contacted", "trial", "converted", "lost"] | None = None
    notes: str | None = Field(default=None, max_length=1000)
    follow_up: date | None = None


class TrialReserve(BaseModel):
    slot_id: str
    pickup_requested: bool = False


class AssistanceRequest(BaseModel):
    contact: Text
    reason: Text
    source: Literal["phone", "telegram", "walk-in", "whatsapp", "web"] = "phone"
    consent: Literal[True]


class Book(BaseModel):
    enrollment_id: str
    slot_id: str
    pickup_requested: bool = False
    accept_extra_paise: int = 0


class Change(BaseModel):
    expected_version: int
    slot_id: str | None = None
    accepted_credit_cost: int = 0


class Completion(BaseModel):
    notes: Text
    skill: str = Field(min_length=1, max_length=100)
    level: int = Field(ge=1, le=5)


class Asset(BaseModel):
    label: Text
    vehicle_class: Literal["car", "scooter"]
    insurance_due: date | None = None
    service_due: date | None = None


class Teacher(BaseModel):
    name: Text
    qualification: Literal["car", "scooter", "both"] = "both"
    gender: Text = "unspecified"
    user_id: str | None = None


class Charge(BaseModel):
    learner_id: str
    amount_paise: int = Field(gt=0, le=100_000_000)
    government_paise: int = Field(default=0, ge=0)
    description: Text
    enrollment_id: str | None = None


class Payment(BaseModel):
    learner_id: str
    amount_paise: int = Field(gt=0, le=100_000_000)
    description: Text
    method: Literal["cash", "card", "upi"] = "cash"
    reference: str | None = Field(default=None, max_length=100)


class Refund(BaseModel):
    learner_id: str
    amount_paise: int = Field(gt=0, le=100_000_000)
    description: Text
    method: Literal["cash", "card", "upi"] = "cash"
    reference: str | None = Field(default=None, max_length=100)


class Incident(BaseModel):
    reason: Text
    # When the car failed, if that was before it was reported.
    occurred_at: AwareDatetime | None = None


class Licence(BaseModel):
    learner_id: str
    issued_on: date
    expires_on: date | None = None


class Event(BaseModel):
    note: Text
    amount_paise: int = Field(gt=0, le=100_000_000)
    # A time without a zone cannot be matched to a lesson.
    occurred_at: AwareDatetime | None = None
    # Vehicle costs only.
    category: Literal["fuel", "service", "repair", "insurance"] | None = None
    odometer_km: int | None = Field(default=None, ge=0, le=5_000_000)


class LinkRequest(BaseModel):
    channel: Literal["telegram", "voice"]
    # Phone codes only; Telegram codes are always short-lived and single use.
    validity: Literal["1h", "1d", "7d", "30d", "90d", "1y", "never"] = "30d"


class Exchange(BaseModel):
    external: Text
    code: str | None = None
