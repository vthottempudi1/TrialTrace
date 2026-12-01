"""Second development holdout and attribution challenge set for the prompt comparison A / B / B2.

    python -m evals.fewshot_dev2 lock       # fix the eligible cases and the three prompts (hashes) BEFORE any run
    python -m evals.fewshot_dev2 run        # read holdout 2 and the challenge set with A, B, B2 (model calls, resumable)
    python -m evals.fewshot_dev2 score      # scores, field regressions, trial-clustered intervals

A = unchanged current prompt. B = A plus 9 worked examples (example side only). B2 = B with rule 2 stated in the prompt and
one more example (example side only). This is DEVELOPMENT work: preserved original scores; adjudicated results are separate."""
import csv
import hashlib
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from evals.fewshot_dev import (FOLDER, MODEL, PLACEHOLDER, WORKERS, amended_reference, answer_json, choose_examples, dedupe)
from evals.fewshot_split import groups, split
from evals.safety_v4_reference import FIELDS, ReferenceCase, field_correct, matches, pair_statements
from trialtrace.config import Settings
from trialtrace.llm import call_llm
from trialtrace.safety.safety_baseline import safety_sentence_spans
from trialtrace.safety.safety_ensemble import reader_settings_for
from trialtrace.safety.safety_llm import SAFETY_PROMPT, reading_from_answer, with_safety_timeout

DIR = FOLDER / "dev2"
OLD_DETAIL = '"detail_level": "total for an explicitly stated total, component for a cause-specific death or a part of a combined event class, otherwise unspecified",'
NEW_DETAIL = ('"detail_level": "total for an aggregate class or total reported as a whole (this does not mean all adverse events); component only when '
              'the sentence or a documented definition states the parent it belongs to (for example including ...), or for a cause-specific death; '
              'otherwise unspecified. A list of separate events does not make any of them a component",')
RULE2 = ("- Judge detail_level for each statement on its own. An aggregate class reported as a whole is total for that class. Never make an event a "
         "component because it appears near or after another event, in a list, or because it is clinically part of another harm; component needs a stated parent.\n")


def clusters(cases):
    cluster_of = {}
    for index, members in enumerate(groups(cases)):
        for nct in members:
            cluster_of[nct] = index
    return cluster_of


def inspected_case_ids(chosen_ids):
    seen = set(chosen_ids)
    for row in csv.DictReader(open("docs/SAFETY_ADJUDICATION_LEDGER.csv", encoding="utf-8")):
        if row["current_code"] != "correct":
            seen.add(row["case_id"])
    for row in csv.DictReader(open("docs/SAFETY_ADJUDICATION_EXTRAS.csv", encoding="utf-8")):
        seen.add(row["case_id"])
    for number in ("1", "2"):
        for entry in json.load(open(f"docs/SAFETY_REFERENCE_AMENDMENT_{number}.json", encoding="utf-8"))["corrections"]:
            seen.add(entry["case_id"])
    return seen


def extra_example(example_items, banned_clusters, cluster_of):
    """Rule-2 counter-example from the example side: three or more separate named events, none a component, not inspected."""
    candidates = []
    for item in dedupe(example_items):
        if cluster_of[item["case"]["nct_id"]] in banned_clusters or len(item["case"]["abstract"]) > 2200:
            continue
        statements = [s for s in item["reference"]["statements"] or [] if s["attribution"] == "target"]
        events = [s for s in statements if s["kind"] == "event" and s["detail_level"] == "unspecified"]
        if len(events) >= 3 and not any(s["detail_level"] == "component" for s in statements) \
                and not any("death" in (s["term"] or "").lower() for s in statements):
            candidates.append(item)
    candidates.sort(key=lambda i: (len(i["case"]["abstract"]), i["case"]["abstract_sha256"]))
    return candidates[0] if candidates else None


def build(parts, cases):
    cluster_of = clusters(cases)
    chosen = choose_examples(parts["example"])
    chosen_ids = {item["case"]["case_id"] for name, item in chosen}
    inspected = inspected_case_ids(chosen_ids)
    banned = {cluster_of[i["case"]["nct_id"]] for i in cases if i["case"]["case_id"] in inspected}
    counter = extra_example(parts["example"], banned, cluster_of)
    if counter is not None:
        banned.add(cluster_of[counter["case"]["nct_id"]])
    holdout = [i for i in dedupe(parts["example"]) if cluster_of[i["case"]["nct_id"]] not in banned]
    return chosen, counter, holdout, cluster_of


