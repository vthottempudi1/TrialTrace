from evals.safety_v4_reference import canonical_cause, canonical_grade


def test_same_grade_threshold_in_different_words_is_equal():
    assert canonical_grade("grade ≥ 3") == canonical_grade("3 or higher") == canonical_grade("Grade 3 or higher")


def test_different_grades_stay_different():
    assert canonical_grade("grade 3-4") != canonical_grade("grade 3 or higher")
    assert canonical_grade("2-4") != canonical_grade("3 or higher")


def test_cause_wording_is_equal_but_different_causes_are_not():
    assert canonical_cause("cardiovascular causes") == canonical_cause("cardiovascular")
    assert canonical_cause("cardiac") != canonical_cause("cardiovascular")
    assert canonical_cause("all causes") != canonical_cause("cardiovascular")
