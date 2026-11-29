import base64
import json
import uuid

import pandas as pd
import pytest

from app.services.ingestion import SchemaError, detect_entity, parse_fhir_bundle, standardise
from fixtures import synthea_frames

P1 = "8f3c2a1e-0000-4000-8000-000000000001"
E1 = "8f3c2a1e-0000-4000-8000-0000000000e1"


def obs_frame(rows):
    base = {"DATE": "2024-03-18T09:00:00Z", "PATIENT": P1, "ENCOUNTER": E1, "CATEGORY": "laboratory",
            "CODE": "2947-0", "DESCRIPTION": "Sodium", "VALUE": "140", "UNITS": "mmol/L", "TYPE": "numeric"}
    return pd.DataFrame([{**base, **r} for r in rows])


def test_detects_synthea_entities():
    frames = synthea_frames(3)
    for name, df in frames.items():
        assert detect_entity(list(df.columns))[0] == name


def test_unknown_layout_rejected_before_import():
    with pytest.raises(SchemaError):
        standardise(pd.DataFrame({"foo": [1], "bar": [2]}))


def test_malformed_date_goes_to_rejection_report():  # TC-12
    res = standardise(obs_frame([{}, {"DATE": "18/31/2024 25:99"}, {}]))
    assert res.rows_total == 3 and res.rows_accepted == 2
    assert res.rejections[0].rule_id == "CONF-03" and res.rejections[0].row == 1


def test_invalid_uuid_rejected():
    res = standardise(obs_frame([{"PATIENT": "not-a-uuid"}]))
    assert res.rows_accepted == 0 and res.rejections[0].rule_id == "CONF-01"


def test_non_numeric_value_rejected():
    res = standardise(obs_frame([{"VALUE": "high"}]))
    assert res.rejections[0].rule_id == "CONF-04"


def test_blank_value_kept_as_missing():
    res = standardise(obs_frame([{"VALUE": ""}]))
    assert res.rows_accepted == 1 and res.frame.at[0, "value"] is None


def test_unit_conversion_counted():
    res = standardise(obs_frame([{"CODE": "2339-0", "VALUE": "5.5", "UNITS": "mmol/L"}]))
    assert res.converted == 1
    assert res.frame.at[0, "unit"] == "mg/dL"
    assert res.frame.at[0, "value"] == pytest.approx(99.09, abs=0.01)


def test_unconvertible_unit_kept_and_reported():
    res = standardise(obs_frame([{}, {"CODE": "2339-0", "UNITS": "mg%"}]))
    assert res.rows_accepted == 2 and res.unit_issues == [1]
    assert res.frame.at[1, "unit"] == "mg%"


def test_non_lab_categories_filtered():
    res = standardise(obs_frame([{}, {"CATEGORY": "survey"}]))
    assert res.rows_total == 1


def test_missing_patient_id_rejected():
    res = standardise(obs_frame([{"PATIENT": ""}]))
    assert res.rejections[0].rule_id == "COMP-00"


def test_patient_gender_normalised():
    df = pd.DataFrame([{"Id": P1, "FIRST": "A", "LAST": "B", "BIRTHDATE": "1980-01-01", "DEATHDATE": "",
                        "GENDER": "female"}])
    res = standardise(df)
    assert res.frame.at[0, "gender"] == "F"
    assert str(res.frame.at[0, "birth_date"]) == "1980-01-01"


def test_internal_layout_csv_accepted():
    df = pd.DataFrame([{"patient_id": P1, "encounter_id": "", "note_type": "Progress note",
                        "note_date": "2024-01-02", "author": "Dr X", "body": "Patient well."}])
    res = standardise(df)
    assert res.entity == "notes" and res.rows_accepted == 1


def test_fhir_bundle_parsed():
    pid = str(uuid.uuid4())
    bundle = {"resourceType": "Bundle", "entry": [
        {"resource": {"resourceType": "Patient", "id": pid, "gender": "male", "birthDate": "1970-05-01",
                      "name": [{"given": ["Lorenzo"], "family": "Rath"}]}},
        {"resource": {"resourceType": "Observation", "subject": {"reference": f"urn:uuid:{pid}"},
                      "code": {"coding": [{"system": "http://loinc.org", "code": "6298-4", "display": "Potassium"}]},
                      "valueQuantity": {"value": 4.3, "unit": "mmol/L"}, "effectiveDateTime": "2024-03-18T09:00:00Z"}},
        {"resource": {"resourceType": "DocumentReference", "subject": {"reference": f"Patient/{pid}"},
                      "date": "2024-03-18", "content": [{"attachment": {
                          "data": base64.b64encode(b"Seen in clinic.").decode()}}]}},
    ]}
    frames = parse_fhir_bundle(json.dumps(bundle))
    assert set(frames) == {"patients", "observations", "notes"}
    obs = standardise(frames["observations"], "observations")
    assert obs.rows_accepted == 1 and obs.frame.at[0, "patient_id"] == pid
    pats = standardise(frames["patients"], "patients")
    assert pats.frame.at[0, "gender"] == "M"


def test_notes_with_explicit_entity():  # regression: notes have no Synthea mapping
    df = pd.DataFrame([{"patient_id": P1, "encounter_id": E1, "note_type": "Progress note",
                        "note_date": "2024-01-02", "author": "Dr X", "body": "Seen."}])
    assert standardise(df, "notes").rows_accepted == 1


def test_medications_vs_conditions_detection():
    core = ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"]
    assert detect_entity(core + ["PAYER", "DISPENSES"])[0] == "medications"
    assert detect_entity(core + ["REASONCODE"])[0] == "conditions"
    assert detect_entity(core, "medications.csv")[0] == "medications"
    assert detect_entity(core, "my_conditions_export.csv")[0] == "conditions"