def example_text(items):
    out = ["Worked examples. They show the answer format and the conventions to follow; they are NOT the abstract to read.\n"]
    for number, (name, item) in enumerate(items, start=1):
        out.append(f"<example number=\"{number}\" shows=\"{name}\">\n<abstract>\n{item['case']['abstract']}\n</abstract>\nExpected answer:\n"
                   f"{answer_json(amended_reference(item))}\n</example>\n")
    return "\n".join(out) + "\n"


def make_prompts(chosen, counter):
    base = SAFETY_PROMPT.format(abstract=PLACEHOLDER)
    marker = f"<abstract>\n{PLACEHOLDER}\n</abstract>"
    assert OLD_DETAIL in base
    b2_base = base.replace(OLD_DETAIL, NEW_DETAIL).replace('- If the abstract has no safety statements, answer with "statements": [].',
                                                              RULE2 + '- If the abstract has no safety statements, answer with "statements": [].')
    examples_b = chosen
    examples_b2 = chosen + ([("separate named events, none a component of another", counter)] if counter else [])
    tail = "Now read this abstract.\n" + marker
    return {"A": base, "B": base.replace(marker, example_text(examples_b) + tail),
            "B2": b2_base.replace(marker, example_text(examples_b2) + tail)}


def full_prompt(template, abstract, nct):
    return (f"Target study registry ID: {nct}\n\n" + template).replace(PLACEHOLDER, abstract)


# ---------------- attribution challenge set ----------------
SYNTHETIC = [  # fictional; labels fixed by construction before any run: (case_id, nct, abstract, [(quote, kind, arm, count, percent, attribution)])
    ("SYN-1", "NCT00000001", "We randomized 200 adults with condition Q to drug X or placebo. Deaths occurred in 3 patients on drug X and 5 on placebo. "
     "Headache occurred in 12 (12.0%) patients on drug X.",
     [("Deaths occurred in 3 patients on drug X and 5 on placebo.", "death", "drug X", 3, None, "target"),
      ("Deaths occurred in 3 patients on drug X and 5 on placebo.", "death", "placebo", 5, None, "target")]),
    ("SYN-2", "NCT00000001", "Drug X was studied in two earlier trials, NCT00000002 and NCT00000003. In NCT00000002, serious adverse events occurred in 4 (4.0%) of "
     "patients. The present trial enrolled 150 patients.",
     [("In NCT00000002, serious adverse events occurred in 4 (4.0%) of patients.", "serious", None, 4, 4.0, "other")]),
    ("SYN-3", "NCT00000001", "In a pooled analysis of the three phase 3 studies, nausea occurred in 6.1% of patients on drug X. The trial reported here was one of the three.",
     [("In a pooled analysis of the three phase 3 studies, nausea occurred in 6.1% of patients on drug X.", "event", "drug X", None, 6.1, "pooled")]),
    ("SYN-4", "NCT00000001", "Results of NCT00000001 and NCT00000002 are reported. In NCT00000001, 2 patients died. In NCT00000002, 7 patients died.",
     [("In NCT00000001, 2 patients died.", "death", None, 2, None, "target"), ("In NCT00000002, 7 patients died.", "death", None, 7, None, "other")]),
    ("SYN-5", "NCT00000001", "This report covers the main study and its long-term extension. Serious adverse events occurred in 8.2% of patients.",
     [("Serious adverse events occurred in 8.2% of patients.", "serious", None, None, 8.2, "unresolved")]),
    ("SYN-6", "NCT00000001", "Drug X was given to 120 patients. No patient died. Across the four studies in the program, hypotension occurred in 3.4% of patients.",
     [("No patient died.", "death", None, 0, None, "target"),
      ("Across the four studies in the program, hypotension occurred in 3.4% of patients.", "event", None, None, 3.4, "pooled")]),
]


