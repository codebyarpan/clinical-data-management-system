"""FastAPI dependencies: current user and role checks."""
from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .security import decode_token

bearer = HTTPBearer(auto_error=False)


@dataclass
class CurrentUser:
    id: int
    username: str
    role: str


def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                     db: Session = Depends(get_db)) -> CurrentUser:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = decode_token(creds.credentials)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token expired")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token")
    # Re-read the account on every request so deactivation and role changes apply immediately,
    # not only when the token expires. The role in the token is ignored.
    u = db.execute(text("SELECT id, username, role, is_active FROM users WHERE id = :i"),
                   {"i": int(payload["sub"])}).first()
    if u is None or not u.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account is disabled")
    return CurrentUser(id=u.id, username=u.username, role=u.role)


def require_roles(*roles: str):
    """Dependency factory: allow only the listed roles (admin is always allowed)."""
    def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role != "admin" and user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role cannot use this endpoint")
        return user
    return checker


ANY_ROLE = require_roles("data_manager", "clinician", "researcher")
DM = require_roles("data_manager")
DM_CL = require_roles("data_manager", "clinician")
ADMIN = require_roles()  # admin only
