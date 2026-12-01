"""Create a separately versioned copy of reference labels with dated, documented corrections (no model calls).
Originals are never edited. Each correction records old value, new value, evidence and rationale.
Any rescoring against the amended copy is post-hoc adjudicated analysis, not new validation."""
import json
from datetime import date
from pathlib import Path

from trialtrace.safety.safety_baseline import safety_sentence_spans

AMENDMENT = "reference-amendment-1"
DATE = "2026-11-30"

# (set, case_id, sentence, kind, term or None, arm or None, field, new value, rationale)
CHANGES = [
    ("v11", "NCT00812955-20524719", 11, "event", "myopathy", None, "treatment_related", True,
     "The sentence says 'drug-related myopathy'; the reference had treatment_related=false (reference/conversion error). Group (combined) and term wording remain separate open mismatches."),
    ("v10", "NCT01120717-23867808", 11, "death", None, "QVA149", "detail_level", "total",
     "Each count is a total within its treatment arm (part of the overall five deaths = an arm decomposition, not a cause-specific component). Reference/schema error."),
    ("v10", "NCT01120717-23867808", 11, "death", None, "placebo", "detail_level", "total",
     "Same as the QVA149 row."),
    ("v12", "NCT00097591-22199016", 5, "death", None, None, "detail_level", "component",
     "Cause-specific cardiovascular deaths are a component of a broader death class, not an unqualified total (applies to both S5 rows)."),
    ("v12", "NCT00417079-22743148", 10, "death", None, "cabazitaxel", "cause", "toxic",
     "The source says 'toxic death related to cabazitaxel'; the cause qualifier was omitted from the reference (annotation omission). Treatment-relatedness was already true; detail level becomes component."),
    ("v12", "NCT00417079-22743148", 10, "death", None, "cabazitaxel", "detail_level", "component",
     "A toxicity-restricted death class is a component, not an unqualified total."),
]
# Confirmed with evidence recorded, value unchanged.
EVIDENCE_ONLY = [
    ("v12", "NCT00174785-19213680", 8, "death", "all_cause stays true: the endpoint definition in sentence 5 says 'death from any cause'; the result sentence (8) alone would not justify it (rule 3: explicit, linked evidence)", 5),
    ("v12", "NCT00097591-22199016", 6, "death", "cause stays cardiovascular: continued from sentence 5 by 'This higher risk' (rule 4: bounded explicit continuation)", 5),
]


def sentence(abstract, number):
    a, b = safety_sentence_spans(abstract)[number - 1]
    return abstract[a:b]


def load(version):
    folder = Path(f"evals/safety_{version}/naturalistic")
    records, cases = {}, {}
    for path in folder.glob("*/references.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                records[row["case_id"]] = (path.parent.name, row)
    for path in folder.glob("*/cases.json"):
        for case in json.loads(path.read_text(encoding="utf-8")):
            cases[case["case_id"]] = case
    return records, cases


def main():
    log, by_set = [], {}
    for version in ("v10", "v11", "v12"):
        by_set[version] = load(version)
    for version, case_id, sent, kind, term, arm, field, new, why in CHANGES:
        records, cases = by_set[version]
        nct, row = records[case_id]
        hits = [s for s in row["statements"] if s["sentence"] == sent and s["kind"] == kind
                and (term is None or s["term"] == term) and (arm is None or s["arm"] == arm) and s["attribution"] == "target"]
        assert hits, (case_id, sent, term, arm)
        for statement in hits:
            log.append({"set": version, "case_id": case_id, "sentence": sent, "kind": kind, "term": statement["term"],
                        "arm": statement["arm"], "field": field, "old": statement[field], "new": new,
                        "evidence": sentence(cases[case_id]["abstract"], sent), "rationale": why})
            statement[field] = new
    for version, case_id, sent, kind, note, source in EVIDENCE_ONLY:
        records, cases = by_set[version]
        log.append({"set": version, "case_id": case_id, "sentence": sent, "kind": kind, "field": "(value unchanged)",
                    "old": None, "new": None, "evidence": sentence(cases[case_id]["abstract"], source) + "  ||  " + sentence(cases[case_id]["abstract"], sent),
                    "rationale": note})
    # write amended copies; the original files are not touched
    for version, (records, cases) in by_set.items():
        touched = {entry["case_id"] for entry in log if entry["set"] == version}
        for case_id in touched:
            nct, row = records[case_id]
            target = Path(f"evals/safety_{version}/amended_1/{nct}")
            target.mkdir(parents=True, exist_ok=True)
            (target / "references.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    record = {"amendment": AMENDMENT, "date": DATE, "note": "Separately versioned corrections to reference labels. Original labels, scores and freezes are unchanged. "
              "Rescoring against these is post-hoc adjudicated analysis, not new validation. Not amended on purpose: stroke event_scope stays unspecified; "
              "ATHENA composite endpoint and LOTUS zeros are scope/representation matters, not label errors; event detail-level rows wait for rule 2.",
              "corrections": log}
    Path("docs/SAFETY_REFERENCE_AMENDMENT_1.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    print(len(log), "entries;", sum(e["field"] != "(value unchanged)" for e in log), "value changes")


if __name__ == "__main__":
    main()
