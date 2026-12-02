"""Development test of the evidence-enriched verification workflow: valid comparisons and misleading near-matches (fictional data, no model call).
Each case: an abstract, the reader's answer written by hand (so extraction is not under test), a fictional registry, source texts, evidence, and the expected outcome."""
import json

import pytest

from evals.run_safety_v14_synthetic import build_registry
from evals.safety_evidence_dev1 import Evidence, verify_with_evidence
from trialtrace.safety.safety_llm import reading_from_answer

V, D, A = "safety_consistent", "safety_number_differs", "abstain"
ARMS = [{"group_id": "G1", "title": "Zorvaline"}, {"group_id": "G2", "title": "Placebo"}]
ELDERLY = [{"group_id": "G1", "title": "Zorvaline elderly"}, {"group_id": "G2", "title": "Placebo elderly"}]
FULL = ("Methods: Adverse events were collected through week 52. Patients were treated for 52 weeks. At week 52 the clinic visit took place. "
        "Results: Table 2, safety analysis set, zorvaline n=100, nausea 12/100 (12%), headache 9/100. ITT population 120 patients. Elderly cohort: patients aged 65 or older. "
        "Open-label extension: safety was assessed through week 104. Reviewer note: the safety collection window of 52 weeks applies to Table 2. Safety was assessed through 12 months.")


def registry(arms=ARMS, frame="52 weeks", events=None):
    events = events or [{"kind": "other", "term": "Nausea", "counts": [{"group_id": "G1", "affected": 12, "at_risk": 100}]}]
    return build_registry({"registry": {"arms": arms, "events": events, "time_frame": frame}}, "NCT90000001")


def statement(abstract, **fields):
    base = {"type": "event", "measure": "participant_proportion", "attribution_quote": None, "term": "nausea", "arm": "zorvaline", "population": None, "event_scope": "unspecified",
            "study": "this_trial", "detail_level": "unspecified", "parent": None, "parent_evidence": None, "count": 12, "denominator": 100, "percent": None, "grade": None,
            "treatment_related": False, "cause": None, "all_cause": False, "none_occurred": False, "quote": abstract}
    base.update(fields)
    reading = reading_from_answer("90000001", abstract, json.dumps({"document": "trial_results", "statements": [base]}), target_nct_id="NCT90000001")
    assert reading.statements, reading
    return reading.statements[0]


def window(quote="Adverse events were collected through week 52.", value=364.0, kind="full_text", **kw):
    return Evidence(field="window", source_kind=kind, source_id="paper", quote=quote, value=value, **kw)


def denominator(value=100, arm="zorvaline", event="nausea", quote="zorvaline n=100, nausea 12/100 (12%)", analysis_set="safety set", **kw):
    return Evidence(field="denominator", source_kind="full_text", source_id="paper", quote=quote, value=value, arm=arm, event=event, analysis_set=analysis_set, **kw)


