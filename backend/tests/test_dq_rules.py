"""Each data-quality rule fires on a planted problem and stays quiet on clean data."""
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from app.constants import FEATURES
from app.services.dq_rules import RULES, normalise_name, rule_catalogue, run_rules

P1, P2, P3 = ("00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002",
              "00000000-0000-4000-8000-000000000003")
E1 = "00000000-0000-4000-8000-0000000000e1"
T = datetime(2024, 3, 18, 9, tzinfo=timezone.utc)
CLEAN_VALUES = dict(zip(FEATURES, [95, 1.0, 15, 140, 4.2, 104, 9.4, 25]))


def patients(**over):
    rows = [{"id": P1, "first_name": "Lorenzo669", "last_name": "Rath779", "birth_date": date(1970, 5, 1),
             "death_date": None, "gender": "M"},
            {"id": P2, "first_name": "Marta91", "last_name": "Kessler402", "birth_date": date(1985, 2, 3),
             "death_date": None, "gender": "F"}]
    for k, v in over.items():
        rows[0][k] = v
    return pd.DataFrame(rows)


def labs(extra=None, panel_id=1, values=None):
    vals = {**CLEAN_VALUES, **(values or {})}
    rows = [{"id": i + 1, "patient_id": P1, "encounter_id": E1, "panel_id": panel_id, "loinc_code": c,
             "value": v, "unit": {"2947-0": "mmol/L", "6298-4": "mmol/L", "2069-3": "mmol/L",
                                  "20565-8": "mmol/L"}.get(c, "mg/dL"), "observed_at": T}
            for i, (c, v) in enumerate(vals.items()) if v is not ...]
    for r in extra or []:
        rows.append({"id": 100 + len(rows), "patient_id": P1, "encounter_id": E1, "panel_id": None,
                     "loinc_code": "2947-0", "value": 140, "unit": "mmol/L", "observed_at": T, **r})
    return pd.DataFrame(rows)


def meds(*rows):
    base = {"id": 1, "patient_id": P1, "code": "860975", "description": "metformin",
            "start_date": date(2020, 1, 1), "stop_date": None}
    return pd.DataFrame([{**base, "id": i + 1, **r} for i, r in enumerate(rows or [{}])])


def encounters(cls="ambulatory"):
    return pd.DataFrame([{"id": E1, "patient_id": P1, "encounter_class": cls, "start_time": T}])


def ds(**over):
    d = {"patients": patients(), "lab_results": labs(), "medications": meds(), "encounters": encounters()}
    d.update(over)
    return d


def ids(issues, rule):
    return [i for i in issues if i.rule_id == rule]


def test_catalogue_has_24_rules_in_four_categories():
    cat = rule_catalogue()
    assert len(cat) == 24
    counts = pd.Series([r["category"] for r in cat]).value_counts().to_dict()
    assert counts == {"conformance": 7, "completeness": 6, "plausibility": 8, "duplicate": 3}
    assert len({r.id for r in RULES}) == 24


def test_clean_dataset_has_no_issues():
    assert run_rules(ds()) == []


def test_conf02_bad_loinc():
    issues = run_rules(ds(lab_results=labs(extra=[{"loinc_code": "2339"}])))
    assert len(ids(issues, "CONF-02")) == 1


def test_conf05_unconvertible_unit():
    issues = run_rules(ds(lab_results=labs(extra=[{"loinc_code": "2339-0", "value": 100, "unit": "mg%"}])))
    assert "mg%" in ids(issues, "CONF-05")[0].detail


def test_conf06_gender():
    assert ids(run_rules(ds(patients=patients(gender="X"))), "CONF-06")


def test_conf07_encounter_class():
    assert ids(run_rules(ds(encounters=encounters("teleportation"))), "CONF-07")


def test_comp01_missing_birth_date_or_gender():
    issues = ids(run_rules(ds(patients=patients(gender=None))), "COMP-01")
    assert issues and issues[0].detail == "Gender missing"


def test_comp02_missing_value():
    assert ids(run_rules(ds(lab_results=labs(extra=[{"value": None}]))), "COMP-02")


def test_comp03_no_encounter():
    assert ids(run_rules(ds(lab_results=labs(extra=[{"encounter_id": None}]))), "COMP-03")


def test_comp04_incomplete_panel():  # TC-27
    issues = ids(run_rules(ds(lab_results=labs(values={"49765-1": ...}))), "COMP-04")
    assert issues and "calcium" in issues[0].detail


def test_comp05_medication_start():
    assert ids(run_rules(ds(medications=meds({"start_date": None}))), "COMP-05")


def test_comp06_names():
    assert ids(run_rules(ds(patients=patients(last_name=None))), "COMP-06")


@pytest.mark.parametrize("rule,code,value", [
    ("PLAU-01", "2947-0", 412), ("PLAU-02", "6298-4", 14.0), ("PLAU-03", "2339-0", 3),
    ("PLAU-04", "38483-4", 60), ("PLAU-05", "49765-1", 0.94)])
def test_range_rules(rule, code, value):
    issues = ids(run_rules(ds(lab_results=labs(values={code: value}))), rule)
    assert len(issues) == 1 and issues[0].severity == "high"


def test_range_boundaries_are_inclusive():  # boundary-value analysis
    assert not ids(run_rules(ds(lab_results=labs(values={"2947-0": 90}))), "PLAU-01")
    assert not ids(run_rules(ds(lab_results=labs(values={"2947-0": 200}))), "PLAU-01")
    assert ids(run_rules(ds(lab_results=labs(values={"2947-0": 200.1}))), "PLAU-01")


def test_plau06_before_birth():
    early = datetime(1960, 1, 1, tzinfo=timezone.utc)
    assert ids(run_rules(ds(lab_results=labs(extra=[{"observed_at": early}]))), "PLAU-06")


def test_plau07_after_death_and_future():
    assert ids(run_rules(ds(patients=patients(death_date=date(2020, 1, 1)))), "PLAU-07")
    future = datetime(2099, 1, 1, tzinfo=timezone.utc)
    assert ids(run_rules(ds(lab_results=labs(extra=[{"observed_at": future}]))), "PLAU-07")


def test_plau08_stop_before_start():
    assert ids(run_rules(ds(medications=meds({"stop_date": date(2019, 1, 1)}))), "PLAU-08")


def test_dup01_duplicate_patient():  # TC-21
    dup = pd.concat([patients(), pd.DataFrame([{"id": P3, "first_name": "Lorenzo12", "last_name": "Rath4",
                                               "birth_date": date(1970, 5, 1), "death_date": None,
                                               "gender": "M"}])], ignore_index=True)
    issues = ids(run_rules(ds(patients=dup)), "DUP-01")
    assert len(issues) == 1 and issues[0].record_id == P3


def test_dup02_duplicate_observation():
    lab = labs()
    lab = pd.concat([lab, lab.iloc[[3]].assign(id=999)], ignore_index=True)
    issues = ids(run_rules(ds(lab_results=lab)), "DUP-02")
    assert len(issues) == 1 and issues[0].record_id == "999" and "#4" in issues[0].detail


def test_dup03_duplicate_prescription():
    assert ids(run_rules(ds(medications=meds({}, {}))), "DUP-03")


def test_name_normalisation_strips_synthea_digits():
    assert normalise_name("Lorenzo669") == normalise_name("lorenzo12") == "lorenzo"


def test_comp04_ignores_standalone_single_tests():
    only_glucose = {c: ... for c in FEATURES if c != "2339-0"}
    assert not ids(run_rules(ds(lab_results=labs(values=only_glucose))), "COMP-04")
