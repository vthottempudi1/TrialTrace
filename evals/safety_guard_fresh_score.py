"""Scoring for the targeted guard test (protocol + amendment 2). Code only; Check 1 needs no model call.

  python -m evals.safety_guard_fresh_score check1

Check 1, controlled omission: every labelled item becomes a reader-shaped record with its denominator removed (owner's arm wording as labelled), the locked guard runs per sentence, each fill is judged from the owner's labels.
Item kinds, decided by code from the labels (never from the owner's notes or the detector strata):
  no          label inheritance_justified = no: any fill is incorrect
  inherited   label yes, and the supporting span does not contain the item's own count with its own denominator: the recovery target
  self        label yes, and the span contains the item's own count with its own denominator: not a recovery target; a fill must equal the label, otherwise incorrect
A sentence is recovered when every inherited item in it is filled with the labelled denominator and no fill in it is incorrect. A trial (PMID) is recovered when all its sentences with inherited items are recovered.
Primary scoring uses the owner's arm wording as labelled (strict). A secondary figure restricts to items whose arm wording occurs in the sentence."""
import csv
import json
import math
import re
import sys
from pathlib import Path

from evals.safety_denominator_inherit_dev1 import inherit_denominators, normalize
from trialtrace.safety.safety_llm import ModelSafetyStatement

FOLDER = Path("evals/safety_guard_fresh")
LABELS = FOLDER / "labelling" / "owner_labels_guard_as_received.csv"
IDENTITY = FOLDER / "labelling" / "identity_checks_as_received.csv"
EXCLUDED_SAME_TRIAL = {"30058839"}
WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
         "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20}
BRACKET = r"(?:\s*[\[(][^\])]*[\])])?"
MIN_SENTENCES, MIN_TRIALS, THRESHOLD = 15, 10, 0.80


def clean(text):
    text = normalize(text or "").replace(",", "")
    return re.sub(r"\b(" + "|".join(WORDS) + r")\b", lambda m: str(WORDS[m.group(1).lower()]), text, flags=re.IGNORECASE)


def own_count_and_denominator(span, count, denominator):
    """True when the span contains the item's own count followed (after an optional bracket) by 'of' or '/' and its own denominator."""
    if count is None or denominator is None:
        return False
    text = clean(span)
    pattern = rf"(?<![\d.]){count}\b{BRACKET}\s*(?:\bof\b|/)\s*{denominator}\b"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def number(text):
    return int(text) if str(text).strip() != "" else None


