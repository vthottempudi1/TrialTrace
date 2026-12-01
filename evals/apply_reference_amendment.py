"""Create a separately versioned copy of reference labels with dated, documented corrections (no model calls).
Originals are never edited. Each correction records old value, new value, evidence and rationale.
Any rescoring against the amended copy is post-hoc adjudicated analysis, not new validation."""
import json
import sys
from pathlib import Path

from trialtrace.safety.safety_baseline import safety_sentence_spans

DATE = "2026-11-30"
DATES = {"1": "2026-11-30", "2": "2026-11-30", "3": "2026-12-01"}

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


# Amendment 2: rule 2 (event detail level, owner decision 2026-11-30). Detail is relative to the recorded parent:
# component only when an explicit or documented definition establishes the parent; otherwise an aggregate class reported
# as a whole is total for that class. "Total" does not imply all adverse events.
CHANGES_2 = [
    ("v12", "NCT00097591-17982182", 8, "event", "life-threatening bleeding", "prasugrel", "detail_level", "total",
     "Rule 2: life-threatening bleeding is reported as a whole, so it is total for its own class; the abstract does not establish it as a part of major bleeding (no inference from proximity or clinical plausibility)."),
    ("v12", "NCT00097591-17982182", 8, "event", "life-threatening bleeding", "clopidogrel", "detail_level", "total",
     "Same as the prasugrel row."),
]
EVIDENCE_ONLY_2 = [
    ("v12", "NCT00097591-17982182", 7, "event", "label unchanged (total): 'major bleeding' is an aggregate class reported as a whole, so total for major bleeding; the reader's 'unspecified' is the difference (prasugrel and clopidogrel rows)", 7),
    ("v12", "NCT00097591-17982182", 8, "event", "label unchanged (component): nonfatal and fatal bleeding follow 'including', an explicit parent (life-threatening bleeding)", 8),
    ("v10", "NCT01309386-24906437", 10, "event", "labels unchanged: gastrointestinal adverse events total; constipation and vomiting component (explicit 'including')", 10),
]


# Amendment 3 (development-reference amendment, owner decisions 2026-12-01): the detail-level contract.
# total = an aggregate class reported as a whole (for that class only); component = an explicit parent-subset relationship;
# unspecified = a standalone named event. Two named events joined by "or" establish neither; "most common" alone establishes neither.
CHANGES_3 = [
    ("v13", "NCT00688740-23246022", 14, "event", "leukaemia or myelodysplasia", "TAC", "detail_level", "unspecified",
     "Two named events joined by 'or' establish neither an aggregate-class total nor a parent-subset relationship; the earlier total label was too strong (owner decision). Each combined count stays one statement."),
    ("v13", "NCT00688740-23246022", 14, "event", "leukaemia or myelodysplasia", "FAC", "detail_level", "unspecified",
     "Same as the TAC row."),
    ("v12", "NCT00097591-18757948", 10, "event", "TIMI major hemorrhage", None, "detail_level", "total",
     "TIMI major hemorrhage is an aggregate class reported as a whole, so total for its own class without the literal word 'total' (owner decision; applies to all four subgroup rows)."),
    ("v10", "NCT00574249-23178916", 8, "event", "infections", None, "detail_level", "total",
     "Infections is a class term reported as a whole; 'the most common AEs were' establishes neither detail level nor hierarchy, so the class is total for itself (owner decision)."),
    ("v12", "NCT00097591-21606391", 5, "event", "serious bleeding", None, "detail_level", "total",
     "Assistant application of the same rule to an older class-term row the owner did not name individually: 'a serious bleeding event' is the bleeding class reported as a whole, like serious infections. Owner may reverse."),
]
EVIDENCE_ONLY_3 = [
    ("v12", "NCT00097591-17982182", 8, "event", "life-threatening bleeding stays total (amendment 2); 'including' makes nonfatal and fatal bleeding components of life-threatening bleeding, and does not make life-threatening bleeding a component of major bleeding", 8),
    ("v12", "NCT00251927-22998687", 7, "event", "left unspecified: 'intestinal metaplasia or atrophy' and 'dysplastic or neoplastic lesions' are two named events joined by 'or' (same reasoning as leukaemia or myelodysplasia)", 7),
    ("v11", "NCT00332189-21646032", 6, "event", "left unspecified (genuine ambiguity, not decided): 'laboratory or physical examination abnormalities requiring medical interventions' with a none statement", 6),
]
AMENDMENTS = {"1": (CHANGES, EVIDENCE_ONLY, "reference-amendment-1"), "2": (CHANGES_2, EVIDENCE_ONLY_2, "reference-amendment-2"),
              "3": (CHANGES_3, EVIDENCE_ONLY_3, "reference-amendment-3")}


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


def main(number="1"):
    changes, evidence_only, name = AMENDMENTS[number]
    log, by_set = [], {}
    for version in ("v10", "v11", "v12", "v13"):
        by_set[version] = load(version)
        for earlier in range(1, int(number)):                       # amendments stack: start from the rows earlier amendments already corrected
            for path in Path(f"evals/safety_{version}/amended_{earlier}").glob("*/references.jsonl"):
                for line in path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        row = json.loads(line)
                        by_set[version][0][row["case_id"]] = (path.parent.name, row)
    for version, case_id, sent, kind, term, arm, field, new, why in changes:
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
    for version, case_id, sent, kind, note, source in evidence_only:
        records, cases = by_set[version]
        log.append({"set": version, "case_id": case_id, "sentence": sent, "kind": kind, "field": "(value unchanged)",
                    "old": None, "new": None, "evidence": sentence(cases[case_id]["abstract"], source) + "  ||  " + sentence(cases[case_id]["abstract"], sent),
                    "rationale": note})
    # write amended copies; the original files are not touched
    for version, (records, cases) in by_set.items():
        changed = {entry["case_id"] for entry in log if entry["set"] == version and entry["field"] != "(value unchanged)"}
        by_nct = {}
        for case_id in sorted(changed):
            nct, row = records[case_id]
            by_nct.setdefault(nct, []).append(row)             # one file per trial holds every corrected case of that trial
        for nct, rows in by_nct.items():
            target = Path(f"evals/safety_{version}/amended_{number}/{nct}")
            target.mkdir(parents=True, exist_ok=True)
            (target / "references.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + chr(10) for r in rows), encoding="utf-8")
    extra = ("Not amended on purpose: stroke event_scope stays unspecified; ATHENA composite endpoint and LOTUS zeros are scope/representation matters, not label errors; "
             "event detail-level rows wait for rule 2." if number == "1" else
             "Rule 2 applied (owner decision 2026-11-30, with the clarification that detail level is relative to the recorded parent and 'total' does not imply all adverse events). "
             "Only the life-threatening bleeding rows change; the other disputed rows keep their labels." if number == "2" else
             "Amendment 3 (owner decisions 2026-12-01): detail-level contract. Leukaemia or myelodysplasia total to unspecified; older class-term event rows re-adjudicated "
             "(TIMI major hemorrhage, infections, serious bleeding event: total for their own class). Development reference only; historical labels and scores stay as they were.")
    record = {"amendment": name, "date": DATES[number], "note": "Separately versioned corrections to reference labels. Original labels, scores and freezes are unchanged. "
              "Rescoring against these is post-hoc adjudicated analysis, not new validation. " + extra,
              "corrections": log}
    Path(f"docs/SAFETY_REFERENCE_AMENDMENT_{number}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    print(len(log), "entries;", sum(e["field"] != "(value unchanged)" for e in log), "value changes")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "1")
