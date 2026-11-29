"""API test cases (Table 4.5 of the report: TC-01 … TC-52)."""
import uuid

import pandas as pd
import pytest
from sqlalchemy import text

from helpers import PASSWORD, csv_bytes, token
from fixtures import synthea_frames

FRAMES = synthea_frames(25, panels_per_patient=(3, 6), seed=5)


def upload(client, H, files: dict):
    return client.post("/api/v1/imports", headers=H,
                       files=[("files", (name, data, "text/csv")) for name, data in files.items()])


@pytest.fixture(scope="module")
def loaded(app_client):
    H = token(app_client, "dm")
    r = upload(app_client, H, {f"{k}.csv": csv_bytes(v) for k, v in FRAMES.items()})
    assert r.status_code == 200, r.text
    notes = pd.DataFrame([
        {"patient_id": FRAMES["patients"]["Id"][0], "encounter_id": "", "note_type": "Cardiology clinic note",
         "note_date": "2025-03-14", "author": "Dr. A. Mehta",
         "body": "Chest tightness on stairs. Started amlodipine 5 mg for hypertension. Review in three months."},
        {"patient_id": FRAMES["patients"]["Id"][1], "encounter_id": "", "note_type": "Outpatient progress note",
         "note_date": "2025-02-01", "author": "Dr. S. Iyer",
         "body": "Started amlodipine for blood pressure. Patient B private note."},
    ])
    r2 = upload(app_client, H, {"notes.csv": csv_bytes(notes)})
    assert r2.status_code == 200, r2.text
    return r.json()


