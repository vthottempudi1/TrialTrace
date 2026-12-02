"""Development measurement of the denominator-inheritance guard on the v14 reader outputs (the same data the 23 omissions came from, so this is a development check).

  python -m evals.analyze_safety_v14_denominators"""
import collections
import copy
import json

from evals import score_safety_v4
from evals.safety_denominator_inherit_dev1 import inherit_denominators
from evals.safety_semantic_scoring import semantic_scoring
from evals.safety_v14_dev1 import ACCEPT_ALIAS, ALL_PARTICIPANTS, DETAIL_AMEND, FORMER_DETAIL_AMEND, amended, context_accepted, detail_mismatch_rows, dev_pairing, with_detail
from evals.safety_v14_real import REAL, build_references, load_cases
from evals.safety_v4_reference import SCORING
from trialtrace.safety.safety_baseline import safety_sentence_spans
from trialtrace.safety.safety_llm import ModelSafetyStatement


def main():
    cases = load_cases()
    references, _ = build_references(cases)
    rows = json.loads((REAL / "analysis" / "arm_mismatches.json").read_text(encoding="utf-8"))
    outputs = {c: json.loads((REAL / "run" / f"{c}.json").read_text(encoding="utf-8")) for c in cases}
    changed = copy.deepcopy(outputs)
    log, applied = [], 0
    for case_id, out in changed.items():
        abstract = cases[case_id]["abstract"]
        spans = safety_sentence_spans(abstract)
        statements = [ModelSafetyStatement(**s) for s in out["reading"]["statements"]]
        by_sentence = collections.defaultdict(list)
        for index, statement in enumerate(statements):
            by_sentence[statement.sentence].append(index)
        for sentence_number, indexes in by_sentence.items():
            start, end = spans[sentence_number - 1]
            found = inherit_denominators(abstract[start:end], [statements[i] for i in indexes])
            for item in found:
                real_index = indexes[item.index]
                out["reading"]["statements"][real_index]["denominator"] = item.denominator
                applied += 1
                log.append({"case_id": case_id, "sentence": sentence_number, "term": statements[real_index].term, "arm": statements[real_index].arm, "inherited": item.denominator,
                            "anchor": item.anchor, "between": item.between})
    (REAL / "analysis" / "denominator_inheritance.json").write_text(json.dumps(log, indent=1, ensure_ascii=False), encoding="utf-8")
    SCORING["canonical"] = True
    refs = amended(references, rows, ACCEPT_ALIAS + context_accepted(cases, references, rows), ALL_PARTICIPANTS)
    print("denominators inherited:", applied)
    detail_rows = detail_mismatch_rows(cases, refs, outputs)
    refs_detail = with_detail(refs, detail_rows, DETAIL_AMEND)
    refs_detail_former = with_detail(refs, detail_rows, FORMER_DETAIL_AMEND)
    for name, data, use in (("arms+context rules only", outputs, refs), ("+ denominator guard", changed, refs), ("+ detail amendments", outputs, refs_detail),
                            ("+ guard + detail amendments (revised)", changed, refs_detail), ("previous configuration (8 amendments)", changed, refs_detail_former)):
        items = [{"case": cases[c], "reference": use[c]} for c in cases]
        with semantic_scoring(True), dev_pairing(True):
            counts = score_safety_v4.score(items, data)
        f = counts["fields"]
        print(f"{name:30s} denominator {f['denominator']['correct']}/{f['denominator']['total']} detail {f['detail_level']['correct']}/{f['detail_level']['total']} all_fields {counts['all_fields_correct']}/{counts['target_labels']}")
    wrong = []
    for entry in log:
        gold = [s for s in references[entry["case_id"]].statements if s.sentence == entry["sentence"] and s.term == entry["term"] and s.attribution == "target"]
        if not any(g.denominator == entry["inherited"] for g in gold):
            wrong.append(entry)
    print("inherited values that no gold statement of that item shares:", len(wrong))
    for entry in wrong:
        print("  ", entry["case_id"], entry["sentence"], entry["term"], entry["arm"], entry["inherited"])


if __name__ == "__main__":
    main()
