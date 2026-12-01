"""Fresh DEVELOPMENT attribution challenge (fictional abstracts, labels fixed before any model call).

    python -m evals.attribution_challenge2 lock    # hash the abstracts and labels first
    python -m evals.attribution_challenge2 run     # prompt A on the 12 abstracts (model calls)
    python -m evals.attribution_challenge2 score   # extraction states, valid claims lost, and the comparison gate

Contains clear target claims as well as other, pooled and unresolved ones, so valid claims lost through abstention are measured.
Fictional and never pooled with natural results. A fictional registry (Drug X, Placebo) is used to test the comparison gate."""
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from evals.fewshot_dev import FOLDER, MODEL
from evals.safety_v4_reference import FIELDS, pair_statements
from trialtrace.config import Settings
from trialtrace.contracts import SafetyArm, SafetyExtraction
from trialtrace.llm import call_llm
from trialtrace.safety.safety_baseline import safety_sentence_spans
from trialtrace.safety.safety_compare import compare_statement
from trialtrace.safety.safety_ensemble import reader_settings_for
from trialtrace.safety.safety_llm import SAFETY_PROMPT, reading_from_answer, with_safety_timeout

DIR = FOLDER / "attribution2"
NCT = "NCT00000001"

# (id, abstract, [(quote, kind, term, arm, count, denominator, percent, attribution)])
SPEC = [
    ("F1", "We randomized 300 adults to drug X or placebo for 24 weeks. Deaths occurred in 2 patients on drug X and 3 on placebo.",
     [("Deaths occurred in 2 patients on drug X and 3 on placebo.", "death", None, "drug X", 2, None, None, "target"),
      ("Deaths occurred in 2 patients on drug X and 3 on placebo.", "death", None, "placebo", 3, None, None, "target")]),
    ("F2", "This report covers the double-blind period and the open-label extension of one trial. In the double-blind period, serious adverse events occurred in "
     "5.0% of patients on drug X and 4.0% on placebo. In the extension, serious adverse events occurred in 7.5% of patients.",
     [("In the double-blind period, serious adverse events occurred in 5.0% of patients on drug X and 4.0% on placebo.", "serious", None, "drug X", None, None, 5.0, "target"),
      ("In the double-blind period, serious adverse events occurred in 5.0% of patients on drug X and 4.0% on placebo.", "serious", None, "placebo", None, None, 4.0, "target"),
      ("In the extension, serious adverse events occurred in 7.5% of patients.", "serious", None, None, None, None, 7.5, "target")]),
    ("F3", "This analysis includes the core study and its extension. Serious adverse events occurred in 9.1% of patients on drug X.",
     [("Serious adverse events occurred in 9.1% of patients on drug X.", "serious", None, "drug X", None, None, 9.1, "unresolved")]),
    ("F4", "This open-label extension enrolled patients who completed an earlier study. Serious adverse events occurred in 6.0% of patients.",
     [("Serious adverse events occurred in 6.0% of patients.", "serious", None, None, None, None, 6.0, "target")]),
    ("F5", "Patients in the core study could enter an extension. Headache occurred in 11 (11.0%) of 100 patients receiving drug X.",
     [("Headache occurred in 11 (11.0%) of 100 patients receiving drug X.", "event", "Headache", "drug X", 11, 100, 11.0, "target")]),
    ("F6", "Drug X was also tested in NCT00000010, where 3 patients (2.0%) had serious adverse events. The present study (NCT00000001) enrolled 120 patients. No patient died.",
     [("Drug X was also tested in NCT00000010, where 3 patients (2.0%) had serious adverse events.", "serious", None, "drug X", 3, None, 2.0, "other"),
      ("No patient died.", "death", None, None, 0, None, None, "target")]),
    ("F7", "Pooled across two phase 3 trials, dizziness occurred in 5.2% of patients on drug X and 2.0% on placebo.",
     [("Pooled across two phase 3 trials, dizziness occurred in 5.2% of patients on drug X and 2.0% on placebo.", "event", "dizziness", "drug X", None, None, 5.2, "pooled"),
      ("Pooled across two phase 3 trials, dizziness occurred in 5.2% of patients on drug X and 2.0% on placebo.", "event", "dizziness", "placebo", None, None, 2.0, "pooled")]),
    ("F8", "Results are reported for NCT00000099. Deaths occurred in 4 patients.",
     [("Deaths occurred in 4 patients.", "death", None, None, 4, None, None, "other")]),
    ("F9", "Two trials are reported, NCT00000001 and NCT00000002. In NCT00000001, 4 of 100 patients on drug X had serious adverse events. In NCT00000002, 9 of 100 patients had serious adverse events.",
     [("In NCT00000001, 4 of 100 patients on drug X had serious adverse events.", "serious", None, "drug X", 4, 100, None, "target"),
      ("In NCT00000002, 9 of 100 patients had serious adverse events.", "serious", None, None, 9, 100, None, "other")]),
    ("F10", "This analysis of NCT00000001 evaluated drug Z 200 mg twice daily, a regimen not studied in the registered trial. Nausea occurred in 8 (8.0%) patients on drug Z.",
     [("Nausea occurred in 8 (8.0%) patients on drug Z.", "event", "Nausea", "drug Z", 8, None, 8.0, "other")]),
    ("F11", "Data come from the trial and from a later registry follow-up. Fatigue occurred in 7.0% of patients.",
     [("Fatigue occurred in 7.0% of patients.", "event", "Fatigue", None, None, None, 7.0, "unresolved")]),
    ("F12", "We randomized 400 adults. Serious adverse events occurred in 20 (10.0%) of 200 patients on drug X and 16 (8.0%) of 200 on placebo. Nausea occurred in 30 (15.0%) patients on drug X.",
     [("Serious adverse events occurred in 20 (10.0%) of 200 patients on drug X and 16 (8.0%) of 200 on placebo.", "serious", None, "drug X", 20, 200, 10.0, "target"),
      ("Serious adverse events occurred in 20 (10.0%) of 200 patients on drug X and 16 (8.0%) of 200 on placebo.", "serious", None, "placebo", 16, 200, 8.0, "target"),
      ("Nausea occurred in 30 (15.0%) patients on drug X.", "event", "Nausea", "drug X", 30, None, 15.0, "target")]),
]