def test_tc01_login_ok(app_client):
    r = app_client.post("/api/v1/auth/login", json={"username": "dm", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["role"] == "data_manager"


def test_tc02_login_wrong_password(app_client):
    r = app_client.post("/api/v1/auth/login", json={"username": "dm", "password": "nope"})
    assert r.status_code == 401 and "access_token" not in r.json()


def test_no_token_is_401(app_client):
    assert app_client.get("/api/v1/patients").status_code == 401


def test_tc05_researcher_cannot_see_patients(app_client, loaded):
    H = token(app_client, "res")
    pid = FRAMES["patients"]["Id"][0]
    assert app_client.get(f"/api/v1/patients/{pid}", headers=H).status_code == 403
    assert app_client.get("/api/v1/stats/overview", headers=H).status_code == 200


def test_import_summary(loaded):
    assert loaded["rows_rejected"] == 0
    assert loaded["by_entity"]["observations"]["accepted"] == len(FRAMES["observations"])
    assert loaded["panels_scored"] > 0


def test_tc09_unit_conversion(app_client, loaded):
    H = token(app_client, "dm")
    pid = FRAMES["patients"]["Id"][2]
    obs = pd.DataFrame([{"DATE": "2025-06-01T10:00:00Z", "PATIENT": pid, "ENCOUNTER": "", "CATEGORY": "laboratory",
                         "CODE": "2339-0", "DESCRIPTION": "Glucose", "VALUE": "5.5", "UNITS": "mmol/L",
                         "TYPE": "numeric"}])
    r = upload(app_client, H, {"glucose.csv": csv_bytes(obs)})
    assert r.status_code == 200 and r.json()["rows_converted"] == 1
    from app.db import SessionLocal
    with SessionLocal() as db:
        v = db.execute(text("""SELECT value::float, unit FROM lab_results WHERE patient_id = CAST(:p AS uuid)
                               AND observed_at = '2025-06-01T10:00:00Z'"""), {"p": pid}).first()
    assert v.unit == "mg/dL" and abs(v.value - 99.09) < 0.01


def test_tc12_malformed_date(app_client, loaded):
    H = token(app_client, "dm")
    pid = FRAMES["patients"]["Id"][3]
    obs = pd.DataFrame([{"DATE": d, "PATIENT": pid, "ENCOUNTER": "", "CATEGORY": "laboratory", "CODE": "2947-0",
                         "DESCRIPTION": "Sodium", "VALUE": "140", "UNITS": "mmol/L", "TYPE": "numeric"}
                        for d in ("2025-07-01T10:00:00Z", "31/31/2025")])
    r = upload(app_client, H, {"dates.csv": csv_bytes(obs)}).json()
    assert r["rows_accepted"] == 1 and r["rows_rejected"] == 1
    assert r["rejections"][0]["rule_id"] == "CONF-03"


def test_tc15_failed_import_rolls_back(app_client, loaded, monkeypatch):
    H = token(app_client, "dm")
    import app.services.import_service as svc

    def boom(*a, **k):
        raise RuntimeError("simulated failure")
    monkeypatch.setattr(svc, "run_dq", boom)
    new_pid = str(uuid.uuid4())
    pats = pd.DataFrame([{"Id": new_pid, "BIRTHDATE": "1990-01-01", "DEATHDATE": "", "FIRST": "Roll",
                          "LAST": "Back", "GENDER": "F"}])
    client = app_client.__class__(app_client.app, raise_server_exceptions=False)
    r = client.post("/api/v1/imports", headers=H, files=[("files", ("p.csv", csv_bytes(pats), "text/csv"))])
    assert r.status_code == 500
    from app.db import SessionLocal
    with SessionLocal() as db:
        assert db.execute(text("SELECT count(*) FROM patients WHERE id = CAST(:p AS uuid)"),
                          {"p": new_pid}).scalar_one() == 0


def test_tc21_duplicate_patient(app_client, loaded):
    H = token(app_client, "dm")
    src = FRAMES["patients"].iloc[4]
    dup = pd.DataFrame([{**src.to_dict(), "Id": str(uuid.uuid4()), "FIRST": src["FIRST"] + "1"}])
    upload(app_client, H, {"dup.csv": csv_bytes(dup)})
    r = app_client.get("/api/v1/quality/issues?rule_id=DUP-01", headers=H).json()
    assert r["total"] >= 1


def test_tc27_incomplete_panel_not_scored(app_client, loaded):
    H = token(app_client, "dm")
    obs = FRAMES["observations"]
    one_time = obs["DATE"].iloc[0]
    pid = obs["PATIENT"].iloc[0]
    seven = obs[(obs["DATE"] == one_time) & (obs["CODE"] != "49765-1")].copy()
    seven["DATE"] = "2025-08-01T09:00:00Z"
    upload(app_client, H, {"seven.csv": csv_bytes(seven)})
    from app.db import SessionLocal
    with SessionLocal() as db:
        row = db.execute(text("""SELECT p.is_complete, (SELECT count(*) FROM anomaly_flags f WHERE f.panel_id = p.id)
                                 FROM lab_panels p WHERE p.patient_id = CAST(:p AS uuid)
                                 AND p.panel_time = '2025-08-01T09:00:00Z'"""), {"p": pid}).first()
    assert row[0] is False and row[1] == 0
    r = app_client.get("/api/v1/quality/issues?rule_id=COMP-04", headers=H).json()
    assert any("calcium" in i["detail"] for i in r["items"])


def test_tc33_urea_divided_by_ten_flagged(app_client, loaded):
    H = token(app_client, "dm")
    obs = FRAMES["observations"]
    parts = []
    for k, t in enumerate(obs["DATE"].unique()[:6]):          # corrupt six different panels
        panel = obs[obs["DATE"] == t].copy()
        panel["DATE"] = f"2025-09-0{k + 1}T09:00:00Z"
        m = panel["CODE"] == "6299-2"
        panel.loc[m, "VALUE"] = (panel.loc[m, "VALUE"].astype(float) / 10).round(2).astype(str)
        parts.append(panel)
    upload(app_client, H, {"urea.csv": csv_bytes(pd.concat(parts))})
    r = app_client.get("/api/v1/anomalies?status=all&limit=500", headers=H).json()
    hits = [f for f in r["items"] if str(f["panel_time"]).startswith("2025-09-0")]
    assert len(hits) >= 4                                         # most corrupted panels flagged
    hit = [f for f in hits if f["top_feature"] == "urea_nitrogen"]
    assert len(hit) >= len(hits) / 2                              # and urea named as the cause
    d = app_client.get(f"/api/v1/anomalies/{hit[0]['id']}", headers=H).json()
    assert any(row["is_top"] and row["feature"] == "urea_nitrogen" for row in d["rows"])
    rv = app_client.patch(f"/api/v1/anomalies/{hit[0]['id']}", headers=H,
                          json={"review_status": "confirmed_error", "comment": "decimal slip"})
    assert rv.status_code == 200


def test_tc41_latest_potassium_exact(app_client, loaded):
    H = token(app_client, "clin")
    pid = FRAMES["patients"]["Id"][5]
    obs = FRAMES["observations"]
    k = obs[(obs["PATIENT"] == pid) & (obs["CODE"] == "6298-4")].sort_values("DATE").iloc[-1]
    r = app_client.post("/api/v1/agent/ask", headers=H,
                        json={"patient_id": pid, "question": "What was the latest potassium value?"}).json()
    assert r["route"] == "template"
    assert f"{float(k['VALUE']):g}" in r["answer"] and r["sources"][0]["type"] == "lab_result"


def test_tc44_notes_restricted_to_selected_patient(app_client, loaded):
    H = token(app_client, "clin")
    app_client.fake_llm.tool, app_client.fake_llm.reply = "search_notes", None
    pid = FRAMES["patients"]["Id"][0]
    r = app_client.post("/api/v1/agent/ask", headers=H,
                        json={"patient_id": pid, "question": "Why was amlodipine started?"}).json()
    assert r["route"] == "rag" and r["sources"]
    from app.db import SessionLocal
    with SessionLocal() as db:
        owners = {db.execute(text("SELECT patient_id::text FROM note_chunks WHERE id = :i"), {"i": s["chunk_id"]})
                  .scalar_one() for s in r["sources"]}
    assert owners == {pid}


def test_tc48_no_answer_in_notes(app_client, loaded):
    H = token(app_client, "clin")
    app_client.fake_llm.reply = "The retrieved notes do not contain this information."
    pid = FRAMES["patients"]["Id"][0]
    r = app_client.post("/api/v1/agent/ask", headers=H,
                        json={"patient_id": pid, "question": "What is the patient's blood type?"}).json()
    app_client.fake_llm.reply = None
    assert "do not contain" in r["answer"] and r["sources"] == []


def test_tool_path_uses_sources(app_client, loaded):
    H = token(app_client, "clin")
    app_client.fake_llm.tool = "get_patient_overview"
    pid = FRAMES["patients"]["Id"][0]
    r = app_client.post("/api/v1/agent/ask", headers=H,
                        json={"patient_id": pid, "question": "Give me an overview of this patient"}).json()
    app_client.fake_llm.tool = "search_notes"
    assert r["route"] == "tool" and r["tool"] == "get_patient_overview" and r["sources"]


def test_dq_issue_review(app_client, loaded):
    H = token(app_client, "dm")
    items = app_client.get("/api/v1/quality/issues?status=all", headers=H).json()["items"]
    r = app_client.patch(f"/api/v1/quality/issues/{items[0]['id']}", headers=H,
                         json={"status": "resolved", "comment": "fixed at source"})
    assert r.status_code == 200
    assert app_client.patch(f"/api/v1/quality/issues/{items[0]['id']}", headers=token(app_client, "clin"),
                            json={"status": "dismissed"}).status_code == 403


def test_reports(app_client, loaded):
    H = token(app_client, "dm")
    pid = FRAMES["patients"]["Id"][0]
    s = app_client.post("/api/v1/reports/summary", headers=H, json={"patient_id": pid}).json()
    assert s["sources"] and s["summary"]
    q = app_client.post("/api/v1/reports/quality", headers=H, json={}).json()
    assert "by_category" in q["statistics"]


def test_admin_user_management(app_client):
    H = token(app_client, "admin")
    r = app_client.post("/api/v1/users", headers=H, json={"username": "newuser", "password": "Secret@123",
                                                          "role": "clinician"})
    assert r.status_code == 201
    assert app_client.post("/api/v1/users", headers=H, json={"username": "newuser", "password": "Secret@123",
                                                             "role": "clinician"}).status_code == 409
    assert app_client.get("/api/v1/users", headers=token(app_client, "dm")).status_code == 403


def test_tc52_audit_log_is_append_only(app_client, loaded):
    from sqlalchemy.exc import DBAPIError

    from app.db import SessionLocal
    with SessionLocal() as db:
        assert db.execute(text("SELECT count(*) FROM audit_log")).scalar_one() > 0
        with pytest.raises(DBAPIError):
            db.execute(text("UPDATE audit_log SET action = 'tampered'"))
        db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text("DELETE FROM audit_log"))
        db.rollback()


def test_patient_list_and_detail(app_client, loaded):
    H = token(app_client, "clin")
    r = app_client.get("/api/v1/patients?limit=5", headers=H).json()
    assert r["total"] >= 25 and len(r["items"]) == 5
    d = app_client.get(f"/api/v1/patients/{r['items'][0]['id']}", headers=H).json()
    assert d["patient"]["id"] == r["items"][0]["id"] and "labs" in d


def test_failed_login_is_audited(app_client):
    app_client.post("/api/v1/auth/login", json={"username": "ghost-user", "password": "nope"})
    from app.db import SessionLocal
    with SessionLocal() as db:
        n = db.execute(text("""SELECT count(*) FROM audit_log WHERE action = 'auth.login_failed'
                               AND detail->>'username' = 'ghost-user'""")).scalar_one()
    assert n == 1


def test_deactivation_and_role_change_apply_immediately(app_client):
    A = token(app_client, "admin")
    uid = app_client.post("/api/v1/users", headers=A, json={"username": "tempclin", "password": PASSWORD,
                                                           "role": "clinician"}).json()["id"]
    H = token(app_client, "tempclin")
    assert app_client.get("/api/v1/patients?limit=1", headers=H).status_code == 200
    app_client.patch(f"/api/v1/users/{uid}", headers=A, json={"role": "researcher"})
    assert app_client.get("/api/v1/patients?limit=1", headers=H).status_code == 403   # same token, new role
    app_client.patch(f"/api/v1/users/{uid}", headers=A, json={"is_active": False})
    assert app_client.get("/api/v1/auth/me", headers=H).status_code == 401           # same token, disabled


def test_admin_cannot_lock_themselves_out(app_client):
    A = token(app_client, "admin")
    me = app_client.get("/api/v1/auth/me", headers=A).json()
    assert app_client.patch(f"/api/v1/users/{me['id']}", headers=A, json={"is_active": False}).status_code == 400
    assert app_client.patch(f"/api/v1/users/{me['id']}", headers=A, json={"role": "clinician"}).status_code == 400
    assert app_client.get("/api/v1/users", headers=A).status_code == 200


def test_reports_reject_bad_patient_id(app_client, loaded):
    H = token(app_client, "dm")
    assert app_client.post("/api/v1/reports/summary", headers=H, json={"patient_id": "not-a-uuid"}).status_code == 404
    assert app_client.post("/api/v1/reports/summary", headers=H,
                           json={"patient_id": str(uuid.uuid4())}).status_code == 404
    assert app_client.post("/api/v1/reports/quality", headers=H, json={"patient_id": "nope"}).status_code == 404
    pid = FRAMES["patients"]["Id"][0]
    assert app_client.post("/api/v1/reports/summary", headers=H,
                           json={"patient_id": pid, "last_n": 500}).status_code == 422


def test_note_search_finds_chunks_without_hnsw(app_client, loaded):
    from app.db import SessionLocal
    with SessionLocal() as db:
        assert db.execute(text("SELECT count(*) FROM pg_indexes WHERE indexname = 'ix_chunks_hnsw'")).scalar_one() == 0
