"""Few-shot development comparison on a fixed split of v8-v12 (a DEVELOPMENT holdout, not validation).

    python -m evals.fewshot_dev examples     # show the chosen examples (no model calls)
    python -m evals.fewshot_dev run          # read the test side with both prompts (model calls, resumable)
    python -m evals.fewshot_dev score        # score both prompts

A: the unchanged current prompt.  B: the same prompt plus worked examples taken ONLY from the example side.
Same model (reader A), same code, same scoring. Once the test side guides further changes it is no longer fresh."""
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evals.fewshot_split import split
from evals.safety_v4_reference import FIELDS, ReferenceCase, field_correct, pair_statements
from trialtrace.config import Settings
from trialtrace.llm import call_llm
from trialtrace.safety.safety_ensemble import reader_settings_for
from trialtrace.safety.safety_llm import SAFETY_PROMPT, reading_from_answer, with_safety_timeout

FOLDER = Path("evals/fewshot_dev")
MODEL = "gpt-6.1-sol"          # reader A of the earlier rounds
WORKERS = 3
MAX_EXAMPLE_CHARS = 2200
PLACEHOLDER = "@@ABSTRACT@@"
STUDY = {"target": "this_trial", "other": "other_study", "pooled": "pooled", "unresolved": "unclear"}


def dedupe(items):
    seen, out = set(), []
    for item in sorted(items, key=lambda i: (i["set"], i["case"]["case_id"])):
        key = item["case"]["abstract_sha256"]
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def amended_reference(item):
    """The reference row with the dated amendments applied, if any (amendments 1, 2, 3 in order; each is made from the original row for the cases it touches). Originals are untouched."""
    row = item["reference"]
    for number in ("1", "2", "3"):
        path = Path(f"evals/safety_{item['set']}/amended_{number}/{item['case']['nct_id']}/references.jsonl")
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip() and json.loads(line)["case_id"] == item["case"]["case_id"]:
                    row = json.loads(line)
    return row


def answer_json(reference):
    """The label in the reader's own answer format."""
    statements = []
    for s in reference["statements"] or []:
        statements.append({"type": s["kind"], "term": s["term"], "arm": s["arm"], "population": s["population"],
                           "event_scope": s["event_scope"], "detail_level": s["detail_level"], "count": s["count"],
                           "denominator": s["denominator"], "percent": s["percent"], "grade": s["grade"],
                           "treatment_related": s["treatment_related"], "cause": s["cause"], "all_cause": s["all_cause"],
                           "none_occurred": s["count"] == 0, "measure": s["measure"], "study": STUDY[s["attribution"]],
                           "quote": s["quote"]})
    return json.dumps({"document": reference["document"], "statements": statements}, ensure_ascii=False, indent=1)


def choose_examples(example_items):
    """Deterministic, from the example side only: one abstract per coverage need, shortest first, ties by hash."""
    def has_death_composite(item):
        # the prompt excludes outcomes that combine death with something else; an example must not contradict it
        return any(s["kind"] == "event" and "death" in (s["term"] or "").lower() for s in item["reference"]["statements"] or [])

    pool = [i for i in dedupe(example_items) if len(i["case"]["abstract"]) <= MAX_EXAMPLE_CHARS and not has_death_composite(i)]

    def statements(item, target=True):
        return [s for s in item["reference"]["statements"] or [] if (s["attribution"] == "target") == target]

    needs = [
        ("death with a cause, component", lambda i: any(s["kind"] == "death" and s["cause"] for s in statements(i))),
        ("serious total with percent", lambda i: any(s["kind"] == "serious" and s["percent"] is not None for s in statements(i))),
        ("named events per group with counts and denominators", lambda i: sum(1 for s in statements(i) if s["kind"] == "event" and s["count"] and s["denominator"]) >= 2),
        ("explicit none", lambda i: any(s["count"] == 0 for s in statements(i))),
        ("pooled or other-study claim", lambda i: bool(statements(i, False))),
        ("event class with explicit 'including' parts", lambda i: any(s["detail_level"] == "component" and s["kind"] == "event" for s in statements(i))),
        ("population stated in the sentence", lambda i: any(s["population"] for s in statements(i))),
        ("time-to-event percent", lambda i: any(s["measure"] == "time_to_event" for s in statements(i))),
        ("empty trial-results abstract", lambda i: i["reference"]["document"] == "trial_results" and not i["reference"]["statements"]),
        ("not trial results", lambda i: i["reference"]["document"] != "trial_results"),
    ]
    chosen, used = [], set()
    for name, test in needs:
        candidates = sorted((i for i in pool if test(i) and i["case"]["case_id"] not in used),
                            key=lambda i: (len(i["case"]["abstract"]), i["case"]["abstract_sha256"]))
        if candidates:
            chosen.append((name, candidates[0]))
            used.add(candidates[0]["case"]["case_id"])
    return chosen


def examples_block(example_items):
    parts = ["Worked examples. They show the answer format and the conventions to follow; they are NOT the abstract to read.\n"]
    for number, (name, item) in enumerate(choose_examples(example_items), start=1):
        reference = amended_reference(item)
        parts.append(f"<example number=\"{number}\" shows=\"{name}\">\n<abstract>\n{item['case']['abstract']}\n</abstract>\nExpected answer:\n"
                     f"{answer_json(reference)}\n</example>\n")
    return "\n".join(parts) + "\n"


