"""Context rule for bare-dose arm names (development, v14 dev1): accepted only when the dose is unique to one regimen and every mention names the drug."""
from evals.safety_v14_dev1 import context_rule

ABSTRACT = ("Adults received ertugliflozin 5 mg or 15 mg, or glimepiride. Mean glimepiride dose was 3.5 mg/day. "
            "Hypoglycemia was 3.8%, 6.4% and 22.1% in the ertugliflozin 5 mg, 15 mg, and glimepiride groups, respectively.")
ARMS = ["ertugliflozin 15 mg", "ertugliflozin 5 mg", "glimepiride"]


def row(reader="15 mg", gold="ertugliflozin 15 mg", number=26):
    return {"number": number, "gold_arm": gold, "reader_arm": reader}


def test_unique_dose_naming_the_drug_everywhere_is_accepted():
    assert context_rule(row(), ARMS, ABSTRACT)[0]


def test_a_dose_mentioned_without_the_drug_stays_pending():
    abstract = ABSTRACT + " Another cohort took 15 mg of an unrelated rescue medicine."
    assert not context_rule(row(), ARMS, abstract)[0]


def test_a_dose_shared_by_two_regimens_stays_pending():
    arms = ARMS + ["glimepiride 15 mg"]
    assert not context_rule(row(), arms, ABSTRACT)[0]


def test_a_reader_arm_that_is_not_a_bare_dose_is_not_accepted():
    assert not context_rule(row(reader="ertugliflozin"), ARMS, ABSTRACT)[0]
