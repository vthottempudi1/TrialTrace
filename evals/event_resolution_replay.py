"""DEVELOPMENT replay: event-name resolution old versus new on saved reader A answers (no model call).

    python -m evals.event_resolution_replay [evals/safety_v13 evals/safety_v12 ...]

Lists every event statement whose resolution changed, so each change can be judged correct or incorrect by a person.
v10-v13 are development data now: this is not an evaluation and changes no frozen score."""
import json
import sys
from pathlib import Path

from evals.run_safety_v7 import load_items
from trialtrace.safety.safety_compare import compare_statement, find_event_rows, resolve_event_rows, SafetyComparison
from trialtrace.safety.safety_llm import reading_from_answer


def main(folder):
    path = Path(folder)
    data = load_items(path, check_lock=False)
    items = data if isinstance(data, list) else data[0]
    saved = json.loads((path / "run" / "outputs_reader_a.json").read_text(encoding="utf-8"))
    tally = {"both_resolved_same": 0, "both_unresolved": 0, "old_resolved_new_unresolved": 0, "old_unresolved_new_resolved": 0, "other_change": 0}
    changes = []
    for item in items:
        case, safety = item["case"], item["safety"]
        reading = reading_from_answer(case["pmid"], case["abstract"], saved[case["case_id"]]["reading"]["llm"]["text"], target_nct_id=case["nct_id"])
        for s in reading.statements:
            if s.kind != "event" or not s.term:
                continue
            old_rows = [r.term for r in find_event_rows(s.term, safety.events)]
            probe = SafetyComparison(category="unknown", reason="", kind=s.kind, term=s.term)
            new_rows = [r.term for r in resolve_event_rows(s, safety, probe)]
            if old_rows and old_rows == new_rows:
                tally["both_resolved_same"] += 1
            elif not old_rows and not new_rows:
                tally["both_unresolved"] += 1
            else:
                key = "old_resolved_new_unresolved" if old_rows and not new_rows else "old_unresolved_new_resolved" if new_rows and not old_rows else "other_change"
                tally[key] += 1
                changes.append((key, case["case_id"], s.term, s.arm, old_rows, new_rows, probe.event_resolution["source_restrictions"], probe.event_resolution["reason"][:160]))
    print(folder, tally)
    for change in changes:
        print("  ", change)


if __name__ == "__main__":
    for name in sys.argv[1:] or ["evals/safety_v13"]:
        main(name)
