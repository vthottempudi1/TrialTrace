"""Development window logic v1: wider evidence, still fail closed."""
from evals.safety_window_dev1 import check_window_dev, registry_window_dev


def window(sentences, own, frame, **kw):
    return check_window_dev(sentences, own, frame, **kw)


def test_registry_forms_resolve_to_a_fixed_length():
    assert registry_window_dev("Up to 24 Weeks Plus 30 Days").days == 198.0
    assert registry_window_dev("Week 0-56 + 14 days. Results are based on the SAS.").days == 406.0
    assert registry_window_dev("Day 1 through Day 37.").days == 37.0
    assert registry_window_dev("Up to Week 26").days == 182.0
    assert registry_window_dev("Up to Week 98 (96 weeks of treatment + 2 weeks of follow up)").days == 686.0
    assert registry_window_dev("1 year, 6 month").days == 547.87
    assert registry_window_dev("From baseline to end of treatment (total 16 weeks)").days == 112.0


def test_registry_measured_from_treatment_stays_unresolved():
    for frame in ("Time from first dose up to 30 days after the last dose of study treatment.", "From start of study treatment until last contact, up to 110 months in treatment period, 48.5 months in active follow-up",
                  "Up to 7 days after sugammadex treatment", None, "", "Total exposure to treatment was 138 subject years for drug vs 123 subject years for placebo"):
        assert registry_window_dev(frame).days is None


def test_a_variable_maximum_from_an_event_is_not_a_fixed_window():
    assert registry_window_dev("From study treatment dispensation to study completion at up to Week 240.").days is None


def test_same_sentence_interval_compatible_and_differs():
    assert window(["Through 52 weeks, nausea occurred in 12 of 100."], 1, "52 weeks").status == "compatible"
    assert window(["Through 12 weeks, nausea occurred in 12 of 100."], 1, "52 weeks").status == "differs"


def test_at_week_is_a_time_point_unless_the_owner_accepts_it():
    sentence = ["At 12 weeks, headache occurred in 8 of 100 patients."]
    assert window(sentence, 1, "12 weeks").code == "paper_window_time_point"
    assert window(sentence, 1, "12 weeks", accept_time_points=True).status == "compatible"


def test_an_offset_from_an_event_is_not_a_window_length():
    check = window(["Adverse events were recorded until 70 days after the last dose.", "Nausea occurred in 12 of 100 patients."], 2, "70 days")
    assert check.status == "unclear" and check.code == "paper_window_missing"


def test_treatment_duration_is_not_a_window():
    check = window(["Patients received zorvaline for 52 weeks.", "Nausea occurred in 12 of 100 patients."], 2, "52 weeks")
    assert check.status == "unclear"


def test_a_safety_sentence_elsewhere_counts_with_its_provenance():
    sentences = ["Safety was assessed through 52 weeks.", "Nausea occurred in 12 of 100 patients."]
    check = window(sentences, 2, "52 weeks")
    assert check.status == "compatible" and check.paper[0].code == "paper_other_sentence" and check.paper[0].source.startswith("S1:")


def test_conflicting_windows_stay_unresolved():
    sentences = ["Safety was assessed through 52 weeks.", "Through 12 weeks, nausea occurred in 12 of 100 patients and through 24 weeks in 15 of 100."]
    assert window(sentences, 2, "52 weeks").code == "paper_window_ambiguous"


def test_52_weeks_and_12_months_are_not_assumed_equal():
    check = window(["Through 52 weeks, nausea occurred in 12 of 100."], 1, "12 months")
    assert check.status == "unclear" and check.code == "duration_units_differ"


def test_nothing_stated_stays_unresolved():
    assert window(["Nausea occurred in 12 of 100 patients."], 1, "52 weeks").code == "paper_window_missing"
    assert window(["Through 52 weeks, nausea occurred in 12 of 100."], 1, None).status == "unclear"


def test_at_week_counts_only_with_a_linked_cumulative_safety_sentence():
    sentences = ["Safety was assessed through week 48.", "At week 48, headache occurred in 8 of 100 patients."]
    check = window(sentences, 2, "48 weeks")
    assert check.status == "compatible" and {w.code for w in check.paper} == {"paper_same_sentence", "paper_other_sentence"}
    assert window(["Safety was assessed through week 52.", "At week 48, headache occurred in 8 of 100 patients."], 2, "48 weeks").code == "paper_window_ambiguous"


def test_calendar_and_nominal_durations_that_are_not_equal_stay_uncertain():
    check = window(["Long-term safety was evaluated up to 3 years.", "Nausea occurred in 12 of 100 patients."], 2, "From baseline up to the end of follow-up (up to Week 156)")
    assert check.status == "unclear" and check.code == "duration_units_differ"
    assert window(["Through 12 weeks, nausea occurred in 12 of 100."], 1, "52 weeks").status == "differs"
