"""DEVELOPMENT analysis v1 of the v14 real run (not validation). The frozen v14 scores are never replaced; this re-scores the SAME saved reader outputs with
  (1) a pairing tie-break that prefers the semantically right arm,
  (2) reference amendments decided by the owner (shorter source names accepted as aliases; all-participants totals recorded as no individual arm),
and reports every variant beside the frozen result.

  python -m evals.safety_v14_dev1

Variants:  frozen | pairing | accepted | accepted+pending
 - accepted: aliases and all-participants rows the owner's rules accept now (adjudicated case by case below)
 - pending : rows where the owner must confirm the case (dropped 'alpha', 'controls' for 'placebo', elided drug name, positional or generic arm names)
The reference's fuller arm description is kept as the statement's `arm`; the shorter source wording is added as an alias. Nothing is written to the frozen files."""
import json
import re
from contextlib import contextmanager

from evals import score_safety_v4
from evals.analyze_safety_v14_fields import words
from evals.safety_semantic_scoring import semantic_scoring
from evals.safety_v14_real import REAL, build_references, load_cases
from evals.safety_v4_reference import FIELDS, SCORING, field_correct, matches

ACCEPT_ALIAS = [5, 6, *range(12, 22), 29, 30, 31, 32, 33, 34, 43, 45, 46, 47, *range(48, 54), *range(54, 59), 63, 64, 65, 66, 67, 69, 70, 71, 73, 74, 76,   # shorter source name, one regimen
                1, 2, 3, 4, 75, 42,                                                                                                                       # with/plus, extra modifier, regimen named without the drug
                23, 24]                                                                                                                                   # two arms named by drug; pairing fixed separately
CONTEXT_RULE_ROWS = [26, 27, 28, 35, 36, 37, 38, 39, 40, 59, 60, 61, 62, 72, 77, 78]     # owner's conditional decisions, applied as context rules (below), not as unrestricted aliases
STILL_PENDING = []                          # the three "15 mg" rows were resolved from source context on 2026-12-02 (context rule 26-28)
PENDING_ALIAS = [35, 36, 37, 38, 39, 40,    # raltegravir: the sentence names no group; "once daily" / "twice daily" follow the abstract's order (positional)
                 59,                         # "liraglutide" while the abstract also has IDegLira (contains liraglutide)
                 60, 61, 62,                 # "active regimen": a generic label for the single active arm
                 72, 77, 78,                 # "controls" for the matched placebo; dropped "alpha"
                 26, 27, 28]                 # "15 mg" with the drug elided in the source sentence
ALL_PARTICIPANTS = [7, 8, 10, 11, 22, 25, 41, 44, 68, 79]   # the sentence's own total over all groups; each judged to state that scope
SWAPPED = {23: 24, 24: 23}                 # the frozen pairing crossed these two identical zero statements
KEPT_AS_READER_ERROR = [9]                  # "open-label CZP" for "CZP SFE": the phase is missing


SCHEDULES = ("once daily", "twice daily")


def schedule_of(text):
    return {s for s in SCHEDULES if s in (text or "").lower().replace("-", " ")}


def context_rule(row, gold_arms, abstract):
    """(accepted, reason) for one of the owner's conditional rows, judged from the actual reference-prediction pair and the abstract."""
    gold, reader = row["gold_arm"], row["reader_arm"] or ""
    lowered = abstract.lower()
    if row["number"] in (35, 36, 37, 38, 39, 40):
        gold_schedule, reader_schedule = schedule_of(gold), schedule_of(reader)
        distinct = len({frozenset(schedule_of(a)) for a in gold_arms}) == len(gold_arms)
        ok = bool(gold_schedule) and gold_schedule == reader_schedule and len(reader_schedule) == 1 and distinct
        return ok, "once-daily versus twice-daily assignment identifiable and schedules not merged" if ok else "schedule differs or is not unique"
    if row["number"] in (59, 77, 78):
        reader_words, gold_words = words(reader), words(gold)
        holders = [a for a in gold_arms if reader_words <= words(a)]
        dropped = gold_words - reader_words
        other_subtype = bool(re.search(r"follitropin\s+(?:beta|delta|gamma)", lowered)) if row["number"] in (77, 78) else False
        ok = reader_words <= gold_words and len(holders) == 1 and not other_subtype and (row["number"] == 59 or dropped <= {"alpha"})
        return ok, "the shorter name uniquely identifies the arm; only the allowed words were dropped" if ok else "not unique or other distinctions dropped"
    if row["number"] in (60, 61, 62):
        active = [a for a in gold_arms if "placebo" not in a.lower()]
        ok = len(active) == 1 and "active" in reader.lower() and "active regimen" in lowered.replace("-", " ")
        return ok, "one active regimen defined in the abstract; the claim refers to it" if ok else "no single defined active regimen"
    if row["number"] == 72:
        comparators = [a for a in gold_arms if a != gold]
        ok = gold.lower() == "placebo" and "matched placebo" in lowered and "historical" not in lowered and len(comparators) == 1
        return ok, "the control is explicitly the matched placebo; no other comparator" if ok else "comparator not explicitly placebo"
    if row["number"] in (26, 27, 28):
        # a bare dose ("15 mg") for "<drug> 15 mg": accepted only when that dose is attached to exactly one gold arm and EVERY mention of the dose in the abstract sits in a sentence that names the drug
        text = abstract.replace(" ", " ")
        dose = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*mg\s*", reader.replace(" ", " "), re.IGNORECASE)
        if not dose:
            return False, "reader arm is not a bare dose"
        drug_words = words(gold) - words(reader) - {dose.group(1), "mg"}
        holders = [a for a in gold_arms if re.search(rf"(?<![\d.]){dose.group(1)}\s*mg", a.replace(" ", " "))]
        mentions = [s for s in re.split(r"(?<=[.;])\s+", text) if re.search(rf"(?<![\d.]){dose.group(1)}\s*mg(?!/)", s)]
        every_mention_names_drug = bool(mentions) and all(drug_words & words(s) for s in mentions)
        ok = bool(drug_words) and len(holders) == 1 and every_mention_names_drug
        return ok, "the dose belongs to one regimen only and every mention of it in the abstract names that drug" if ok else "dose not unique to one regimen, or a mention without the drug"
    return False, "kept pending by the owner"


