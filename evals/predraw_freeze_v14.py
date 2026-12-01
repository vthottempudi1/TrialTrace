"""Three separate freezes for the v14 exploratory run. Each refuses to overwrite and each writes its own record in evals/safety_v14/.

  python -m evals.predraw_freeze_v14 system   system freeze: code, prompt, scorer, rules, conventions, synthetic cases, settings, dependencies
  python -m evals.predraw_freeze_v14 order    candidate-order freeze: registry search, excluded-trial snapshot, seeded order (no abstract is fetched)
  python -m evals.predraw_freeze_v14 labels   reference-label freeze: label files and provenance, before any model run

The system freeze refuses to run when a tracked file has uncommitted changes. Ignored inputs (rules, conventions, amendments, synthetic cases)
are listed explicitly and hashed; a missing one stops the freeze. Source snapshots are copied and made read-only. Nothing is sent anywhere."""
import argparse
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

FOLDER = Path("evals/safety_v14")
SEED_ORDER, SEED_SECOND_LABELLER = 20261201, 20261202
SIZES = {"representative_B": 60, "enriched_A": 40, "challenge_C": 20, "synthetic": 20}
REGISTRY_FILTER = "AREA[HasResults]true AND AREA[Phase]PHASE3 AND AREA[StudyFirstPostDate]RANGE[MIN,2023-12-31]"
AIMS = {"recall_min": 0.90, "precision_min": 0.85, "joint_min": 0.75, "designation": "exploratory; no claim of validation or clinical readiness"}

TRACKED_CODE = [
    "trialtrace/safety/safety_llm.py", "trialtrace/safety/safety_arm.py", "trialtrace/safety/safety_event.py", "trialtrace/safety/safety_compare.py",
    "trialtrace/safety/safety_baseline.py", "trialtrace/safety/read_safety.py", "trialtrace/config.py", "trialtrace/contracts.py",
    "evals/safety_v4_reference.py", "evals/safety_semantic_scoring.py", "evals/score_safety_v4.py", "evals/safety_overlap_check.py",
    "evals/safety_v14_screen.py", "evals/predraw_freeze_v14.py",
]
IGNORED_INPUTS = [
    "docs/SAFETY_FRESH_DRAW_RULES.md", "docs/SAFETY_CONVENTIONS_PROPOSAL_V13.md", "docs/SAFETY_V13_LABELLING_INSTRUCTIONS.md",
    "docs/SAFETY_REFERENCE_AMENDMENT_1.json", "docs/SAFETY_REFERENCE_AMENDMENT_2.json", "docs/SAFETY_REFERENCE_AMENDMENT_3.json",
    "evals/safety_v14/synthetic_cases.json",
]
PACKAGES = ["pydantic", "httpx", "psycopg", "openai", "pytest", "pydantic-settings"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def now():
    return datetime.now(timezone.utc).isoformat()


def write_once(path, record):
    if path.exists():
        raise SystemExit("already frozen, never overwritten: " + str(path))
    FOLDER.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    os.chmod(path, stat.S_IREAD)
    print("wrote", path)


def snapshot(files, target):
    for name in files:
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(Path(name).read_bytes())
        os.chmod(destination, stat.S_IREAD)


def freeze_system():
    changed = git("status", "--porcelain", "--untracked-files=no")
    if changed:
        raise SystemExit("tracked files have uncommitted changes, commit first:\n" + changed)
    missing = [name for name in TRACKED_CODE + IGNORED_INPUTS if not Path(name).exists()]
    if missing:
        raise SystemExit("missing inputs: " + ", ".join(missing))
    from trialtrace.config import Settings
    from trialtrace.safety.safety_llm import safety_prompt_hash
    settings = Settings()
    packages = {}
    for package in PACKAGES:
        try:
            packages[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            packages[package] = "not installed"
    freeze_output = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True).stdout
    tests = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "-k", "safety"], capture_output=True, text=True)
    record = {
        "kind": "system_freeze", "frozen_at": now(), "commit": git("rev-parse", "HEAD"), "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "prompt_hash": safety_prompt_hash(), "scoring": {"canonical": 2, "semantic": 3},
        "model_settings": {"reader_model": settings.paper_reader_model, "reader_temperature": settings.paper_reader_temperature,
                           "safety_timeout_seconds": settings.safety_llm_timeout_seconds},
        "python": sys.version, "packages": packages, "pip_freeze_sha256": hashlib.sha256(freeze_output.encode()).hexdigest(),
        "tracked_code": {name: sha(name) for name in TRACKED_CODE}, "ignored_inputs": {name: sha(name) for name in IGNORED_INPUTS},
        "seeds": {"candidate_order": SEED_ORDER, "second_labeller_sample": SEED_SECOND_LABELLER}, "sizes": SIZES, "registry_filter": REGISTRY_FILTER,
        "aims": AIMS, "safety_tests": tests.stdout.strip().splitlines()[-1] if tests.stdout.strip() else "no output",
        "snapshot": "evals/safety_v14/system_snapshot (read-only copies of every hashed file)",
        "external_timestamp": "none; a local commit is not an external timestamp",
    }
    snapshot(TRACKED_CODE + IGNORED_INPUTS, FOLDER / "system_snapshot")
    write_once(FOLDER / "system_freeze.json", record)


