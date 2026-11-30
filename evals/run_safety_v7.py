"""Safety v7 loader and runner helpers.

Reuses the v4 checks (source hashes, system lock, case coverage, label validation) but does NOT require a
human review record or a 20-case blind subset, because v7 labels are written by a language model and are not
human-reviewed. Nothing here fakes a review: the record says so.
"""
import json
import hashlib
from pathlib import Path

from evals import run_safety_v4 as v4
from evals.run_safety_v4 import (read_json, digest, safety_reader_info, reader_settings, Settings, HELPER_VERSION,
                                 SafetyExtraction, ReferenceCase, validate_case)


def load_items(folder, require_labels=True, require_review=False, check_lock=True):
    manifest = read_json(folder / "manifest.json")
    for name, expected in manifest["input_hashes"].items():
        if digest(folder / name) != expected:
            raise ValueError(f"Prepared source changed: {name}")
    candidate = read_json(folder / "system_candidate.json")
    amendment_path = folder / "system_amendment.json"
    if amendment_path.exists():
        # The system was changed after the first lock but BEFORE any v7 model output existed; the amendment records why.
        candidate = {**candidate, "files": read_json(amendment_path)["files"]}
    if check_lock and (candidate["reader"] != safety_reader_info(reader_settings(Settings()))
            or candidate["helper_version"] != HELPER_VERSION):
        raise ValueError("System changed after the pre-label candidate lock")
    for name, expected in (candidate["files"].items() if check_lock else []):
        if digest(Path(name)) != expected:
            raise ValueError(f"System changed after pre-label lock: {name}")
    data, seen = [], set()
    for cohort in ("naturalistic", "targeted"):
        for directory in sorted((folder / cohort).iterdir()):
            if not directory.is_dir():
                continue
            safety = SafetyExtraction(**read_json(directory / "safety.json"))
            cases = read_json(directory / "cases.json")
            if cohort == "naturalistic":
                selection = read_json(directory / "selection.json")
                if len(cases) > 10 or selection["selected_pmids"] != [c["pmid"] for c in cases]:
                    raise ValueError("Cases differ from the recorded production paper selection")
            references = {}
            if require_labels:
                records = [json.loads(line) for line in (directory / "references.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
                if len({r["case_id"] for r in records}) != len(records):
                    raise ValueError("Duplicate reference case ID")
                references = {r["case_id"]: ReferenceCase(**r) for r in records}
                if set(references) != {c["case_id"] for c in cases}:
                    raise ValueError("Reference case coverage differs from prepared sources")
            for case in cases:
                if case["synthetic"] != (cohort == "targeted"):
                    raise ValueError("Constructed and naturalistic source provenance cannot be interchanged")
                if case["case_id"] in seen:
                    raise ValueError("Duplicate prepared case ID")
                seen.add(case["case_id"])
                if case["abstract_sha256"] != hashlib.sha256(case["abstract"].encode()).hexdigest():
                    raise ValueError("Abstract fingerprint differs")
                if any(arm.nct_id != case["nct_id"] or arm.content_hash != case["registry_hash"] for arm in safety.arms):
                    raise ValueError("Registry source identity/version differs")
                if require_labels:
                    validate_case(references[case["case_id"]], case, safety)
                data.append({"cohort": cohort, "case": case, "safety": safety,
                             "reference": references.get(case["case_id"])})
    natural = [i for i in data if i["cohort"] == "naturalistic"]
    targeted = [i for i in data if i["cohort"] == "targeted"]
    if len(natural) != manifest["naturalistic_cases"] or len(targeted) != manifest["targeted_cases"]:
        raise ValueError("Prepared cohort counts differ from manifest")
    if {i["case"]["nct_id"] for i in natural} != set(manifest["selected_trials"]):
        raise ValueError("Naturalistic trial IDs differ from the saved draw")
    return data




def amend_lock(folder, reason):
    """Record a new set of code hashes. Allowed only while no v7 model output exists."""
    if (folder / "run").exists() or (folder / "model_run_started.json").exists() or (folder / "freeze.json").exists():
        raise ValueError("A model run or freeze exists: the system can no longer be amended")
    paths = list(Path("trialtrace").rglob("*.py")) + list(Path("trialtrace/db/migrations").glob("*.sql"))
    record = {"amended_at": v4.now(), "reason": reason,
              "no_v7_model_output_existed": True,
              "files": {str(p): digest(p) for p in paths}}
    path = folder / "system_amendment.json"
    history = read_json(path)["history"] if path.exists() else []
    record["history"] = history + [{"at": record["amended_at"], "reason": reason}]
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record
