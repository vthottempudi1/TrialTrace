"""Supplementary v8 result: re-read only the cases where every reader timed out, then rescore. The primary run is untouched."""
import json
from pathlib import Path

from evals import run_safety_v4 as v4
from evals.run_safety_v7 import load_items
from evals.run_safety_v7_main import POLICIES, variants, write_json
from trialtrace.config import Settings
from trialtrace.parse.pubmed_parser import Paper
from trialtrace.safety.safety_assist import comparison_for_report
from trialtrace.safety.safety_ensemble import read_with_ensemble
from trialtrace.safety.safety_identity import check_reading_identity

FOLDER = Path("evals/safety_v8")


def main():
    data = load_items(FOLDER)
    outputs = {n: json.loads((FOLDER / "run" / f"outputs_{n}.json").read_text(encoding="utf-8")) for n in POLICIES}
    redone = []
    for item in data:
        case, safety = item["case"], item["safety"]
        if outputs["ensemble"][case["case_id"]]["reading"]["status"] != "failed":
            continue
        paper = Paper(pmid=case["pmid"], title=case["title"], abstract=case["abstract"])
        merged, parts = read_with_ensemble(paper, Settings(), target_nct_id=case["nct_id"])
        for name, raw in variants(parts, merged).items():
            checked = check_reading_identity(raw, case["abstract"], safety, case["registry_title"])
            outputs[name][case["case_id"]] = {"case_id": case["case_id"], "source_reading": raw.model_dump(mode="json"),
                "reading": checked.model_dump(mode="json"), "helpers": {},
                "comparisons": [comparison_for_report(s, safety).model_dump(mode="json") for s in checked.statements]}
        redone.append(case["case_id"])
    out = FOLDER / "run_supplement"
    out.mkdir(exist_ok=True)
    results = {n: v4.score_sets(data, outputs[n]) for n in POLICIES}
    write_json(out / "scores.json", {"re_read_cases": redone, **results})
    for n in POLICIES:
        write_json(out / f"outputs_{n}.json", outputs[n])
    print("re-read:", redone)


if __name__ == "__main__":
    v4.items = load_items
    main()