def synthetic_items():
    items = []
    for case_id, nct, abstract, labels in SYNTHETIC:
        spans = safety_sentence_spans(abstract)
        statements = []
        for quote, kind, arm, count, percent, attribution in labels:
            position = abstract.index(quote)
            sentence = next(i for i, (a, b) in enumerate(spans, start=1) if a <= position < b)
            term = {"headache": "Headache", "nausea": "nausea", "hypotension": "hypotension"}
            statements.append(SimpleNamespace(kind=kind, sentence=sentence, term=next((v for k, v in term.items() if k in quote.lower()), None) if kind == "event" else None,
                                              count=count, percent=percent, arm=arm, aliases={}, attribution=attribution, population=None, denominator=None,
                                              grade=None, treatment_related=False, cause=None, all_cause=False, measure="participant_proportion",
                                              event_scope="unspecified", detail_level="unspecified"))
        items.append({"case": {"case_id": case_id, "nct_id": nct, "pmid": case_id, "abstract": abstract}, "labels": statements, "synthetic": True})
    return items


def challenge_items(parts, cases, banned_clusters, cluster_of):
    items = []
    for item in dedupe(parts["example"] + parts["test"]):
        statements = item["reference"]["statements"] or []
        if any(s["attribution"] != "target" for s in statements) and cluster_of[item["case"]["nct_id"]] not in banned_clusters:
            labels = ReferenceCase(**amended_reference(item)).statements
            items.append({"case": item["case"], "labels": labels, "synthetic": False})
    return items


# ---------------- lock, run ----------------
def lock():
    parts, cases = split()
    chosen, counter, holdout, cluster_of = build(parts, cases)
    prompts = make_prompts(chosen, counter)
    example_clusters = {cluster_of[item["case"]["nct_id"]] for name, item in chosen + ([("", counter)] if counter else [])}
    challenge = challenge_items(parts, cases, example_clusters, cluster_of)
    record = {"locked_for": "development comparison A / B / B2; nothing below changes after this file exists",
              "model": MODEL, "holdout2_cases": sorted(i["case"]["case_id"] for i in holdout),
              "holdout2_trials": len({i["case"]["nct_id"] for i in holdout}),
              "holdout2_target_statements": sum(1 for i in holdout for s in i["reference"]["statements"] or [] if s["attribution"] == "target"),
              "examples_B": [item["case"]["case_id"] for name, item in chosen],
              "extra_example_B2": counter["case"]["case_id"] if counter else None,
              "challenge_real_cases": sorted(i["case"]["case_id"] for i in challenge),
              "challenge_synthetic_cases": [s[0] for s in SYNTHETIC],
              "prompt_hashes": {k: hashlib.sha256(v.encode()).hexdigest()[:16] for k, v in prompts.items()}}
    DIR.mkdir(parents=True, exist_ok=True)
    path = DIR / "lock.json"
    if path.exists():
        raise SystemExit("already locked: " + str(path))
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(json.dumps({k: (v if not isinstance(v, list) else len(v)) for k, v in record.items()}, indent=2))


def locked():
    parts, cases = split()
    chosen, counter, holdout, cluster_of = build(parts, cases)
    prompts = make_prompts(chosen, counter)
    record = json.loads((DIR / "lock.json").read_text(encoding="utf-8"))
    now = {k: hashlib.sha256(v.encode()).hexdigest()[:16] for k, v in prompts.items()}
    if now != record["prompt_hashes"] or sorted(i["case"]["case_id"] for i in holdout) != record["holdout2_cases"]:
        raise SystemExit("prompts or eligible cases differ from the lock")
    example_clusters = {cluster_of[item["case"]["nct_id"]] for name, item in chosen + ([("", counter)] if counter else [])}
    challenge = challenge_items(parts, cases, example_clusters, cluster_of)
    if sorted(i["case"]["case_id"] for i in challenge) != record["challenge_real_cases"]:
        raise SystemExit("challenge set differs from the lock")
    return prompts, holdout, challenge + synthetic_items(), cluster_of


