"""Replay saved A answers through the current code (no model calls) and list claims moved to unresolved by the phase rule.
Shows valid target claims lost through abstention and wrong claims removed. Development evidence only."""
import json
from pathlib import Path

from evals.fewshot_dev import amended_reference
from evals.fewshot_dev2 import synthetic_items
from evals.fewshot_split import load
from evals.safety_v4_reference import ReferenceCase, pair_statements
from trialtrace.safety.safety_llm import reading_from_answer


def saved_texts():
    out = {}
    for folder in ("evals/fewshot_dev/run/A", "evals/fewshot_dev/dev2/run/A"):
        for path in Path(folder).glob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["llm"]["status"] == "ok":
                out[data["case_id"]] = data["llm"]["text"]
    return out


def main():
    texts = saved_texts()
    items = {i["case"]["case_id"]: i for i in load()}
    rows, scanned = [], 0
    for case_id, text in texts.items():
        if case_id not in items:
            continue
        item = items[case_id]
        case = item["case"]
        reading = reading_from_answer(case["pmid"], case["abstract"], text, target_nct_id=case["nct_id"])
        scanned += 1
        moved = [s for s in reading.non_target if s.attribution_reason == "trial_phase_unverified"]
        if not moved:
            continue
        labels = ReferenceCase(**amended_reference(item)).statements
        pairs = pair_statements(labels, moved)
        for gi, si in pairs.items():
            rows.append((case_id, labels[gi].attribution, moved[si].sentence, moved[si].kind, moved[si].term, moved[si].arm))
        for si, s in enumerate(moved):
            if si not in set(pairs.values()):
                rows.append((case_id, "no label", s.sentence, s.kind, s.term, s.arm))
    print("abstracts replayed:", scanned)
    print("claims moved to unresolved by the phase rule:", len(rows))
    for row in rows:
        print("  ", row)
    lost = sum(r[1] == "target" for r in rows)
    print("valid target claims lost:", lost, "| non-target labelled claims removed:", sum(r[1] in ("other", "pooled", "unresolved") for r in rows),
          "| unlabelled:", sum(r[1] == "no label" for r in rows))


if __name__ == "__main__":
    main()
