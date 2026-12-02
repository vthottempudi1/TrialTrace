"""Builds the v14 labelling sheet from the frozen selection. No model is called. Abstracts are in shuffled order so the set is not visible while labelling; the set key is a separate file."""
import json
import random
from pathlib import Path

from trialtrace.safety.safety_baseline import safety_sentence_spans

FOLDER = Path("evals/safety_v14")
OUT = FOLDER / "labelling"
SEED = 20261203

HEADER = """# My labels (safety v14)

One block per abstract. Under each, write one line per statement; write `none` if the abstract has no statements,
and `NOT TRIAL RESULTS (review/protocol/other)` if it is not a results paper.

Line format (use - for anything not stated):
sentence# | kind (death/serious/event) | term (events only) | group | count | denominator | percent | target/other/pooled | note

Rules: same conventions as v13 (evals/safety_v13/CONVENTIONS.md). Exact numbers only (never calculate); exclude baseline,
approximate/bounded numbers, efficacy outcomes, withdrawals, unnamed adverse events.
Sentence numbers below are the numbers to use. The order is shuffled; the set of each abstract is not shown.

"""


def main():
    sets = json.loads((FOLDER / "selection" / "sets.json").read_text(encoding="utf-8"))["sets"]
    rows = []
    for set_name, items in sets.items():
        for item in items:
            rows.append((set_name, item["nct_id"], item["pmid"]))
    random.Random(SEED).shuffle(rows)
    OUT.mkdir(exist_ok=True)
    blocks = [HEADER]
    key = {}
    for number, (set_name, nct_id, pmid) in enumerate(rows, start=1):
        case_id = f"{nct_id}-{pmid}"
        record = json.loads((FOLDER / "selection" / "abstracts" / f"{nct_id}.json").read_text(encoding="utf-8"))
        text = record["abstract"]
        lines = [f"## {number:03d}  {case_id}", ""]
        for index, (start, end) in enumerate(safety_sentence_spans(text), start=1):
            lines.append(f"{index}. {text[start:end].strip()}")
        lines += ["", "LABELS:", "", ""]
        blocks.append(chr(10).join(lines))
        key[case_id] = {"order": number, "set": set_name, "nct_id": nct_id, "pmid": pmid}
    (OUT / "LABEL_SHEET.md").write_text(chr(10).join(blocks), encoding="utf-8")
    (OUT / "set_key.json").write_text(json.dumps(key, indent=2), encoding="utf-8")
    print(f"wrote {len(rows)} abstracts to {OUT / 'LABEL_SHEET.md'}")


if __name__ == "__main__":
    main()
