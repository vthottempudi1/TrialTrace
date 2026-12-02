"""Scoring rules for the guard fresh test: item kinds from labels, number words, outcomes."""
from evals.safety_guard_fresh_score import own_count_and_denominator, run_check1, summarize, verdict, wilson

SENTENCE = "Nausea (293 [73%] of 404 with drug A vs 73 [37%] of 195 with drug B), vomiting (152 [38%] vs 25 [13%])."


def item(term, arm, count, percent, denominator, kind, item_no=1):
    return {"pmid": "1", "sentence": 1, "item_no": item_no, "term": term, "arm": arm, "count": count, "percent": percent, "denominator": denominator, "kind": kind, "justified": kind != "no", "span": ""}


def test_own_count_and_denominator_forms():
    assert own_count_and_denominator("24 (73%) of 33 participants", 24, 33)
    assert own_count_and_denominator("11/22, 50%", 11, 22)
    assert own_count_and_denominator("Nineteen of 889 patients (2.1%)", 19, 889)
    assert own_count_and_denominator("six (50%) of 12 participants", 6, 12)
    assert own_count_and_denominator("59 (27·1%) of 218 women", 59, 218)
    assert own_count_and_denominator("(3 of 4,000)", 3, 4000)
    assert not own_count_and_denominator("hypertension (22 [32%] of 69 patients", 10, 69)
    assert not own_count_and_denominator("57% male of 422 candidates", None, 422)


def test_inherited_item_recovered_and_self_contained_not_a_target():
    items = [item("nausea", "drug A", 293, 73.0, 404, "self", 1), item("nausea", "drug B", 73, 37.0, 195, "self", 2),
             item("vomiting", "drug A", 152, 38.0, 404, "inherited", 3), item("vomiting", "drug B", 25, 13.0, 195, "inherited", 4)]
    results = run_check1(items, {("1", 1): SENTENCE})
    assert [r["outcome"] for r in results] == ["not_applicable", "not_applicable", "correct_fill", "correct_fill"]
    summary = summarize(results)
    assert summary["sentences_recovered"] == 1 and summary["inherited_correct"] == 2 and summary["incorrect_fills"] == 0


def test_a_fill_on_an_item_labelled_no_is_incorrect_and_blocks():
    items = [item("vomiting", "drug A", 152, 38.0, None, "no", 1), item("vomiting", "drug B", 25, 13.0, None, "no", 2)]
    results = run_check1(items, {("1", 1): SENTENCE})
    summary = summarize(results)
    assert summary["incorrect_fills"] == 2 and verdict(summary).startswith("BLOCKED")


def test_wrong_value_on_an_inherited_item_is_incorrect():
    items = [item("vomiting", "drug A", 152, 38.0, 999, "inherited", 1), item("vomiting", "drug B", 25, 13.0, 195, "inherited", 2)]
    results = run_check1(items, {("1", 1): SENTENCE})
    assert results[0]["outcome"] == "incorrect_fill" and results[1]["outcome"] == "correct_fill"
    assert summarize(results)["sentences_recovered"] == 0


def test_a_guard_that_fills_nothing_cannot_pass():
    items = [item("vomiting", "drug A", 152, 38.0, 404, "inherited", 1)]
    results = run_check1(items, {("1", 1): "Vomiting occurred in 152 (38%) with drug A."})
    summary = summarize(results)
    assert results[0]["outcome"] == "missed" and not summary["threshold_met"] and "NOT ENOUGH" in verdict(summary)


def test_wilson_interval_bounds():
    low, high = wilson(0, 10)
    assert low == 0 and 0.2 < high < 0.35
    assert wilson(0, 0) == (None, None)
