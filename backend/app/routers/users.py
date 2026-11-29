from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import ADMIN, CurrentUser
from ..security import hash_password

router = APIRouter(prefix="/users", tags=["users"])
Role = Literal["admin", "data_manager", "clinician", "researcher"]


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8)
    role: Role


class UserUpdate(BaseModel):
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8)


@router.get("")
def list_users(db: Session = Depends(get_db), user: CurrentUser = Depends(ADMIN)):
    rows = db.execute(text("SELECT id, username, role, is_active, created_at FROM users ORDER BY id")).mappings().all()
    return [dict(r) for r in rows]


@router.post("", status_code=201)
def create_user(body: UserCreate, db: Session = Depends(get_db), user: CurrentUser = Depends(ADMIN)):
    try:
        with db.begin_nested():
            uid = db.execute(text("INSERT INTO users (username, password_hash, role) VALUES (:u, :h, :r) RETURNING id"),
                             {"u": body.username, "h": hash_password(body.password), "r": body.role}).scalar_one()
    except IntegrityError:
        raise HTTPException(409, "Username already exists")
    audit(db, user.id, "user.create", new_user=body.username, role=body.role)
    return {"id": uid, "username": body.username, "role": body.role}


@router.patch("/{user_id}")
def update_user(user_id: int, body: UserUpdate, db: Session = Depends(get_db), user: CurrentUser = Depends(ADMIN)):
    if user_id == user.id and (body.is_active is False or (body.role and body.role != "admin")):
        raise HTTPException(400, "You cannot deactivate or demote your own account")
    sets, params = [], {"i": user_id}
    if body.role:
        sets.append("role = :r"); params["r"] = body.role
    if body.is_active is not None:
        sets.append("is_active = :a"); params["a"] = body.is_active
    if body.password:
        sets.append("password_hash = :h"); params["h"] = hash_password(body.password)
    if not sets:
        raise HTTPException(400, "Nothing to update")
    r = db.execute(text(f"UPDATE users SET {', '.join(sets)} WHERE id = :i RETURNING id"), params).first()
    if r is None:
        raise HTTPException(404, "User not found")
    audit(db, user.id, "user.update", target=user_id, role=body.role, is_active=body.is_active,
          password_changed=bool(body.password))
    return {"id": user_id}


@router.get("/audit")
def audit_log(limit: int = 100, db: Session = Depends(get_db), user: CurrentUser = Depends(ADMIN)):
    rows = db.execute(text("""SELECT a.id, a.action, a.detail, a.created_at, u.username FROM audit_log a
                              LEFT JOIN users u ON u.id = a.user_id ORDER BY a.id DESC LIMIT :l"""),
                      {"l": limit}).mappings().all()
    return [dict(r) for r in rows]
