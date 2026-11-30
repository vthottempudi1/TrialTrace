##############################################################################
# tests/test_safety_ensemble.py
#
# PURPOSE: Prove the ensemble: statements both readers found are kept, a statement only one reader
#          found is kept only if the judge says keep, the judge never changes a number, an unclear
#          judge answer drops the statement, and a failed reader never turns into "nothing stated".
#          A fake client replies by model name: no network, no key.
##############################################################################

import json
from types import SimpleNamespace

import pytest

from trialtrace.config import Settings
from trialtrace.parse.pubmed_parser import Paper
from trialtrace.safety.safety_ensemble import read_with_ensemble, statement_key

DEATHS = "There were 6 deaths in the drug group and 4 in the placebo group."
SERIOUS = "Serious adverse events occurred in 42 (41.6%) of 101 patients."
ABSTRACT = f"We enrolled 201 patients. {DEATHS} {SERIOUS}"


def entry(kind, quote, **fields):
    return {"type": kind, "quote": quote, **fields}


def answer(*entries):
    return json.dumps({"document": "trial_results", "statements": list(entries)})


class ModelClient:
    """Replies with a different text per model name; the judge gets `judge_reply`."""

    def __init__(self, replies, judge_reply="", judge_model="judge"):
        self.replies, self.judge_reply, self.judge_model = replies, judge_reply, judge_model
        self.models_called = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        model = kwargs["model"]
        self.models_called.append(model)
        text = self.judge_reply if model == self.judge_model else self.replies[model]
        message = SimpleNamespace(content=text)
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], model=model, usage=usage)


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return Settings(_env_file=None)


def run(settings, replies, judge_reply):
    client = ModelClient(replies, judge_reply)
    paper = Paper(pmid="1", abstract=ABSTRACT)
    reading, parts = read_with_ensemble(paper, settings, ("a", "b"), "judge", client=client, sleep=lambda s: None)
    return reading, parts, client


both_death = entry("death", DEATHS, arm="drug group", count=6)
serious_only = entry("serious", SERIOUS, count=42, denominator=101, percent=41.6)


def test_a_statement_both_readers_found_is_kept_without_calling_the_judge(settings):
    replies = {"a": answer(both_death), "b": answer(both_death)}
    reading, parts, client = run(settings, replies, "")
    assert [s.count for s in reading.statements] == [6]
    assert client.models_called == ["a", "b"]                       # no judge call
    assert parts["judged"] == []


def test_a_statement_only_one_reader_found_is_kept_when_the_judge_says_keep(settings):
    replies = {"a": answer(both_death, serious_only), "b": answer(both_death)}
    reading, parts, client = run(settings, replies, '{"keep": true, "reason": "states the serious total"}')
    assert [s.kind for s in reading.statements] == ["death", "serious"]
    assert client.models_called.count("judge") == 1
    kept = reading.statements[1]
    assert (kept.count, kept.denominator, kept.percent) == (42, 101, 41.6)      # numbers are the reader's, untouched
    assert any("kept by the judge" in note for note in kept.validation_notes)


def test_a_statement_only_one_reader_found_is_dropped_when_the_judge_says_drop(settings):
    replies = {"a": answer(both_death, serious_only), "b": answer(both_death)}
    reading, parts, _ = run(settings, replies, '{"keep": false, "reason": "not a participant count"}')
    assert [s.kind for s in reading.statements] == ["death"]
    assert parts["judged"][0]["keep"] is False


@pytest.mark.parametrize("judge_reply", ["not json at all", '{"keep": "yes"}', "{}", ""])
def test_an_unclear_judge_answer_drops_the_statement(settings, judge_reply):
    replies = {"a": answer(both_death, serious_only), "b": answer(both_death)}
    reading, _, _ = run(settings, replies, judge_reply)
    assert [s.kind for s in reading.statements] == ["death"]


def test_a_statement_that_fails_the_code_checks_never_reaches_the_judge(settings):
    invented = entry("death", "There were 9 deaths.", count=9)              # quote is not in the abstract
    replies = {"a": answer(both_death, invented), "b": answer(both_death)}
    reading, parts, client = run(settings, replies, '{"keep": true}')
    assert [s.count for s in reading.statements] == [6]
    assert client.models_called.count("judge") == 0


def test_the_same_finding_with_different_capitals_is_one_statement(settings):
    a = entry("death", DEATHS, arm="Drug group", count=6)
    b = entry("death", DEATHS, arm="drug group ", count=6)
    reading, parts, client = run(settings, {"a": answer(a), "b": answer(b)}, "")
    assert len(reading.statements) == 1 and client.models_called.count("judge") == 0


def test_when_one_reader_fails_the_other_reader_still_counts_and_its_statements_are_judged(settings):
    replies = {"a": "not json", "b": answer(both_death)}
    reading, parts, _ = run(settings, replies, '{"keep": true}')
    assert reading.status == "ok" and [s.count for s in reading.statements] == [6]


def test_when_every_reader_fails_the_reading_is_failed_not_empty(settings):
    reading, _, _ = run(settings, {"a": "not json", "b": "not json"}, "")
    assert reading.status == "failed" and reading.statements == []


def test_statement_key_ignores_capitals_and_spacing():
    from trialtrace.safety.safety_llm import ModelSafetyStatement
    one = ModelSafetyStatement(kind="event", term="Nausea", arm="Drug  Group", count=3, sentence=2)
    two = ModelSafetyStatement(kind="event", term="nausea", arm="drug group", count=3, sentence=2)
    assert statement_key(one) == statement_key(two)


def test_one_reader_naming_the_group_and_the_other_not_is_still_one_agreed_statement(settings):
    named = entry("death", DEATHS, arm="drug group", count=6)
    unnamed = entry("death", DEATHS, count=6)
    reading, parts, client = run(settings, {"a": answer(named), "b": answer(unnamed)}, "")
    assert len(reading.statements) == 1 and client.models_called.count("judge") == 0
    assert reading.statements[0].arm == "drug group"                      # the first reader's version is kept
    assert any("disagreed on the group" in note for note in reading.statements[0].validation_notes)


def test_two_groups_with_the_same_number_stay_two_statements(settings):
    quote = "There were 6 deaths in the drug group and 6 in the placebo group."
    abstract_text = f"We enrolled 201 patients. {quote}"
    drug = entry("death", quote, arm="drug group", count=6)
    placebo = entry("death", quote, arm="placebo group", count=6)
    client = ModelClient({"a": answer(drug, placebo), "b": answer(placebo, drug)}, "")
    reading, parts = read_with_ensemble(Paper(pmid="1", abstract=abstract_text), settings, ("a", "b"), "judge",
                                        client=client, sleep=lambda s: None)
    assert sorted(s.arm for s in reading.statements) == ["drug group", "placebo group"]
    assert client.models_called.count("judge") == 0


def test_group_name_with_and_without_the_word_group_is_one_statement(settings):
    plain = entry("death", DEATHS, arm="drug", count=6)
    worded = entry("death", DEATHS, arm="drug group", count=6)
    reading, parts, client = run(settings, {"a": answer(plain), "b": answer(worded)}, "")
    assert len(reading.statements) == 1 and client.models_called.count("judge") == 0
