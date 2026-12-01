import json

import pytest

from evals import select_safety_v14 as runner
from evals.safety_overlap_check import Seen

LONG = ("In this randomized trial we assigned patients to a new drug or placebo. Nausea occurred in 12 of 100 patients receiving the drug and 5 of 100 patients "
        "receiving placebo during the treatment period of twelve weeks. Headache occurred in 8 of 100 patients receiving the drug. No other differences were found.")


def registry(nct, pmids, results=True):
    body = {"protocolSection": {"identificationModule": {"nctId": nct},
                                "referencesModule": {"references": [{"pmid": p, "type": "RESULT"} for p in pmids] + [{"pmid": "999", "type": "BACKGROUND"}]}}}
    if results:
        body["resultsSection"] = {"adverseEventsModule": {
            "eventGroups": [{"id": "EG000", "title": "Drug"}, {"id": "EG001", "title": "Placebo"}],
            "otherEvents": [{"term": "Nausea", "stats": [{"groupId": "EG000", "numAffected": 12, "numAtRisk": 100}, {"groupId": "EG001", "numAffected": 5, "numAtRisk": 100}]}]}}
    return json.dumps(body).encode()


def article(pmid, abstract=LONG, language="eng", types=("Journal Article",)):
    abstract_xml = f"<Abstract><AbstractText>{abstract}</AbstractText></Abstract>" if abstract else ""
    kinds = "".join(f"<PublicationType>{t}</PublicationType>" for t in types)
    return (f"<PubmedArticle><MedlineCitation><PMID>{pmid}</PMID><Article><ArticleTitle>Title {pmid}</ArticleTitle>{abstract_xml}"
            f"<Language>{language}</Language><PublicationTypeList>{kinds}</PublicationTypeList></Article></MedlineCitation></PubmedArticle>")


def xml(*articles):
    return ("<PubmedArticleSet>" + "".join(articles) + "</PubmedArticleSet>").encode()


class Fake:
    def __init__(self, registries, papers, fail=()):
        self.registries, self.papers, self.fail, self.calls = registries, papers, set(fail), []

    def registry(self, nct):
        self.calls.append(("registry", nct))
        return (False, None) if ("registry", nct) in self.fail else (True, self.registries[nct])

    def pubmed(self, nct, pmids):
        self.calls.append(("pubmed", nct))
        return (False, None) if ("pubmed", nct) in self.fail else (True, xml(*[self.papers[p] for p in pmids if p in self.papers]))


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "SELECTION", tmp_path / "selection")
    return tmp_path


def test_the_smallest_eligible_pmid_is_chosen_and_passed_over_papers_are_recorded_with_reasons():
    fetcher = Fake({"NCT00000001": registry("NCT00000001", ["105", "100", "101", "102", "103"])},
                   {"100": article("100", abstract=None), "101": article("101", abstract="Too short to count."), "102": article("102", language="fre"),
                    "103": article("103", types=("Published Erratum",)), "105": article("105")})
    record = runner.decide("NCT00000001", fetcher)
    assert record["state"] == "selected" and record["selected_pmid"] == "105"
    reasons = {p["pmid"]: p["reasons"] for p in record["papers"]}
    assert reasons["100"] == ["no_abstract"] and reasons["101"] == ["abstract_under_50_words"]
    assert reasons["102"] == ["not_english"] and reasons["103"][0].startswith("publication_type")
    assert record["replaced_pmids"] == ["100", "101", "102", "103"]


def test_a_smaller_eligible_paper_wins_over_a_larger_one():
    fetcher = Fake({"NCT00000001": registry("NCT00000001", ["200", "150"])}, {"150": article("150"), "200": article("200")})
    assert runner.decide("NCT00000001", fetcher)["selected_pmid"] == "150"


def test_no_eligible_paper_and_no_posted_results_are_skipped_with_reasons():
    none = Fake({"NCT00000001": registry("NCT00000001", ["100"])}, {"100": article("100", abstract=None)})
    assert runner.decide("NCT00000001", none)["skip_reason"] == "no_eligible_paper"
    no_results = Fake({"NCT00000002": registry("NCT00000002", ["100"], results=False)}, {"100": article("100")})
    assert runner.decide("NCT00000002", no_results)["skip_reason"] == "no_posted_adverse_event_results"


def test_a_failed_fetch_decides_nothing_and_a_final_decision_is_never_changed_by_later_fetches():
    good = {"NCT00000001": registry("NCT00000001", ["100", "101"])}
    papers = {"100": article("100", abstract=None), "101": article("101")}
    broken = Fake(good, papers, fail={("pubmed", "NCT00000001")})
    assert runner.decide("NCT00000001", broken) is None
    assert not (runner.SELECTION / "trials" / "NCT00000001.json").exists()
    first = runner.decide("NCT00000001", Fake(good, papers))
    assert first["selected_pmid"] == "101"
    changed = Fake(good, {"100": article("100"), "101": article("101")})          # the source would now give a different answer
    assert runner.decide("NCT00000001", changed)["selected_pmid"] == "101" and changed.calls == []


def test_after_the_maximum_attempts_a_trial_is_skipped_for_good():
    broken = Fake({"NCT00000001": registry("NCT00000001", ["100"])}, {}, fail={("registry", "NCT00000001")})
    assert runner.decide("NCT00000001", broken) is None and runner.decide("NCT00000001", broken) is None
    final = runner.decide("NCT00000001", broken)
    assert final["skip_reason"] == "fetch_failed_after_retries"
    assert runner.decide("NCT00000001", Fake({"NCT00000001": registry("NCT00000001", ["100"])}, {"100": article("100")}))["state"] == "skipped"


