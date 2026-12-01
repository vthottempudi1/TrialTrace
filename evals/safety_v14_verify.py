"""Verification of the v14 freeze records. The selection runner and the candidate-order freeze call this first and STOP when anything frozen has changed.

verify_system(): every file hashed in system_freeze.json (code, tests, ignored inputs such as the rules and the synthetic cases) still has its recorded hash,
and so does its read-only snapshot copy.
verify_order(): the system freeze file itself is the one the candidate-order freeze was linked to, and the saved registry pages, NCT list, excluded-trial
snapshot and seeded candidate order still have their recorded hashes."""
import hashlib
import json
from pathlib import Path

FOLDER = Path("evals/safety_v14")


class FreezeChanged(SystemExit):
    pass


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(name, folder):
    path = Path(folder) / name
    if not path.exists():
        raise FreezeChanged(f"missing freeze record: {path}")
    return json.loads(path.read_text(encoding="utf-8")), path


def verify_system(folder=FOLDER):
    record, path = load("system_freeze.json", folder)
    problems = []
    for name, expected in {**record["tracked_code"], **record["ignored_inputs"]}.items():
        if not Path(name).exists():
            problems.append(f"missing: {name}")
        elif sha(name) != expected:
            problems.append(f"changed after the system freeze: {name}")
        copy = Path(folder) / "system_snapshot" / name
        if not copy.exists() or sha(copy) != expected:
            problems.append(f"snapshot copy missing or changed: {name}")
    if problems:
        raise FreezeChanged("the frozen system has changed, stopping:" + chr(10) + chr(10).join(problems))
    return sha(path)


def verify_order(folder=FOLDER):
    system_hash = verify_system(folder)
    record, _ = load("candidate_order_freeze.json", folder)
    problems = []
    if record["system_freeze_sha256"] != system_hash:
        problems.append("the candidate-order freeze was made against a different system freeze")
    for name, expected in record["file_hashes"].items():
        path = Path(folder) / name
        if not path.exists() or sha(path) != expected:
            problems.append(f"changed after the candidate-order freeze: {name}")
    if problems:
        raise FreezeChanged("the frozen candidate order has changed, stopping:" + chr(10) + chr(10).join(problems))
    return record
