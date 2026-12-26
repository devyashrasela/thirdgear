"""Fleet costs and fines schemas."""

from typing import Literal

from pydantic import BaseModel, Field

FineStatus = Literal["unassigned", "confirmed", "disputed", "resolved"]


class FineAttributionUpdate(BaseModel):
    """Human confirmation of actual driver attribution for a vehicle fine."""

    status: FineStatus
    confirmed_learner_id: str | None = None
    # For a fine picked up while staff were driving.
    confirmed_instructor_id: str | None = None
    confirmed_booking_id: str | None = None
    note: str | None = Field(default=None, max_length=250)