def load_rows():
    rows = []
    with open(LABELS, encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            count, denominator = number(row["count"]), number(row["denominator"])
            percent = float(row["percent"]) if row["percent"].strip() else None
            justified = row["inheritance_justified"].strip().lower() == "yes"
            if not justified:
                kind = "no"
            elif own_count_and_denominator(row["supporting_span"], count, denominator):
                kind = "self"
            else:
                kind = "inherited"
            rows.append({"pmid": row["pmid"], "sentence": int(row["sentence"]), "item_no": int(row["item_no"]), "term": row["term"], "arm": row["arm"], "count": count, "percent": percent,
                         "denominator": denominator, "justified": justified, "kind": kind, "span": row["supporting_span"]})
    return rows


def load_identity():
    with open(IDENTITY, encoding="utf-8", newline="") as handle:
        return {row["pmid"]: row["matches_earlier_trial"] for row in csv.DictReader(handle)}


def sentence_texts():
    candidates = json.loads((FOLDER / "candidates.json").read_text(encoding="utf-8"))
    return {(c["pmid"], c["sentence"]): c["text"] for rows in candidates["chosen"].values() for c in rows}


def statements_for(items):
    return [ModelSafetyStatement(kind="event", term=i["term"], arm=i["arm"], count=i["count"], percent=i["percent"], denominator=None, sentence=1) for i in items]


def span_ok(fill, arm):
    anchor = re.sub(r"(?<=\d),(?=\d{3})", "", fill.anchor)
    first = (arm or "").lower().split()[0] if (arm or "").split() else ""
    return str(fill.denominator) in anchor and first in fill.anchor.lower()


def wilson(successes, total, z=1.96):
    if total == 0:
        return (None, None)
    p = successes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return (round(max(0, centre - half), 3), round(min(1, centre + half), 3))


def run_check1(rows, texts):
    by_sentence = {}
    for row in rows:
        by_sentence.setdefault((row["pmid"], row["sentence"]), []).append(row)
    results = []
    for key, items in by_sentence.items():
        sentence = texts[key]
        found = {fill.index: fill for fill in inherit_denominators(sentence, statements_for(items))}
        for index, item in enumerate(items):
            fill = found.get(index)
            value = None if fill is None else fill.denominator
            arm_in_sentence = bool(item["arm"]) and item["arm"].lower() in normalize(sentence).lower()
            if item["kind"] == "no":
                outcome = "incorrect_fill" if value is not None else "abstained_ok"
            elif item["kind"] == "inherited":
                outcome = "correct_fill" if value == item["denominator"] else "incorrect_fill" if value is not None else "missed"
            else:
                outcome = "incorrect_fill" if value not in (None, item["denominator"]) else "fill_equals_label" if value is not None else "not_applicable"
            results.append({**{k: item[k] for k in ("pmid", "sentence", "item_no", "term", "arm", "kind", "denominator")}, "filled": value, "outcome": outcome, "arm_in_sentence": arm_in_sentence,
                            "span_ok": None if fill is None else span_ok(fill, item["arm"])})
    return results


def summarize(results, keep=lambda pmid: True, only_arm_in_sentence=False):
    results = [r for r in results if keep(r["pmid"]) and (not only_arm_in_sentence or r["kind"] != "inherited" or r["arm_in_sentence"])]
    sentences, trials = {}, {}
    for r in results:
        s = sentences.setdefault((r["pmid"], r["sentence"]), {"inherited": 0, "correct": 0, "bad": 0})
        s["inherited"] += r["kind"] == "inherited"
        s["correct"] += r["outcome"] == "correct_fill"
        s["bad"] += r["outcome"] == "incorrect_fill"
    targets = {k: v for k, v in sentences.items() if v["inherited"]}
    recovered = {k for k, v in targets.items() if v["correct"] == v["inherited"] and v["bad"] == 0}
    for (pmid, _), v in targets.items():
        trials.setdefault(pmid, []).append(((pmid, _) in recovered))
    trial_recovered = [p for p, flags in trials.items() if all(flags)]
    incorrect = [r for r in results if r["outcome"] == "incorrect_fill"]
    fills = [r for r in results if r["filled"] is not None]
    return {"sentences_with_inherited_items": len(targets), "trials_with_inherited_items": len(trials), "sentences_recovered": len(recovered), "trials_recovered": len(trial_recovered),
            "sentence_rate": None if not targets else round(len(recovered) / len(targets), 3), "sentence_wilson": wilson(len(recovered), len(targets)),
            "trial_rate": None if not trials else round(len(trial_recovered) / len(trials), 3), "trial_wilson": wilson(len(trial_recovered), len(trials)),
            "inherited_items": sum(r["kind"] == "inherited" for r in results), "inherited_correct": sum(r["outcome"] == "correct_fill" for r in results),
            "incorrect_fills": len(incorrect), "incorrect_detail": [(r["pmid"], r["sentence"], r["term"], r["arm"], r["kind"], r["filled"], r["denominator"]) for r in incorrect],
            "fills_total": len(fills), "span_failed": sum(1 for r in fills if not r["span_ok"]),
            "self_contained_items": sum(r["kind"] == "self" for r in results), "self_contained_filled_equal": sum(r["outcome"] == "fill_equals_label" for r in results),
            "no_items": sum(r["kind"] == "no" for r in results), "no_items_filled": sum(r["kind"] == "no" and r["filled"] is not None for r in results),
            "enough_evidence": len(targets) >= MIN_SENTENCES and len(trials) >= MIN_TRIALS,
            "threshold_met": bool(targets and trials and len(recovered) / len(targets) >= THRESHOLD and len(trial_recovered) / len(trials) >= THRESHOLD)}


def verdict(summary):
    if summary["incorrect_fills"]:
        return "BLOCKED: incorrect fill"
    if not summary["enough_evidence"]:
        return "NOT ENOUGH EVIDENCE (fewer than 15 sentences from 10 trials with inherited items)"
    return "PASS" if summary["threshold_met"] else "NO ADOPTION: usefulness threshold not met"


def main():
    if len(sys.argv) < 2 or sys.argv[1] != "check1":
        raise SystemExit("action: check1")
    rows, identity, texts = load_rows(), load_identity(), sentence_texts()
    results = run_check1(rows, texts)
    unknown = {p for p, v in identity.items() if v == "unknown"}
    views = {"all_except_same_trial": summarize(results, lambda p: p not in EXCLUDED_SAME_TRIAL),
             "without_unknown_identities": summarize(results, lambda p: p not in EXCLUDED_SAME_TRIAL and p not in unknown),
             "strict_secondary_arm_wording_in_sentence": summarize(results, lambda p: p not in EXCLUDED_SAME_TRIAL, only_arm_in_sentence=True)}
    for name, summary in views.items():
        summary["verdict"] = verdict(summary)
    output = {"views": views, "items": results}
    (FOLDER / "check1_results.json").write_text(json.dumps(output, indent=1, ensure_ascii=False), encoding="utf-8")
    for name, summary in views.items():
        print(name, {k: v for k, v in summary.items() if k != "incorrect_detail"})
        for detail in summary["incorrect_detail"]:
            print("   INCORRECT", detail)


if __name__ == "__main__":
    main()