# Detail-level amendments under the owner's class-term convention (v1.1, 2026-12-02). Precedence: explicit parent relationship -> component; otherwise approved aggregate category -> total;
# otherwise unspecified. Relatedness alone establishes no hierarchy. Numbers are the rows of real/analysis/detail_mismatches.txt.
DETAIL_AMEND = {9: "total", 10: "total",                  # "infection": an approved aggregate category reported as a whole ("most common" gives no hierarchy)
                18: "total", 19: "total",                 # "injection-site reactions": approved aggregate category
                20: "total",                              # "No treatment-related deaths": restricted class, no explicit broader parent in the sentence
                22: "unspecified", 23: "unspecified"}     # hypoglycaemia is a standalone named event, not an approved category
DETAIL_PENDING = {}                                       # none left: the owner confirmed rows 11, 21, 24, 25 as component (their gold labels already say component)
PARENT_EVIDENCE = {11: "S14: 'most common related serious adverse events were infections and vascular disorders' (one combined statement)",
                   21: "S9: 'Serious TEAEs were reported by 25.9%' is the parent of S13 'No serious TEAEs were related to study drug'",
                   24: "S5: the broader composite containing major bleeding (parent evidence)", 25: "S5: the broader composite containing major bleeding (parent evidence)"}
FORMER_DETAIL_AMEND = {9: "total", 10: "total", 18: "total", 19: "total", 20: "total", 21: "total", 22: "unspecified", 23: "unspecified"}   # the configuration reported as 161/205


def detail_mismatch_rows(cases, references, outputs):
    from evals.analyze_safety_v14_fields import pairs_for
    rows = []
    SCORING["canonical"] = True
    with semantic_scoring(True):
        for case_id, gold, reader in pairs_for(cases, references, outputs):
            if not field_correct(gold, reader, "detail_level"):
                rows.append({"number": len(rows) + 1, "case_id": case_id, "sentence": gold.sentence, "kind": gold.kind, "term": gold.term, "arm": gold.arm, "gold": gold.detail_level, "reader": reader.detail_level})
    return rows


def with_detail(references, rows, mapping):
    copies = {cid: ref.model_copy(deep=True) for cid, ref in references.items()}
    for number, level in mapping.items():
        row = rows[number - 1]
        for statement in copies[row["case_id"]].statements:
            if (statement.sentence, statement.kind, statement.term, statement.arm) == (row["sentence"], row["kind"], row["term"], row["arm"]):
                statement.detail_level = level
    return copies


def arm_similarity(gold, predicted):
    options = [gold.arm] + gold.aliases.get("arm", [])
    best = 0.0
    for option in options:
        a, b = words(option), words(predicted.arm)
        if a | b:
            best = max(best, len(a & b) / len(a | b))
    return best


def pair_with_arm_tiebreak(labels, statements):
    """Same maximum one-to-one matching as the frozen pairing, but ties are broken by arm similarity before reference order."""
    edges = {i: sorted((j for j, st in enumerate(statements) if matches(gold, st)),
                       key=lambda j: (-sum(field_correct(gold, statements[j], f) for f in FIELDS), -arm_similarity(gold, statements[j]), j))
             for i, gold in enumerate(labels)}
    assigned = {}

    def assign(i, visited):
        for j in edges[i]:
            if j in visited:
                continue
            visited.add(j)
            if j not in assigned or assign(assigned[j], visited):
                assigned[j] = i
                return True
        return False

    for i in range(len(labels)):
        assign(i, set())
    return {i: j for j, i in assigned.items()}


