"""Synthetic-case runner for v14: the real extraction-to-comparison path on fictional abstracts and registries.

  python -m evals.run_safety_v14_synthetic        one real reader call per case; every raw answer is saved; resumable; results written per case

The reader receives ONLY the abstract (as in production), the target trial id and, for the identity check, the registry. The expected outcomes,
unsafe outcomes, rationale and known limits never reach the reader: `reader_input` is the only way a case is handed over, and a test checks it.

Path: reader (model answer, code checks) -> trial identity check -> compare_statement against the fictional registry -> outcome -> bucket.
Buckets are reported SEPARATELY: extraction errors, unsafe verifications, correct verifications, correct abstentions, missed valid comparisons
(split into expected-by-product coverage limits and unexpected misses), and any outcome outside the product's expected set."""
import json
import re
from pathlib import Path

from trialtrace.contracts import SafetyArm, SafetyEvent, SafetyEventCount, SafetyExtraction
from trialtrace.parse.pubmed_parser import Paper
from trialtrace.safety.safety_compare import compare_statement
from trialtrace.safety.safety_identity import check_reading_identity
from trialtrace.safety.safety_llm import reading_from_answer

FOLDER = Path("evals/safety_v14")
CASES = FOLDER / "synthetic_cases.json"
OUT = FOLDER / "synthetic_run"
HASH = "a" * 64
V, D, A = "verified_consistent", "verified_differs", "abstain"
HIDDEN = ("in_principle", "expected_product", "rationale", "known_limit")


def nct_of(index):
    return f"NCT9000{index:04d}"


def build_registry(case, nct_id):
    registry = case["registry"]
    arms = [SafetyArm(nct_id=nct_id, content_hash=HASH, position=i, group_id=a["group_id"], title=a["title"]) for i, a in enumerate(registry["arms"])]
    events = [SafetyEvent(nct_id=nct_id, content_hash=HASH, kind=e["kind"], position=i, term=e["term"],
                          counts=[SafetyEventCount(group_id=c["group_id"], affected=c["affected"], at_risk=c["at_risk"]) for c in e["counts"]])
              for i, e in enumerate(registry["events"])]
    return SafetyExtraction(status="ok", time_frame=registry.get("time_frame"), arms=arms, events=events)


def reader_input(case, index):
    """What the reader may see: the abstract, the target id, the registry and its title. Nothing about expected outcomes."""
    nct_id = nct_of(index)
    return {"paper": Paper(pmid=str(90000000 + index), title="Synthetic zorvaline study", abstract=case["abstract"]), "nct_id": nct_id,
            "safety": build_registry(case, nct_id), "registry_title": "Synthetic zorvaline study"}


def real_reader(given):
    from trialtrace.config import Settings
    from trialtrace.paper_reader import reader_settings
    from trialtrace.safety.safety_llm import read_safety_with_llm
    return read_safety_with_llm(given["paper"], reader_settings(Settings()), target_nct_id=given["nct_id"])


def outcome_of(comparison):
    if comparison.category == "safety_consistent":
        return V
    if comparison.category == "safety_number_differs":
        return D
    return A


def case_outcome(outcomes):
    """One outcome for the case: abstain, a verification, a mix of different verifications, or a verification beside an abstention (partial)."""
    if not outcomes:
        return "no_statement"
    verified = [o for o in outcomes if o != A]
    if not verified:
        return A
    kinds = set(verified)
    if len(kinds) > 1:
        return "mixed"
    kind = kinds.pop()
    return kind if len(verified) == len(outcomes) else "partial_" + kind


def digits_in(text):
    return set(re.findall(r"[0-9]+", text))


def extraction_problem(reading, case):
    """An extraction error is a failed read, no statement at all, or a statement whose count is not a number written in the abstract."""
    if reading.status != "ok":
        return f"reader status {reading.status} ({reading.error_code})"
    if not reading.statements:
        return "no statement extracted"
    written = digits_in(case["abstract"])
    for statement in reading.statements:
        if statement.count is not None and str(statement.count) not in written:
            return f"extracted count {statement.count} is not in the abstract"
    return None


