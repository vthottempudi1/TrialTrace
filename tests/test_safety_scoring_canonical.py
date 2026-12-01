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


def test_grades_with_extra_qualifiers_are_not_merged_into_a_simple_threshold():
    simple = canonical_grade("grade 3 or higher")
    for other in ("grade >=3 and <=4", "not grade >=3", "grade >=3 and grade 4 only", "3-4", "grade 1 or 2 or higher than 3"):
        assert canonical_grade(other) != simple


def test_legacy_scoring_stays_exact_text_unless_the_freeze_asks_for_version_2():
    from types import SimpleNamespace
    from evals.safety_v4_reference import SCORING, field_correct
    gold = SimpleNamespace(grade="3 or higher", aliases={})
    predicted = SimpleNamespace(grade="grade 3 or higher")
    assert SCORING["canonical"] is False
    assert field_correct(gold, predicted, "grade") is False
    assert field_correct(gold, predicted, "grade", canonical=True) is True