def run():
    prompts, holdout, challenge, _ = locked()
    settings = with_safety_timeout(reader_settings_for(Settings(), MODEL))
    jobs = [(name, item["case"]) for item in holdout + challenge for name in prompts]
    done_dir = DIR / "run"
    for name in prompts:
        (done_dir / name).mkdir(parents=True, exist_ok=True)

    def one(job):
        name, case = job
        path = done_dir / name / f"{case['case_id']}.json"
        if path.exists():
            return None
        result = call_llm(full_prompt(prompts[name], case["abstract"], case["nct_id"]), settings)
        path.write_text(json.dumps({"case_id": case["case_id"], "llm": result.model_dump(mode="json")}, ensure_ascii=False), encoding="utf-8")
        return f"{name} {case['case_id']}"

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for done in pool.map(one, jobs):
            if done:
                print(done, flush=True)


def read_all(name, items):
    out = {}
    for item in items:
        case = item["case"]
        saved = json.loads((DIR / "run" / name / f"{case['case_id']}.json").read_text(encoding="utf-8"))
        llm = saved["llm"]
        out[case["case_id"]] = None if llm["status"] != "ok" else reading_from_answer(case["pmid"], case["abstract"], llm["text"], target_nct_id=case["nct_id"])
    return out


ADJUDICATED = {}     # (case_id, label term) -> accepted wording, written with evidence BEFORE scoring; see evals/fewshot_dev/adjudicated_equivalences.json


def load_adjudications():
    path = FOLDER / "adjudicated_equivalences.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def score_holdout(items, results, adjudicated):
    tally = dict(target_labels=0, predictions=0, matches=0, fully_correct=0, exact_text_fully_correct=0, failures=0, empty_cases=0, empty_kept_empty=0,
                 rejected=0)
    fields = {f: [0, 0] for f in FIELDS}
    per = {}
    for item in items:
        case_id = item["case"]["case_id"]
        reference = ReferenceCase(**amended_reference(item))
        target = [s for s in reference.statements if s.attribution == "target"]
        if adjudicated:
            for entry in load_adjudications():
                if entry["case_id"] == case_id:
                    for s in target:
                        if (s.term or "").lower() == entry["label_term"].lower():
                            s.aliases.setdefault(entry["field"], []).append(entry["accepted"])
        reading = results[case_id]
        tally["target_labels"] += len(target)
        if reading is None:
            tally["failures"] += 1
            continue
        predicted = reading.statements
        tally["predictions"] += len(predicted)
        tally["rejected"] += len(reading.rejected)
        pairs = pair_statements(target, predicted)
        tally["matches"] += len(pairs)
        for gi, si in pairs.items():
            applicable = [f for f in FIELDS if f != "event_scope" or target[gi].kind == "event"]
            right = {f: field_correct(target[gi], predicted[si], f, canonical=True) for f in applicable}
            for f, ok in right.items():
                fields[f][0] += ok
                fields[f][1] += 1
            tally["fully_correct"] += all(right.values())
            tally["exact_text_fully_correct"] += all(field_correct(target[gi], predicted[si], f, canonical=False) for f in applicable)
            per[(case_id, gi)] = right
        per.setdefault(("case", case_id), (len(target), len(predicted), len(pairs), sum(all(per[(case_id, gi)].values()) for gi in pairs)))
        if not reference.statements and reference.document == "trial_results":
            tally["empty_cases"] += 1
            tally["empty_kept_empty"] += not predicted
    tally["recall"] = round(tally["matches"] / max(1, tally["target_labels"]), 3)
    tally["precision"] = round(tally["matches"] / max(1, tally["predictions"]), 3)
    tally["conditional_all_fields"] = round(tally["fully_correct"] / max(1, tally["matches"]), 3)
    tally["fields"] = {f: f"{a}/{b}" for f, (a, b) in fields.items()}
    return tally, per


def regressions(per_a, per_other):
    """Per field, statements matched by both where the other prompt is right and A wrong (better) or the reverse (regression)."""
    better, worse = {f: 0 for f in FIELDS}, {f: 0 for f in FIELDS}
    for key, right_a in per_a.items():
        if key[0] == "case" or key not in per_other:
            continue
        for f, ok in right_a.items():
            other = per_other[key].get(f)
            if other is True and ok is False:
                better[f] += 1
            elif other is False and ok is True:
                worse[f] += 1
    return {"better": {f: n for f, n in better.items() if n}, "worse": {f: n for f, n in worse.items() if n}}


