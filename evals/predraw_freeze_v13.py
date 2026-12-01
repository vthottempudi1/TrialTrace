"""Freeze everything that must not change after the v13 draw (run BEFORE the draw; refuses on uncommitted code).

Records the commit, hashes of the reader, comparison gate, scorer, converter, prompt, scoring version, aims and the rule documents.
Any later change to these makes the v13 run development, not an exploratory test of this frozen system."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from trialtrace.safety.safety_llm import safety_prompt_hash

FILES = [
    "trialtrace/safety/safety_llm.py", "trialtrace/safety/safety_compare.py", "trialtrace/safety/safety_ensemble.py",
    "trialtrace/safety/read_safety.py", "trialtrace/safety/safety_identity.py", "trialtrace/config.py",
    "evals/safety_v4_reference.py", "evals/score_safety_v4.py", "evals/run_safety_v7_main.py", "evals/run_safety_v7.py",
    "evals/safety_label_notes.py", "evals/convert_safety_labels.py",
    "docs/SAFETY_V13_PROTOCOL.md", "docs/SAFETY_CONVENTIONS_PROPOSAL_V13.md", "docs/SAFETY_V13_LABELLING_INSTRUCTIONS.md",
    "docs/SAFETY_REFERENCE_AMENDMENT_1.json", "docs/SAFETY_REFERENCE_AMENDMENT_2.json",
]
AIMS = {"recall_min": 0.90, "precision_min": 0.85, "joint_min": 0.75,
        "joint_definition": "fully correct target statements / all target reference statements (a miss counts as not correct)",
        "also_reported": ["conditional all-fields", "exact-text and scoring v2", "abstentions and rejected claims", "claims by attribution state",
                          "wrong target acceptances (extraction level, observed count)",
                          "wrong claims reaching safety_consistent or safety_number_differs (must be zero)"],
        "designation": "exploratory; no claim of validation or clinical readiness; aims are development aims"}


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def main():
    dirty = [line for line in git("status", "--porcelain").splitlines()
             if not line.startswith("??") and (" trialtrace/" in line or " tests/" in line or " evals/" in line)]
    if dirty:
        raise SystemExit("uncommitted code, commit first:\n" + "\n".join(dirty))
    folder = Path("evals/safety_v13")
    folder.mkdir(exist_ok=True)
    path = folder / "predraw_freeze.json"
    if path.exists():
        raise SystemExit("already frozen: " + str(path))
    record = {"frozen_before_draw": True, "commit": git("rev-parse", "HEAD"), "prompt": "A (current prompt, no examples)",
              "prompt_hash": safety_prompt_hash(), "scoring_version": 2, "aims": AIMS,
              "files": {f: hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in FILES},
              "test_suite": "last full run 2026-11-30: 1270 passed, 1 failed (known Streamlit dashboard test, unrelated to safety; see protocol section 8)"}
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    print("frozen at commit", record["commit"][:10], "prompt", record["prompt_hash"])


if __name__ == "__main__":
    main()
