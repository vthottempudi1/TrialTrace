"""Analysis only: the owner-reviewable classification of the 79 arm mismatches (made by reading each source sentence), and what the joint score would be
under each class if its arm were accepted. Frozen scores are not changed; this file is a proposal, not an amendment."""
import json

from evals.analyze_safety_v14_fields import pairs_for
from evals.safety_semantic_scoring import semantic_scoring
from evals.safety_v14_real import REAL, build_references, load_cases
from evals.safety_v4_reference import FIELDS, SCORING, field_correct

H, P, R, T, E = "harmless_wording", "pairing_artifact", "reference_combines_sentences", "all_participants_total", "reader_error"
CLASSES = {}
for numbers, name in (([1, 2, 3, 4, 42, 72, 75, 77, 78], H), ([23, 24], P), ([7, 8, 10, 11, 22, 25, 41, 44, 68, 79], T), ([9, 26, 27, 28], E)):
    for number in numbers:
        CLASSES[number] = name
for number in range(1, 80):
    CLASSES.setdefault(number, R)
NOTES = {H: "same regimen, dose and phase in other words (with/plus, omitted 'alpha', 'controls' for the matched placebo group); the scorer does not accept it",
         P: "reader names both arms; two identical zero statements were paired crosswise",
         R: "the sentence states a shorter group name; the reference adds dose, background therapy or phase taken from other sentences; the reader is faithful to the sentence",
         T: "the sentence states a total over all groups; the reference lists every group, the reader leaves the arm empty",
         E: "reader drops the drug name ('15 mg') or the phase ('SFE')"}


def main():
    cases = load_cases()
    references, _ = build_references(cases)
    outputs = {c: json.loads((REAL / "run" / f"{c}.json").read_text(encoding="utf-8")) for c in cases}
    SCORING["canonical"] = True
    counter, rows, sole = 0, [], {name: 0 for name in NOTES}
    with semantic_scoring(True):
        for case_id, gold, reader in pairs_for(cases, references, outputs):
            if field_correct(gold, reader, "arm"):
                continue
            counter += 1
            wrong = [f for f in FIELDS if (f != "event_scope" or gold.kind == "event") and not field_correct(gold, reader, f)]
            rows.append({"number": counter, "case_id": case_id, "set": cases[case_id]["set"], "class": CLASSES[counter], "gold_arm": gold.arm, "reader_arm": reader.arm,
                         "other_wrong_fields": [f for f in wrong if f != "arm"]})
            if wrong == ["arm"]:
                sole[CLASSES[counter]] += 1
    by_set = {}
    for row in rows:
        by_set.setdefault(row["set"], {}).setdefault(row["class"], 0)
        by_set[row["set"]][row["class"]] += 1
    result = {"status": "PROPOSED, not applied; the frozen scores are unchanged", "classes": NOTES, "counts": {n: sum(r["class"] == n for r in rows) for n in NOTES},
              "by_set": by_set, "arm_is_only_wrong_field": sole, "rows": rows}
    (REAL / "analysis" / "arm_classification.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(result["counts"], by_set, sole)


if __name__ == "__main__":
    main()