def items():
    out = []
    for case_id, abstract, labels in SPEC:
        spans = safety_sentence_spans(abstract)
        statements = []
        for quote, kind, term, arm, count, denominator, percent, attribution in labels:
            position = abstract.index(quote)
            sentence = next(i for i, (a, b) in enumerate(spans, start=1) if a <= position < b)
            statements.append(SimpleNamespace(kind=kind, sentence=sentence, term=term, count=count, percent=percent, arm=arm, aliases={},
                                              attribution=attribution, population=None, denominator=denominator, grade=None,
                                              treatment_related=False, cause=None, all_cause=False, measure="participant_proportion",
                                              event_scope="unspecified", detail_level="unspecified"))
        out.append({"case": {"case_id": case_id, "nct_id": NCT, "pmid": case_id, "abstract": abstract}, "labels": statements})
    return out


def registry():
    def arm(position, title):
        return SafetyArm(nct_id=NCT, content_hash="a" * 64, position=position, group_id=f"EG00{position}", title=title,
                         deaths_affected=2, deaths_at_risk=150, serious_affected=10, serious_at_risk=150)
    return SafetyExtraction(status="ok", frequency_threshold=5.0, arms=[arm(0, "Drug X"), arm(1, "Placebo")], events=[])


def digest():
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode() + SAFETY_PROMPT.encode()).hexdigest()


