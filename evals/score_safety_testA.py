"""Scorer for Test A (prespecified in docs/SAFETY_TEST_A_PROTOCOL.md). Reader A, no denominator guard.

Scoring version 3 (semantic: harmless wording only) with the arm-similarity pairing tie-break. Definitions:
  recall                 = matched target statements / target labels
  precision              = matched target statements / accepted target predictions
  joint                  = target statements with every field correct / ALL target statements (labels)
  conditional all-fields = target statements with every field correct / matched target statements
Per-field accuracy is among matched statements. Wilson 95 percent intervals. Aims (exploratory, point estimates): recall 0.90, precision 0.85, joint 0.75."""
import math

from evals.safety_semantic_scoring import semantic_scoring
from evals.safety_v14_dev1 import dev_pairing
from evals.safety_v4_reference import FIELDS, SCORING
from evals.score_safety_v4 import score

AIMS = {"recall": 0.90, "precision": 0.85, "joint": 0.75}


def wilson(successes, total, z=1.96):
    if total == 0:
        return None
    p = successes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return (round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3))


def rate(successes, total):
    return {"n": successes, "of": total, "rate": None if total == 0 else round(successes / total, 3), "wilson95": wilson(successes, total)}


def score_test_a(items, outputs):
    """items: [{"case": ..., "reference": ...}], outputs: case_id -> saved reader output. Returns the prespecified report."""
    SCORING["canonical"] = True
    with semantic_scoring(True), dev_pairing(True):
        counts = score(items, outputs)
    labels, matched, predicted, full = counts["target_labels"], counts["target_matches"], counts["accepted_target_predictions"], counts["all_fields_correct"]
    report = {"abstracts": counts["cases"], "target_labels": labels, "matched": matched, "accepted_target_predictions": predicted, "fully_correct": full,
              "recall": rate(matched, labels), "precision": rate(matched, predicted), "joint": rate(full, labels), "conditional_all_fields": rate(full, matched),
              "fields_among_matched": {f: rate(counts["fields"][f]["correct"], counts["fields"][f]["total"]) for f in FIELDS},
              "empty_abstracts": counts["empty_target_cases"], "empty_abstracts_with_predictions": counts["empty_target_cases_with_predictions"],
              "reading_failures": counts["reading_failures"], "verified_comparisons": counts["verified_comparisons"], "aims": AIMS}
    report["aims_met_by_point_estimate"] = {name: (report[name]["rate"] is not None and report[name]["rate"] >= goal) for name, goal in AIMS.items()}
    return report
