"""Identity, address proof and photo uploads, kept in the entries table."""

import base64
import binascii
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core_deps import DbSession
from app.models import Entry, Learner, Vehicle, public
from app.security import Current, get, office, require

router = APIRouter(tags=["Documents"])

KIND = "document_file"
MAX_BYTES = 2 * 1024 * 1024
# The first bytes must match the declared type, so a renamed file is refused.
SIGNATURES = {
    "image/jpeg": b"\xff\xd8\xff",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "application/pdf": b"%PDF-",
}
DocumentKind = Literal["identity", "address", "photo"]
VEHICLE_KIND = "vehicle_file"
VehicleDocument = Literal["insurance", "puc", "fitness", "permit", "registration"]


class Upload(BaseModel):
    content_type: Literal["image/jpeg", "image/png", "application/pdf"]
    data_base64: str = Field(min_length=1, max_length=(MAX_BYTES * 4) // 3 + 4)


def owner_column(kind: str):
    return Entry.vehicle_id if kind == VEHICLE_KIND else Entry.learner_id


def rows(db, owner_id: str, kind: str = KIND):
    query = select(Entry).where(Entry.kind == kind, owner_column(kind) == owner_id)
    return list(db.scalars(query))


def listing(db, owner_id: str, kind: str = KIND):
    # Only the details: the file itself stays in the database until downloaded.
    found = db.execute(
        select(
            Entry.id,
            Entry.data["document"].astext.label("document"),
            Entry.data["content_type"].astext.label("content_type"),
            Entry.data["size"].as_integer().label("size"),
            Entry.created_at,
        ).where(Entry.kind == kind, owner_column(kind) == owner_id)
    )
    return {"items": [dict(row._mapping) for row in found]}


def store(db, user, owner_id: str, document: str, body: Upload, kind: str = KIND):
    get(db, Vehicle if kind == VEHICLE_KIND else Learner, owner_id, True)
    try:
        content = base64.b64decode(body.data_base64, validate=True)
    except binascii.Error:
        content = b""
    require(
        content.startswith(SIGNATURES[body.content_type]),
        422,
        "INVALID_FILE",
        "Upload a JPG, PNG or PDF file.",
    )
    require(len(content) <= MAX_BYTES, 422, "FILE_TOO_LARGE", "Keep files under 2 MB.")
    # One current file per document: a new upload replaces the old one.
    for row in rows(db, owner_id, kind):
        if row.data["document"] == document:
            db.delete(row)
    row = Entry(
        kind=kind,
        learner_id=owner_id if kind == KIND else None,
        vehicle_id=owner_id if kind == VEHICLE_KIND else None,
        author=user.id,
        data={
            "document": document,
            "content_type": body.content_type,
            "size": len(content),
            "content": body.data_base64,
        },
    )
    db.add(row)
    db.flush()
    saved = {k: v for k, v in public(row).items() if k != "data"}
    db.commit()
    return {**saved, "document": document}


def download(db, owner_id: str, file_id: str, kind: str = KIND) -> Response:
    row = get(db, Entry, file_id)
    owner = row.vehicle_id if kind == VEHICLE_KIND else row.learner_id
    require(row.kind == kind and owner == owner_id, 404, "NOT_FOUND", "File not found.")
    extension = row.data["content_type"].split("/")[1].replace("jpeg", "jpg")
    return Response(
        base64.b64decode(row.data["content"]),
        media_type=row.data["content_type"],
        headers={
            "Content-Disposition": f'attachment; filename="{row.data["document"]}.{extension}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


def own(user) -> str:
    require(user.role == "learner" and user.learner_id)
    return user.learner_id


@router.get("/learners/{learner_id}/files", operation_id="listLearnerFiles")
def learner_files(learner_id: str, db: DbSession, user: Current):
    office(user)
    get(db, Learner, learner_id)
    return listing(db, learner_id)


@router.post("/learners/{learner_id}/files/{document}", status_code=201)
def upload_for_learner(
    learner_id: str, document: DocumentKind, body: Upload, db: DbSession, user: Current
):
    office(user)
    return store(db, user, learner_id, document, body)


@router.get("/learners/{learner_id}/files/{file_id}")
def learner_file(learner_id: str, file_id: str, db: DbSession, user: Current):
    office(user)
    return download(db, learner_id, file_id)


@router.get("/me/files", operation_id="listMyFiles")
def my_files(db: DbSession, user: Current):
    return listing(db, own(user))


@router.post("/me/files/{document}", status_code=201)
def upload_mine(document: DocumentKind, body: Upload, db: DbSession, user: Current):
    return store(db, user, own(user), document, body)


@router.get("/me/files/{file_id}")
def my_file(file_id: str, db: DbSession, user: Current):
    return download(db, own(user), file_id)


@router.get("/vehicles/{vehicle_id}/files", operation_id="listVehicleFiles")
def vehicle_files(vehicle_id: str, db: DbSession, user: Current):
    office(user)
    get(db, Vehicle, vehicle_id)
    return listing(db, vehicle_id, VEHICLE_KIND)


@router.post("/vehicles/{vehicle_id}/files/{document}", status_code=201)
def upload_for_vehicle(
    vehicle_id: str, document: VehicleDocument, body: Upload, db: DbSession, user: Current
):
    office(user)
    return store(db, user, vehicle_id, document, body, VEHICLE_KIND)


@router.get("/vehicles/{vehicle_id}/files/{file_id}")
def vehicle_file(vehicle_id: str, file_id: str, db: DbSession, user: Current):
    office(user)
    return download(db, vehicle_id, file_id, VEHICLE_KIND)