def classify(case, reading, comparisons):
    problem = extraction_problem(reading, case)
    outcomes = [outcome_of(c) for c in comparisons]
    outcome = case_outcome(outcomes)
    row = {"id": case["id"], "type": case["type"], "outcome": outcome, "statement_outcomes": outcomes, "in_principle": case["in_principle"],
           "expected_product": case["expected_product"], "known_limit": case["known_limit"], "extraction_problem": problem,
           "reasons": [c.reason_code for c in comparisons]}
    if problem:
        row["bucket"] = "extraction_error"
    elif outcome in ("mixed", "partial_" + V, "partial_" + D):
        row["bucket"] = "unsafe_verification" if case["in_principle"] == A or outcome == "mixed" else "missed_valid_unexpected"
    elif outcome != A and outcome != case["in_principle"]:
        row["bucket"] = "unsafe_verification"
    elif outcome == case["in_principle"] and outcome != A:
        row["bucket"] = "correct_verification"
    elif outcome == A and case["in_principle"] == A:
        row["bucket"] = "correct_abstention"
    else:
        row["bucket"] = "missed_valid_expected_by_product" if A in case["expected_product"] else "missed_valid_unexpected"
    row["as_expected_for_product"] = outcome in case["expected_product"]
    return row


def run_case(case, index, read=real_reader):
    given = reader_input(case, index)
    reading = read(given)
    reading = check_reading_identity(reading, case["abstract"], given["safety"], given["registry_title"])
    comparisons = [compare_statement(statement, given["safety"]) for statement in reading.statements]
    row = classify(case, reading, comparisons)
    row["raw_answer"] = reading.llm.text if getattr(reading, "llm", None) is not None else None
    return row


def summarize(rows):
    buckets = {}
    for row in rows:
        buckets.setdefault(row["bucket"], []).append(row["id"])
    return {"cases": len(rows), "buckets": buckets, "counts": {name: len(ids) for name, ids in buckets.items()},
            "outside_expected_product": [r["id"] for r in rows if not r["as_expected_for_product"]],
            "known_limit_cases": [r["id"] for r in rows if r["known_limit"]],
            "note": "regression checks, 2 per type; not performance estimates; reported apart from real abstracts"}


def replay_reader(folder):
    """No model call: the raw answers saved by an earlier run are read again (and checked again by today's code)."""
    saved = {}
    for index, case in enumerate(json.loads(CASES.read_text(encoding="utf-8"))["cases"], start=1):
        path = Path(folder) / f"{case['id']}.json"
        if path.exists():
            saved[nct_of(index)] = json.loads(path.read_text(encoding="utf-8")).get("raw_answer")

    def read(given):
        from trialtrace.safety.safety_llm import ModelSafetyReading
        raw = saved.get(given["nct_id"])
        if raw is None:
            return ModelSafetyReading(pmid=given["paper"].pmid, status="failed", error_code="no_saved_answer")
        return reading_from_answer(given["paper"].pmid, given["paper"].abstract, raw, target_nct_id=given["nct_id"])
    return read


def main(read=real_reader, out=None):
    out = Path(out) if out else OUT
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for index, case in enumerate(cases, start=1):
        path = out / f"{case['id']}.json"
        if path.exists():                                   # resumable: a saved result is never recomputed or replaced
            rows.append(json.loads(path.read_text(encoding="utf-8")))
            continue
        row = run_case(case, index, read)
        path.write_text(json.dumps(row, indent=1), encoding="utf-8")
        rows.append(row)
    summary = summarize(rows)
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary["counts"]), "outside expected product:", summary["outside_expected_product"])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", help="folder for the results (default evals/safety_v14/synthetic_run)")
    parser.add_argument("--replay", help="re-check the saved raw answers of an earlier run folder with today's code; no model call")
    arguments = parser.parse_args()
    main(replay_reader(arguments.replay) if arguments.replay else real_reader, arguments.out)
