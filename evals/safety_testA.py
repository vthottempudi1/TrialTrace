"""Test A: fresh, representative extraction test of reader A (guard disabled). Protocol: docs/SAFETY_TEST_A_PROTOCOL.md. Exploratory; no validation claim.

  python -m evals.safety_testA system     system freeze (code, protocol, instructions, scorer, reader hashes, settings). Refuses when a tracked file has uncommitted changes
  python -m evals.safety_testA order      candidate-order freeze: registry search, exclusion snapshot, seeded order. No abstract is fetched
  python -m evals.safety_testA draw       fetch candidates in the saved order and take the first 100 eligible (content-blind); writes selection/sets.json once
  python -m evals.safety_testA sheet      label sheet (shuffled) and set key from the frozen selection
  python -m evals.safety_testA labels     reference-label freeze (--files --provenance --reviewers [--second-labeller --ai-assistance]), before any model run
  python -m evals.safety_testA check|run|score   convert the owner's labels, run reader A once per abstract, score with the prespecified scorer

Every stage verifies the earlier freezes first and stops when anything frozen has changed. This module reuses the v14 selection, conversion and run code by pointing it at the Test A folder."""
import hashlib
import json
import os
import random
import stat
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

FOLDER = Path("evals/safety_testA")
SELECTION = FOLDER / "selection"
SEED_ORDER, SEED_SHEET = 20261204, 20261205
SAMPLE_SIZE = 100
REGISTRY_FILTER = "AREA[HasResults]true AND AREA[Phase]PHASE3 AND AREA[StudyFirstPostDate]RANGE[MIN,2023-12-31]"
JOINT_DEFINITION = "joint = target statements with every field correct / ALL target statements; conditional all-fields = fully correct / matched target statements (reported separately)"
AIMS = {"recall_min": 0.90, "precision_min": 0.85, "joint_min": 0.75, "designation": "exploratory; no claim of validation or clinical readiness; point estimates compared with the aims, intervals reported"}
READER_FILES = ["trialtrace/safety/safety_llm.py", "trialtrace/safety/safety_arm.py", "trialtrace/safety/safety_event.py", "trialtrace/safety/safety_compare.py",
                "trialtrace/safety/safety_baseline.py", "trialtrace/safety/read_safety.py", "trialtrace/config.py", "trialtrace/contracts.py", "trialtrace/safety/safety_identity.py",
                "trialtrace/safety/safety_parser.py", "trialtrace/paper_reader.py", "trialtrace/llm.py", "trialtrace/parse/pubmed_parser.py", "trialtrace/sources/registry.py", "trialtrace/sources/pubmed.py"]
TRACKED_CODE = READER_FILES + [
    "evals/safety_v4_reference.py", "evals/safety_semantic_scoring.py", "evals/score_safety_v4.py", "evals/safety_overlap_check.py", "evals/safety_v14_verify.py", "evals/select_safety_v14.py",
    "evals/safety_v14_real.py", "evals/build_safety_v14_label_sheet.py", "evals/convert_safety_labels.py", "evals/safety_label_notes.py", "evals/safety_v14_dev1.py",
    "evals/score_safety_testA.py", "evals/safety_testA.py", "evals/safety_class_terms_v1.json",
    "tests/test_safety_label_alias.py", "tests/test_safety_testA.py", "tests/test_select_safety_v14.py", "tests/test_safety_overlap_check.py"]
IGNORED_INPUTS = ["docs/SAFETY_TEST_A_PROTOCOL.md", "docs/SAFETY_TEST_A_LABELLING_INSTRUCTIONS.md"]
PACKAGES = ["pydantic", "httpx", "psycopg", "openai", "pytest", "pydantic-settings"]
GUARD_MODULE = "evals.safety_denominator_inherit_dev1"
V14_SYSTEM_FREEZE = Path("evals/safety_v14/system_freeze.json")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def write_once(path, record):
    if Path(path).exists():
        raise SystemExit("already exists, never overwritten: " + str(path))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    os.chmod(path, stat.S_IREAD)


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def reader_unchanged_since_v14():
    """Reader files compared with the hashes frozen for v14. Returns the list of files that differ (must be empty for 'reader A unchanged')."""
    frozen = json.loads(V14_SYSTEM_FREEZE.read_text(encoding="utf-8"))["tracked_code"]
    return [name for name in READER_FILES if name in frozen and frozen[name] != sha(name)] + [name for name in READER_FILES if name not in frozen]


def guard_is_not_imported():
    """Import everything Test A executes and confirm the denominator guard module was never loaded."""
    import importlib
    for module in ("evals.safety_testA", "evals.score_safety_testA", "evals.safety_v14_real", "evals.select_safety_v14", "evals.build_safety_v14_label_sheet", "evals.safety_v14_dev1"):
        importlib.import_module(module)
    return GUARD_MODULE not in sys.modules


