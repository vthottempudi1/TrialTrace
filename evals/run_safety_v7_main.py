"""Safety v7: extend, freeze and run the reader ensemble once, then score every policy from the same calls.

Labels are written by a language model and are NOT human-reviewed. Nothing here claims otherwise.
"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg

from evals import prepare_safety_v2 as legacy
from evals import run_safety_v4 as v4
from evals.prepare_safety_v4 import write_trial
from evals.safety_v4_reference import SCORING
from evals.run_safety_v7 import load_items
from trialtrace.config import Settings
from trialtrace.parse.pubmed_parser import Paper
from trialtrace.safety.safety_assist import comparison_for_report
from trialtrace.safety.safety_ensemble import (ENSEMBLE_VERSION, JUDGE_MODEL, MODELS, pair_statements,
                                               read_with_ensemble)
from trialtrace.safety.safety_identity import check_reading_identity
from trialtrace.safety.safety_llm import ModelSafetyReading

FOLDER = Path("evals/safety_v7")
WORKERS = 6
POLICIES = ("reader_a", "reader_b", "ensemble", "union_no_judge", "intersection")   # "ensemble" is the primary policy


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def target_total(data):
    return sum(st.attribution == "target" for item in v4.strict(data) for st in item["reference"].statements)


def extend_with(folder, ncts):
    """Add trials from a new acquisition to the prepared set, before labelling them. Same rules as v4.extend."""
    if (folder / "freeze.json").exists() or (folder / "model_run_started.json").exists():
        raise ValueError("Cannot extend a frozen or started evaluation")
    manifest = v4.read_json(folder / "manifest.json")
    with psycopg.connect(Settings().database_url) as conn:
        pool, _, _ = legacy.pool_from_database(conn)
    added_cases, added = [], []
    for nct in ncts:
        if nct in manifest["selected_trials"] or nct not in pool:
            continue
        added_cases.extend(write_trial(folder / "naturalistic" / nct, nct, pool[nct]))
        added.append(nct)
    manifest["selected_trials"] += added
    manifest["naturalistic_cases"] += len(added_cases)
    manifest["strict_unseen_cases"] += sum(c["strict_holdout"] for c in added_cases)
    names = ("cases.json", "safety.json", "snapshot.json", "selection.json", "sheet.md", "registry.md")
    for path in (folder / "naturalistic").rglob("*"):
        if path.is_file() and path.name in names:
            manifest["input_hashes"][str(path.relative_to(folder))] = v4.digest(path)
    manifest.setdefault("extensions", []).append({"at": v4.now(), "trials": added, "source": "second acquisition"})
    write_json(folder / "manifest.json", manifest)
    print("Added", len(added), "trials,", len(added_cases), "abstracts")
    return added


def review_record(folder):
    """Who wrote the labels. v8 supplies its own record in review_note.json; otherwise the v7 statement applies."""
    note = folder / "review_note.json"
    if note.exists():
        return json.loads(note.read_text(encoding="utf-8"))
    return {"human_reviewed": False, "label_author": "language model",
            "note": "Labels were written by a language model from the abstract and registry alone. "
                    "No human review or independent labelling."}


def freeze_v7(folder):
    """Hash the sources, labels, code and configuration. States plainly that no human review exists."""
    if (folder / "freeze.json").exists() or (folder / "model_run_started.json").exists():
        raise ValueError("This evaluation is already frozen or started")
    data = load_items(folder)
    v4.check_unseen(data)
    record = {"at": v4.now(), "configuration": v4.configuration(), "files": v4.source_hashes(folder),
              "strict_target_statements": target_total(data),
              "ensemble": {"version": ENSEMBLE_VERSION, "models": list(MODELS), "judge": JUDGE_MODEL,
                           "primary_policy": "ensemble", "policies_reported": list(POLICIES)},
              "review": review_record(folder), "scoring_version": 2}
    with (folder / "freeze.json").open("x", encoding="utf-8") as out:
        json.dump(record, out, indent=2)
    (folder / "freeze.md").write_text("# Safety v7 freeze\n\n" + record["at"] +
                                      "\n\nLabels are model-written and NOT human-reviewed. See freeze.json.\n", encoding="utf-8")
    print("Frozen:", record["strict_target_statements"], "strict target statements")


def variants(parts, merged):
    """The reading of every policy, built from the same model calls. Only 'ensemble' used the judge."""
    readings = parts["readings"]
    first, second = readings[MODELS[0]], readings[MODELS[1]]
    out = {"reader_a": first, "reader_b": second, "ensemble": merged}
    usable = [r for r in (first, second) if r.status == "ok"]
    document = usable[0].document if usable else None
    status = "ok" if usable else first.status
    union, both = [], []
    for a, b in pair_statements(first.statements if first.status == "ok" else [],
                                second.statements if second.status == "ok" else []):
        union.append(a if a is not None else b)
        if a is not None and b is not None:
            both.append(a)
    if len(usable) == 1:
        both = list(union)                  # one reader failed: agreement is the surviving reader's statements
    out["union_no_judge"] = ModelSafetyReading(pmid=merged.pmid, status=status, document=document, statements=union)
    out["intersection"] = ModelSafetyReading(pmid=merged.pmid, status=status, document=document, statements=both)
    return out


def run_v7(folder):
    v4.verify_freeze(folder)
    frozen = json.loads((folder / "freeze.json").read_text(encoding="utf-8"))
    SCORING["canonical"] = frozen.get("scoring_version", 1) >= 2     # older freezes keep the legacy scoring
    data = load_items(folder)
    v4.check_unseen(data)
    settings = Settings()
    if not settings.openai_api_key:
        raise ValueError("OPENAI_API_KEY is not configured")
    with (folder / "model_run_started.json").open("x", encoding="utf-8") as out:
        json.dump({"at": v4.now()}, out)
    directory = folder / "run"
    directory.mkdir(exist_ok=False)
    outputs = {name: {} for name in POLICIES}
    calls = []

    def read_case(item):
        case = item["case"]
        paper = Paper(pmid=case["pmid"], title=case["title"], abstract=case["abstract"])
        return read_with_ensemble(paper, settings, target_nct_id=case["nct_id"])

    # Read several abstracts at once (each call is slow). Results are used in the original case order.
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results_in_order = list(pool.map(read_case, data))
    for item, (merged, parts) in zip(data, results_in_order):
        case, safety = item["case"], item["safety"]
        record = {"case_id": case["case_id"],
                  "readers": {m: r.model_dump(mode="json") for m, r in parts["readings"].items()},
                  "agreed": [list(k) for k in parts["agreed"]], "judged": parts["judged"]}
        for reading in parts["readings"].values():
            if reading.llm:
                calls.append(reading.llm.model_dump(mode="json"))
        for entry in parts["judged"]:
            calls.append(entry["llm"])
        for name, raw in variants(parts, merged).items():
            checked = check_reading_identity(raw, case["abstract"], safety, case["registry_title"])
            outputs[name][case["case_id"]] = {
                "case_id": case["case_id"], "source_reading": raw.model_dump(mode="json"),
                "reading": checked.model_dump(mode="json"), "helpers": {},
                "comparisons": [comparison_for_report(s, safety).model_dump(mode="json") for s in checked.statements]}
        write_json(directory / (case["case_id"] + ".json"), record)
        print(case["case_id"], {n: len(outputs[n][case["case_id"]]["reading"]["statements"]) for n in POLICIES}, flush=True)
    v4.verify_freeze(folder)
    results = {name: v4.score_sets(data, outputs[name]) for name in POLICIES}
    results["usage"] = {"logical_calls": len(calls), "served_models": sorted({c["model"] for c in calls}),
                        "input_tokens": sum(c.get("input_tokens") or 0 for c in calls),
                        "output_tokens": sum(c.get("output_tokens") or 0 for c in calls)}
    write_json(directory / "scores.json", results)
    for name in POLICIES:
        write_json(directory / f"outputs_{name}.json", outputs[name])
        v4.write_report(directory / f"report_{name}.md", results[name])
    write_json(directory / "receipt.json", {"at": v4.now(), "usage": results["usage"],
        "files": {str(p.relative_to(directory)): v4.digest(p) for p in directory.rglob("*") if p.is_file()}})
    print(json.dumps(results["usage"]))


def main():
    v4.items = load_items               # the v4 helpers call items() by name
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("check-labels", "freeze", "run"))
    parser.add_argument("--folder", type=Path, default=FOLDER)
    args = parser.parse_args()
    if args.action == "check-labels":
        data = load_items(args.folder)
        print("Validated", len(data), "cases;", target_total(data), "strict target statements; no model called")
    elif args.action == "freeze":
        freeze_v7(args.folder)
    else:
        run_v7(args.folder)


if __name__ == "__main__":
    main()
