from types import SimpleNamespace

import pytest

from evals.safety_semantic_scoring import arm_equal, population_equal, semantic_scoring, term_equal
from evals.safety_v4_reference import SCORING, field_correct, matches


@pytest.mark.parametrize("a,b", [
    ("ulipristal acetate 10 mg", "10 mg of ulipristal acetate"),
    ("esomeprazole", "esomeprazole treatment group"),
    ("placebo", "placebo patients"),
    ("Placebo", "the placebo group"),
    ("saxagliptin + metformin", "saxagliptin + metformin"),
    ("teriparatide 20 microg/day", "teriparatide 20 μg/day"),
    ("glargine", "Glargine group"),
])
def test_harmless_arm_wording_is_the_same(a, b):
    assert arm_equal(a, b)


@pytest.mark.parametrize("a,b", [
    ("teriparatide 20 microg/day", "teriparatide"),                  # dose dropped
    ("tadalafil 5mg", "tadalafil"),
    ("ulipristal acetate 5 mg", "ulipristal acetate 10 mg"),         # different dose
    ("adalimumab retreatment", "adalimumab"),                        # regimen or phase dropped
    ("adalimumab with MTX", "adalimumab"),                           # population in the name
    ("high-dose aspirin", "high-dose"),                              # drug dropped
    ("double-dose clopidogrel", "double-dose group"),
    ("standard care", "standard group"),                             # generic label, needs registry resolution
    ("esomeprazole and placebo", None),                              # combined group left out
    ("new disposable rhGH injection pen", "new disposable pen"),     # qualifier dropped: kept strict
    ("saxagliptin + metformin", "saxagliptin"),
])
def test_dose_regimen_drug_population_and_hierarchy_are_never_merged_in_arms(a, b):
    assert not arm_equal(a, b)


def test_none_equals_none_only():
    assert arm_equal(None, None) and not arm_equal(None, "placebo")


@pytest.mark.parametrize("a,b", [
    ("headache", "Headaches"), ("hypoglycaemia", "hypoglycemia"), ("serious bleeding", "serious bleeding event"), ("anaemia", "anemia"),
    ("upper respiratory infection", "Upper respiratory tract infection"), ("hot flushes", "hot flashes"),
    ("Acute renal failure", "renal failure acute"),
])
def test_harmless_event_wording_is_the_same(a, b):
    assert term_equal(a, b)


@pytest.mark.parametrize("a,b", [
    ("Moderate-to-severe hot flashes", "hot flashes"),               # severity
    ("non-severe hypoglycaemic episodes", "severe hypoglycaemic episodes"),
    ("hypoglycaemia", "hypoglycaemic episodes"),            # counting unit (episodes) is not erased
    ("severe hypoglycaemic episodes", "severe episodes"),            # event name lost
    ("multiple hypoglycemic events", "hypoglycemia"),                # recurrence
    ("confirmed hypoglycaemia", "hypoglycaemia"),
    ("treatment-related nausea", "nausea"),                          # cause
    ("major bleeding", "bleeding"),                                  # hierarchy
    ("heart failure", "heart failure congestive"),
    ("leukaemia or myelodysplasia", "leukaemia"),
])
def test_severity_recurrence_cause_and_hierarchy_are_never_merged_in_terms(a, b):
    assert not term_equal(a, b)


def test_population_wording():
    assert population_equal("patients with obstructive CAD", "those with obstructive CAD")
    assert population_equal("patients with MTX", "with MTX")
    assert not population_equal("patients with MTX", "patients without MTX")
    assert not population_equal("patients with diabetes", "patients with diabetes and CKD")
    assert population_equal(None, None) and not population_equal(None, "patients with MTX")


def statement(**fields):
    base = dict(kind="event", sentence=3, term="hot flashes", count=None, percent=11.0, arm="ulipristal acetate 5 mg", population=None,
                aliases={}, cause=None)
    return SimpleNamespace(**{**base, **fields})


def test_the_switch_changes_pairing_and_fields_only_inside_the_block():
    gold, found = statement(), statement(arm="5 mg of ulipristal acetate", term="Hot Flushes")
    assert not field_correct(gold, found, "arm") and SCORING["semantic"] is False
    with semantic_scoring():
        assert field_correct(gold, found, "arm") and matches(gold, found)
    assert not field_correct(gold, found, "arm") and not matches(gold, found)
    assert SCORING["semantic"] is False


def test_semantic_scoring_does_not_touch_detail_level_or_cause_meaning():
    gold, found = statement(detail_level="total", cause="cardiovascular"), statement(detail_level="unspecified", cause="cardiac")
    with semantic_scoring():
        assert not field_correct(gold, found, "detail_level") and not field_correct(gold, found, "cause")


def test_each_dose_stays_with_its_own_drug_in_a_multi_drug_regimen():
    assert not arm_equal("drugA 10 mg and drugB 20 mg", "drugA 20 mg and drugB 10 mg")
    assert arm_equal("10 mg of X and 20 mg of Y", "Y 20 mg and X 10 mg")
