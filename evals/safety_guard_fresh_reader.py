"""Check 2 for the guard fresh test: the frozen reader A on the abstracts, then the locked guard on the reader's statements (protocol section 5, amendment 2).

  python -m evals.safety_guard_fresh_reader run      model calls (one per abstract), saved write-once per PMID under evals/safety_guard_fresh/reader/
  python -m evals.safety_guard_fresh_reader score    no model call: pair reader statements with the owner's labelled items, run the guard, judge from the labels

Pairing: a labelled item pairs with a reader statement of the same abstract sentence that has the same count (or, when the label has no count, the same percent) and a close percent; arm wording breaks ties.
Reported: eligible omissions (labelled denominator on a justified item, reader left it empty), fills (correct, incorrect, on items labelled no, on unpaired or unlabelled statements), overwritten denominators,
denominator-field correctness of paired records before and after (improved, unchanged, regressed). Benefit is reported apart from the Check 1 decision; zero eligible omissions means the benefit is untested."""
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from evals.safety_denominator_inherit_dev1 import inherit_denominators, normalize
from evals.safety_guard_fresh_score import EXCLUDED_SAME_TRIAL, FOLDER, load_identity, load_rows, sentence_texts, span_ok, wilson
from evals.safety_semantic_scoring import arm_equal
from trialtrace.parse.pubmed_parser import Paper, parse_article
from trialtrace.safety.safety_baseline import safety_sentence_spans
from trialtrace.safety.safety_llm import ModelSafetyStatement

OUT = FOLDER / "reader"


def abstracts():
    """pmid -> (abstract, title, listed NCT) for the labelled abstracts, from the saved PubMed batches."""
    wanted = {r["pmid"] for r in load_rows()} - EXCLUDED_SAME_TRIAL
    found = {}
    for path in sorted((FOLDER / "sources").glob("batch_*.xml")):
        for article in ET.fromstring(path.read_bytes()).findall("PubmedArticle"):
            pmid = article.findtext("MedlineCitation/PMID")
            if pmid in wanted:
                paper = parse_article(article)
                found[pmid] = paper
    return found


def run(workers=6):
    from concurrent.futures import ThreadPoolExecutor
    from trialtrace.config import Settings
    from trialtrace.paper_reader import reader_settings
    from trialtrace.safety.safety_llm import read_safety_with_llm
    papers = abstracts()
    OUT.mkdir(parents=True, exist_ok=True)
    settings = reader_settings(Settings())
    todo = [p for p in papers.values() if not (OUT / f"{p.pmid}.json").exists()]

    def work(paper):
        raw = read_safety_with_llm(Paper(pmid=paper.pmid, title=paper.title, abstract=paper.abstract), settings, target_nct_id=(paper.listed_nct_ids[0] if paper.listed_nct_ids else None))
        (OUT / f"{paper.pmid}.json").write_text(json.dumps(raw.model_dump(mode="json"), indent=1, ensure_ascii=False), encoding="utf-8")
        return paper.pmid, raw.status, len(raw.statements)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for pmid, status, count in pool.map(work, todo):
            print(pmid, status, count, flush=True)


def pair(items, statements):
    """labelled item index -> reader statement index, one to one."""
    taken, paired = set(), {}
    for index, item in enumerate(items):
        options = []
        for j, s in enumerate(statements):
            if j in taken:
                continue
            same_count = item["count"] is not None and s.count == item["count"]
            same_percent = item["percent"] is not None and s.percent is not None and abs(s.percent - item["percent"]) < 0.051
            if item["count"] is not None and not same_count:
                continue
            if item["count"] is None and not same_percent:
                continue
            if item["count"] is not None and item["percent"] is not None and s.percent is not None and not same_percent:
                continue
            options.append((0 if (s.arm and item["arm"] and (arm_equal(s.arm, item["arm"]) or arm_equal(item["arm"], s.arm))) else 1, j))
        if options:
            _, j = min(options)
            taken.add(j)
            paired[index] = j
    return paired


