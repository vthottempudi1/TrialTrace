"""DEVELOPMENT replay: which of the frozen v13 reader A rejected statements the guard fixes recover, and whether anything NEW passes.

    python -m evals.guard_recovery_replay [evals/safety_v13 evals/safety_v12 ...]

Re-checks the saved model answers with the current code (no model call). v13 is development data; the frozen v13 scores never change."""
import json
from pathlib import Path

from evals.run_safety_v7 import load_items
from evals.safety_v4_reference import FIELDS, field_correct, pair_statements
from trialtrace.safety.safety_llm import reading_from_answer

import sys


def key(s):
    return (s["kind"], s["term"], s["arm"], s["count"], s["percent"], s["denominator"], s["detail_level"], s["cause"], s["all_cause"])


def main(folder):
    FOLDER = Path(folder)
    data = load_items(FOLDER, check_lock=False)           # code changed on purpose after the frozen run
    items = data if isinstance(data, list) else data[0]
    saved = json.loads((FOLDER / "run" / "outputs_reader_a.json").read_text(encoding="utf-8"))
    recovered, removed, still_rejected = [], [], []
    for item in items:
        case, reference = item["case"], item["reference"]
        old = saved[case["case_id"]]["reading"]
        reading = reading_from_answer(case["pmid"], case["abstract"], old["llm"]["text"], target_nct_id=case["nct_id"])
        before = [key(s) for s in old["statements"]]
        after = [(key(s.model_dump()), s) for s in reading.statements]
        for k, s in after:
            if k not in before:
                recovered.append((case["case_id"], s, reference))
        for k in before:
            if k not in [a for a, _ in after]:
                removed.append((case["case_id"], k))
        for s in reading.rejected:
            still_rejected.append((case["case_id"], s.error_code, s.kind, s.term, s.arm, s.count, s.percent))
    print("previously accepted statements that no longer pass:", len(removed), removed)
    print("newly accepted statements:", len(recovered))
    for case_id, s, reference in recovered:
        target = [t for t in reference.statements if t.attribution == "target"]
        pairs = pair_statements(target, [s])
        if not pairs:
            print(" ", case_id, s.kind, s.term, s.arm, s.count, s.percent, "-> NO MATCHING REFERENCE STATEMENT")
            continue
        gi = next(iter(pairs))
        wrong = [f for f in FIELDS if (f != "event_scope" or target[gi].kind == "event") and not field_correct(target[gi], s, f, canonical=True)]
        print(" ", case_id, s.kind, s.term, s.arm, s.count, s.percent, "-> matches a reference statement; wrong fields:", wrong or "none")
    print("still rejected:", len(still_rejected))
    for row in still_rejected:
        print(" ", row)


if __name__ == "__main__":
    for name in sys.argv[1:] or ["evals/safety_v13"]:
        print("=====", name)
        main(name)
