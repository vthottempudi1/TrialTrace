"""DEVELOPMENT replay of the saved v13 reader A answers through the arm-resolution code. No model calls, no label changes.

    python -m evals.arm_resolution_replay

v13 is development data now: this is not a fresh evaluation and never replaces the frozen v13 scores."""
import json
from collections import Counter
from pathlib import Path

from evals.run_safety_v7 import load_items
from trialtrace.safety.safety_compare import compare_statement
from trialtrace.safety.safety_llm import reading_from_answer

FOLDER = Path("evals/safety_v13")


def main():
    data = load_items(FOLDER, check_lock=False)   # code changed on purpose after the frozen run
    items = data if isinstance(data, list) else data[0]
    saved = json.loads((FOLDER / "run" / "outputs_reader_a.json").read_text(encoding="utf-8"))
    before, after, lines, same_statements = Counter(), Counter(), [], True
    for item in items:
        case, safety = item["case"], item["safety"]
        old = saved[case["case_id"]]
        reading = reading_from_answer(case["pmid"], case["abstract"], old["reading"]["llm"]["text"], target_nct_id=case["nct_id"])
        if len(reading.statements) != len(old["reading"]["statements"]):
            same_statements = False
        for statement, previous in zip(reading.statements, old["comparisons"]):
            now = compare_statement(statement, safety)
            before[(previous["category"], previous["reason_code"])] += 1
            after[(now.category, now.reason_code)] += 1
            resolution = now.arm_resolution or {}
            lines.append((case["case_id"], statement.arm, previous["reason_code"], now.category, now.reason_code, now.registry_arm,
                          resolution.get("basis"), resolution.get("evidence_sentences"), resolution.get("reason", "")[:110]))
    print("same accepted statements as the frozen run:", same_statements)
    print("BEFORE", dict(before))
    print("AFTER ", dict(after))
    print()
    for line in lines:
        if line[2] != line[4] or line[3] in ("safety_consistent", "safety_number_differs"):
            print(" | ".join(str(x) for x in line))


if __name__ == "__main__":
    main()
