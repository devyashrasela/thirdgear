"""Identity, address proof and photo uploads, kept in the entries table."""

import base64
import binascii
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core_deps import DbSession
from app.models import Entry, Learner, public
from app.security import Current, get, office, require

router = APIRouter(tags=["Learner documents"])

KIND = "document_file"
MAX_BYTES = 2 * 1024 * 1024
# The first bytes must match the declared type, so a renamed file is refused.
SIGNATURES = {
    "image/jpeg": b"\xff\xd8\xff",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "application/pdf": b"%PDF-",
}
DocumentKind = Literal["identity", "address", "photo"]


class Upload(BaseModel):
    content_type: Literal["image/jpeg", "image/png", "application/pdf"]
    data_base64: str = Field(min_length=1, max_length=(MAX_BYTES * 4) // 3 + 4)


def rows(db, learner_id: str):
    return list(
        db.scalars(
            select(Entry).where(Entry.kind == KIND, Entry.learner_id == learner_id)
        )
    )


def listing(db, learner_id: str):
    return {
        "items": [
            {
                "id": row.id,
                "document": row.data["document"],
                "content_type": row.data["content_type"],
                "size": row.data["size"],
                "created_at": row.created_at,
            }
            for row in rows(db, learner_id)
        ]
    }


def store(db, user, learner_id: str, document: str, body: Upload):
    get(db, Learner, learner_id, True)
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
    for row in rows(db, learner_id):
        if row.data["document"] == document:
            db.delete(row)
    row = Entry(
        kind=KIND,
        learner_id=learner_id,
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


def download(db, learner_id: str, file_id: str) -> Response:
    row = get(db, Entry, file_id)
    require(row.kind == KIND and row.learner_id == learner_id, 404, "NOT_FOUND", "File not found.")
    extension = row.data["content_type"].split("/")[1]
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
