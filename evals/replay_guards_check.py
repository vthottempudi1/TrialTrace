"""Replay saved model answers through the current guards (no model calls). Development evidence only.
Compares COMPLETE records: status, error code, every statement and every rejected statement with all fields."""
import glob
import json
import sys
from collections import Counter

from trialtrace.safety.safety_llm import reading_from_answer

IGNORE = {"llm", "validation_notes"}


DEFAULTS = {"attribution": "target", "attribution_reason": None}      # fields added after the old answers were saved


def record(statement):
    data = {k: v for k, v in statement.items() if k not in IGNORE}
    for key, value in DEFAULTS.items():
        data.setdefault(key, value)
    return json.dumps(data, sort_keys=True, ensure_ascii=False)


def replay(version, reader="reader_a"):
    cases = {}
    for path in glob.glob(f"evals/safety_{version}/naturalistic/*/cases.json"):
        for case in json.load(open(path, encoding="utf-8")):
            cases[case["case_id"]] = case
    outputs = json.load(open(f"evals/safety_{version}/run/outputs_{reader}.json", encoding="utf-8"))
    changes = []
    for case_id, row in outputs.items():
        old = row["reading"]
        text = (old.get("llm") or {}).get("text")
        if not text:
            continue
        case = cases[case_id]
        new = reading_from_answer(case["pmid"], case["abstract"], text, target_nct_id=case["nct_id"]).model_dump(mode="json")
        parts = {}
        for name in ("statements", "rejected", "non_target"):
            before, after = Counter(record(s) for s in old.get(name, [])), Counter(record(s) for s in new[name])
            parts[name] = (list((before - after).elements()), list((after - before).elements()))
        head = (old["status"], old.get("error_code")) != (new["status"], new.get("error_code"))
        if head or any(a or b for a, b in parts.values()):
            changes.append((case_id, (old["status"], old.get("error_code")), (new["status"], new.get("error_code")), parts))
    return changes


if __name__ == "__main__":
    for version in sys.argv[1:]:
        changes = replay(version)
        print(version, "cases with any change:", len(changes))
        for case_id, old_head, new_head, parts in changes:
            print(" ", case_id, old_head, "->", new_head)
            for name, (gone, added) in parts.items():
                for kind, items in (("only before", gone), ("only after", added)):
                    for item in items:
                        data = json.loads(item)
                        print("    ", name, kind, {k: data.get(k) for k in ("sentence", "kind", "term", "arm", "count", "percent", "population", "measure", "error_code")})
