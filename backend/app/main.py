"""FastAPI application: routers under /api/v1, CORS for the dashboard, audit middleware."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from .audit import audit
from .config import settings
from .db import SessionLocal
from .routers import agent, anomalies, auth, imports, patients, quality, reports, stats, users
from .security import decode_token

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="AI-Powered Clinical Data Management System", version="1.0.0",
              docs_url="/api/docs", openapi_url="/api/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

API = "/api/v1"
for r in (auth, patients, imports, quality, anomalies, agent, reports, stats, users):
    app.include_router(r.router, prefix=API)


@app.middleware("http")
async def audit_requests(request: Request, call_next):
    """Record every state-changing request (method, path, status, user) in the audit log."""
    response = await call_next(request)
    if request.method in ("POST", "PATCH", "PUT", "DELETE") and request.url.path.startswith(API) \
            and not request.url.path.endswith("/auth/login"):
        user_id = None
        authz = request.headers.get("authorization", "")
        if authz.lower().startswith("bearer "):
            try:
                user_id = int(decode_token(authz[7:])["sub"])
            except Exception:  # noqa: BLE001
                user_id = None
        db = SessionLocal()
        try:
            audit(db, user_id, "http." + request.method.lower(), path=request.url.path, status=response.status_code)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
        finally:
            db.close()
    return response


@app.get("/api/v1/ping")
def ping():
    return {"status": "ok"}
