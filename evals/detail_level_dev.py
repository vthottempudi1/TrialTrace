"""DEVELOPMENT test of the detail-level contract prompt (total / component with a parent / unspecified).

    python -m evals.detail_level_dev run      # reader A, new prompt, v13 (all abstracts) and v10-v12 (abstracts with target statements); model calls, resumable
    python -m evals.detail_level_dev score    # new prompt against the saved frozen reader A answers, by detail level and by field

v10-v13 shaped the contract, so this is development evidence only, never a fresh evaluation and never a replacement for the frozen scores.
The disputed v13 rows (leukaemia or myelodysplasia) are reported on their own."""
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evals.fewshot_dev import amended_reference
from evals.run_safety_v7 import load_items
from evals.safety_v4_reference import FIELDS, ReferenceCase, field_correct, pair_statements
from trialtrace.config import Settings
from trialtrace.llm import call_llm
from trialtrace.safety.safety_ensemble import reader_settings_for
from trialtrace.safety.safety_llm import SAFETY_PROMPT, ModelSafetyStatement, reading_from_answer, with_safety_timeout

OUT = Path("evals/detail_dev")
MODEL = "gpt-6.1-sol"
SETS = ["v13", "v12", "v11", "v10"]
DISPUTED_TERMS = ("leukaemia or myelodysplasia",)       # reference total, contract says a list alone is not a class: owner adjudication pending


def sets_items(name):
    data = load_items(Path(f"evals/safety_{name}"), check_lock=False)
    items = data if isinstance(data, list) else data[0]
    if name != "v13":
        items = [i for i in items if any(s.attribution == "target" for s in i["reference"].statements)]
    return items


def run():
    settings = with_safety_timeout(reader_settings_for(Settings(), MODEL))
    jobs = [(name, item) for name in SETS for item in sets_items(name)]

    def one(job):
        name, item = job
        case = item["case"]
        path = OUT / "run" / name / f"{case['case_id']}.json"
        if path.exists():
            return case["case_id"]
        path.parent.mkdir(parents=True, exist_ok=True)
        prompt = f"Target study registry ID: {case['nct_id']}\n\n" + SAFETY_PROMPT.format(abstract=case["abstract"])
        result = call_llm(prompt, settings)
        path.write_text(json.dumps({"case_id": case["case_id"], "llm": result.model_dump(mode="json")}, ensure_ascii=False), encoding="utf-8")
        return case["case_id"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        for done in pool.map(one, jobs):
            print(done, flush=True)


def tally_set(name, which, amended=False):
    saved_old = json.loads(Path(f"evals/safety_{name}/run/outputs_reader_a.json").read_text(encoding="utf-8"))
    out = {"targets": 0, "predictions": 0, "matches": 0, "fully_correct": 0, "detail_wrong": 0, "field_wrong": Counter(), "event_detail": Counter(),
           "false_total_or_component": 0, "disputed": Counter(), "failures": 0}
    for item in sets_items(name):
        case = item["case"]
        row = item["reference"].model_dump()
        if amended:
            row = amended_reference({"set": name, "case": case, "reference": row})
        target = [s for s in ReferenceCase(**row).statements if s.attribution == "target"]
        out["targets"] += len(target)
        if which == "old":
            predicted = [ModelSafetyStatement(**s) for s in saved_old[case["case_id"]]["reading"]["statements"]]
        else:
            path = OUT / "run" / name / f"{case['case_id']}.json"
            llm = json.loads(path.read_text(encoding="utf-8"))["llm"]
            if llm["status"] != "ok":
                out["failures"] += 1
                continue
            predicted = reading_from_answer(case["pmid"], case["abstract"], llm["text"], target_nct_id=case["nct_id"]).statements
        out["predictions"] += len(predicted)
        pairs = pair_statements(target, predicted)
        out["matches"] += len(pairs)
        for gi, si in pairs.items():
            gold, found = target[gi], predicted[si]
            wrong = [f for f in FIELDS if (f != "event_scope" or gold.kind == "event") and not field_correct(gold, found, f, canonical=True)]
            out["fully_correct"] += not wrong
            for f in wrong:
                out["field_wrong"][f] += 1
            if gold.kind == "event":
                out["event_detail"][(gold.detail_level, found.detail_level)] += 1
                if gold.detail_level == "unspecified" and found.detail_level != "unspecified":
                    out["false_total_or_component"] += 1
                if (gold.term or "").lower() in DISPUTED_TERMS:
                    out["disputed"][(gold.detail_level, found.detail_level)] += 1
    return out


def score():
    report = {}
    for name in SETS:
        report[name] = {"old": tally_set(name, "old"), "new": tally_set(name, "new"),
                        "old_amended_refs": tally_set(name, "old", True), "new_amended_refs": tally_set(name, "new", True)}
    for name, both in report.items():
        for which in ("old", "new", "old_amended_refs", "new_amended_refs"):
            r = both[which]
            print(name, which, {k: (dict(v) if isinstance(v, Counter) else v) for k, v in r.items()})
    def plain(value):
        if isinstance(value, dict):
            return {str(k): plain(v) for k, v in value.items()}
        return value
    flat = json.dumps(plain(report), indent=1)
    (OUT / "report.json").write_text(flat, encoding="utf-8")


if __name__ == "__main__":
    {"run": run, "score": score}[sys.argv[1]]()