def freeze_system():
    path = FOLDER / "system_freeze.json"
    if path.exists():
        raise SystemExit("already exists, never overwritten: " + str(path))
    dirty = [n for n in TRACKED_CODE if git("status", "--porcelain", "--", n)]
    if dirty:
        raise SystemExit("tracked files with uncommitted changes, commit first: " + ", ".join(dirty))
    missing = [n for n in TRACKED_CODE + IGNORED_INPUTS if not Path(n).exists()]
    if missing:
        raise SystemExit("missing: " + ", ".join(missing))
    changed_reader = reader_unchanged_since_v14()
    if changed_reader:
        raise SystemExit("reader A differs from the v14 freeze (it must be unchanged): " + ", ".join(changed_reader))
    if not guard_is_not_imported():
        raise SystemExit("the denominator guard module is loaded by Test A code; it must stay disabled")
    from trialtrace.config import Settings
    from trialtrace.paper_reader import reader_settings
    from trialtrace.safety.safety_llm import safety_reader_info
    snapshot = FOLDER / "system_snapshot"
    for name in TRACKED_CODE + IGNORED_INPUTS:
        target = snapshot / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(name).read_bytes())
        os.chmod(target, stat.S_IREAD)
    write_once(path, {
        "kind": "test_a_system_freeze", "frozen_at": now(), "git_head": git("rev-parse", "HEAD"), "designation": AIMS["designation"],
        "tracked_code": {n: sha(n) for n in TRACKED_CODE}, "ignored_inputs": {n: sha(n) for n in IGNORED_INPUTS},
        "reader": {**safety_reader_info(reader_settings(Settings())), "unchanged_since_v14_freeze": True, "denominator_guard": "disabled (module never imported)"},
        "sample_size": SAMPLE_SIZE, "seeds": {"candidate_order": SEED_ORDER, "label_sheet": SEED_SHEET}, "registry_filter": REGISTRY_FILTER, "aims": AIMS, "joint_definition": JOINT_DEFINITION,
        "packages": {p: metadata.version(p) for p in PACKAGES}, "python": sys.version.split()[0],
        "note": "frozen before the registry search, the candidate order, any abstract fetch and any label"})
    print("system freeze written; reader files unchanged since v14; guard not imported")


def verify(folder=FOLDER, order=False):
    from evals.safety_v14_verify import verify_order, verify_system
    return verify_order(folder) if order else verify_system(folder)


# Candidate-decision dumps of the v14 walk: the v14 challenge search walked EVERY candidate (11,476 trials decided, 1,702 abstracts saved) although only 117 trials were labelled and run.
# Those files are not earlier-set cases; excluding them would remove every eligible trial (found 2026-12-02, superseded freeze 1). Earlier sets = trials that were labelled, run or scored.
NOT_EARLIER_SETS = ("evals/safety_v14/selection/trials/", "evals/safety_v14/selection/abstracts/", "evals/safety_v14/selection/sources/", "evals/safety_v14/system_snapshot",
                    "evals/safety_v14/candidate_order_superseded_1/", "evals/safety_v14/registry_pages.json", "evals/safety_v14/registry_nct_list.json", "evals/safety_v14/candidate_order.json",
                    "evals/safety_v14/selection/sets.json",                      # its "logs" list every walked candidate; only the accepted sets are added below
                    "evals/safety_guard_fresh/candidates.json")                   # its "log" lists every abstract walked; only the chosen 65 abstracts are added below


def earlier_sets():
    """Earlier-set trials, PMIDs and texts: everything labelled, run or scored, plus the accepted v14 sets and the 65 chosen guard-test abstracts."""
    from evals.safety_overlap_check import harvest_previous
    seen = harvest_previous("evals", skip=("safety_testA",), skip_prefixes=NOT_EARLIER_SETS)
    sets = json.loads(Path("evals/safety_v14/selection/sets.json").read_text(encoding="utf-8"))["sets"]
    for items in sets.values():
        for item in items:
            seen.add(item["nct_id"], item["pmid"], None)
    from evals.safety_guard_fresh_reader import abstracts as guard_abstracts
    for pmid, paper in guard_abstracts().items():
        seen.add(paper.listed_nct_ids[0] if paper.listed_nct_ids else None, pmid, paper.abstract)
    return seen


