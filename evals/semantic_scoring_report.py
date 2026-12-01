"""DEVELOPMENT report: original scoring beside semantic scoring (version 3) and amended development references (amendments 1-3).

    python -m evals.semantic_scoring_report

Rows: the same saved reader A statements scored four ways. The first row is the original reported scoring and is never replaced.
Every statement that becomes correct (or a pairing that appears) only because of the semantic rule is listed, so each equivalence can be inspected.
Amended references and semantic scoring are post-hoc analysis, not validation; v10-v13 are development data."""
import json
from pathlib import Path

from evals.fewshot_dev import amended_reference
from evals.run_safety_v7 import load_items
from evals.safety_semantic_scoring import semantic_scoring
from evals.safety_v4_reference import FIELDS, ReferenceCase, field_correct, pair_statements
from trialtrace.safety.safety_llm import ModelSafetyStatement, reading_from_answer

SETS = ["v13", "v12", "v11", "v10"]


def statements_of(name, item, source):
    case = item["case"]
    if source == "frozen":
        saved = json.loads(Path(f"evals/safety_{name}/run/outputs_reader_a.json").read_text(encoding="utf-8"))
        return [ModelSafetyStatement(**s) for s in saved[case["case_id"]]["reading"]["statements"]]
    path = Path("evals/detail_dev/run") / name / f"{case['case_id']}.json"
    if not path.exists():
        return None
    llm = json.loads(path.read_text(encoding="utf-8"))["llm"]
    return reading_from_answer(case["pmid"], case["abstract"], llm["text"], target_nct_id=case["nct_id"]).statements


def score(name, items, source, amended, semantic):
    out = {"targets": 0, "predictions": 0, "matches": 0, "fully_correct": 0}
    changed = []
    with semantic_scoring(semantic):
        for item in items:
            predicted = statements_of(name, item, source)
            if predicted is None:
                continue
            row = amended_reference({"set": name, "case": item["case"], "reference": item["reference"].model_dump()}) if amended else item["reference"].model_dump()
            reference = ReferenceCase(**row)
            target = [s for s in reference.statements if s.attribution == "target"]
            pairs = pair_statements(target, predicted)
            out["targets"] += len(target)
            out["predictions"] += len(predicted)
            out["matches"] += len(pairs)
            for gi, si in pairs.items():
                applicable = [f for f in FIELDS if f != "event_scope" or target[gi].kind == "event"]
                ok = all(field_correct(target[gi], predicted[si], f, canonical=True) for f in applicable)
                out["fully_correct"] += ok
    return out


def line(label, r):
    t, m, p, f = r["targets"], r["matches"], r["predictions"], r["fully_correct"]
    return f"  {label:<46} recall {m}/{t}={100*m/t:.1f}%  precision {m}/{p}={100*m/p:.1f}%  joint {f}/{t}={100*f/t:.1f}%  conditional {f}/{m}={100*f/m:.1f}%"


def listed_equivalences(name, items, source):
    """Statements whose arm, population or event pairing differs between exact and semantic scoring, so each equivalence can be read."""
    found = []
    for item in items:
        predicted = statements_of(name, item, source)
        if predicted is None:
            continue
        target = [s for s in ReferenceCase(**item["reference"].model_dump()).statements if s.attribution == "target"]
        with semantic_scoring(False):
            exact = pair_statements(target, predicted)
        with semantic_scoring(True):
            semantic = pair_statements(target, predicted)
            for gi, si in semantic.items():
                for f in ("arm", "population"):
                    with semantic_scoring(False):
                        was = field_correct(target[gi], predicted[si], f, canonical=True)
                    if not was and field_correct(target[gi], predicted[si], f, canonical=True):
                        found.append((item["case"]["case_id"][-17:], f, getattr(target[gi], f), getattr(predicted[si], f)))
                if gi not in exact:
                    found.append((item["case"]["case_id"][-17:], "pairing by term", target[gi].term, predicted[si].term))
    return found


def main():
    for source, title in (("frozen", "FROZEN reader A answers (the runs that were scored)"), ("dev", "DEVELOPMENT run with the detail-level prompt (one run)")):
        print("=" * 100)
        print(title)
        for name in SETS:
            data = load_items(Path(f"evals/safety_{name}"), check_lock=False)
            items = data if isinstance(data, list) else data[0]
            if source == "dev" and name != "v13":
                items = [i for i in items if any(s.attribution == "target" for s in i["reference"].statements)]
            print(name)
            print(line("original references, canonical scoring (v2)", score(name, items, source, False, False)))
            print(line("original references, semantic scoring (v3)", score(name, items, source, False, True)))
            print(line("amended references 1-3, canonical scoring (v2)", score(name, items, source, True, False)))
            print(line("amended references 1-3, semantic scoring (v3)", score(name, items, source, True, True)))
            if name == "v13":
                for row in listed_equivalences(name, items, source):
                    print("     equivalence applied:", row)


if __name__ == "__main__":
    main()
