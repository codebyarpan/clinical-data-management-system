"""Create the schema (Alembic upgrade) and seed one demo user per role.

Usage: python scripts/init_db.py [--password <demo password>]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

from _common import ROOT
from sqlalchemy import text

USERS = [("admin", "admin"), ("datamanager", "data_manager"), ("clinician", "clinician"),
         ("researcher", "researcher")]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--password", default=os.getenv("DEMO_PASSWORD", "ClinData@2026"))
    args = ap.parse_args()

    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT / "backend", check=True)

    from app.db import SessionLocal
    from app.security import hash_password
    with SessionLocal() as db:
        for username, role in USERS:
            db.execute(text("""INSERT INTO users (username, password_hash, role) VALUES (:u, :h, :r)
                               ON CONFLICT (username) DO NOTHING"""),
                       {"u": username, "h": hash_password(args.password), "r": role})
        db.commit()
    print("Database ready. Demo users (password: %s): %s" % (args.password, ", ".join(u for u, _ in USERS)))


if __name__ == "__main__":
    main()
