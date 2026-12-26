"""Enrolment form signing: the agreement text, the one-time link and the drawn signature."""

from base64 import b64decode
from binascii import Error as BinasciiError
from datetime import timedelta
from hashlib import sha256

import jwt
from sqlalchemy import select

from app.core.errors import AppError
from app.models import Course, Enrollment, Entry, Learner, now
from app.modules.scheduling.service import extra_lesson_paise
from app.security import get, require, secret

LINK_LIFETIME = timedelta(hours=24)
# About 150 KB of PNG, far more than a line drawing needs.
MAX_SIGNATURE_CHARS = 200_000
_PNG_PREFIX = "data:image/png;base64,"


def _rupees(paise: int) -> str:
    rupees, rest = divmod(paise, 100)
    return f"₹{rupees:,}" + (f".{rest:02d}" if rest else "")


def agreement(db, enrollment: Enrollment) -> dict:
    """The form as it reads now. `version` changes whenever any of it does."""
    learner = get(db, Learner, enrollment.learner_id)
    course = get(db, Course, enrollment.course_id)
    terms = (
        f"I, {learner.name}, join the {course.name} course for {_rupees(course.fee_paise)}. "
        "Lessons cancelled less than 3 hours ahead still count. "
        f"Extra lessons are charged at {_rupees(extra_lesson_paise(db, course))} per lesson. "
        "My documents are true."
    )
    return {
        "name": learner.name,
        "course": course.name,
        "terms": terms,
        "version": sha256(terms.encode()).hexdigest()[:16],
    }


def signature_entry(db, enrollment_id: str) -> Entry | None:
    rows = db.scalars(
        select(Entry).where(
            Entry.kind == "signature", Entry.learner_id == get(db, Enrollment, enrollment_id).learner_id
        )
    )
    return next((r for r in rows if r.data.get("enrollment_id") == enrollment_id), None)


def check_image(image: str) -> str:
    """Accept only a PNG data URL, so nothing else is ever shown back as an image."""
    valid = image.startswith(_PNG_PREFIX) and len(image) <= MAX_SIGNATURE_CHARS
    if valid:
        try:
            raw = b64decode(image[len(_PNG_PREFIX) :], validate=True)
        except (BinasciiError, ValueError):
            valid = False
        else:
            valid = raw.startswith(b"\x89PNG\r\n\x1a\n")
    require(valid, 422, "INVALID_SIGNATURE", "Draw your signature again.")
    return image


def sign(db, enrollment: Enrollment, *, name: str, image: str | None, version: str | None,
         author: str, via: str) -> None:
    """Record the signature once. The caller holds the enrollment lock and commits."""
    if enrollment.signed_at:
        return
    form = agreement(db, enrollment)
    require(
        version is None or version == form["version"],
        409,
        "FORM_CHANGED",
        "The form changed. Read it again and sign.",
    )
    db.add(
        Entry(
            kind="signature",
            learner_id=enrollment.learner_id,
            author=author,
            data={
                "enrollment_id": enrollment.id,
                "signed_name": name,
                "image": check_image(image) if image else None,
                "terms": form["terms"],
                "course": form["course"],
                "via": via,
            },
        )
    )
    enrollment.signed_at = now()


def _audience(request) -> str:
    # A different audience from sign-in tokens, so a link can never be used to sign in.
    return f"{request.app.state.settings.jwt_audience}:enrolment-signing"


def issue_link(request, enrollment: Enrollment, issuer: str) -> dict:
    expires = now() + LINK_LIFETIME
    token = jwt.encode(
        {
            "sub": enrollment.id,
            "by": issuer,
            "iss": request.app.state.settings.jwt_issuer,
            "aud": _audience(request),
            "exp": expires,
        },
        secret(request),
        algorithm="HS256",
    )
    return {"token": token, "expires_at": expires.isoformat()}


def read_link(request, token: str) -> dict:
    try:
        return jwt.decode(
            token,
            secret(request),
            algorithms=["HS256"],
            audience=_audience(request),
            issuer=request.app.state.settings.jwt_issuer,
            options={"require": ["exp", "sub", "by"]},
        )
    except jwt.PyJWTError:
        raise AppError(
            410, "SIGN_LINK_INVALID", "This signing link has expired or is not valid."
        ) from None