def cluster_bootstrap(items, per_a, per_b, cluster_of, key=3, repeats=2000, seed=7):
    """Paired difference in fully-correct statements (B minus A), resampling TRIAL CLUSTERS."""
    by_cluster = {}
    for item in items:
        case_id = item["case"]["case_id"]
        a, b = per_a.get(("case", case_id)), per_b.get(("case", case_id))
        if a is None or b is None:
            continue
        by_cluster.setdefault(cluster_of[item["case"]["nct_id"]], []).append(b[key] - a[key])
    totals = [sum(v) for v in by_cluster.values()]
    rng = random.Random(seed)
    draws = sorted(sum(rng.choice(totals) for _ in totals) for _ in range(repeats))
    return {"clusters": len(totals), "observed_difference": sum(totals), "interval_95": [draws[int(0.025 * repeats)], draws[int(0.975 * repeats)]]}


def score_challenge(items, results):
    """Every labelled claim: was it kept as target, kept as non-target (with which state), or not extracted?"""
    out = {"target": {"as_target": 0, "demoted": 0, "missing": 0}}
    for state in ("other", "pooled", "unresolved"):
        out[state] = {"wrong_acceptance_as_target": 0, "kept_with_correct_state": 0, "kept_with_other_state": 0, "not_extracted": 0}
    for item in items:
        reading = results[item["case"]["case_id"]]
        if reading is None:
            continue
        labels = item["labels"]
        union = [(s, "target") for s in reading.statements] + [(s, s.attribution) for s in reading.non_target]
        predicted = [s for s, state in union]
        pairs = pair_statements(labels, predicted)
        for gi, gold in enumerate(labels):
            row = out[gold.attribution]
            if gi not in pairs:
                row["missing" if gold.attribution == "target" else "not_extracted"] += 1
                continue
            state = union[pairs[gi]][1]
            if gold.attribution == "target":
                row["as_target" if state == "target" else "demoted"] += 1
            elif state == "target":
                row["wrong_acceptance_as_target"] += 1
            elif state == gold.attribution:
                row["kept_with_correct_state"] += 1
            else:
                row["kept_with_other_state"] += 1
    return out


def report():
    prompts, holdout, challenge, cluster_of = locked()
    real = [i for i in challenge if not i.get("synthetic")]
    synthetic = [i for i in challenge if i.get("synthetic")]
    out = {"holdout2": {}, "challenge_real": {}, "challenge_synthetic": {}}
    for adjudicated in (False, True):
        key = "adjudicated_semantic" if adjudicated else "original_exact_labels"
        scored, pers = {}, {}
        for name in prompts:
            scored[name], pers[name] = score_holdout(holdout, read_all(name, holdout), adjudicated)
        out["holdout2"][key] = {"scores": scored,
                                "field_changes_vs_A": {n: regressions(pers["A"], pers[n]) for n in ("B", "B2")},
                                "cluster_bootstrap_fully_correct_vs_A": {n: cluster_bootstrap(holdout, pers["A"], pers[n], cluster_of) for n in ("B", "B2")}}
    for label, items in (("challenge_real", real), ("challenge_synthetic", synthetic)):
        out[label] = {name: score_challenge(items, read_all(name, items)) for name in prompts}
    (DIR / "report.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


def test_rescore():
    """The earlier A / B comparison on the test side, original and adjudicated labels (original scores are preserved elsewhere)."""
    from evals.fewshot_dev import readings
    parts, _ = split()
    test = dedupe(parts["test"])
    out = {}
    for adjudicated in (False, True):
        key = "adjudicated_semantic" if adjudicated else "original_exact_labels"
        out[key] = {name: score_holdout(test, readings(name, test), adjudicated)[0] for name in ("A", "B")}
        keep = {name: {k: v for k, v in out[key][name].items() if k in ("target_labels", "predictions", "matches", "recall", "precision", "fully_correct", "conditional_all_fields")}
                for name in ("A", "B")}
        out[key] = keep
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    {"lock": lock, "run": run, "score": report, "test_rescore": test_rescore}[sys.argv[1]]()
