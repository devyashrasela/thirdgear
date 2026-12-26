from datetime import timedelta
from secrets import compare_digest
from uuid import uuid4
from typing import Annotated
import jwt
from fastapi import Depends, Header, Request
from pwdlib import PasswordHash
from sqlalchemy import select
from app.core.errors import AppError
from app.core_deps import DbSession
from app.models import Link, Revoked, User, now

passwords=PasswordHash.recommended()
OFFICE={"owner","receptionist"}
def require(condition, status=403, code="FORBIDDEN", message="You do not have access."):
    if not condition:
        raise AppError(status,code,message)

def secret(request):
    value=request.app.state.settings.jwt_secret
    require(value and len(value.get_secret_value())>=32,503,"CONFIGURATION","Configure a JWT secret of at least 32 characters.")
    return value.get_secret_value()

def issue(request,user,**claims):
    return jwt.encode(dict(sub=user.id,iss="thirdgear",aud="thirdgear-api",jti=str(uuid4()),exp=now()+timedelta(minutes=15),**claims),secret(request),algorithm="HS256")

def actor(request:Request,db:DbSession,authorization:str=Header(default="")):
    try:
        token=authorization.removeprefix("Bearer ")
        data=jwt.decode(token,secret(request),algorithms=["HS256"],audience="thirdgear-api",issuer="thirdgear",options={"require":["exp","jti","sub"]})
    except jwt.PyJWTError:
        raise AppError(401,"UNAUTHENTICATED","Please sign in again.") from None
    user=db.get(User,data["sub"])
    require(user and user.active and not db.scalar(select(Revoked).where(Revoked.token_id==data["jti"])),401,"TOKEN_EXPIRED","Please sign in again.")
    if "link" in data:
        require(db.get(Link,data["link"]),401,"LINK_EXPIRED","Link your account again.")
    request.state.claims=data
    return user

Current=Annotated[User,Depends(actor)]
def office(user):
    require(user.role in OFFICE)

def channel(request,credential):
    for name in ("voice","telegram"):
        expected=getattr(request.app.state.settings,name+"_service_key")
        if expected and credential and compare_digest(expected.get_secret_value(),credential):
            return name
    raise AppError(401,"SERVICE_AUTH","Channel authentication failed.")

def get(db,table,identifier,lock=False):
    row=db.get(table,identifier,with_for_update=lock,populate_existing=lock)
    require(row,404,"NOT_FOUND","Record was not found.")
    return row
