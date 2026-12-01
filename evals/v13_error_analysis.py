"""POST-RUN error analysis of the frozen v13 run (reader A). It reads the saved output and changes no score.

    python -m evals.v13_error_analysis

Every mismatch is classified by the assistant afterwards. The classes can overlap, so unique statement counts are reported too.
Nothing here is validated by the owner yet: the adjudication status column says so."""
import csv
import json
from pathlib import Path

from evals.run_safety_v7 import load_items
from evals.safety_v4_reference import FIELDS, field_correct, pair_statements
from trialtrace.safety.safety_baseline import safety_sentence_spans
from trialtrace.safety.safety_llm import ModelSafetyStatement

FOLDER = Path("evals/safety_v13")
HARMLESS, SEMANTIC, OMISSION, REFERENCE = "harmless wording", "semantic error", "genuine omission", "unresolved reference question"

# arm pairs (reference, prediction) -> (class, note). Anything not listed is reported as unclassified.
ARM_PAIRS = {
    ("esomeprazole", "esomeprazole treatment group"): (HARMLESS, "word 'treatment group' added"),
    ("placebo", "placebo patients"): (HARMLESS, "word 'patients' added"),
    ("ulipristal acetate 10 mg", "10 mg of ulipristal acetate"): (HARMLESS, "same regimen, word order"),
    ("new disposable rhGH injection pen", "new disposable pen"): (HARMLESS, "device qualifier 'rhGH injection' dropped; same device"),
    ("saxagliptin + metformin", "saxagliptin + metformin"): (HARMLESS, "identical after normalising spaces or characters"),
    ("glipizide + metformin", "glipizide + metformin"): (HARMLESS, "identical after normalising spaces or characters"),
    ("standard care", "standard group"): (SEMANTIC, "generic group label; needs registry resolution to the standard-care arm"),
    ("high-dose aspirin", "high-dose"): (SEMANTIC, "drug name missing; needs arm resolution"),
    ("double-dose clopidogrel", "double-dose group"): (SEMANTIC, "drug name missing; needs arm resolution"),
    ("standard-dose clopidogrel", "standard-dose group"): (SEMANTIC, "drug name missing; needs arm resolution"),
    ("adalimumab retreatment", "adalimumab"): (SEMANTIC, "regimen or phase 'retreatment' lost"),
    ("adalimumab with MTX", "adalimumab"): (SEMANTIC, "'with MTX' lost from the group name"),
    ("teriparatide 20 microg/day", "teriparatide"): (SEMANTIC, "dose lost; check whether the sentence states it"),
    ("tadalafil 5mg", "tadalafil"): (SEMANTIC, "dose lost; check whether the sentence states it"),
    ("esomeprazole and placebo", None): (SEMANTIC, "combined-group statement left without an arm"),
}
POPULATION_PAIRS = {
    ("patients with obstructive CAD", "those with obstructive CAD"): (HARMLESS, "'patients' replaced by 'those'"),
    ("patients with MTX", "with MTX"): (HARMLESS, "'patients' dropped"),
}
# missed reference statements: (case suffix, kind, term fragment, arm fragment) -> (class, how the output looked, note, status)
MISSES = {
    ("23999452", "severe hypoglycaemic"): (SEMANTIC, "emitted as 'severe episodes' (same numbers)", "term lacks 'hypoglycaemic'; the quoted sentence names hypoglycaemic episodes earlier", "not adjudicated"),
    ("24574355", "cancer event"): (OMISSION, "not emitted, not rejected", "953 of 12537 developed a cancer event; no statement produced", "not adjudicated"),
    ("21993710", "death"): (OMISSION, "emitted without a count, rejected by the guard (no_number)", "number words ('ten vs three') and 'all-cause deaths; 19 vs 20' were not turned into counts", "not adjudicated"),
    ("23638466", "hypoglycaemia"): (OMISSION, "emitted, rejected by the guard (order_does_not_match or count_not_in_quote)", "'vs' ordering inside brackets; the guard is the likely cause", "not adjudicated"),
    ("24397584", "multiple hypoglycemic"): (SEMANTIC, "emitted as 'hypoglycemia' 124 (75%)", "drops 'multiple': recurrence information lost, and the number now reads as 124 patients with hypoglycemia", "not adjudicated"),
    ("25414932", "confirmed hypoglycemia"): (REFERENCE, "not emitted", "owner flagged the two-study reading; reference interpretation unresolved", "reference disputed by owner (flagged before the run)"),
    ("23246022", "death"): (OMISSION, "emitted, rejected by the guard (order_does_not_match)", "heart-failure deaths named after the event; guard order check", "not adjudicated"),
    ("22296076", "Moderate-to-severe"): (SEMANTIC, "emitted as 'hot flashes' (same percents)", "severity restriction 'moderate-to-severe' dropped; leuprolide dose absent", "not adjudicated"),
    ("21118739", "injection-site"): (OMISSION, "not emitted by reader A (reader B emitted them)", "owner flagged the unit: 3 + 5 = 8 events, so these may be event counts, not subject counts", "reference flagged by owner; counts 3 and 5 unchanged either way"),
}
EXTRA_FALSE_POSITIVES = {
    "42508308": "case-control abstract: the 137 selected cases are not safety incidence (reference: no statement)",
    "24457604": "gonadotrophin elevation in the placebo group; reference holds no safety statement (efficacy abstract)",
}


def normal(text):
    return " ".join(str(text).lower().replace(" ", " ").replace("＋", "+").split()) if text is not None else None


def sentence_text(case, number):
    spans = safety_sentence_spans(case["abstract"])
    if number is None or not 1 <= number <= len(spans):
        return ""
    a, b = spans[number - 1]
    return case["abstract"][a:b].strip()


