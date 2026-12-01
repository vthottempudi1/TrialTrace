import json

from trialtrace.safety.safety_llm import reading_from_answer

HEART = ("Grade 3-4 heart failure occurred in 26 (3%) patients in the TAC group and 17 (2%) patients in the FAC group, "
         "and caused death in two patients in the TAC group and four patients in the FAC group.")
HYPO = ("Fewer patients treated with saxagliptin experienced hypoglycaemia (3.5% vs. 38.4% with glipizide; difference, -34.9%, "
        "95% CI, -39.8 to -30.0) or confirmed hypoglycaemia (0 vs. 9.1% with glipizide).")


def read(abstract, *statements):
    entries = [{"quote": abstract, **s} for s in statements]
    return reading_from_answer("1", "Intro text. " + abstract, json.dumps({"document": "trial_results", "statements": entries}))


def death(arm, count):
    return {"type": "death", "arm": arm, "count": count, "cause": "heart failure"}


def hypo(term, arm, percent):
    return {"type": "event", "term": term, "arm": arm, "percent": percent}


def test_grade_numbers_do_not_become_the_participant_count():
    reading = read(HEART, death("TAC", 2), death("FAC", 4))
    assert [(s.arm, s.count) for s in reading.statements] == [("TAC", 2), ("FAC", 4)] and reading.rejected == []


def test_reversed_counts_are_still_rejected_even_with_a_grade_range_before_them():
    reading = read(HEART, death("TAC", 4), death("FAC", 2))
    assert reading.statements == [] and {r.error_code for r in reading.rejected} == {"order_does_not_match"}


def test_vs_with_group_after_the_second_number_binds_by_clause_order():
    reading = read(HYPO, hypo("hypoglycaemia", "saxagliptin", 3.5), hypo("hypoglycaemia", "glipizide", 38.4),
                   hypo("confirmed hypoglycaemia", "glipizide", 9.1))
    assert [(s.term, s.arm, s.percent) for s in reading.statements] == [
        ("hypoglycaemia", "saxagliptin", 3.5), ("hypoglycaemia", "glipizide", 38.4), ("confirmed hypoglycaemia", "glipizide", 9.1)]
    assert reading.rejected == []


def test_swapped_vs_numbers_are_rejected():
    reading = read(HYPO, hypo("hypoglycaemia", "saxagliptin", 38.4), hypo("hypoglycaemia", "glipizide", 3.5))
    assert reading.statements == [] and {r.error_code for r in reading.rejected} == {"order_does_not_match"}


def test_a_confidence_interval_and_an_intervening_number_do_not_decide_the_order():
    text = "Per analysis (95% CI, 4 to 9), deaths occurred in 9 patients on drug and 4 on placebo."
    reading = read(text, {"type": "death", "arm": "drug", "count": 9}, {"type": "death", "arm": "placebo", "count": 4})
    assert [(s.arm, s.count) for s in reading.statements] == [("drug", 9), ("placebo", 4)]


def test_number_words_count_only_as_exact_numbers():
    exact = read("Two patients died.", {"type": "death", "count": 2})
    assert exact.statements and exact.statements[0].count == 2
    approximate = read("About ten patients died.", {"type": "death", "count": 10})
    assert approximate.statements == [] and approximate.rejected
    ranged = read("Two to four patients died.", {"type": "death", "count": 2})
    assert ranged.statements == [] and ranged.rejected


def test_a_percent_written_without_its_sign_is_not_accepted_as_a_count():
    reading = read(HYPO, {"type": "event", "term": "confirmed hypoglycaemia", "arm": "saxagliptin", "count": 0})
    assert reading.statements == [] and {r.error_code for r in reading.rejected} == {"count_not_in_quote"}


def test_a_statement_with_no_number_at_all_is_rejected():
    text = "Cardiovascular death was higher in the olmesartan group than the placebo group (ten vs three cases)."
    reading = read(text, {"type": "death", "arm": "olmesartan group", "cause": "Cardiovascular"})
    assert reading.statements == [] and {r.error_code for r in reading.rejected} == {"no_number"}