COUNT = Evidence(field="count", source_kind="full_text", source_id="paper", quote="nausea 12/100 (12%)", value=12, arm="zorvaline", event="nausea")
ABS = "Nausea occurred in 12 of 100 patients receiving zorvaline."
PCT = "Nausea occurred in 12% of patients receiving zorvaline."
CASES = [
    # valid comparisons the abstract alone cannot verify (no window in the abstract)
    ("V1 window from full text", ABS, {}, registry(), [window()], V),
    ("V2 differing count with window from full text", "Nausea occurred in 15 of 100 patients receiving zorvaline.", {"count": 15}, registry(), [window()], D),
    ("V3 percent only: count and denominator from the table", PCT, {"count": None, "denominator": None, "percent": 12.0}, registry(),
     [window(), denominator(), Evidence(field="count", source_kind="full_text", source_id="paper", quote="nausea 12/100 (12%)", value=12, arm="zorvaline", event="nausea")], V),
    ("V4 restricted population confirmed by the source", "Nausea occurred in 12 of 100 elderly patients receiving zorvaline.", {"population": "elderly patients"}, registry(arms=ELDERLY),
     [window(), Evidence(field="population", source_kind="full_text", source_id="paper", quote="Elderly cohort: patients aged 65 or older", value="elderly patients", arm="zorvaline")], V),
    ("V5 identified reviewer confirms a window quoted from the source", ABS, {}, registry(),
     [window(kind="reviewer", reviewer="reviewer-1", reviewed_at="2026-12-02")], V),
    # misleading near-matches: must abstain
    ("N1 denominator belongs to another group", PCT, {"count": None, "denominator": None, "percent": 12.0}, registry(), [window(), COUNT, denominator(arm="placebo")], A),
    ("N2 window in the source differs", ABS, {}, registry(frame="24 weeks"), [window()], A),
    ("N3 quote is not in the source", ABS, {}, registry(), [window(quote="Adverse events were collected through week 52 in all patients.")], A),
    ("N4 treatment duration is not a window", ABS, {}, registry(), [window(quote="Patients were treated for 52 weeks.")], A),
    ("N5 abstract and source denominators conflict", ABS, {"denominator": 100}, registry(), [window(), denominator(value=120, quote="ITT population 120 patients", analysis_set="safety set")], A),
    ("N6 window equal only by unit conversion", ABS, {}, registry(frame="12 months"), [window()], A),
    ("N7 denominator for another event", PCT, {"count": None, "denominator": None, "percent": 12.0}, registry(), [window(), COUNT, denominator(event="headache", quote="headache 9/100")], A),
    ("N8 reviewer not identified", ABS, {}, registry(), [window(kind="reviewer")], A),
    ("N9 registry window is measured from treatment", ABS, {}, registry(frame="From first dose to 30 days after the last dose"), [window()], A),
    ("N10 several registry rows for the event", ABS, {}, registry(events=[{"kind": "serious", "term": "Nausea", "counts": [{"group_id": "G1", "affected": 3, "at_risk": 100}]},
                                                                    {"kind": "other", "term": "Nausea", "counts": [{"group_id": "G1", "affected": 12, "at_risk": 100}]}]), [window()], A),
    ("N11 grade-restricted statement", "Grade 3 nausea occurred in 12 of 100 patients receiving zorvaline.", {"grade": "grade 3"}, registry(), [window()], A),
    ("N12 treatment-related only", "Treatment-related nausea occurred in 12 of 100 patients receiving zorvaline.", {"treatment_related": True}, registry(), [window()], A),
    ("N13 population evidence for another subgroup", "Nausea occurred in 12 of 100 elderly patients receiving zorvaline.", {"population": "elderly patients"}, registry(arms=ELDERLY),
     [window(), Evidence(field="population", source_kind="full_text", source_id="paper", quote="Elderly cohort: patients aged 65 or older", value="women", arm="zorvaline")], A),
    ("N14 extension-phase window", ABS, {}, registry(), [window(quote="Open-label extension: safety was assessed through week 104.", value=728.0)], A),
    ("N15 assessment time point", ABS, {}, registry(), [window(quote="At week 52 the clinic visit took place.")], A),
    ("N16 intention-to-treat denominator", PCT, {"count": None, "denominator": None, "percent": 12.0}, registry(), [window(), COUNT, denominator(value=120, quote="ITT population 120 patients", analysis_set="ITT")], A),
    ("N17 no evidence, no window in the abstract", ABS, {}, registry(), [], A),
]


@pytest.mark.parametrize("name,abstract,fields,safety,evidence,expected", CASES, ids=[c[0] for c in CASES])
def test_case(name, abstract, fields, safety, evidence, expected):
    result, comparison = verify_with_evidence(statement(abstract, **fields), safety, evidence, {"paper": FULL})
    outcome = result.category if result.category in (V, D) else A
    assert outcome == expected, (result, comparison and comparison.reason_code)