def miss_info(case_id, gold):
    for (suffix, fragment), info in MISSES.items():
        if case_id.endswith(suffix) and fragment.lower() in f"{gold.kind} {gold.term or ''}".lower():
            return info
    return (OMISSION, "not emitted", "unclassified", "not adjudicated")


def main():
    data = load_items(FOLDER)
    items = data if isinstance(data, list) else data[0]
    outputs = json.loads((FOLDER / "run" / "outputs_reader_a.json").read_text(encoding="utf-8"))
    rows = []
    unique = {}
    counts = {"reference_target": 0, "fully_correct": 0, "matched": 0, "missed": 0, "extra_predictions": 0}
    abstract_groups = {"all": len(items), "strict": 0, "no_rows": 0, "non_target_only": 0, "with_target": 0, "strict_with_target": 0,
                       "strict_no_target": 0, "strict_non_target_only": 0}
    for item in items:
        case, reference = item["case"], item["reference"]
        case_id = case["case_id"]
        target = [s for s in reference.statements if s.attribution == "target"]
        others = [s for s in reference.statements if s.attribution != "target"]
        strict = case["strict_holdout"]
        abstract_groups["strict"] += strict
        if not reference.statements:
            abstract_groups["no_rows"] += 1
        elif not target:
            abstract_groups["non_target_only"] += 1
            abstract_groups["strict_non_target_only"] += strict
        else:
            abstract_groups["with_target"] += 1
            abstract_groups["strict_with_target"] += strict
        if strict and not target:
            abstract_groups["strict_no_target"] += 1
        predicted = [ModelSafetyStatement(**s) for s in outputs[case_id]["reading"]["statements"]]
        pairs = pair_statements(target, predicted)
        counts["reference_target"] += len(target)
        counts["matched"] += len(pairs)
        for gi, gold in enumerate(target):
            key = (case_id, gi)
            label = f"{gold.kind} {gold.term or ''} | {gold.arm} | count {gold.count} | percent {gold.percent}"
            sentence = sentence_text(case, gold.sentence)
            if gi not in pairs:
                counts["missed"] += 1
                klass, how, note, status = miss_info(case_id, gold)
                rows.append([case_id, gold.sentence, "missed reference statement", label, how, klass, note, sentence, status])
                unique.setdefault(key, set()).add(klass)
                continue
            statement = predicted[pairs[gi]]
            wrong = [f for f in FIELDS if (f != "event_scope" or gold.kind == "event") and not field_correct(gold, statement, f, canonical=True)]
            predicted_label = f"{statement.kind} {statement.term or ''} | {statement.arm} | count {statement.count} | percent {statement.percent}"
            if not wrong:
                counts["fully_correct"] += 1
            for field in wrong:
                g, p = getattr(gold, field), getattr(statement, field)
                klass, note, status = SEMANTIC, "", "not adjudicated"
                if field == "arm":
                    found = ARM_PAIRS.get((g, p)) or ARM_PAIRS.get((g, normal(p)))
                    klass, note = found if found else (SEMANTIC, "unclassified arm difference")
                elif field == "population":
                    found = POPULATION_PAIRS.get((g, p))
                    klass, note = found if found else (SEMANTIC, "unclassified population difference")
                elif field == "detail_level":
                    note = "reference rule 2 says total/component; the reader returned 'unspecified' (possible contract mismatch, see ledger causes)"
                    status = "open: reference and prompt may disagree"
                elif field == "cause":
                    klass, note = REFERENCE, "reference cause comes from another sentence (explicit primary-outcome reference S4)"
                    status = "open: cross-sentence evidence"
                elif field == "all_cause":
                    note = "reference all-cause = true with evidence S11; reader said false"
                rows.append([case_id, gold.sentence, f"field wrong: {field}", f"{label} | {field}={g}", f"{predicted_label} | {field}={p}", klass, note, sentence, status])
                unique.setdefault(key, set()).add(klass)
        used = set(pairs.values())
        for si, statement in enumerate(predicted):
            if si in used:
                continue
            counts["extra_predictions"] += 1
            label = f"{statement.kind} {statement.term or ''} | {statement.arm} | count {statement.count} | percent {statement.percent}"
            suffix = case_id.split("-")[-1]
            if suffix in EXTRA_FALSE_POSITIVES:
                rows.append([case_id, statement.sentence, "unmatched prediction", "(no reference statement)", label, "false positive", EXTRA_FALSE_POSITIVES[suffix], sentence_text(case, statement.sentence), "not adjudicated"])
            else:
                rows.append([case_id, statement.sentence, "unmatched prediction", "(paired with a missed reference statement by value)", label, "near match to a missed statement", "counted as a missed target and as an extra prediction by the frozen scorer", sentence_text(case, statement.sentence), "see the missed row"])
    classes = {}
    for key, kinds in unique.items():
        for kind in kinds:
            classes[kind] = classes.get(kind, 0) + 1
    problem_statements = len(unique)
    summary = {"counts": counts, "abstracts": abstract_groups, "unique_reference_statements_with_a_problem": problem_statements,
               "unique_statements_by_class_overlap_allowed": classes,
               "statements_with_only_harmless_wording": sum(1 for kinds in unique.values() if kinds == {HARMLESS})}
    out = Path("docs")
    with open(out / "SAFETY_V13_ERROR_ANALYSIS.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["case_id", "sentence", "error_type", "reference", "prediction", "class", "note_and_evidence", "supporting_sentence", "adjudication_status"])
        writer.writerows(rows)
    (out / "SAFETY_V13_ERROR_ANALYSIS_SUMMARY.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print("rows", len(rows))


if __name__ == "__main__":
    main()
