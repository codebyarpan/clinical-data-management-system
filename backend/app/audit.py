"""Append-only audit trail (FR10). Every data change and every AI query is recorded."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def audit(db: Session, user_id: int | None, action: str, **detail: Any) -> None:
    db.execute(
        text("INSERT INTO audit_log (user_id, action, detail) VALUES (:u, :a, CAST(:d AS JSONB))"),
        {"u": user_id, "a": action[:40], "d": json.dumps(detail, default=str)},
    )
