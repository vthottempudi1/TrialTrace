"""Development guard: list items inherit the first item's arm denominators only when the structure preserves them. Misleading lists must inherit nothing."""
from evals.safety_denominator_inherit_dev1 import inherit_denominators
from trialtrace.safety.safety_llm import ModelSafetyStatement


def st(term, arm, percent, kind="event"):
    return ModelSafetyStatement(kind=kind, term=term, arm=arm, percent=percent, sentence=1)


def got(sentence, statements):
    return {r.index: r.denominator for r in inherit_denominators(sentence, statements)}


TWO = ("The most common adverse events were nausea (293 [73%] of 404 with drug A vs 73 [37%] of 195 with drug B), vomiting (152 [38%] vs 25 [13%]), "
       "alopecia (150 [37%] vs eight [4%]).")


def test_two_arm_list_inherits_in_order():
    statements = [st("vomiting", "drug A", 38.0), st("vomiting", "drug B", 13.0), st("alopecia", "drug A", 37.0), st("alopecia", "drug B", 4.0)]
    assert got(TWO, statements) == {0: 404, 1: 195, 2: 404, 3: 195}


def test_three_arm_list_with_arm_names_in_the_first_item():
    sentence = ("The most common adverse events were ALT increases (32 [8%] of 385 patients in the placebo group vs 46 [11%] of 409 patients in the teriflunomide 7 mg group "
                "vs 52 [14%] of 371 patients in the teriflunomide 14 mg group), hair thinning (17 [4%] vs 42 [10%] vs 50 [13%]).")
    statements = [st("hair thinning", "placebo", 4.0), st("hair thinning", "teriflunomide 7 mg", 10.0), st("hair thinning", "teriflunomide 14 mg", 13.0)]
    assert got(sentence, statements) == {0: 385, 1: 409, 2: 371}


def test_in_both_groups_assigns_each_arm_its_own_denominator():
    sentence = ("Headache was common (35 [10.4%] of 336 participants in the drug X group, 16 [4.8%] of 336 in the baseline group), infection rates were similar (113 [33.6%] in both groups).")
    statements = [st("infection", "drug X group", 33.6), st("infection", "baseline group", 33.6)]
    assert got(sentence, statements) == {0: 336, 1: 336}
    unequal = sentence.replace("16 [4.8%] of 336", "16 [4.8%] of 340")
    assert got(unequal, [st("infection", "baseline group", 33.6), st("infection", "drug X group", 33.6)]) == {0: 340, 1: 336}


def test_reversed_arm_order_in_the_later_item_inherits_nothing():
    sentence = "Nausea (293 [73%] of 404 with drug A vs 73 [37%] of 195 with drug B), vomiting (25 [13%] with drug B vs 152 [38%] with drug A)."
    assert got(sentence, [st("vomiting", "drug B", 13.0), st("vomiting", "drug A", 38.0)]) == {}


def test_missing_arm_inherits_nothing():
    assert got(TWO, [st("vomiting", "drug A", 38.0)]) == {}


def test_a_second_denominator_set_inherits_nothing():
    sentence = ("Nausea (12 of 100 with drug A vs 5 of 100 with drug B), headache (6 of 80 with drug A vs 3 of 70 with drug B), rash (3% vs 4%).")
    assert got(sentence, [st("rash", "drug A", 3.0), st("rash", "drug B", 4.0)]) == {}


def test_subgroup_change_inherits_nothing():
    sentence = "Nausea (12 of 100 with drug A vs 5 of 100 with drug B), and among women, headache (4% vs 6%)."
    assert got(sentence, [st("headache", "drug A", 4.0), st("headache", "drug B", 6.0)]) == {}


def test_analysis_population_change_inherits_nothing():
    sentence = "Nausea (12 of 100 with drug A vs 5 of 100 with drug B); in the per-protocol population, headache (4% vs 6%)."
    assert got(sentence, [st("headache", "drug A", 4.0), st("headache", "drug B", 6.0)]) == {}


def test_a_value_that_appears_twice_inherits_nothing():
    sentence = "Nausea (12 of 100 with drug A vs 5 of 100 with drug B), headache (4% vs 4%)."
    assert got(sentence, [st("headache", "drug A", 4.0), st("headache", "drug B", 4.0)]) == {}


def test_an_existing_denominator_is_never_replaced():
    statements = [st("vomiting", "drug A", 38.0), st("vomiting", "drug B", 13.0)]
    statements[0].denominator = 999
    assert got(TWO, statements) == {}


def test_no_anchor_means_nothing_to_inherit():
    assert got("Nausea occurred in 12% of patients receiving drug A and 5% receiving drug B.", [st("nausea", "drug A", 12.0), st("nausea", "drug B", 5.0)]) == {}
