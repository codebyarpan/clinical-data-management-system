from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import settings
from ..db import get_db
from ..deps import CurrentUser, get_current_user
from ..security import create_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str
    expires_in: int


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    u = db.execute(text("SELECT id, username, password_hash, role, is_active FROM users WHERE username = :u"),
                   {"u": body.username}).first()
    if u is None or not u.is_active or not verify_password(body.password, u.password_hash):
        audit(db, None, "auth.login_failed", username=body.username)
        db.commit()  # get_db rolls back when the request raises, which would discard this audit row
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect username or password")
    audit(db, u.id, "auth.login")
    return TokenOut(access_token=create_token(u.id, u.username, u.role), username=u.username, role=u.role,
                    expires_in=settings.jwt_expiry_minutes * 60)


@router.get("/me")
def me(user: CurrentUser = Depends(get_current_user)):
    return {"id": user.id, "username": user.username, "role": user.role}
