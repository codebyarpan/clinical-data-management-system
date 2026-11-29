import pytest

from app.services.units import UnitError, normalise_unit, to_canonical


def test_glucose_mmol_converted_to_mg_dl():  # TC-09
    v, u, conv = to_canonical("2339-0", 5.5, "mmol/L")
    assert u == "mg/dL" and conv
    assert v == pytest.approx(99.09, abs=0.01)


def test_canonical_unit_unchanged():
    assert to_canonical("2947-0", 140.0, "mmol/L") == (140.0, "mmol/L", False)


def test_unit_aliases_are_normalised():
    assert normalise_unit("MG/DL") == "mg/dL"
    assert normalise_unit("mmol/l") == "mmol/L"
    assert normalise_unit("µmol/L") == "umol/L"


def test_creatinine_umol_to_mg_dl():
    v, u, conv = to_canonical("38483-4", 88.42, "umol/L")
    assert u == "mg/dL" and v == pytest.approx(1.0, abs=1e-3)


def test_calcium_mmol_to_mg_dl():  # the bug found during testing (Section 4.4)
    v, _, _ = to_canonical("49765-1", 2.35, "mmol/L")
    assert v == pytest.approx(9.42, abs=0.01)


def test_meq_equals_mmol_for_monovalent_ions():
    assert to_canonical("6298-4", 4.1, "mEq/L")[0] == pytest.approx(4.1)


def test_unknown_unit_raises():
    with pytest.raises(UnitError):
        to_canonical("2339-0", 100, "mg%")


def test_non_feature_code_passes_through():
    assert to_canonical("8480-6", 120.0, "mm[Hg]") == (120.0, "mm[Hg]", False)


def test_empty_unit_assumed_canonical():
    assert to_canonical("2947-0", 141.0, "")[1] == "mmol/L"