def freeze_order():
    system_path = FOLDER / "system_freeze.json"
    if not system_path.exists():
        raise SystemExit("freeze the system first")
    import httpx
    import psycopg
    from evals.safety_overlap_check import harvest_previous
    from trialtrace.config import Settings
    from trialtrace.db.repository import list_trial_ids
    pages, ncts, token = [], [], None
    with httpx.Client(timeout=60) as http:
        while True:
            params = {"format": "json", "pageSize": 1000, "filter.overallStatus": "COMPLETED", "filter.advanced": REGISTRY_FILTER, "fields": "NCTId"}
            if token:
                params["pageToken"] = token
            response = http.get("https://clinicaltrials.gov/api/v2/studies", params=params)
            response.raise_for_status()
            body = response.json()
            pages.append(body)
            ncts += [study["protocolSection"]["identificationModule"]["nctId"] for study in body.get("studies", [])]
            token = body.get("nextPageToken")
            if not token:
                break
    ncts = sorted(set(ncts))
    with psycopg.connect(Settings().database_url) as conn:
        stored = sorted(list_trial_ids(conn))
    previous = harvest_previous("evals")
    excluded = sorted(set(stored) | previous.ncts)
    eligible = [n for n in ncts if n not in set(excluded)]
    order = list(eligible)
    random.Random(SEED_ORDER).shuffle(order)
    FOLDER.mkdir(parents=True, exist_ok=True)
    files = {"registry_pages.json": pages, "registry_nct_list.json": ncts, "excluded_trials_snapshot.json":
             {"database_trials": stored, "earlier_set_trials": sorted(previous.ncts), "earlier_set_pmids": sorted(previous.pmids),
              "earlier_set_text_hashes": sorted(previous.hashes)}, "candidate_order.json": order}
    hashes = {}
    for name, content in files.items():
        path = FOLDER / name
        if path.exists():
            raise SystemExit("already exists, never overwritten: " + str(path))
        path.write_text(json.dumps(content), encoding="utf-8")
        os.chmod(path, stat.S_IREAD)
        hashes[name] = sha(path)
    write_once(FOLDER / "candidate_order_freeze.json", {
        "kind": "candidate_order_freeze", "frozen_at": now(), "system_freeze_sha256": sha(system_path), "search_date": now()[:10],
        "registry_filter": REGISTRY_FILTER, "registry_candidates": len(ncts), "excluded_trials": len(excluded), "eligible_candidates": len(eligible),
        "seed": SEED_ORDER, "algorithm": "sorted NCT list minus excluded trials, then random.Random(seed).shuffle; fill order B, A, C walking this order from position 1",
        "file_hashes": hashes, "abstracts_fetched": False, "note": "the representative population is eligible trials absent from the database and earlier sets, not all eligible trials"})


def freeze_labels(args):
    order_path = FOLDER / "candidate_order_freeze.json"
    if not order_path.exists():
        raise SystemExit("freeze the candidate order first")
    if (FOLDER / "run").exists():
        raise SystemExit("a model run already exists; the label freeze must come before any model output")
    if not args.files or not args.provenance:
        raise SystemExit("give --files (label files) and --provenance (the labeller's own statement of provenance)")
    write_once(FOLDER / "reference_freeze.json", {
        "kind": "reference_label_freeze", "frozen_at": now(), "candidate_order_freeze_sha256": sha(order_path),
        "label_files": {name: sha(name) for name in args.files}, "provenance_as_stated_by_owner": args.provenance,
        "second_labeller": args.second_labeller, "ai_cross_check": args.ai_cross_check, "system_output_seen_by_labeller": False})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["system", "order", "labels"])
    parser.add_argument("--files", nargs="*")
    parser.add_argument("--provenance")
    parser.add_argument("--second-labeller", default="not available (exploratory)")
    parser.add_argument("--ai-cross-check", default="not stated")
    args = parser.parse_args()
    {"system": freeze_system, "order": freeze_order, "labels": lambda: freeze_labels(args)}[args.stage]()


if __name__ == "__main__":
    main()