def freeze_order():
    verify()
    if (FOLDER / "candidate_order_freeze.json").exists():
        raise SystemExit("candidate order already frozen")
    import httpx
    import psycopg
    from evals.safety_overlap_check import harvest_previous
    from evals.select_safety_v14 import Pacer
    from trialtrace.config import Settings
    from trialtrace.db.repository import list_trial_ids
    pacer = Pacer(min_gap=2.0, retries=6, first_wait=10.0)
    pages, ncts, token = [], [], None
    with httpx.Client(timeout=60) as http:
        while True:
            params = {"format": "json", "pageSize": 1000, "filter.overallStatus": "COMPLETED", "filter.advanced": REGISTRY_FILTER, "fields": "NCTId"}
            if token:
                params["pageToken"] = token

            def once():
                response = http.get("https://clinicaltrials.gov/api/v2/studies", params=params)
                return response.status_code == 200, response, response.status_code in (429, 500, 502, 503, 504)
            ok, response = pacer.call(once)
            if not ok:
                raise SystemExit("the registry search failed after retries; nothing was saved")
            body = response.json()
            pages.append(body)
            ncts += [study["protocolSection"]["identificationModule"]["nctId"] for study in body.get("studies", [])]
            token = body.get("nextPageToken")
            if not token:
                break
    ncts = sorted(set(ncts))
    with psycopg.connect(Settings().database_url) as conn:
        stored = sorted(list_trial_ids(conn))
    previous = earlier_sets()             # includes the v14 labelled and run cases and the guard test folder (its PMIDs); NCT IDs of the guard test are added below
    guard_trials = sorted(guard_test_trials())
    excluded = sorted(set(stored) | previous.ncts | set(guard_trials))
    eligible = [n for n in ncts if n not in set(excluded)]
    order = list(eligible)
    random.Random(SEED_ORDER).shuffle(order)
    files = {"registry_pages.json": pages, "registry_nct_list.json": ncts,
             "excluded_trials_snapshot.json": {"database_trials": stored, "earlier_set_trials": sorted(previous.ncts), "guard_test_trials": guard_trials,
                                               "earlier_set_pmids": sorted(previous.pmids), "earlier_set_text_hashes": sorted(previous.hashes)},
             "candidate_order.json": order}
    hashes = {}
    for name, content in files.items():
        path = FOLDER / name
        if path.exists():
            raise SystemExit("already exists, never overwritten: " + str(path))
        path.write_text(json.dumps(content), encoding="utf-8")
        os.chmod(path, stat.S_IREAD)
        hashes[name] = sha(path)
    write_once(FOLDER / "candidate_order_freeze.json", {
        "kind": "test_a_candidate_order_freeze", "frozen_at": now(), "system_freeze_sha256": sha(FOLDER / "system_freeze.json"), "search_date": now()[:10], "registry_filter": REGISTRY_FILTER,
        "registry_candidates": len(ncts), "excluded_trials": len(excluded), "eligible_candidates": len(eligible), "seed": SEED_ORDER,
        "algorithm": "sorted NCT list minus excluded trials, then random.Random(seed).shuffle; take the first 100 eligible candidates walking this order from position 1",
        "file_hashes": hashes, "abstracts_fetched": False})
    print(len(ncts), "registry candidates,", len(excluded), "excluded,", len(eligible), "eligible; order frozen")


def guard_test_trials():
    """NCT IDs of the guard fresh test: PubMed-listed IDs in candidates.json and registrations in the identity file."""
    import csv
    import re
    found = set()
    candidates = Path("evals/safety_guard_fresh/candidates.json")
    if candidates.exists():
        for rows in json.loads(candidates.read_text(encoding="utf-8"))["chosen"].values():
            for row in rows:
                found |= set(row.get("nct_ids") or [])
    identity = Path("evals/safety_guard_fresh/labelling/identity_checks_as_received.csv")
    if identity.exists():
        for row in csv.DictReader(open(identity, encoding="utf-8")):
            found |= set(re.findall(r"NCT\d{8}", row["trial_name_or_registration"]))
    return found


def use_test_a():
    """Point the reused v14 modules at the Test A folder (their constants are read at call time)."""
    import evals.build_safety_v14_label_sheet as sheet
    import evals.safety_v14_real as real
    import evals.select_safety_v14 as select
    select.FOLDER, select.SELECTION = FOLDER, SELECTION
    select.verify_order = lambda: verify(FOLDER, order=True)
    real.FOLDER, real.SELECTION, real.LABELS, real.REAL = FOLDER, SELECTION, FOLDER / "labelling", FOLDER / "real"
    real.verify_order = lambda: verify(FOLDER, order=True)
    sheet.FOLDER, sheet.OUT, sheet.SEED = FOLDER, FOLDER / "labelling", SEED_SHEET
    sheet.HEADER = sheet.HEADER.replace("safety v14", "safety Test A").replace("same conventions as v13 (evals/safety_v13/CONVENTIONS.md)", "conventions: docs/SAFETY_TEST_A_LABELLING_INSTRUCTIONS.md")
    return select, real, sheet


