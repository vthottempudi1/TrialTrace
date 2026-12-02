"""Analysis only: which checks block verification, and would the window check alone have blocked the statement anyway?

  python -m evals.analyze_safety_v14_blockers

The product stops at the FIRST failing check, so one reason code hides the others. This lists, independently for every reader statement:
the actual first blocker, and the checks that can be evaluated without the arm resolution: grade, treatment-related, cause, missing denominator and the window check."""
import collections
import json

from evals.safety_v14_real import REAL, load_cases
from trialtrace.safety.safety_window import check_window

ARM_STEP = {"group_name_unresolved", "group_outside_quote", "group_not_stated", "event_name_unresolved", "event_multiple_rows"}


def main():
    cases = load_cases()
    rows = []
    for case_id, case in cases.items():
        out = json.loads((REAL / "run" / f"{case_id}.json").read_text(encoding="utf-8"))
        for index, comparison in enumerate(out["comparisons"]):
            statement = out["reading"]["statements"][index]
            window = check_window(comparison["quote"]["text"], case["safety"].time_frame)
            side = []
            if statement.get("grade"):
                side.append("grade")
            if statement.get("treatment_related"):
                side.append("treatment_related")
            if statement.get("cause"):
                side.append("cause")
            if statement.get("denominator") is None:
                side.append("paper_denominator_missing")
            rows.append({"case_id": case_id, "set": case["set"], "index": index, "kind": statement["kind"], "term": statement.get("term"),
                         "actual": comparison["reason_code"], "side_blockers": side, "window": window.code, "paper_windows": window.paper_days,
                         "registry_days": window.registry_days, "time_frame": case["safety"].time_frame})
    (REAL / "analysis" / "blockers.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    print("statements", len(rows))
    print("window verdict (independent of arm resolution):", dict(collections.Counter(r["window"] for r in rows)))
    clean = [r for r in rows if not r["side_blockers"]]
    print("no grade / treatment-related / cause / missing denominator:", len(clean), "of", len(rows))
    print("  of those, window verdict:", dict(collections.Counter(r["window"] for r in clean)))
    print("  of those, actual first blocker:", dict(collections.Counter(r["actual"] for r in clean)))
    ok = [r for r in clean if r["window"] == "window_compatible"]
    print("  clean AND window compatible:", len(ok), [(r["case_id"], r["term"], r["actual"]) for r in ok])
    differs = [r for r in clean if r["window"] == "window_differs"]
    print("  clean but window differs:", len(differs))


if __name__ == "__main__":
    main()
