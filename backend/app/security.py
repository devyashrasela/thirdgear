from datetime import timedelta
from secrets import compare_digest
from typing import Annotated
from uuid import uuid4

import jwt
from fastapi import Depends, Header, Request
from pwdlib import PasswordHash
from sqlalchemy import select

from app.core.errors import AppError
from app.core_deps import DbSession
from app.models import Link, Revoked, User, now

passwords = PasswordHash.recommended()
OFFICE = {"owner", "receptionist"}
ACCESS_TOKEN_LIFETIME = timedelta(minutes=15)
# How long a browser stays signed in. Its cookie only buys new access tokens.
SESSION_LIFETIME = timedelta(hours=12)


def require(
    condition: object,
    status: int = 403,
    code: str = "FORBIDDEN",
    message: str = "You do not have access.",
) -> None:
    if not condition:
        raise AppError(status, code, message)


def secret(request: Request) -> str:
    value = request.app.state.settings.jwt_secret
    require(
        value and len(value.get_secret_value()) >= 32,
        503,
        "CONFIGURATION",
        "Configure a JWT secret of at least 32 characters.",
    )
    return value.get_secret_value()


def issue(
    request: Request,
    user: User,
    lifetime: timedelta = ACCESS_TOKEN_LIFETIME,
    **claims: object,
) -> str:
    settings = request.app.state.settings
    return jwt.encode(
        {
            "sub": user.id,
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "jti": str(uuid4()),
            "exp": now() + lifetime,
            **claims,
        },
        secret(request),
        algorithm="HS256",
    )


def actor(
    request: Request,
    db: DbSession,
    authorization: str = Header(default=""),
) -> User:
    if not authorization.startswith("Bearer "):
        raise AppError(401, "UNAUTHENTICATED", "Please sign in again.")
    return authenticate(request, db, authorization.removeprefix("Bearer ").strip())


def authenticate(request: Request, db, token: str, *, session: bool = False) -> User:
    """Resolve a token. `session` selects the cookie token, which is never a bearer token."""
    settings = request.app.state.settings
    try:
        data = jwt.decode(
            token,
            secret(request),
            algorithms=["HS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "jti", "sub"]},
        )
    except jwt.PyJWTError:
        raise AppError(401, "UNAUTHENTICATED", "Please sign in again.") from None
    require(
        (data.get("use") == "session") is session,
        401,
        "UNAUTHENTICATED",
        "Please sign in again.",
    )
    user = db.get(User, data["sub"])
    # Signing out revokes the whole browser session, not just one access token.
    wanted = (
        Revoked.token_id.in_((data["jti"], data["sid"]))
        if data.get("sid")
        else Revoked.token_id == data["jti"]
    )
    revoked = db.scalar(select(Revoked).where(wanted).limit(1))
    require(
        user and user.active and not revoked,
        401,
        "TOKEN_EXPIRED",
        "Please sign in again.",
    )
    if "link" in data or "channel" in data:
        # Channel tokens are learner-only, even if the account's role has since changed.
        link = db.get(Link, data.get("link", ""))
        require(
            link and link.user_id == user.id, 401, "LINK_EXPIRED", "Link your account again."
        )
        require(user.role == "learner")
    request.state.claims = data
    return user


Current = Annotated[User, Depends(actor)]


def office(user: User) -> None:
    require(user.role in OFFICE)


def channel(request: Request, credential: str) -> str:
    for name in ("voice", "telegram"):
        expected = getattr(request.app.state.settings, f"{name}_service_key")
        if (
            expected
            and credential
            and compare_digest(expected.get_secret_value(), credential)
        ):
            return name
    raise AppError(401, "SERVICE_AUTH", "Channel authentication failed.")


def get(db, table, identifier: str, lock: bool = False):
    row = db.get(table, identifier, with_for_update=lock, populate_existing=lock)
    require(row, 404, "NOT_FOUND", "Record was not found.")
    return row