def prompts(example_items, abstract, nct):
    base = SAFETY_PROMPT.format(abstract=PLACEHOLDER)
    marker = f"<abstract>\n{PLACEHOLDER}\n</abstract>"
    head = f"Target study registry ID: {nct}\n\n"
    a = head + base
    b = head + base.replace(marker, examples_block(example_items) + "Now read this abstract.\n" + marker)
    return a.replace(PLACEHOLDER, abstract), b.replace(PLACEHOLDER, abstract)


def run():
    parts, _ = split()
    test = dedupe(parts["test"])
    settings = with_safety_timeout(reader_settings_for(Settings(), MODEL))
    for name in ("A", "B"):
        (FOLDER / "run" / name).mkdir(parents=True, exist_ok=True)

    def one(item):
        case = item["case"]
        pa, pb = prompts(parts["example"], case["abstract"], case["nct_id"])
        for name, prompt in (("A", pa), ("B", pb)):
            path = FOLDER / "run" / name / f"{case['case_id']}.json"
            if path.exists():
                continue
            result = call_llm(prompt, settings)
            path.write_text(json.dumps({"case_id": case["case_id"], "prompt_sha": hashlib.sha256(prompt.encode()).hexdigest()[:12],
                                        "llm": result.model_dump(mode="json")}, ensure_ascii=False), encoding="utf-8")
        return case["case_id"]

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for done in pool.map(one, test):
            print(done, flush=True)


def readings(name, test):
    out = {}
    for item in test:
        case = item["case"]
        saved = json.loads((FOLDER / "run" / name / f"{case['case_id']}.json").read_text(encoding="utf-8"))
        llm = saved["llm"]
        if llm["status"] != "ok":
            out[case["case_id"]] = None
        else:
            out[case["case_id"]] = reading_from_answer(case["pmid"], case["abstract"], llm["text"], target_nct_id=case["nct_id"])
    return out


def score(test, results, use_amended):
    tally = dict(abstracts=0, failures=0, target_labels=0, predictions=0, matches=0, fully_correct=0, exact_text_fully_correct=0,
                 wrong_target_acceptances=0, non_target_claims=0, target_labels_demoted=0, empty_cases=0, empty_kept_empty=0,
                 rejected=0)
    fields = {f: [0, 0] for f in FIELDS}
    per_statement = {}
    for item in test:
        case_id = item["case"]["case_id"]
        reference = ReferenceCase(**(amended_reference(item) if use_amended else item["reference"]))
        reading = results[case_id]
        tally["abstracts"] += 1
        target = [s for s in reference.statements if s.attribution == "target"]
        other = [s for s in reference.statements if s.attribution != "target"]
        if reading is None:
            tally["failures"] += 1
            tally["target_labels"] += len(target)
            continue
        predicted, demoted = reading.statements, reading.non_target
        tally["target_labels"] += len(target)
        tally["predictions"] += len(predicted)
        tally["non_target_claims"] += len(demoted)
        tally["rejected"] += len(reading.rejected)
        pairs = pair_statements(target, predicted)
        tally["matches"] += len(pairs)
        for gi, si in pairs.items():
            applicable = [f for f in FIELDS if f != "event_scope" or target[gi].kind == "event"]
            right = [field_correct(target[gi], predicted[si], f, canonical=True) for f in applicable]
            for f, ok in zip(applicable, right):
                fields[f][0] += ok
                fields[f][1] += 1
            tally["fully_correct"] += all(right)
            tally["exact_text_fully_correct"] += all(field_correct(target[gi], predicted[si], f, canonical=False) for f in applicable)
            per_statement[(case_id, gi)] = all(right)
        leftover = [p for i, p in enumerate(predicted) if i not in set(pairs.values())]
        tally["wrong_target_acceptances"] += len(pair_statements(other, leftover)) if other and leftover else 0
        tally["target_labels_demoted"] += len(pair_statements([t for gi, t in enumerate(target) if gi not in pairs], demoted)) if demoted else 0
        if not reference.statements and reference.document == "trial_results":
            tally["empty_cases"] += 1
            tally["empty_kept_empty"] += not predicted
    tally["recall"] = round(tally["matches"] / max(1, tally["target_labels"]), 3)
    tally["precision"] = round(tally["matches"] / max(1, tally["predictions"]), 3)
    tally["fully_correct_recall"] = round(tally["fully_correct"] / max(1, tally["target_labels"]), 3)
    tally["conditional_all_fields"] = round(tally["fully_correct"] / max(1, tally["matches"]), 3)
    tally["fields"] = {f: f"{a}/{b}" for f, (a, b) in fields.items()}
    return tally, per_statement


def report():
    parts, _ = split()
    test = dedupe(parts["test"])
    out = {}
    for use_amended in (False, True):
        key = "amended_references" if use_amended else "original_references"
        scored = {}
        for name in ("A", "B"):
            scored[name], per = score(test, readings(name, test), use_amended)
            scored[name + "_per"] = per
        a, b = scored["A_per"], scored["B_per"]
        both = set(a) | set(b)
        out[key] = {"A_unchanged_prompt": scored["A"], "B_few_shot": scored["B"],
                    "fully_correct_only_A": sum(a.get(k, False) and not b.get(k, False) for k in both),
                    "fully_correct_only_B": sum(b.get(k, False) and not a.get(k, False) for k in both)}
    (FOLDER / "report.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "examples":
        parts, _ = split()
        for name, item in choose_examples(parts["example"]):
            print(f"- {name}: {item['case']['case_id']} ({item['set']}), {len(item['case']['abstract'])} characters")
    elif command == "run":
        run()
    elif command == "score":
        report()
