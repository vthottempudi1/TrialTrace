"""Analysis only: the development window logic (safety_window_dev1) beside the frozen window check, on the v14 real run and the synthetic cases. No model call.

  python -m evals.analyze_safety_v14_windows"""
import collections
import json

from evals.safety_v14_real import REAL, load_cases
from evals.safety_window_dev1 import check_window_dev, registry_window_dev
from trialtrace.safety.safety_baseline import safety_sentence_spans
from trialtrace.safety.safety_window import check_window


def sentences_of(abstract):
    return [abstract[a:b].strip() for a, b in safety_sentence_spans(abstract)]


def main():
    cases = load_cases()
    registry_rows, statement_rows = [], []
    seen = set()
    for case_id, case in cases.items():
        out = json.loads((REAL / "run" / f"{case_id}.json").read_text(encoding="utf-8"))
        if not out["comparisons"]:
            continue
        frame = case["safety"].time_frame
        if case_id not in seen:
            seen.add(case_id)
            window = registry_window_dev(frame)
            registry_rows.append({"case_id": case_id, "set": case["set"], "time_frame": frame, "frozen": check_window("x", frame).code, "dev_code": window.code, "dev_days": window.days})
        sentences = sentences_of(case["abstract"])
        for index, comparison in enumerate(out["comparisons"]):
            frozen = check_window(comparison["quote"]["text"], frame)
            dev = check_window_dev(sentences, comparison["sentence"], frame)
            statement_rows.append({"case_id": case_id, "set": case["set"], "term": comparison["term"], "sentence": comparison["sentence"], "frozen": frozen.code, "dev": dev.code,
                                   "paper": [(w.days, w.code, w.source) for w in dev.paper], "registry": [dev.registry.days, dev.registry.code, dev.registry.source[:120]] if dev.registry else None})
    (REAL / "analysis" / "window_dev1.json").write_text(json.dumps({"registry": registry_rows, "statements": statement_rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    print("registry time frames (cases with statements):", len(registry_rows))
    print("  frozen:", dict(collections.Counter(r["frozen"] for r in registry_rows)))
    print("  dev   :", dict(collections.Counter(r["dev_code"] for r in registry_rows)))
    print("statements:", len(statement_rows))
    print("  frozen window code:", dict(collections.Counter(r["frozen"] for r in statement_rows)))
    print("  dev window code   :", dict(collections.Counter(r["dev"] for r in statement_rows)))
    for r in statement_rows:
        if r["dev"] in ("window_compatible", "window_differs") or r["dev"] == "paper_window_ambiguous":
            print("  ", r["dev"], r["case_id"], r["term"], "paper", r["paper"], "registry", r["registry"])
    for r in registry_rows:
        print("   REG", r["case_id"].split("-")[0], r["dev_code"], r["dev_days"], "|", (r["time_frame"] or "NONE")[:90].replace(chr(10), " "))
    print("cases with a paper window found anywhere:", len({r["case_id"] for r in statement_rows if r["paper"]}))


if __name__ == "__main__":
    main()
