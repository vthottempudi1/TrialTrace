from evals.safety_label_notes import check_row, parse_note


def test_known_keys_become_reference_fields_case_insensitively():
    fields, problems = parse_note("Cause=cardiovascular; detail=component; Population=type 4a MI; measure=time_to_event; evidence=S5; family=mi-deaths")
    assert problems == []
    assert fields == {"cause": "cardiovascular", "detail_level": "component", "population": "type 4a MI",
                      "measure": "time_to_event", "evidence_sentences": [5], "claim_family": "mi-deaths"}


def test_free_words_are_never_turned_into_fields():
    fields, problems = parse_note("Total SAEs; component of the total; explicitly serious")
    assert fields == {} and problems == []


def test_unknown_duplicate_and_bad_values_are_reported_not_guessed():
    _, problems = parse_note("detail=whole; scope=very; all_cause=maybe; wibble=1; grade=3 or higher; grade=4; evidence=5")
    assert any("detail" in p for p in problems) and any("scope" in p for p in problems)
    assert any("all_cause" in p for p in problems) and any("unknown note key 'wibble'" in p for p in problems)
    assert any("twice" in p for p in problems) and any("evidence" in p for p in problems)


def test_a_death_with_a_cause_must_state_its_detail_level():
    assert check_row("death", "cause=cardiovascular")[1] == ["a death with a cause needs detail=total or detail=component (rule 1)"]
    assert check_row("death", "cause=cardiovascular; detail=component")[1] == []
    assert check_row("death", "")[1] == []


def test_scope_and_all_cause_are_limited_to_their_kinds():
    assert check_row("death", "scope=serious")[1] == ["scope= applies to events only"]
    assert check_row("event", "all_cause=true")[1] == ["all_cause applies to deaths only"]
    assert check_row("death", "all_cause=true; evidence=S5")[1] == []


def test_equal_sign_inside_a_word_is_not_a_key():
    fields, problems = parse_note("treatment_related=true; population=patients with HbA1c>=7")
    assert fields["population"] == "patients with HbA1c>=7" and problems == []


# --- the converter, with stand-ins for the reference store ---

def run_convert(rows, none_rows=None, cases=("A-1", "B-2")):
    from evals.convert_safety_labels import convert
    saved = {"statements": [], "empty": []}

    def add(case_id, sentence, kind, **kwargs):
        saved["statements"].append((case_id, sentence, kind, kwargs))

    def empty(case_id, note, doc="trial_results"):
        saved["empty"].append((case_id, doc))

    row = lambda **k: {"case_id": "A-1", "sentence": "3", "kind": "death", "term": "-", "group": "drug", "count": "2",
                       "denominator": "-", "percent": "-", "attribution": "target", "note": "", **k}
    problems = convert([row(**r) for r in rows], none_rows if none_rows is not None else {"B-2": "none"}, set(cases), add, empty)
    return problems, saved


def test_a_good_row_is_converted_with_the_notes_fields():
    problems, saved = run_convert([{"note": "cause=cardiovascular; detail=component; evidence=S2"}])
    assert problems == []
    case_id, sentence, kind, kwargs = saved["statements"][0]
    assert (case_id, sentence, kind, kwargs["arm"], kwargs["count"], kwargs["cause"], kwargs["detail_level"]) == \
        ("A-1", 3, "death", "drug", 2, "cardiovascular", "component")


def test_every_problem_is_listed_and_a_case_in_neither_file_is_reported():
    problems, _ = run_convert([{"note": "cause=cv"}, {"kind": "nonsense"}, {"attribution": "maybe"}], none_rows={}, cases=("A-1", "B-2"))
    text = " | ".join(problems)
    assert "needs detail" in text and "kind must be" in text and "attribution must be" in text and "B-2: not in either file" in text


def test_a_case_listed_twice_or_unknown_is_reported():
    problems, _ = run_convert([{}], none_rows={"A-1": "none", "B-2": "none", "Z-9": "none"})
    text = " | ".join(problems)
    assert "A-1: listed both" in text and "Z-9: unknown case" in text


def test_not_trial_results_marks_the_document_as_a_review():
    _, saved = run_convert([{}], none_rows={"B-2": "NOT TRIAL RESULTS"})
    assert ("B-2", "review") in saved["empty"]


def test_evidence_sentences_are_logged_not_lost():
    from evals.convert_safety_labels import convert
    log = []
    row = {"case_id": "A-1", "sentence": "8", "kind": "death", "term": "-", "group": "drug", "count": "116", "denominator": "-",
           "percent": "5.0", "attribution": "target", "note": "all_cause=true; evidence=S5"}
    assert convert([row], {"B-2": "none"}, {"A-1", "B-2"}, lambda *a, **k: None, lambda *a, **k: None, log) == []
    assert log == [{"case_id": "A-1", "sentence": 8, "kind": "death", "term": "-", "group": "drug", "evidence_sentences": [5]}]