def draw():
    select, _, _ = use_test_a()
    verify(FOLDER, order=True)
    from evals.safety_overlap_check import fill, harvest_previous
    order = json.loads((FOLDER / "candidate_order.json").read_text(encoding="utf-8"))
    snapshot = json.loads((FOLDER / "excluded_trials_snapshot.json").read_text(encoding="utf-8"))
    previous = earlier_sets()
    if sorted(previous.hashes) != snapshot["earlier_set_text_hashes"]:
        raise SystemExit("the earlier-set texts differ from the frozen snapshot; the draw is not reproducible")
    previous.ncts |= set(snapshot["database_trials"]) | set(snapshot["earlier_set_trials"]) | set(snapshot["guard_test_trials"])
    previous.pmids |= set(snapshot["earlier_set_pmids"])
    fetcher = select.Fetcher()
    candidates = (select.load_candidate(nct, fetcher) for nct in order)       # lazy: only what is needed is fetched, always in order

    def usable(candidate):
        return True if candidate["state"] == "selected" else candidate["skip_reason"]
    accepted, log = fill(candidates, previous, [], SAMPLE_SIZE, usable)
    record = {"sets": {"B": [{k: v for k, v in c.items() if k != "abstract"} | {"abstract_sha256": select.sha_bytes(c["abstract"].encode("utf-8"))} for c in accepted]},
              "log": log, "summary": {"wanted": SAMPLE_SIZE, "accepted": len(accepted), "shortfall": SAMPLE_SIZE - len(accepted)}}
    target = SELECTION / "sets.json"
    if target.exists():
        if json.loads(target.read_text(encoding="utf-8"))["sets"] != json.loads(json.dumps(record["sets"])):
            raise SystemExit("re-run gave a different selection than the saved sets.json: determinism failure")
        print("sets.json reproduced exactly")
    else:
        select.save_once(target, record)
        print("wrote", target, record["summary"])


def sheet():
    _, _, builder = use_test_a()
    verify(FOLDER, order=True)
    builder.main()


def freeze_labels():
    """Reference-label freeze before any model run. Provenance, reviewers, second labeller and AI assistance are recorded exactly as the owner states them ('not stated' stays unknown)."""
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("stage")
    parser.add_argument("--files", nargs="*")
    parser.add_argument("--provenance")
    parser.add_argument("--reviewers")
    parser.add_argument("--second-labeller", default="not stated")
    parser.add_argument("--ai-assistance", default="not stated")
    args = parser.parse_args()
    verify(FOLDER, order=True)
    if (FOLDER / "real" / "run").exists():
        raise SystemExit("a model run already exists; the label freeze must come before any model output")
    if not args.files or not args.provenance or not args.reviewers:
        raise SystemExit("give --files, --provenance and --reviewers exactly as the owner states them (use 'not stated' when unknown)")
    write_once(FOLDER / "reference_freeze.json", {
        "kind": "test_a_reference_label_freeze", "frozen_at": now(), "candidate_order_freeze_sha256": sha(FOLDER / "candidate_order_freeze.json"),
        "label_files": {name: sha(name) for name in args.files}, "provenance_as_stated_by_owner": args.provenance, "reviewers_as_stated": args.reviewers,
        "second_labeller_as_stated": args.second_labeller, "ai_assistance_as_stated": args.ai_assistance,
        "note": "values are recorded exactly as stated; 'not stated' means unknown and is never read as none", "system_output_seen_by_labeller": False})
    print("reference labels frozen")


def check():
    _, real, _ = use_test_a()
    return real.check()


def run():
    _, real, _ = use_test_a()
    real.run()


def score():
    from evals.score_safety_testA import score_test_a
    _, real, _ = use_test_a()
    cases = real.load_cases()
    references, problems = real.build_references(cases)
    if problems:
        raise SystemExit("label problems: " + "; ".join(problems))
    outputs = {cid: json.loads((real.REAL / "run" / f"{cid}.json").read_text(encoding="utf-8")) for cid in cases if (real.REAL / "run" / f"{cid}.json").exists()}
    missing = sorted(set(cases) - set(outputs))
    report = score_test_a([{"case": cases[c], "reference": references[c]} for c in outputs], outputs)
    report["cases_missing"] = missing
    (real.REAL / "scores_testA.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    for key in ("abstracts", "target_labels", "matched", "accepted_target_predictions", "fully_correct", "recall", "precision", "joint", "conditional_all_fields", "aims_met_by_point_estimate"):
        print(key, report[key])


if __name__ == "__main__":
    stages = {"system": freeze_system, "order": freeze_order, "draw": draw, "sheet": sheet, "labels": freeze_labels, "check": check, "run": run, "score": score}
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    if stage not in stages:
        raise SystemExit("stage: " + " | ".join(stages))
    stages[stage]()