def score():
    rows, texts, identity = load_rows(), sentence_texts(), load_identity()
    unknown = {p for p, v in identity.items() if v == "unknown"}
    papers = abstracts()
    by_pmid = {}
    for row in rows:
        if row["pmid"] not in EXCLUDED_SAME_TRIAL:
            by_pmid.setdefault(row["pmid"], {}).setdefault(row["sentence"], []).append(row)
    totals = {"pairs": 0, "items": 0, "unpaired_items": 0, "eligible_omissions": 0, "omissions_filled_correct": 0, "omissions_unresolved": 0, "fills": 0, "fills_correct": 0, "fills_incorrect": 0,
              "fills_on_no_items": 0, "fills_on_unpaired_or_unlabelled": 0, "overwritten": 0, "records_improved": 0, "records_regressed": 0, "span_failed": 0, "reader_denominator_already_correct": 0,
              "reader_denominator_wrong": 0}
    detail, fills_out = [], []
    for pmid, sentences in by_pmid.items():
        reading = json.loads((OUT / f"{pmid}.json").read_text(encoding="utf-8"))
        statements = [ModelSafetyStatement(**s) for s in reading["statements"]]
        spans = safety_sentence_spans(papers[pmid].abstract)
        by_sentence = {}
        for j, s in enumerate(statements):
            by_sentence.setdefault(s.sentence, []).append(j)
        for number in range(1, len(spans) + 1):
            indexes = by_sentence.get(number, [])
            if not indexes:
                continue
            sentence = papers[pmid].abstract[spans[number - 1][0]:spans[number - 1][1]]
            group = [statements[j] for j in indexes]
            found = {f.index: f for f in inherit_denominators(sentence, group)}
            items = sentences.get(number)
            pairs = pair(items, group) if items else {}
            reverse = {j: i for i, j in pairs.items()}
            for local, fill in found.items():
                totals["fills"] += 1
                if group[local].denominator is not None:
                    totals["overwritten"] += 1
                item = items[reverse[local]] if items and local in reverse else None
                if item is None:
                    kind = "unpaired_or_unlabelled"
                    totals["fills_on_unpaired_or_unlabelled"] += 1
                elif not item["justified"]:
                    kind = "on_no_item"
                    totals["fills_on_no_items"] += 1
                elif fill.denominator == item["denominator"]:
                    kind = "correct"
                    totals["fills_correct"] += 1
                else:
                    kind = "incorrect"
                totals["fills_incorrect"] += kind in ("incorrect", "on_no_item")
                ok = span_ok(fill, group[local].arm)
                totals["span_failed"] += not ok
                fills_out.append({"pmid": pmid, "sentence": number, "term": group[local].term, "arm": group[local].arm, "inherited": fill.denominator, "label": None if item is None else item["denominator"], "result": kind,
                                  "span_ok": ok, "unknown_identity": pmid in unknown, "sentence_text": sentence if kind != "correct" or not ok else None})
            if items:
                for i, item in enumerate(items):
                    totals["items"] += 1
                    if i not in pairs:
                        totals["unpaired_items"] += 1
                        continue
                    totals["pairs"] += 1
                    reader = group[pairs[i]]
                    if item["justified"] and item["denominator"] is not None:
                        if reader.denominator is None:
                            totals["eligible_omissions"] += 1
                            if pairs[i] in found:
                                filled_ok = found[pairs[i]].denominator == item["denominator"]
                                totals["omissions_filled_correct"] += filled_ok
                                totals["records_improved"] += filled_ok
                                totals["records_regressed"] += not filled_ok
                            else:
                                totals["omissions_unresolved"] += 1
                        elif reader.denominator == item["denominator"]:
                            totals["reader_denominator_already_correct"] += 1
                        else:
                            totals["reader_denominator_wrong"] += 1
                    detail.append({"pmid": pmid, "sentence": number, "term": item["term"], "arm": item["arm"], "kind": item["kind"], "label": item["denominator"], "reader": reader.denominator,
                                   "guard": found[pairs[i]].denominator if pairs[i] in found else None})
    (FOLDER / "check2_results.json").write_text(json.dumps({"totals": totals, "fills": fills_out, "items": detail}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(totals)
    for f in fills_out:
        if f["result"] != "correct" or not f["span_ok"]:
            print("CHECK", f["pmid"], f["sentence"], f["term"], f["arm"], "inherited", f["inherited"], "label", f["label"], f["result"], "span_ok", f["span_ok"])
    print("eligible omissions:", totals["eligible_omissions"], "-> benefit", "UNTESTED" if totals["eligible_omissions"] == 0 else "measured")


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "run":
        run()
    elif action == "score":
        score()
    else:
        raise SystemExit("action: run | score")
