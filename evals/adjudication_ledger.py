"""Statement-level ledger for finished sets (no model calls). Development analysis only; frozen scores are not changed.
For every target label: is it fully correct (a) as frozen, legacy scoring, (b) with canonical grade and cause, (c) after
replaying the saved model answer through the CURRENT guards with canonical scoring? Also lists extras."""
import csv
import json
import sys
from pathlib import Path

from evals.run_safety_v7 import load_items
from evals.safety_v4_reference import FIELDS, field_correct, pair_statements
from trialtrace.safety.safety_llm import ModelSafetyStatement, reading_from_answer


def ledger(version, reader="reader_a"):
    folder = Path(f"evals/safety_{version}")
    items = load_items(folder, check_lock=False)
    outputs = json.load(open(folder / "run" / f"outputs_{reader}.json", encoding="utf-8"))
    rows, extras = [], []
    for item in items:
        case, reference = item["case"], item["reference"]
        old = outputs[case["case_id"]]["reading"]
        old_statements = [ModelSafetyStatement(**s) for s in old["statements"]]
        text = (old.get("llm") or {}).get("text")
        new_statements = old_statements
        if text:
            new_statements = reading_from_answer(case["pmid"], case["abstract"], text, target_nct_id=case["nct_id"]).statements
        target = [s for s in reference.statements if s.attribution == "target"]

        def fields_wrong(statements, canonical, gold, predicted):
            applicable = [f for f in FIELDS if f != "event_scope" or gold.kind == "event"]
            return [f for f in applicable if not field_correct(gold, predicted, f, canonical=canonical)]

        old_pairs, new_pairs = pair_statements(target, old_statements), pair_statements(target, new_statements)
        for gi, gold in enumerate(target):
            row = {"set": version, "case_id": case["case_id"], "sentence": gold.sentence, "kind": gold.kind, "term": gold.term or "",
                   "label_group": gold.arm or "", "count": gold.count, "percent": gold.percent}
            if gi not in old_pairs:
                row["frozen"] = "missed"
                row["wrong_fields_frozen"] = ""
            else:
                wrong = fields_wrong(old_statements, False, gold, old_statements[old_pairs[gi]])
                row["frozen"] = "correct" if not wrong else "wrong fields"
                row["wrong_fields_frozen"] = " ".join(wrong)
            if gi in old_pairs:
                row["canonical_scoring"] = "correct" if not fields_wrong(old_statements, True, gold, old_statements[old_pairs[gi]]) else "wrong fields"
            else:
                row["canonical_scoring"] = "missed"
            if gi not in new_pairs:
                row["current_code"] = "missed"
                row["wrong_fields_current"] = ""
                row["label_vs_reader"] = ""
            else:
                wrong = fields_wrong(new_statements, True, gold, new_statements[new_pairs[gi]])
                row["current_code"] = "correct" if not wrong else "wrong fields"
                row["wrong_fields_current"] = " ".join(wrong)
                predicted = new_statements[new_pairs[gi]]
                row["label_vs_reader"] = "; ".join(f"{f}: label={getattr(gold, f)!r} reader={getattr(predicted, f)!r}" for f in wrong)
            row["cause"] = ""      # to be classified by the owner: representation / system error / reference-or-conversion error / unresolved ambiguity
            rows.append(row)
        matched_new = set(new_pairs.values())
        for si, statement in enumerate(new_statements):
            if si not in matched_new:
                extras.append({"set": version, "case_id": case["case_id"], "sentence": statement.sentence, "kind": statement.kind,
                               "term": statement.term or "", "group": statement.arm or "", "count": statement.count, "percent": statement.percent})
    return rows, extras


if __name__ == "__main__":
    all_rows, all_extras = [], []
    for version in sys.argv[1:]:
        rows, extras = ledger(version)
        all_rows += rows
        all_extras += extras
        n = len(rows)
        tally = lambda key, value: sum(r[key] == value for r in rows)
        print(version, "target statements", n, "| fully correct: frozen", tally("frozen", "correct"),
              "canonical", tally("canonical_scoring", "correct"), "current code", tally("current_code", "correct"),
              "| missed: frozen", tally("frozen", "missed"), "current", tally("current_code", "missed"),
              "| extras (current code)", len(extras))
    out = Path("docs/SAFETY_ADJUDICATION_LEDGER.csv")
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(all_rows[0]))
        writer.writeheader()
        writer.writerows(all_rows)
    with Path("docs/SAFETY_ADJUDICATION_EXTRAS.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(all_extras[0]))
        writer.writeheader()
        writer.writerows(all_extras)
