from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.db.session import get_session

DbSession = Annotated[Session, Depends(get_session)]


class Role(StrEnum):
    OWNER = "owner"
    RECEPTIONIST = "receptionist"
    INSTRUCTOR = "instructor"
    LEARNER = "learner"
    PARENT = "parent"


class Actor(BaseModel):
    """Authenticated user identity and role for service authorization."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    role: Role
    learner_id: UUID | None = None
