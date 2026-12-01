import json

from trialtrace.safety.safety_llm import SAFETY_PROMPT, reading_from_answer

SAE = "Serious adverse events occurred in two patients (one pancreatitis and one syncope)."
STROKE = "Strokes occurred in 12 patients, including 3 haemorrhagic strokes."


def read(quote, *entries):
    statements = [{"quote": quote, **entry} for entry in entries]
    return reading_from_answer("1", "Intro text. " + quote, json.dumps({"document": "trial_results", "statements": statements}))


def test_a_component_with_its_parent_written_in_the_quote_keeps_the_parent():
    reading = read(SAE, {"type": "event", "term": "pancreatitis", "count": 1, "detail_level": "component", "parent": "serious adverse events"})
    found = reading.statements[0]
    assert found.detail_level == "component" and found.parent == "serious adverse events"


def test_a_component_with_no_parent_is_unspecified_and_says_why():
    reading = read(SAE, {"type": "event", "term": "pancreatitis", "count": 1, "detail_level": "component"})
    found = reading.statements[0]
    assert found.detail_level == "unspecified" and found.parent is None
    assert any("parent" in note for note in found.validation_notes)


def test_a_parent_that_is_not_written_in_the_quote_does_not_count():
    reading = read(SAE, {"type": "event", "term": "pancreatitis", "count": 1, "detail_level": "component", "parent": "cardiac disorders"})
    assert reading.statements[0].detail_level == "unspecified" and reading.statements[0].parent is None


def test_a_part_of_a_stated_class_inside_a_sentence_with_including():
    reading = read(STROKE, {"type": "event", "term": "haemorrhagic strokes", "count": 3, "detail_level": "component", "parent": "Strokes"})
    assert reading.statements[0].detail_level == "component" and reading.statements[0].parent == "Strokes"


def test_total_and_unspecified_do_not_need_a_parent():
    quote = "Major bleeding occurred in 3 patients."
    total = read(quote, {"type": "event", "term": "Major bleeding", "count": 3, "detail_level": "total"})
    plain = read("Nausea occurred in 3 patients.", {"type": "event", "term": "Nausea", "count": 3})
    assert total.statements[0].detail_level == "total" and total.statements[0].parent is None
    assert plain.statements[0].detail_level == "unspecified"


def test_a_cause_specific_death_stays_a_component_without_a_parent_field():
    reading = read("Two patients died of heart failure.", {"type": "death", "count": 2, "cause": "heart failure"})
    assert reading.statements[0].detail_level == "component"


def test_the_prompt_states_the_contract_with_examples_and_counterexamples():
    for words in ("aggregate class reported as a whole", "not for all adverse events", "standalone named event", "never makes an event total or component",
                  "major bleeding", "gastrointestinal disorders", "serious infections", "severe nausea", "headache (4%) and back pain (3%)"):
        assert words in SAFETY_PROMPT