@contextmanager
def dev_pairing(on):
    original = score_safety_v4.pair_statements
    score_safety_v4.pair_statements = pair_with_arm_tiebreak if on else original
    try:
        yield
    finally:
        score_safety_v4.pair_statements = original


def amended(references, rows, alias_rows, all_rows):
    """Copies of the references with the chosen amendments. `rows` are the 79 arm-mismatch records of the frozen run (case, sentence, term, gold arm, reader arm)."""
    copies = {cid: ref.model_copy(deep=True) for cid, ref in references.items()}
    for number in alias_rows:
        row = rows[number - 1]
        alias = rows[SWAPPED[number] - 1]["reader_arm"] if number in SWAPPED else row["reader_arm"]     # a crosswise-paired row takes the other row's reader arm
        for statement in copies[row["case_id"]].statements:
            if statement.sentence == row["sentence"] and statement.kind == row["kind"] and statement.term == row["term"] and statement.arm == row["gold_arm"]:
                statement.aliases.setdefault("arm", []).append(alias)
    for number in all_rows:
        row = rows[number - 1]
        for statement in copies[row["case_id"]].statements:
            if statement.sentence == row["sentence"] and statement.kind == row["kind"] and statement.arm == row["gold_arm"]:
                statement.aliases.setdefault("arm", []).append(row["gold_arm"])      # keep the reference's full description
                statement.arm = None                                                 # scope = all participants, no individual arm
    return copies


def context_accepted(cases, references, rows):
    accepted = []
    for number in CONTEXT_RULE_ROWS:
        row = {**rows[number - 1], "number": number}
        gold_arms = sorted({s.arm for s in references[row["case_id"]].statements if s.attribution == "target" and s.arm})
        ok, reason = context_rule(row, gold_arms, cases[row["case_id"]]["abstract"])
        DECISIONS[number] = {"accepted": ok, "reason": reason, "gold": row["gold_arm"], "reader": row["reader_arm"]}
        if ok:
            accepted.append(number)
    return accepted


DECISIONS = {}


def variants():
    cases = load_cases()
    references, _ = build_references(cases)
    rows = json.loads((REAL / "analysis" / "arm_mismatches.json").read_text(encoding="utf-8"))
    outputs = {c: json.loads((REAL / "run" / f"{c}.json").read_text(encoding="utf-8")) for c in cases}
    return cases, references, rows, outputs, {
        "frozen": (references, False),
        "pairing": (references, True),
        "accepted": (amended(references, rows, ACCEPT_ALIAS, ALL_PARTICIPANTS), True),
        "accepted+context_rules": (amended(references, rows, ACCEPT_ALIAS + context_accepted(cases, references, rows), ALL_PARTICIPANTS), True),
        "accepted+all_pending": (amended(references, rows, ACCEPT_ALIAS + PENDING_ALIAS, ALL_PARTICIPANTS), True)}


def main():
    cases, _, rows, outputs, versions = variants()
    SCORING["canonical"] = True
    report = {"note": "DEVELOPMENT analysis of the same saved reader outputs; the frozen scores are unchanged", "variants": {}}
    for name, (refs, pairing) in versions.items():
        report["variants"][name] = {}
        for group, ids in {"all": list(cases), **{s: [c for c in cases if cases[c]["set"] == s] for s in "BAC"}}.items():
            items = [{"case": cases[c], "reference": refs[c]} for c in ids]
            with semantic_scoring(True), dev_pairing(pairing):
                counts = score_safety_v4.score(items, outputs)
            fields = counts["fields"]
            report["variants"][name][group] = {"labels": counts["target_labels"], "matched": counts["target_matches"], "predicted": counts["accepted_target_predictions"],
                                               "all_fields": counts["all_fields_correct"], "arm": f"{fields['arm']['correct']}/{fields['arm']['total']}",
                                               "denominator": f"{fields['denominator']['correct']}/{fields['denominator']['total']}",
                                               "detail_level": f"{fields['detail_level']['correct']}/{fields['detail_level']['total']}"}
    report["context_rule_decisions"] = DECISIONS
    (REAL / "analysis" / "dev1_scores.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    for number, value in DECISIONS.items():
        print(f"  row {number}: {'ACCEPT' if value['accepted'] else 'pending'} | {value['gold']} <- {value['reader']} | {value['reason']}")
    for name, groups in report["variants"].items():
        for group, value in groups.items():
            print(f"{name:17s} {group:3s} labels {value['labels']:3d} matched {value['matched']:3d} all_fields {value['all_fields']:3d} arm {value['arm']:8s} den {value['denominator']:8s} detail {value['detail_level']}")


if __name__ == "__main__":
    main()
