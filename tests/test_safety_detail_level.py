import json

from trialtrace.safety.safety_llm import SAFETY_PROMPT, reading_from_answer

SAE = "Serious adverse events occurred in two patients, including one pancreatitis and one syncope."
SAE_PAREN = "Serious adverse events occurred in two patients (one pancreatitis and one syncope)."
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


TRITON = ("Also greater in the prasugrel group was the rate of life-threatening bleeding (1.4% vs. 0.9%; P=0.01), "
          "including nonfatal bleeding (1.1% vs. 0.9%; hazard ratio, 1.25; P=0.23) and fatal bleeding (0.4% vs. 0.1%; P=0.002).")


def read_in(abstract, quote, *entries):
    statements = [{"quote": quote, **entry} for entry in entries]
    return reading_from_answer("1", abstract, json.dumps({"document": "trial_results", "statements": statements}))


def test_including_makes_nonfatal_bleeding_a_component_of_life_threatening_bleeding():
    reading = read(TRITON, {"type": "event", "term": "nonfatal bleeding", "arm": "prasugrel group", "percent": 1.1, "detail_level": "component",
                            "parent": "life-threatening bleeding"})
    found = reading.statements[0]
    assert found.detail_level == "component" and found.parent == "life-threatening bleeding" and found.parent_sentence == 2


def test_including_does_not_make_life_threatening_bleeding_a_component_of_major_bleeding():
    reading = read(TRITON, {"type": "event", "term": "life-threatening bleeding", "arm": "prasugrel group", "percent": 1.4, "detail_level": "component",
                            "parent": "major bleeding"})
    assert reading.statements[0].detail_level == "unspecified" and reading.statements[0].parent is None


def test_a_parent_in_the_sentence_without_a_linking_word_is_not_enough():
    quote = "Bleeding occurred in 5% of patients and hematoma in 2% of patients."
    reading = read(quote, {"type": "event", "term": "hematoma", "percent": 2, "detail_level": "component", "parent": "Bleeding"})
    assert reading.statements[0].detail_level == "unspecified"


def test_a_parent_in_another_sentence_needs_an_explicit_link_and_is_recorded():
    abstract = "Major bleeding, including intracranial haemorrhage, was assessed. Intracranial haemorrhage occurred in 4 patients."
    quote = "Intracranial haemorrhage occurred in 4 patients."
    entry = {"type": "event", "term": "Intracranial haemorrhage", "count": 4, "detail_level": "component", "parent": "Major bleeding",
             "parent_evidence": "Major bleeding, including intracranial haemorrhage, was assessed."}
    found = read_in(abstract, quote, entry).statements[0]
    assert found.detail_level == "component" and found.parent == "Major bleeding" and found.parent_sentence == 1
    no_cue = abstract.replace("including", "and")
    weak = dict(entry, parent_evidence="Major bleeding and intracranial haemorrhage, was assessed.")
    assert read_in(no_cue, quote, weak).statements[0].detail_level == "unspecified"
    made_up = dict(entry, parent_evidence="Major bleeding, including every haemorrhage, was assessed.")
    assert read_in(abstract, quote, made_up).statements[0].detail_level == "unspecified"
    assert read_in(abstract, quote, {k: v for k, v in entry.items() if k != "parent_evidence"}).statements[0].detail_level == "unspecified"


def test_deaths_counted_as_cases_are_counts_of_participants():
    text = "Cardiovascular death was higher in the olmesartan group than the placebo group (ten vs three cases)."
    reading = read(text, {"type": "death", "arm": "olmesartan group", "count": 10, "cause": "Cardiovascular"},
                   {"type": "death", "arm": "placebo group", "count": 3, "cause": "Cardiovascular"})
    assert [(s.arm, s.count) for s in reading.statements] == [("olmesartan group", 10), ("placebo group", 3)]


def test_the_prompt_narrows_the_cases_exclusion_to_non_fatal_counts():
    assert "Deaths identify affected participants" in SAFETY_PROMPT
    assert "non-fatal" in SAFETY_PROMPT and "parent_evidence" in SAFETY_PROMPT


from trialtrace.safety.safety_llm import explicit_link


def test_valid_subset_wording_links_the_event_to_its_own_parent():
    assert explicit_link("Bleeding occurred in 5%, including fatal bleeding in 1%.", "Bleeding", "fatal bleeding")
    assert explicit_link("Serious infections occurred in 8%, of which pneumonia in 3%.", "Serious infections", "pneumonia")
    assert explicit_link("Major bleeding (including intracranial haemorrhage) occurred in 2%.", "Major bleeding", "intracranial haemorrhage")


def test_weak_or_misleading_wording_does_not_link():
    assert not explicit_link("Bleeding occurred in 5%, among them hematoma in 2%.", "Bleeding", "hematoma")
    assert not explicit_link("Bleeding occurred in 5%, such as hematoma in 2%.", "Bleeding", "hematoma")
    assert not explicit_link("Bleeding (5%) and hematoma (2%) were reported.", "Bleeding", "hematoma")
    # the list after "including" belongs to stroke, not to bleeding
    assert not explicit_link("Bleeding occurred in 5% and stroke in 3%, including fatal stroke in 1%.", "Bleeding", "fatal stroke")
    assert not explicit_link("Bleeding occurred in 5%; stroke, including fatal stroke, in 3%.", "Bleeding", "fatal stroke")
    # event before parent
    assert not explicit_link("Fatal bleeding was a part of the group of events, including bleeding.", "Bleeding", "fatal bleeding")


def test_a_bare_parenthesis_does_not_make_a_component():
    reading = read(SAE_PAREN, {"type": "event", "term": "pancreatitis", "count": 1, "detail_level": "component", "parent": "serious adverse events"})
    assert reading.statements[0].detail_level == "unspecified"


# Valid relationships the parent-first rule MISSES. This is a conservative implementation limit, not a linguistic rule:
# each stays unresolved (unspecified) and is never assigned to a wrong parent.
MISSED_RELATIONSHIPS = [
    ("Pneumonia accounted for two of the serious infections.", "pneumonia", "serious infections"),
    ("Of the 8 serious infections, 2 were pneumonia.", "pneumonia", "serious infections"),
    ("Serious infections occurred in 8 patients, mostly pneumonia (n=2).", "pneumonia", "serious infections"),
    ("Pneumonia was the most common serious infection (2 patients).", "pneumonia", "serious infection"),
]


def test_valid_relationships_the_parent_first_rule_misses_stay_unresolved():
    for sentence, term, parent in MISSED_RELATIONSHIPS:
        assert not explicit_link(sentence, parent, term), sentence
        reading = read(sentence, {"type": "event", "term": term, "count": 2, "detail_level": "component", "parent": parent})
        found = reading.statements[0] if reading.statements else None
        assert found is None or (found.detail_level == "unspecified" and found.parent is None), sentence
