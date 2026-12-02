"""Replay of the LOCKED denominator-inheritance candidate on earlier development sets (v8-v13, reader A answers as saved). Development evidence only; no model call.

  python -m evals.replay_safety_denominator_guard

The guard is run on EVERY sentence that has at least one reader statement, including sentences where it should do nothing. Reported: sentences examined and acted on; correct, incorrect, gold-empty and unpaired fills;
eligible omissions (gold has a denominator, reader left it empty) filled and left unresolved; overwritten denominators; whole-record rescoring (every field) before and after, with any regression listed;
supporting-span checks. An incorrect fill blocks adoption until investigated."""
import collections
import copy
import json
import re
from pathlib import Path

from evals import score_safety_v4
from evals.run_safety_v7 import load_items
from evals.safety_denominator_inherit_dev1 import inherit_denominators, normalize
from evals.safety_semantic_scoring import semantic_scoring
from evals.safety_v4_reference import FIELDS, SCORING, field_correct, pair_statements
from trialtrace.safety.safety_baseline import safety_sentence_spans
from trialtrace.safety.safety_llm import ModelSafetyStatement

SETS = ["v8", "v9", "v10", "v11", "v12", "v13"]
OUT = Path("evals/safety_dev1_replay")


def digits(text):
    return re.sub(r"(?<=\d),(?=\d{3})", "", text)


def load(name):
    data = load_items(Path(f"evals/safety_{name}"), check_lock=False)
    items = data if isinstance(data, list) else data[0]
    saved = json.loads(Path(f"evals/safety_{name}/run/outputs_reader_a.json").read_text(encoding="utf-8"))
    return [i for i in items if i["cohort"] == "naturalistic" and i["case"]["case_id"] in saved], saved


def all_fields(gold, reader):
    return all(field_correct(gold, reader, f) for f in FIELDS if f != "event_scope" or gold.kind == "event")


def replay_set(name):
    items, saved = load(name)
    after = copy.deepcopy(saved)
    stats = collections.Counter()
    fills, problems = [], []
    for item in items:
        case, reference = item["case"], item["reference"]
        out_before, out_after = saved[case["case_id"]], after[case["case_id"]]
        statements = [ModelSafetyStatement(**s) for s in out_before["reading"]["statements"]]
        target = [s for s in reference.statements if s.attribution == "target"]
        with semantic_scoring(True):
            pairs = pair_statements(target, statements)
        gold_of = {si: target[gi] for gi, si in pairs.items()}
        spans = safety_sentence_spans(case["abstract"])
        by_sentence = collections.defaultdict(list)
        for index, statement in enumerate(statements):
            by_sentence[statement.sentence].append(index)
        for number, indexes in by_sentence.items():
            stats["sentences_examined"] += 1
            sentence = case["abstract"][spans[number - 1][0]:spans[number - 1][1]]
            found = inherit_denominators(sentence, [statements[i] for i in indexes])
            if found:
                stats["sentences_acted_on"] += 1
            for entry in found:
                real = indexes[entry.index]
                if statements[real].denominator is not None:
                    stats["overwritten_existing_denominators"] += 1
                out_after["reading"]["statements"][real]["denominator"] = entry.denominator
                gold = gold_of.get(real)
                kind = "unpaired" if gold is None else "gold_empty" if gold.denominator is None else "correct" if gold.denominator == entry.denominator else "incorrect"
                stats[f"fills_{kind}"] += 1
                anchor_ok = str(entry.denominator) in digits(entry.anchor) and (statements[real].arm or "").lower().split()[0] in entry.anchor.lower() and entry.anchor in normalize(sentence)
                stats["span_ok" if anchor_ok else "span_failed"] += 1
                fills.append({"set": name, "case_id": case["case_id"], "sentence": number, "term": statements[real].term, "arm": statements[real].arm, "inherited": entry.denominator,
                              "gold_denominator": None if gold is None else gold.denominator, "result": kind, "span_ok": anchor_ok, "sentence_text": sentence if kind != "correct" or not anchor_ok else None,
                              "anchor": entry.anchor, "between": entry.between})
        for si, gold in gold_of.items():
            if gold.denominator is not None and statements[si].denominator is None:
                stats["eligible_omissions"] += 1
                filled = after[case["case_id"]]["reading"]["statements"][si]["denominator"] is not None
                stats["omissions_filled" if filled else "omissions_unresolved"] += 1
                if not filled:
                    number = statements[si].sentence
                    sentence = case["abstract"][spans[number - 1][0]:spans[number - 1][1]]
                    stats["unresolved_number_in_same_sentence" if str(gold.denominator) in digits(sentence) else "unresolved_number_not_in_sentence"] += 1
            changed = after[case["case_id"]]["reading"]["statements"][si]["denominator"] != saved[case["case_id"]]["reading"]["statements"][si]["denominator"]
            if changed:
                before_ok = all_fields(gold, statements[si])
                new_statement = ModelSafetyStatement(**after[case["case_id"]]["reading"]["statements"][si])
                after_ok = all_fields(gold, new_statement)
                stats["records_improved"] += (not before_ok) and after_ok
                if before_ok and not after_ok:
                    stats["records_regressed"] += 1
                    problems.append({"set": name, "case_id": case["case_id"], "sentence": statements[si].sentence, "term": statements[si].term, "arm": statements[si].arm})
    SCORING["canonical"] = True
    result = {}
    for label, data in (("before", saved), ("after", after)):
        with semantic_scoring(True):
            counts = score_safety_v4.score(items, data)
        result[label] = {"labels": counts["target_labels"], "matched": counts["target_matches"], "predicted": counts["accepted_target_predictions"], "all_fields": counts["all_fields_correct"],
                         "denominator": counts["fields"]["denominator"]["correct"], "denominator_total": counts["fields"]["denominator"]["total"]}
    return dict(stats), fills, problems, result


def main():
    OUT.mkdir(exist_ok=True)
    total, every_fill, every_problem = collections.Counter(), [], []
    for name in SETS:
        if not Path(f"evals/safety_{name}/run/outputs_reader_a.json").exists():
            print(name, "no reader A outputs, skipped")
            continue
        stats, fills, problems, result = replay_set(name)
        total.update(stats)
        every_fill += fills
        every_problem += problems
        print(f"{name}: {stats}")
        print(f"   whole-record scoring before {result['before']}  after {result['after']}")
    (OUT / "replay_fills.json").write_text(json.dumps({"totals": dict(total), "fills": every_fill, "regressions": every_problem}, indent=1, ensure_ascii=False), encoding="utf-8")
    print("TOTAL", dict(total))
    for fill in every_fill:
        if fill["result"] != "correct" or not fill["span_ok"]:
            print("  CHECK", fill["set"], fill["case_id"], "S", fill["sentence"], fill["term"], fill["arm"], "inherited", fill["inherited"], "gold", fill["gold_denominator"], fill["result"], "span_ok", fill["span_ok"])
            print("     ", (fill["sentence_text"] or "")[:420])
    print("regressions:", every_problem)


if __name__ == "__main__":
    main()