def unique_text(i):
    filler = " ".join(f"term{i}x{j}" for j in range(60))        # distinct words per paper, so no two are near-duplicates
    return f"Nausea occurred in 12 of 100 patients receiving the drug and 5 of 100 receiving placebo. {filler}"


def world(count):
    registries = {f"NCT0000000{i}": registry(f"NCT0000000{i}", [str(100 + i)]) for i in range(1, count + 1)}
    papers = {str(100 + i): article(str(100 + i), abstract=unique_text(i)) for i in range(1, count + 1)}
    return registries, papers


def test_the_fill_is_lazy_in_order_deterministic_and_resumable(monkeypatch):
    monkeypatch.setattr(runner, "SIZES", {"B": 2, "A": 1, "C": 0})
    registries, papers = world(8)
    order = [f"NCT0000000{i}" for i in (3, 1, 2, 5, 4, 6, 7, 8)]
    first = runner.run(Fake(registries, papers), order, Seen())
    assert [c["nct_id"] for c in first["sets"]["B"]] == ["NCT00000003", "NCT00000001"]
    assert [c["nct_id"] for c in first["sets"]["A"]] == ["NCT00000002"]
    assert first["summary"]["B"]["shortfall"] == 0 and runner.cross_set_check(first) == []
    again_fetcher = Fake(registries, papers)
    again = runner.run(again_fetcher, order, Seen())
    assert again["sets"] == first["sets"] and again_fetcher.calls == []          # same answer from the saved decisions, no network


def test_only_what_the_fill_needs_is_fetched(monkeypatch):
    monkeypatch.setattr(runner, "SIZES", {"B": 2, "A": 0, "C": 0})
    registries, papers = world(6)
    fetcher = Fake(registries, papers)
    runner.run(fetcher, [f"NCT0000000{i}" for i in range(1, 7)], Seen())
    assert {nct for _, nct in fetcher.calls} == {"NCT00000001", "NCT00000002"}


def test_a_trial_in_an_earlier_set_is_excluded_with_its_reason_and_replaced_in_order(monkeypatch):
    monkeypatch.setattr(runner, "SIZES", {"B": 2, "A": 0, "C": 0})
    registries, papers = world(4)
    previous = Seen()
    previous.add("NCT00000001", None, None)
    result = runner.run(Fake(registries, papers), [f"NCT0000000{i}" for i in range(1, 5)], previous)
    assert [c["nct_id"] for c in result["sets"]["B"]] == ["NCT00000002", "NCT00000003"]
    assert result["logs"]["B"][0]["decision"] == "same_trial"


def test_a_pending_fetch_stops_the_run_instead_of_skipping_silently(monkeypatch):
    monkeypatch.setattr(runner, "SIZES", {"B": 2, "A": 0, "C": 0})
    registries, papers = world(3)
    with pytest.raises(runner.Pending):
        runner.run(Fake(registries, papers, fail={("pubmed", "NCT00000001")}), ["NCT00000001", "NCT00000002", "NCT00000003"], Seen())


def quiet_text(i):
    return " ".join(f"quiet{i}x{j}" for j in range(60))


def test_set_a_skips_papers_the_baseline_reader_finds_nothing_in_and_logs_why(monkeypatch):
    monkeypatch.setattr(runner, "SIZES", {"B": 0, "A": 1, "C": 0})
    registries, papers = world(3)
    papers["101"] = article("101", abstract=quiet_text(1))
    result = runner.run(Fake(registries, papers), ["NCT00000001", "NCT00000002", "NCT00000003"], Seen())
    assert [c["nct_id"] for c in result["sets"]["A"]] == ["NCT00000002"]
    assert result["logs"]["A"][0]["decision"] == "not_enriched"


def test_set_c_records_the_stratum_and_the_sentence_and_respects_the_quota(monkeypatch):
    monkeypatch.setattr(runner, "SIZES", {"B": 0, "A": 0, "C": 2})
    monkeypatch.setattr(runner, "STRATA", {"comparable_plain": 2})
    registries, papers = world(4)
    result = runner.run(Fake(registries, papers), [f"NCT0000000{i}" for i in range(1, 5)], Seen())
    assert [c["nct_id"] for c in result["sets"]["C"]] == ["NCT00000001", "NCT00000002"]
    assert result["challenge_strata"]["NCT00000001"]["stratum"] == "comparable_plain"
    assert result["summary"]["C"]["shortfall"] == 0 and result["summary"]["C"]["strata_filled"] == {"comparable_plain": 2}


class Clock:
    def __init__(self):
        self.now, self.slept = 0.0, []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def pacer(clock, **kwargs):
    return runner.Pacer(sleep=clock.sleep, clock=clock.time, **kwargs)


def test_requests_are_spaced_by_the_minimum_gap():
    clock = Clock()
    p = pacer(clock, min_gap=1.5)
    for _ in range(3):
        assert p.call(lambda: (True, b"x", False)) == (True, b"x")
    assert clock.slept == [1.5, 1.5]


def test_a_rate_limited_answer_is_retried_inside_the_fetch_with_a_growing_wait():
    clock = Clock()
    p = pacer(clock, min_gap=0, first_wait=5, longest_wait=12)
    answers = iter([(False, None, True), (False, None, True), (False, None, True), (True, b"ok", False)])
    assert p.call(lambda: next(answers)) == (True, b"ok")
    assert p.waited == [5, 10, 12]


def test_a_non_retryable_failure_is_not_retried_and_exhausted_retries_report_failure():
    clock = Clock()
    p = pacer(clock, min_gap=0, retries=3, first_wait=1)
    assert p.call(lambda: (False, None, False)) == (False, None) and p.waited == []
    assert p.call(lambda: (False, None, True)) == (False, None) and len(p.waited) == 2
