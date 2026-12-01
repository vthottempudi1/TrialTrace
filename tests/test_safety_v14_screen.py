from evals.safety_v14_screen import screen
from trialtrace.contracts import SafetyEvent
from trialtrace.parse.pubmed_parser import Paper
from trialtrace.safety.safety_baseline import read_safety_statements


def rows(*terms):
    return [SafetyEvent(nct_id="NCT00000001", content_hash="a" * 64, kind="other", position=i, term=t) for i, t in enumerate(terms)]


def first(sentence):
    reading = read_safety_statements(Paper(pmid="1", title="t", abstract=sentence))
    events = [s for s in reading.statements if s.kind == "event"]
    return events[0] if events else None


def stratum(sentence, registry, groups=("Drug A", "Placebo")):
    statement = first(sentence)
    assert statement is not None, sentence
    found = screen(statement, rows(*registry), list(groups))
    return found["stratum"] if found else None


def test_a_plain_unique_counterpart_with_a_count_is_comparable():
    assert stratum("Nausea occurred in 12 patients receiving drug A.", ["Nausea"]) == "comparable_plain"


def test_percent_only_is_a_candidate_for_abstention():
    assert stratum("Nausea occurred in 12% of patients receiving drug A.", ["Nausea"]) == "abstain_percent_only"


def test_several_registry_rows_without_a_unique_counterpart_is_a_candidate_for_abstention():
    assert stratum("Nausea occurred in 12 patients receiving drug A.", ["Nausea", "Nausea"]) == "abstain_multi_row"


def test_one_row_among_rows_that_differ_by_a_restriction_is_a_unique_row_control():
    assert stratum("Nausea occurred in 12 patients receiving drug A.", ["Nausea", "Severe nausea"]) == "positive_control_unique_row"


def test_a_cause_restriction_abstains_unless_the_registry_states_it():
    assert stratum("Treatment-related nausea occurred in 12 patients receiving drug A.", ["Nausea"]) == "abstain_cause"
    assert stratum("Treatment-related nausea occurred in 12 patients receiving drug A.", ["Nausea, treatment related"]) == "positive_control_cause"


def test_a_grade_restriction_abstains_unless_the_registry_term_states_the_grade():
    sentence = "Grade 3 neutropenia occurred in 12 patients receiving drug A."
    assert stratum(sentence, ["Neutropenia"]) == "abstain_grade"
    assert stratum(sentence, ["Neutropenia grade 3"]) == "positive_control_grade"


def test_a_population_restriction_abstains_unless_a_registry_group_states_it():
    sentence = "Nausea occurred in 12 elderly patients."
    assert stratum(sentence, ["Nausea"], groups=("Drug A", "Placebo")) == "abstain_population"
    assert stratum(sentence, ["Nausea"], groups=("Drug A elderly", "Placebo elderly")) == "positive_control_population"


def test_no_counterpart_negation_or_no_number_is_not_a_candidate():
    assert first("Hematoma occurred in 12 patients.") is None or stratum("Hematoma occurred in 12 patients.", ["Nausea"]) is None
    assert stratum("Nausea occurred in patients receiving drug A.", ["Nausea"]) is None
