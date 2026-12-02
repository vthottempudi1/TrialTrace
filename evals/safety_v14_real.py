"""v14 real abstracts: load the frozen selection, turn the owner's label CSVs into reference cases, then run and score.

  python -m evals.safety_v14_real check     no model call: loads the 117 cases, converts the labels, validates them, lists every problem
  python -m evals.safety_v14_real run       one real reader call per abstract, saved per case, resumable (after the run-addendum is written)
  python -m evals.safety_v14_real score     scores the saved outputs; no model call

This file was written AFTER the system freeze (the frozen system covered only the synthetic runner). It calls the frozen reader, identity check and comparison gate
unchanged; `evals/safety_v14/run_addendum.json` records its hash before the first model call."""
import csv
import hashlib
import json
from pathlib import Path

from evals.convert_safety_labels import convert
from evals.safety_v14_verify import verify_order
from evals.safety_v4_reference import SCORING, ReferenceCase, validate_case
from trialtrace.parse.pubmed_parser import Paper
from trialtrace.safety.safety_baseline import safety_sentence_spans

FOLDER = Path("evals/safety_v14")
SELECTION = FOLDER / "selection"
LABELS = FOLDER / "labelling"
REAL = FOLDER / "real"


def load_cases():
    """The 117 frozen cases: abstract, PMID, registry safety tables and registry title."""
    from evals.select_safety_v14 import registry_for
    key = json.loads((LABELS / "set_key.json").read_text(encoding="utf-8"))
    cases = {}
    for case_id, info in key.items():
        record = json.loads((SELECTION / "abstracts" / f"{info['nct_id']}.json").read_text(encoding="utf-8"))
        registry = json.loads((SELECTION / "sources" / "registry" / f"{info['nct_id']}.json").read_text(encoding="utf-8"))
        title = registry["protocolSection"]["identificationModule"]["briefTitle"]
        cases[case_id] = {"case_id": case_id, "set": info["set"], "nct_id": info["nct_id"], "pmid": info["pmid"], "title": record["title"],
                          "abstract": record["abstract"], "registry_title": title, "safety": registry_for(info["nct_id"])}
    return cases


def make_label_functions(cases):
    labels = {}

    def empty(case_id, note="Labels supplied by the owner (CSV).", doc="trial_results"):
        labels[case_id] = dict(case_id=case_id, document=doc, notes=note, statements=[])

    def add(case_id, sentence, kind, arm=None, **fields):
        abstract = cases[case_id]["abstract"]
        start, end = safety_sentence_spans(abstract)[sentence - 1]
        statement = dict(sentence=sentence, quote=abstract[start:end], kind=kind, term=None, arm=arm, population=None, count=None, denominator=None,
                         percent=None, grade=None, treatment_related=False, cause=None, all_cause=False, measure="participant_proportion",
                         event_scope="unspecified", detail_level="total" if kind != "event" else "unspecified", claim_family=f"s{sentence}-{kind}-{arm}",
                         attribution="target", category="safety_unclear", acceptable_arm_ids=[], acceptable_event_ids=[], window="unknown",
                         population_relation="unknown", abstract_window_quote=None, registry_window_quote=None, aliases={})
        statement.update(fields)
        if arm:
            statement["aliases"].setdefault("arm", list(dict.fromkeys([arm + " group", arm + "-treated patients"])))
        if statement["population"]:
            statement["aliases"].setdefault("population", [statement["population"] + " patients"])
        if statement["attribution"] != "target":
            statement["category"] = None
        labels[case_id]["statements"].append(statement)
    return labels, add, empty


def read_label_files():
    rows = list(csv.DictReader(open(LABELS / "owner_labels_statements.csv", encoding="utf-8")))
    none_rows = {r["case_id"]: r["result"] for r in csv.DictReader(open(LABELS / "owner_labels_empty.csv", encoding="utf-8"))}
    return rows, none_rows


def build_references(cases):
    """(references, problems). References are validated against the abstract and registry; nothing is saved here."""
    rows, none_rows = read_label_files()
    labels, add, empty = make_label_functions(cases)
    problems = convert(rows, none_rows, cases, add, empty)
    references = {}
    if not problems:
        for case_id, label in labels.items():
            try:
                references[case_id] = ReferenceCase.model_validate(label)
                validate_case(references[case_id], cases[case_id], cases[case_id]["safety"])
            except Exception as error:
                problems.append(f"{case_id}: {error}")
    return references, problems


def check():
    verify_order()
    cases = load_cases()
    references, problems = build_references(cases)
    print(len(cases), "cases loaded;", len(references), "references;", sum(len(r.statements) for r in references.values()), "statements")
    for problem in problems:
        print(" -", problem)
    return cases, references, problems


