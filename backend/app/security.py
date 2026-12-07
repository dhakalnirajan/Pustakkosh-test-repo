from datetime import datetime, timedelta, timezone
import secrets
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session
from .config import settings
from .db import get_db
from .models import User, RefreshSession, Tenant, JITRoleGrant

pwd = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
ALGORITHM = "HS256"
bearer = HTTPBearer(auto_error=False)


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")
    return pwd.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return pwd.verify(hashed, password)
    except (VerificationError, InvalidHashError, TypeError):
        return False


def create_token(subject: str, token_type: str, expires: timedelta, extra_claims: dict | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": subject, "type": token_type, "iat": now, "exp": now + expires}
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def create_access_token(subject: str, tenant_id: int, session_id: str) -> str:
    if not session_id:
        raise ValueError("Access tokens must be bound to a persisted refresh session")
    claims = {"tenant_id": int(tenant_id), "sid": str(session_id)}
    return create_token(subject, "access", timedelta(minutes=settings.access_token_minutes), claims)


def issue_refresh_token(db: Session, user_id: int, tenant_id: int) -> str:
    jti = secrets.token_urlsafe(36)
    expiry = utcnow() + timedelta(days=settings.refresh_token_days)
    db.add(RefreshSession(jti=jti, user_id=user_id, tenant_id=int(tenant_id), expires_at=expiry))
    return create_token(str(user_id), "refresh", timedelta(days=settings.refresh_token_days), {"jti": jti, "tenant_id": int(tenant_id)})


def decode_refresh_token(token: str) -> dict:
    payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    if payload.get("type") != "refresh" or not payload.get("jti"):
        raise ValueError("Not a refresh token")
    return payload


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    if not credentials:
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(credentials.credentials, settings.secret_key, algorithms=[ALGORITHM])
        if payload.get("type") != "access":
            raise ValueError("Wrong token type")
        user_id = int(payload["sub"])
        tenant_id = int(payload["tenant_id"])
        session_id = str(payload["sid"])
        if not session_id:
            raise ValueError("Access token is not bound to a session")
    except (jwt.InvalidTokenError, ValueError, KeyError, TypeError):
        raise HTTPException(401, "Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"})
    user = db.scalar(select(User).where(User.id == user_id, User.tenant_id == tenant_id))
    tenant = db.scalar(select(Tenant).where(Tenant.id == tenant_id, Tenant.is_active.is_(True), Tenant.status == "active"))
    session = db.scalar(select(RefreshSession.id).where(
        RefreshSession.jti == session_id, RefreshSession.user_id == user_id,
        RefreshSession.tenant_id == tenant_id, RefreshSession.revoked_at.is_(None),
        RefreshSession.expires_at > utcnow(),
    ))
    if not user or not user.is_active or tenant is None or session is None:
        raise HTTPException(401, "Account or session unavailable")
    return user


def has_effective_role(db: Session, user: User, *roles: str) -> bool:
    """Check permanent RBAC or an unexpired tenant-scoped JIT grant."""
    if user.role in roles:
        return True
    return db.scalar(
        select(JITRoleGrant.id).where(
            JITRoleGrant.tenant_id == user.tenant_id,
            JITRoleGrant.user_id == user.id,
            JITRoleGrant.role.in_(roles),
            JITRoleGrant.revoked_at.is_(None),
            JITRoleGrant.expires_at > utcnow(),
        ).limit(1)
    ) is not None
