"""Supplementary stress test of the LOCKED denominator guard (the guard files are not changed). The earlier development sets contain no omissions to fill (the reader gave the denominators),
so every reader denominator is blanked and the guard is asked to restore only what the list structure allows. A fill is correct when it equals the paired gold denominator.
Also counts sentences that contain a denominator anchor at all.

  python -m evals.replay_safety_denominator_guard_blanked"""
import collections
import json

from evals.replay_safety_denominator_guard import SETS, digits, load
from evals.safety_denominator_inherit_dev1 import anchor_groups, inherit_denominators, normalize
from evals.safety_semantic_scoring import semantic_scoring
from evals.safety_v4_reference import pair_statements
from trialtrace.safety.safety_baseline import safety_sentence_spans
from trialtrace.safety.safety_llm import ModelSafetyStatement


def main():
    total, rows = collections.Counter(), []
    for name in SETS:
        items, saved = load(name)
        for item in items:
            case, reference = item["case"], item["reference"]
            statements = [ModelSafetyStatement(**s) for s in saved[case["case_id"]]["reading"]["statements"]]
            target = [s for s in reference.statements if s.attribution == "target"]
            with semantic_scoring(True):
                gold_of = {si: target[gi] for gi, si in pair_statements(target, statements).items()}
            spans = safety_sentence_spans(case["abstract"])
            by_sentence = collections.defaultdict(list)
            for index, statement in enumerate(statements):
                by_sentence[statement.sentence].append(index)
            for number, indexes in by_sentence.items():
                sentence = case["abstract"][spans[number - 1][0]:spans[number - 1][1]]
                anchored = bool(anchor_groups(normalize(sentence)))
                total["sentences"] += 1
                total["sentences_with_an_anchor"] += anchored
                blanked = [statements[i].model_copy(update={"denominator": None}) for i in indexes]
                found = inherit_denominators(sentence, blanked)
                total["sentences_acted_on"] += bool(found)
                for entry in found:
                    gold = gold_of.get(indexes[entry.index])
                    result = "unpaired" if gold is None else "gold_empty" if gold.denominator is None else "correct" if gold.denominator == entry.denominator else "incorrect"
                    total["fills_" + result] += 1
                    rows.append({"set": name, "case_id": case["case_id"], "sentence": number, "term": blanked[entry.index].term, "arm": blanked[entry.index].arm, "inherited": entry.denominator,
                                 "gold": None if gold is None else gold.denominator, "result": result})
    print(dict(total))
    for row in rows:
        if row["result"] != "correct":
            print("  CHECK", row)
    (json.loads if False else (lambda x: x))(None)


if __name__ == "__main__":
    main()