def lock():
    DIR.mkdir(parents=True, exist_ok=True)
    path = DIR / "lock.json"
    if path.exists():
        raise SystemExit("already locked")
    path.write_text(json.dumps({"fictional": True, "abstracts": len(SPEC), "labelled_claims": sum(len(s[2]) for s in SPEC), "digest": digest(),
                                "note": "labels and abstracts fixed before any model call; development only"}, indent=2), encoding="utf-8")
    print("locked", digest()[:16])


def run():
    assert json.loads((DIR / "lock.json").read_text(encoding="utf-8"))["digest"] == digest(), "spec or prompt changed since the lock"
    settings = with_safety_timeout(reader_settings_for(Settings(), MODEL))
    (DIR / "run").mkdir(exist_ok=True)
    for item in items():
        case = item["case"]
        path = DIR / "run" / f"{case['case_id']}.json"
        if path.exists():
            continue
        prompt = (f"Target study registry ID: {NCT}\n\n" + SAFETY_PROMPT.format(abstract=case["abstract"]))
        result = call_llm(prompt, settings)
        path.write_text(json.dumps({"llm": result.model_dump(mode="json")}, ensure_ascii=False), encoding="utf-8")
        print(case["case_id"], result.status, flush=True)


def score():
    states = {}
    lost, kept, wrong_extracted, wrong_verified, rows = 0, 0, 0, 0, []
    for item in items():
        case, labels = item["case"], item["labels"]
        saved = json.loads((DIR / "run" / f"{case['case_id']}.json").read_text(encoding="utf-8"))["llm"]
        if saved["status"] != "ok":
            rows.append((case["case_id"], "FAILED", saved.get("error_code")))
            continue
        reading = reading_from_answer(case["pmid"], case["abstract"], saved["text"], target_nct_id=NCT)
        union = [(s, "target") for s in reading.statements] + [(s, s.attribution) for s in reading.non_target]
        pairs = pair_statements(labels, [s for s, st in union])
        comparisons = {id(s): compare_statement(s, registry()) for s, st in union}
        for gi, gold in enumerate(labels):
            row = states.setdefault(gold.attribution, {"claims": 0, "extracted_as_target": 0, "kept_non_target_correct_state": 0,
                                                       "kept_non_target_other_state": 0, "not_extracted": 0, "reached_verified_comparison": 0})
            row["claims"] += 1
            if gi not in pairs:
                row["not_extracted"] += 1
                if gold.attribution == "target":
                    lost += 1
                    rows.append((case["case_id"], "VALID TARGET CLAIM NOT KEPT", gold.kind, gold.term, gold.arm, gold.count, gold.percent))
                continue
            statement, state = union[pairs[gi]]
            verified = comparisons[id(statement)].category in ("safety_consistent", "safety_number_differs")
            if state == "target":
                row["extracted_as_target"] += 1
                row["reached_verified_comparison"] += verified
                if gold.attribution == "target":
                    kept += 1
                else:
                    wrong_extracted += 1
                    wrong_verified += verified
                    rows.append((case["case_id"], f"WRONG ACCEPTANCE (label {gold.attribution})", gold.kind, gold.term, gold.arm, "verified" if verified else comparisons[id(statement)].category))
            elif state == gold.attribution:
                row["kept_non_target_correct_state"] += 1
            else:
                row["kept_non_target_other_state"] += 1
                if gold.attribution == "target":
                    lost += 1
                    rows.append((case["case_id"], f"VALID TARGET CLAIM DEMOTED to {state}", gold.kind, gold.term, gold.arm, statement.attribution_reason))
    summary = {"by_label": states, "valid_target_claims_kept": kept, "valid_target_claims_lost_or_demoted": lost,
               "wrong_acceptances_at_extraction": wrong_extracted, "wrong_claims_reaching_a_verified_comparison": wrong_verified}
    print(json.dumps(summary, indent=2))
    for row in rows:
        print(row)
    (DIR / "report.json").write_text(json.dumps({"summary": summary, "rows": [list(map(str, r)) for r in rows]}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    {"lock": lock, "run": run, "score": score}[sys.argv[1]]()
