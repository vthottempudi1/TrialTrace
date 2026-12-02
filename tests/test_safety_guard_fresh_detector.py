"""Detector for the targeted guard test: structure-only strata, fixtures with fictional sentences."""
from evals.safety_guard_fresh_detector import classify


def stratum(sentence):
    return classify(sentence)[0]


TWO = ("The most common adverse events were nausea (293 [73%] of 404 with drug A vs 73 [37%] of 195 with drug B), vomiting (152 [38%] vs 25 [13%]), "
       "alopecia (150 [37%] vs eight [4%]).")


def test_s1_two_arm_list():
    assert stratum(TWO) == "S1"


def test_s1_three_arm_list():
    sentence = ("The most common adverse events were ALT increases (32 [8%] of 385 patients in the placebo group vs 46 [11%] of 409 patients in the teriflunomide 7 mg group "
                "vs 52 [14%] of 371 patients in the teriflunomide 14 mg group), hair thinning (17 [4%] vs 42 [10%] vs 50 [13%]).")
    assert stratum(sentence) == "S1"


def test_s2_arm_order_changes():
    sentence = "Nausea (293 [73%] of 404 with drug A vs 73 [37%] of 195 with drug B), vomiting (25 [13%] with drug B vs 152 [38%] with drug A)."
    assert stratum(sentence) == "S2"


def test_s3_subgroup_between_first_item_and_later_value():
    sentence = "Nausea (12 [12%] of 100 with drug A vs 5 [5%] of 100 with drug B), and among women, headache (4% vs 6%)."
    assert stratum(sentence) == "S3"


def test_s3_population_wording_per_protocol():
    sentence = "Nausea (12 [12%] of 100 with drug A vs 5 [5%] of 100 with drug B); in the per-protocol population, headache (4% vs 6%)."
    assert stratum(sentence) == "S3"


def test_s4_one_arm_has_no_denominator():
    sentence = "Nausea (293 [73%] of 404 with drug A vs 73 [37%] with drug B), vomiting (38% vs 13%)."
    assert stratum(sentence) == "S4"


def test_s5_two_denominator_sets():
    sentence = "Nausea (12 [12%] of 100 with drug A vs 5 [5%] of 100 with drug B), headache (6 [8%] of 80 with drug A vs 3 [4%] of 70 with drug B), rash (3% vs 4%)."
    assert stratum(sentence) == "S5"


def test_s6_percent_without_any_denominator():
    assert stratum("Nausea occurred in 12% of patients receiving drug A and 5% receiving drug B.") == "S6"


def test_self_contained_items_without_later_values_are_not_candidates():
    assert stratum("Nausea occurred in 12 of 100 patients receiving drug A and 5 of 100 receiving drug B.") is None


def test_small_fractions_and_dates_are_not_denominators():
    assert stratum("Nausea occurred in 1/2 of patients, 40% overall.") == "S6"
    assert stratum("The study ran 3 of 5 years, with no events.") is None


def test_percent_inside_a_bracketed_item_is_not_a_later_value():
    assert stratum("Nausea occurred in 12 [12%] of 100 patients.") is None


def test_no_safety_word_no_negative_control():
    assert stratum("Response rate was 40% in the treated group and 20% in controls.") is None


def test_sample_value_equals_exact_features():
    stratum_name, features = classify(TWO)
    assert features["items"] == 2 and features["runs"] == 1 and features["later_values"] >= 2


def test_comma_in_thousands_is_one_number():
    sentence = "Nausea (1,293 [73%] of 1,404 with drug A vs 573 [37%] of 1,195 with drug B), vomiting (152 [38%] vs 25 [13%])."
    assert stratum(sentence) == "S1"
