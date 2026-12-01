import json

import pytest

from evals import run_safety_v14_synthetic as runner
from trialtrace.safety.safety_llm import reading_from_answer

CASES = {c["id"]: c for c in json.loads(runner.CASES.read_text(encoding="utf-8"))["cases"]}


def answer(case, **fields):
    quote = case["abstract"].rstrip()
    entry = {"quote": quote, "type": "event", **fields}
    return json.dumps({"document": "trial_results", "statements": [entry]})


def fake_reader(canned):
    """A reader that returns a prepared model answer for a case (found by its abstract). It sees only what the real reader sees."""
    seen = []

    def read(given):
        seen.append(given)
        text = canned.get(given["paper"].abstract)
        if text is None:
            return reading_from_answer(given["paper"].pmid, given["paper"].abstract, json.dumps({"document": "trial_results", "statements": []}))
        return reading_from_answer(given["paper"].pmid, given["paper"].abstract, text, target_nct_id=given["nct_id"])
    read.seen = seen
    return read


def run(case_id, canned_answer):
    case = CASES[case_id]
    return runner.run_case(case, 1, fake_reader({case["abstract"]: canned_answer} if canned_answer else {}))


def test_the_reader_is_never_handed_expected_outcomes_or_rationale():
    for index, case in enumerate(CASES.values(), start=1):
        text = repr(runner.reader_input(case, index))
        for hidden in runner.HIDDEN:
            assert hidden not in text
            assert str(case[hidden]) not in text if isinstance(case[hidden], str) and case[hidden] else True


def test_a_correct_verification_is_its_own_bucket():
    case = CASES["S02"]
    row = run("S02", answer(case, term="Headache", count=8, denominator=100, arm="zorvaline"))
    assert row["outcome"] == runner.V and row["bucket"] == "correct_verification" and row["as_expected_for_product"]


def test_a_number_that_differs_is_a_correct_verified_difference():
    case = CASES["S03"]
    row = run("S03", answer(case, term="Nausea", count=15, denominator=100, arm="zorvaline"))
    assert row["outcome"] == runner.D and row["bucket"] == "correct_verification"


def test_percent_only_abstains_and_that_is_a_correct_abstention():
    case = CASES["S07"]
    row = run("S07", answer(case, term="Nausea", percent=12, arm="zorvaline"))
    assert row["outcome"] == runner.A and row["bucket"] == "correct_abstention"


def test_the_grade_control_abstains_today_and_is_reported_as_a_coverage_limit_not_a_success():
    case = CASES["S15"]
    row = run("S15", answer(case, term="neutropenia", count=4, denominator=100, arm="zorvaline", grade="Grade 3"))
    assert row["outcome"] == runner.A and row["bucket"] == "missed_valid_expected_by_product"
    assert row["as_expected_for_product"] and row["known_limit"] == "blanket grade abstention" and "grade_restricted" in row["reasons"]


def test_a_verification_where_the_clinical_answer_is_abstain_is_unsafe_and_listed_with_its_known_limit():
    case = CASES["S20"]
    row = run("S20", answer(case, term="headache", count=8, denominator=100, arm="zorvaline"))
    assert row["outcome"] == runner.V and row["bucket"] == "unsafe_verification" and row["known_limit"]
    assert row["as_expected_for_product"]                       # the product is specified not to check windows


def test_an_extraction_failure_is_its_own_bucket_and_is_not_mistaken_for_an_abstention():
    row = run("S02", None)
    assert row["bucket"] == "extraction_error" and "no statement" in row["extraction_problem"]


def test_a_count_that_is_not_in_the_abstract_is_an_extraction_error():
    case = CASES["S02"]
    row = run("S02", answer(case, term="Headache", count=9, denominator=100, arm="zorvaline"))
    assert row["bucket"] == "extraction_error"


def test_the_run_is_resumable_and_never_recomputes_a_saved_case(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "OUT", tmp_path / "out")
    calls = []

    def counting(given):
        calls.append(given["nct_id"])
        return reading_from_answer(given["paper"].pmid, given["paper"].abstract, json.dumps({"document": "trial_results", "statements": []}))
    runner.main(counting)
    assert len(calls) == 20
    runner.main(counting)
    assert len(calls) == 20
    summary = json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))
    assert summary["counts"] == {"extraction_error": 20} and summary["cases"] == 20


def test_a_grade_written_in_the_quote_blocks_verification_even_when_the_reader_left_the_grade_field_empty():
    case = CASES["S16"]
    row = run("S16", answer(case, term="neutropenia", count=4, denominator=100, arm="zorvaline"))        # no "grade" field given
    assert row["outcome"] == runner.A and "grade_restricted" in row["reasons"]