def write_addendum():
    """Write-once record, before any model call: this runner's hash and the fact that it was added after the system freeze."""
    path = FOLDER / "run_addendum.json"
    if path.exists():
        return
    files = ["evals/safety_v14_real.py", "evals/convert_safety_labels.py", "evals/safety_label_notes.py"]
    record = {"kind": "run_addendum", "written_before_first_model_call": True, "files": {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in files},
              "note": "Added after the system freeze: the frozen system covered only the synthetic runner. These files call the frozen reader, identity check and "
                      "comparison gate unchanged. convert_safety_labels.py and safety_label_notes.py are older v13 code, reused unchanged.",
              "reference_freeze_sha256": hashlib.sha256((FOLDER / "reference_freeze.json").read_bytes()).hexdigest()}
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")


def read_one(case):
    from trialtrace.config import Settings
    from trialtrace.paper_reader import reader_settings
    from trialtrace.safety.safety_compare import compare_statement
    from trialtrace.safety.safety_identity import check_reading_identity
    from trialtrace.safety.safety_llm import read_safety_with_llm
    paper = Paper(pmid=case["pmid"], title=case["title"], abstract=case["abstract"])
    raw = read_safety_with_llm(paper, reader_settings(Settings()), target_nct_id=case["nct_id"])
    checked = check_reading_identity(raw, case["abstract"], case["safety"], case["registry_title"])
    comparisons = [compare_statement(statement, case["safety"]).model_dump(mode="json") for statement in checked.statements]
    return {"case_id": case["case_id"], "source_reading": raw.model_dump(mode="json"), "reading": checked.model_dump(mode="json"), "helpers": {},
            "comparisons": comparisons}


def run(workers=6):
    from concurrent.futures import ThreadPoolExecutor
    verify_order()
    cases = load_cases()
    references, problems = build_references(cases)
    if problems:
        raise SystemExit("label problems, no model call: " + "; ".join(problems))
    write_addendum()
    out = REAL / "run"
    out.mkdir(parents=True, exist_ok=True)
    todo = [case for case in cases.values() if not (out / f"{case['case_id']}.json").exists()]

    def work(case):
        result = read_one(case)
        (out / f"{case['case_id']}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        return case["case_id"], result["reading"]["status"], len(result["reading"]["statements"])

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for case_id, status, count in pool.map(work, todo):
            print(case_id, status, count, flush=True)


def score_all():
    from evals.safety_semantic_scoring import semantic_scoring
    from evals.score_safety_v4 import score
    cases = load_cases()
    references, problems = build_references(cases)
    if problems:
        raise SystemExit("label problems: " + "; ".join(problems))
    outputs = {cid: json.loads((REAL / "run" / f"{cid}.json").read_text(encoding="utf-8")) for cid in cases if (REAL / "run" / f"{cid}.json").exists()}
    result = {"cases_scored": len(outputs), "cases_missing": sorted(set(cases) - set(outputs)), "scoring": {}}
    groups = {"all": list(outputs), **{name: [c for c in outputs if cases[c]["set"] == name] for name in ("B", "A", "C")}}
    SCORING["canonical"] = True
    for version, semantic in (("v2_original", False), ("v3_semantic", True)):
        with semantic_scoring(semantic):
            for name, ids in groups.items():
                items = [{"case": cases[c], "reference": references[c]} for c in ids]
                counts = score(items, outputs)
                counts.pop("targets", None)
                result["scoring"][f"{version}/{name}"] = counts
    verified = []
    for cid, out in outputs.items():
        for index, comparison in enumerate(out["comparisons"]):
            if comparison["category"] in ("safety_consistent", "safety_number_differs"):
                verified.append({"case_id": cid, "set": cases[cid]["set"], "statement": index, "category": comparison["category"]})
    result["verified_comparisons"] = verified
    result["comparison_categories"] = {}
    for out in outputs.values():
        for comparison in out["comparisons"]:
            result["comparison_categories"][comparison["category"]] = result["comparison_categories"].get(comparison["category"], 0) + 1
    (REAL / "scores.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    for key, counts in result["scoring"].items():
        labels, hits, preds, full = counts["target_labels"], counts["target_matches"], counts["accepted_target_predictions"], counts["all_fields_correct"]
        print(key, "labels", labels, "matched", hits, "predicted", preds, "all_fields", full, "failures", counts["reading_failures"])
    print("verified comparisons:", len(verified), "categories:", result["comparison_categories"])


if __name__ == "__main__":
    import sys
    action = sys.argv[1:] or ["?"]
    {"check": check, "run": run, "score": score_all}.get(action[0], lambda: sys.exit("use: check | run | score"))()
