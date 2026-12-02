"""Convert a label CSV pair into reference statements for v13 and later. No labelling decision is made here.

    python -m evals.convert_safety_labels v13        # reads evals/safety_v13/user_labels.csv and user_empty.csv

Every problem found in any row is listed together; nothing is saved while problems remain."""
import csv
import importlib
import json
import sys
from pathlib import Path

from evals.safety_label_notes import check_row

ATTRIBUTION = {"target", "other", "pooled", "unresolved"}
KIND = {"death", "serious", "event"}


def number(text, kind):
    return None if text == "-" else kind(text)


def convert(rows, none_rows, cases, add, empty, evidence_log=None):
    """Fill the reference statements through add/empty. Returns the list of problems (empty = all good)."""
    problems = []
    covered = {r["case_id"] for r in rows} | set(none_rows)
    for case_id in cases:
        if case_id not in covered:
            problems.append(f"{case_id}: not in either file")
    for case_id in set(rows_case for rows_case in {r["case_id"] for r in rows} & set(none_rows)):
        problems.append(f"{case_id}: listed both with statements and as nothing to extract")
    for case_id in sorted(set(none_rows) | {r["case_id"] for r in rows}):
        if case_id not in cases:
            problems.append(f"{case_id}: unknown case")
    for case_id in cases:
        result = none_rows.get(case_id, "")
        empty(case_id, "Labels supplied by the owner (CSV).", doc="review" if result.startswith("NOT TRIAL RESULTS") else "trial_results")
    for number_, row in enumerate(rows, start=2):
        where = f"row {number_} ({row['case_id']} S{row['sentence']})"
        if row["case_id"] not in cases:
            continue
        if row["kind"] not in KIND:
            problems.append(f"{where}: kind must be death, serious or event")
            continue
        if row["attribution"] not in ATTRIBUTION:
            problems.append(f"{where}: attribution must be target, other, pooled or unresolved")
            continue
        fields, found = check_row(row["kind"], row["note"])
        problems += [f"{where}: {p}" for p in found]
        if found:
            continue
        group = row["group"]
        evidence = fields.pop("evidence_sentences", None)
        arm_alias = fields.pop("arm_alias", None)
        extra = {}
        if arm_alias:      # accepted alternative arm wordings written by the labeller from the abstract; the usual default aliases stay
            defaults = [] if group in ("all", "-") else [group + " group", group + "-treated patients"]
            extra = {"aliases": {"arm": list(dict.fromkeys(defaults + arm_alias))}}
        if evidence and evidence_log is not None:
            evidence_log.append({"case_id": row["case_id"], "sentence": int(row["sentence"]), "kind": row["kind"],
                                 "term": row["term"], "group": group, "evidence_sentences": evidence})
        try:
            add(row["case_id"], int(row["sentence"]), row["kind"], arm=None if group in ("all", "-") else group,
                term=None if row["term"] == "-" else row["term"], count=number(row["count"], int),
                denominator=number(row["denominator"], int), percent=number(row["percent"], float),
                attribution=row["attribution"], **{k: v for k, v in fields.items() if k != "claim_family"},
                **({"claim_family": fields["claim_family"]} if "claim_family" in fields else {}), **extra)
        except Exception as error:      # a sentence number outside the abstract, a bad value, and so on
            problems.append(f"{where}: {error}")
    return problems


def main(version):
    folder = Path(f"evals/safety_{version}")
    sources = importlib.import_module(f"evals.label_safety_{version}_sources")
    rows = list(csv.DictReader(open(folder / "user_labels.csv", encoding="utf-8")))
    none_rows = {r["case_id"]: r["result"] for r in csv.DictReader(open(folder / "user_empty.csv", encoding="utf-8"))}
    evidence_log = []
    problems = convert(rows, none_rows, sources.CASES, sources.add, sources.empty, evidence_log)
    if problems:
        print(len(problems), "problems; nothing saved:")
        for problem in problems:
            print(" -", problem)
        raise SystemExit(1)
    ids = list(sources.LABELS)
    sources.save(ids, f"ALL_{len(ids)}")
    (folder / "label_evidence.json").write_text(json.dumps(evidence_log, indent=2, ensure_ascii=False), encoding="utf-8")   # sentences used under rules 3 and 4
    print("saved", len(ids), "cases,", sum(len(v["statements"]) for v in sources.LABELS.values()), "statements")


if __name__ == "__main__":
    main(sys.argv[1])
