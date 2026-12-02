"""Analysis only (no scoring change): list every arm and denominator mismatch of the v14 real run, with the sentences needed to judge it.

  python -m evals.analyze_safety_v14_fields      writes evals/safety_v14/real/analysis/{arm_mismatches,denominator_mismatches}.json and a readable .txt of each"""
import json
import re
from pathlib import Path

from evals.safety_semantic_scoring import semantic_scoring
from evals.safety_v14_real import REAL, build_references, load_cases
from evals.safety_v4_reference import SCORING, field_correct, pair_statements
from trialtrace.safety.safety_baseline import safety_sentence_spans
from trialtrace.safety.safety_llm import ModelSafetyStatement

OUT = REAL / "analysis"
STOP = {"the", "and", "of", "with", "plus", "group", "arm", "patients", "or", "in", "a", "mg", "once", "daily", "twice", "treated", "-treated"}


def words(text):
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP}


def sentences(abstract):
    return [abstract[a:b].strip() for a, b in safety_sentence_spans(abstract)]


def supporting(abstract, source_number, *arms):
    """Other sentences that mention a word of either arm name (where the groups are defined or described)."""
    wanted = set().union(*[words(a) for a in arms if a])
    found = []
    for number, text in enumerate(sentences(abstract), start=1):
        if number != source_number and wanted & words(text):
            found.append((number, text))
    return found[:4]


def pairs_for(cases, references, outputs):
    SCORING["canonical"] = True
    with semantic_scoring(True):
        for case_id, out in outputs.items():
            target = [s for s in references[case_id].statements if s.attribution == "target"]
            accepted = [ModelSafetyStatement(**s) for s in out["reading"]["statements"]]
            for gold_index, reader_index in pair_statements(target, accepted).items():
                yield case_id, target[gold_index], accepted[reader_index]


def main():
    cases = load_cases()
    references, problems = build_references(cases)
    assert not problems
    outputs = {c: json.loads((REAL / "run" / f"{c}.json").read_text(encoding="utf-8")) for c in cases}
    arm_rows, denominator_rows = [], []
    for case_id, gold, reader in pairs_for(cases, references, outputs):
        abstract = cases[case_id]["abstract"]
        base = {"case_id": case_id, "set": cases[case_id]["set"], "sentence": gold.sentence, "kind": gold.kind, "term": gold.term,
                "source_sentence": sentences(abstract)[gold.sentence - 1]}
        with semantic_scoring(True):
            arm_ok = field_correct(gold, reader, "arm")
            denominator_ok = field_correct(gold, reader, "denominator")
        if not arm_ok:
            arm_rows.append({**base, "gold_arm": gold.arm, "reader_arm": reader.arm, "shared_words": sorted(words(gold.arm) & words(reader.arm)),
                             "gold_only_words": sorted(words(gold.arm) - words(reader.arm)), "reader_only_words": sorted(words(reader.arm) - words(gold.arm)),
                             "gold_arm_in_sentence": bool(words(gold.arm) <= words(base["source_sentence"])),
                             "reader_arm_in_sentence": bool(words(reader.arm) <= words(base["source_sentence"])),
                             "supporting": supporting(abstract, gold.sentence, gold.arm, reader.arm)})
        if not denominator_ok:
            number = str(reader.denominator)
            denominator_rows.append({**base, "arm": gold.arm, "gold_denominator": gold.denominator, "reader_denominator": reader.denominator,
                                     "reader_denominator_in_sentence": number in re.sub(r"(?<=\d),(?=\d{3})", "", base["source_sentence"]),
                                     "reader_denominator_in_abstract": number in re.sub(r"(?<=\d),(?=\d{3})", "", abstract),
                                     "gold_count": gold.count, "reader_count": reader.count, "gold_percent": gold.percent})
    OUT.mkdir(parents=True, exist_ok=True)
    for name, rows in (("arm_mismatches", arm_rows), ("denominator_mismatches", denominator_rows)):
        (OUT / f"{name}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
        lines = []
        for number, row in enumerate(rows, start=1):
            lines.append(f"[{number}] {row['case_id']} set {row['set']} S{row['sentence']} {row['kind']} {row.get('term') or ''}")
            lines.append("  SENTENCE: " + row["source_sentence"])
            if name == "arm_mismatches":
                lines.append(f"  GOLD ARM:   {row['gold_arm']}")
                lines.append(f"  READER ARM: {row['reader_arm']}   (gold in sentence: {row['gold_arm_in_sentence']}, reader in sentence: {row['reader_arm_in_sentence']})")
                for sentence_number, text in row["supporting"]:
                    lines.append(f"  also S{sentence_number}: {text[:260]}")
            else:
                lines.append(f"  ARM: {row['arm']} | gold count {row['gold_count']} pct {row['gold_percent']} den {row['gold_denominator']} | reader count {row['reader_count']} den {row['reader_denominator']}"
                             f" (in sentence: {row['reader_denominator_in_sentence']}, in abstract: {row['reader_denominator_in_abstract']})")
            lines.append("")
        (OUT / f"{name}.txt").write_text(chr(10).join(lines), encoding="utf-8")
    print(len(arm_rows), "arm mismatches;", len(denominator_rows), "denominator mismatches")


if __name__ == "__main__":
    main()
