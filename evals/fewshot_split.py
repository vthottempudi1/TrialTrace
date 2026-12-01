"""Fixed development split of the v8-v12 labelled trials for the few-shot test. No model calls.
Trials that share any abstract (same hash or same PMID under different registry IDs) stay on the same side,
so an example can never leak into the test. The split is by hash of the group, not by results."""
import hashlib
import json
from collections import defaultdict
from pathlib import Path

SETS = ("v8", "v9", "v10", "v11", "v12")
SEED = "fewshot-dev-1"


def load():
    cases = []
    for version in SETS:
        for path in sorted(Path(f"evals/safety_{version}/naturalistic").glob("*/cases.json")):
            labels = {}
            ref = path.parent / "references.jsonl"
            for line in ref.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    labels[row["case_id"]] = row
            for case in json.loads(path.read_text(encoding="utf-8")):
                cases.append({"set": version, "case": case, "reference": labels[case["case_id"]]})
    return cases


def groups(cases):
    """Union trials that share an abstract hash or a PMID."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    for item in cases:
        trial = "trial:" + item["case"]["nct_id"]
        find(trial)
        union(trial, "abs:" + item["case"]["abstract_sha256"])
        union(trial, "pmid:" + item["case"]["pmid"])
    members = defaultdict(set)
    for item in cases:
        members[find("trial:" + item["case"]["nct_id"])].add(item["case"]["nct_id"])
    return list(members.values())


def split():
    cases = load()
    side = {}
    for members in groups(cases):
        key = "|".join(sorted(members))
        digest = int(hashlib.sha256((SEED + key).encode()).hexdigest(), 16)
        for nct in members:
            side[nct] = "example" if digest % 2 == 0 else "test"
    out = {"example": [], "test": []}
    for item in cases:
        out[side[item["case"]["nct_id"]]].append(item)
    return out, cases


if __name__ == "__main__":
    parts, cases = split()
    seen = defaultdict(set)
    for name, items in parts.items():
        for item in items:
            seen[item["case"]["abstract_sha256"]].add(name)
    leaks = [h for h, sides in seen.items() if len(sides) > 1]
    summary = {}
    for name, items in parts.items():
        target = [s for i in items for s in (i["reference"]["statements"] or []) if s["attribution"] == "target"]
        summary[name] = {"trials": len({i["case"]["nct_id"] for i in items}), "abstracts": len(items),
                         "target_statements": len(target), "non_target_statements": sum(len(i["reference"]["statements"] or []) for i in items) - len(target)}
    print(json.dumps(summary, indent=2), "\nabstracts on both sides:", len(leaks))
    folder = Path("evals/fewshot_dev")
    folder.mkdir(exist_ok=True)
    (folder / "split.json").write_text(json.dumps({"seed": SEED, "sets": SETS, "example": sorted({i["case"]["case_id"] for i in parts["example"]}),
                                                   "test": sorted({i["case"]["case_id"] for i in parts["test"]}), "summary": summary}, indent=2), encoding="utf-8")
