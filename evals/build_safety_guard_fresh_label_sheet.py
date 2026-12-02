"""Label sheet for the targeted guard test (protocol section 4). Shows each full abstract with numbered sentences, in shuffled order, the sentences to label marked by number only.
Detector strata, guard output and reader output are NOT shown; the strata go to a separate key file the owner does not need. No model call.

  python -m evals.build_safety_guard_fresh_label_sheet"""
import csv
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from evals.safety_guard_fresh_search import FOLDER, SEED
from trialtrace.safety.safety_baseline import safety_sentence_spans

NCT_IN_TEXT = re.compile(r"NCT\d{8}", re.IGNORECASE)
REGISTRATION = re.compile(r"(?:ISRCTN|ChiCTR|ACTRN|EudraCT|UMIN|CTRI|DRKS|NTR)[\w-]*\d[\w-]*", re.IGNORECASE)
OUT = FOLDER / "labelling"
COLUMNS = ["pmid", "sentence", "item_no", "term", "arm", "count", "percent", "denominator", "inheritance_justified", "supporting_span", "notes"]


def load_articles(pmids):
    found = {}
    for path in sorted((FOLDER / "sources").glob("batch_*.xml")):
        for article in ET.fromstring(path.read_bytes()).findall("PubmedArticle"):
            pmid = article.findtext("MedlineCitation/PMID")
            if pmid in pmids:
                parts = ["".join(p.itertext()).strip() for p in article.findall("MedlineCitation/Article/Abstract/AbstractText")]
                found[pmid] = "\n".join(p for p in parts if p)
    return found


def main():
    candidates = json.loads((FOLDER / "candidates.json").read_text(encoding="utf-8"))
    marked, key = {}, []
    for stratum, rows in candidates["chosen"].items():
        for row in rows:
            marked.setdefault(row["pmid"], {"row": row, "sentences": set()})["sentences"].add(row["sentence"])
            key.append({"pmid": row["pmid"], "sentence": row["sentence"], "stratum": stratum, "trial_key": row["trial_key"], "identity": row["identity"]})
    abstracts = load_articles(set(marked))
    order = sorted(marked, key=lambda p: hashlib.sha256(f"{SEED}:label:{p}".encode()).hexdigest())
    lines = ["# Guard test: label sheet", "",
             "For each abstract, label ONLY the marked sentence(s). For every statement item in a marked sentence, add one row to owner_labels_guard.csv: term, arm, count, percent, true denominator (blank if none),",
             "inheritance_justified (yes/no: does the sentence structure itself preserve arm binding, population and the denominator set, so a reader can take this item's denominator from the sentence?), and the supporting span quoted from the sentence.",
             "Also fill identity_checks.csv for every abstract (trial name, drug, design, registration; does it match any earlier trial you know?). Do not use AI; record exactly what you did.", ""]
    for number, pmid in enumerate(order, start=1):
        entry, text = marked[pmid], abstracts[pmid]
        spans = safety_sentence_spans(text)
        texts = [text[a:b].replace("\n", " ") for a, b in spans]
        ids = entry["row"]["nct_ids"]
        in_text = sorted(set(NCT_IN_TEXT.findall(text)) | set(REGISTRATION.findall(text)))
        lines += [f"## Abstract {number} (PMID {pmid})", f"Title: {entry['row']['title']}", f"Year: {entry['row']['year']}",
                  f"NCT ID listed by PubMed: {', '.join(ids) if ids else 'none'}", f"Registration found in the abstract text: {', '.join(in_text) if in_text else 'none'}",
                  f"**Sentence(s) to label: {', '.join(str(s) for s in sorted(entry['sentences']))}**", ""]
        lines += [f"{i}. {t}" for i, t in enumerate(texts, start=1)] + [""]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "LABEL_SHEET_GUARD.md").write_text("\n".join(lines), encoding="utf-8")
    with open(OUT / "owner_labels_guard_template.csv", "w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerow(COLUMNS)
    with open(OUT / "identity_checks_template.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["pmid", "trial_name_or_registration", "matches_earlier_trial", "how_checked"])
        for pmid in order:
            writer.writerow([pmid, "", "", ""])
    (OUT / "set_key_guard.json").write_text(json.dumps({"order": order, "marked": key}, indent=1), encoding="utf-8")
    print(len(order), "abstracts,", sum(len(m["sentences"]) for m in marked.values()), "sentences marked")


if __name__ == "__main__":
    main()
