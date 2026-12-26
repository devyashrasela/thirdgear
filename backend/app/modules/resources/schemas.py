"""Pydantic schemas for instructors, shifts, vehicles, and resource blocks (B02)."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.modules.scheduling.rules import ShiftWindow, TimeInterval

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)
]
VehicleClass = Literal["car", "scooter"]
VehicleStatus = Literal["available", "garage", "inactive"]
Qualification = Literal["car", "scooter", "both"]


class ShiftWindowInput(BaseModel):
    """One IST working shift window as HH:MM strings."""

    start: str
    end: str

    @model_validator(mode="after")
    def validate_window(self) -> "ShiftWindowInput":
        ShiftWindow(start=self.start, end=self.end)
        return self

    def as_pair(self) -> list[str]:
        return [self.start, self.end]


# Catches a mistyped year.
PaperDate = Annotated[date | None, Field(ge=date(2000, 1, 1), le=date(2100, 12, 31))]


class VehicleUpdate(BaseModel):
    label: Text | None = None
    vehicle_class: VehicleClass | None = None
    status: VehicleStatus | None = None
    insurance_due: PaperDate = None
    service_due: PaperDate = None
    puc_due: PaperDate = None
    fitness_due: PaperDate = None
    permit_due: PaperDate = None
    policy_number: str | None = Field(default=None, max_length=60)
    registration_number: str | None = Field(default=None, max_length=30)
    dual_controls: bool | None = None


class VehicleBlockCreate(BaseModel):
    starts_at: datetime
    ends_at: datetime
    reason: Text

    @model_validator(mode="after")
    def validate_interval(self) -> "VehicleBlockCreate":
        TimeInterval(starts_at=self.starts_at, ends_at=self.ends_at)
        return self


class InstructorUpdate(BaseModel):
    name: Text | None = None
    qualification: Qualification | None = None
    gender: Text | None = None
    user_id: str | None = None
    shifts: list[ShiftWindowInput] | None = Field(default=None, max_length=8)

    @field_validator("name", "qualification", "gender", "shifts")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("Omit this field to leave it unchanged.")
        return value


class ShiftListCreate(BaseModel):
    shifts: list[ShiftWindowInput] = Field(min_length=1, max_length=8)
