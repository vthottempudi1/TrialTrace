"""Optional alias= note key (Test A): accepted alternative arm wordings, converted mechanically."""
from evals.convert_safety_labels import convert
from evals.safety_label_notes import parse_note


def test_alias_key_is_read_and_split():
    fields, problems = parse_note("alias=15 mg|ertugliflozin 15 mg;detail=total")
    assert not problems and fields["arm_alias"] == ["15 mg", "ertugliflozin 15 mg"] and fields["detail_level"] == "total"


def collect():
    got = []

    def add(case_id, sentence, kind, **fields):
        got.append(fields)

    def empty(case_id, note="", doc="trial_results"):
        pass
    return got, add, empty


def row(group, note):
    return {"case_id": "c", "sentence": "1", "kind": "event", "term": "nausea", "group": group, "count": "1", "denominator": "10", "percent": "10", "attribution": "target", "note": note}


def test_alias_keeps_the_default_aliases_for_a_named_group():
    got, add, empty = collect()
    assert convert([row("drug A", "alias=A")], {}, {"c": {}}, add, empty) == []
    assert got[0]["aliases"] == {"arm": ["drug A group", "drug A-treated patients", "A"]}


def test_alias_for_an_all_participants_statement_has_no_default_group_names():
    got, add, empty = collect()
    assert convert([row("-", "alias=all participants")], {}, {"c": {}}, add, empty) == []
    assert got[0]["arm"] is None and got[0]["aliases"] == {"arm": ["all participants"]}


def test_no_alias_key_changes_nothing():
    got, add, empty = collect()
    assert convert([row("drug A", "")], {}, {"c": {}}, add, empty) == []
    assert "aliases" not in got[0]
