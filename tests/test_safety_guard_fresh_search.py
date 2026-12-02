"""Search runner for the targeted guard test: frame, ordering, exclusions, quotas and shortfalls, with a fake network and fictional abstracts."""
import json

from evals import safety_guard_fresh_search as search
from evals.safety_overlap_check import Seen

LIST = ("Nausea (293 [73%] of 404 with drug A vs 73 [37%] of 195 with drug B), vomiting (152 [38%] vs 25 [13%]), alopecia (150 [37%] vs 4 [4%]).")
import hashlib


def filler(pmid):
    """About 70 pseudo-words that differ for every PMID, so fictional abstracts are not near-duplicates of each other."""
    words = [hashlib.sha256(f"{pmid}-{i}".encode()).hexdigest()[:6] for i in range(70)]
    return "Design " + " ".join(words) + "."


def article(pmid, extra="", nct=None, language="eng", types=("Randomized Controlled Trial",), title=None):
    pmid = str(pmid)
    nct_xml = f"<DataBankList><DataBank><DataBankName>ClinicalTrials.gov</DataBankName><AccessionNumberList><AccessionNumber>{nct}</AccessionNumber></AccessionNumberList></DataBank></DataBankList>" if nct else ""
    kinds = "".join(f"<PublicationType>{t}</PublicationType>" for t in types)
    return (f"<PubmedArticle><MedlineCitation><PMID>{pmid}</PMID><Article><Journal><JournalIssue><PubDate><Year>2022</Year></PubDate></JournalIssue><Title>J</Title></Journal>"
            f"<ArticleTitle>{title or 'Trial ' + pmid}</ArticleTitle><Abstract><AbstractText>{filler(pmid)} {extra}</AbstractText></Abstract><Language>{language}</Language>"
            f"<PublicationTypeList>{kinds}</PublicationTypeList>{nct_xml}</Article></MedlineCitation></PubmedArticle>")


class Fake:
    def __init__(self, articles):
        self.articles, self.calls = articles, []

    def get(self, path, params):
        self.calls.append(path)
        if path == "esearch.fcgi":
            ids = [p for p, month in self.months.items() if month == params["mindate"][:7].replace("/", "-")] if hasattr(self, "months") else []
            return True, json.dumps({"esearchresult": {"idlist": ids, "count": str(len(ids))}}).encode()
        wanted = params["id"].split(",")
        return True, ("<PubmedArticleSet>" + "".join(self.articles[p] for p in wanted if p in self.articles) + "</PubmedArticleSet>").encode()


def run_walk(articles, previous=None, tmp=None, monkeypatch=None):
    monkeypatch.setattr(search, "FOLDER", tmp)
    frame = {"pmids": sorted(articles, key=int), "sha256": "x"}
    return search.walk(Fake(articles), frame, previous or Seen())


def small(monkeypatch, s1=2):
    monkeypatch.setattr(search, "QUOTAS", {"S1": s1, "S2": 0, "S3": 0, "S4": 0, "S5": 0, "S6": 0})


def test_order_is_the_seeded_hash_and_is_stable():
    ids = [str(i) for i in range(1, 30)]
    assert sorted(ids, key=search.order_key) == sorted(ids, key=search.order_key)
    assert sorted(ids, key=search.order_key) != ids


def test_fills_the_quota_with_one_s1_sentence_per_trial(monkeypatch, tmp_path):
    small(monkeypatch, 2)
    articles = {str(i): article(i, LIST, nct=f"NCT0000000{i}") for i in range(1, 6)}
    chosen, log, walked = run_walk(articles, tmp=tmp_path, monkeypatch=monkeypatch)
    assert len(chosen["S1"]) == 2 and len({c["trial_key"] for c in chosen["S1"]}) == 2
    assert walked <= 5


def test_same_trial_twice_is_not_chosen_twice(monkeypatch, tmp_path):
    small(monkeypatch, 3)
    articles = {"1": article(1, LIST, nct="NCT00000001"), "2": article(2, LIST, nct="NCT00000001"), "3": article(3, LIST + " Extra words.", nct="NCT00000003")}
    chosen, log, _ = run_walk(articles, tmp=tmp_path, monkeypatch=monkeypatch)
    assert len(chosen["S1"]) == 2 and any(e["reason"] == "excluded:same_trial" for e in log)


def test_earlier_trial_pmid_and_text_are_excluded(monkeypatch, tmp_path):
    small(monkeypatch, 5)
    previous = Seen()
    previous.add("NCT00000001", "9999", None)
    previous.add(None, "7", None)
    articles = {"1": article(1, LIST, nct="NCT00000001"), "7": article(7, LIST), "3": article(3, LIST, nct="NCT00000003")}
    chosen, log, _ = run_walk(articles, previous=previous, tmp=tmp_path, monkeypatch=monkeypatch)
    reasons = {e["pmid"]: e["reason"] for e in log if "pmid" in e}
    assert reasons["1"] == "excluded:same_trial" and reasons["7"] == "excluded:same_pmid" and reasons["3"] == "chosen"


def test_near_duplicate_text_without_an_nct_is_excluded(monkeypatch, tmp_path):
    small(monkeypatch, 5)
    first = article(1, LIST)
    second = first.replace("<PMID>1</PMID>", "<PMID>2</PMID>").replace("Trial 1", "Another title entirely")  # same abstract text under another PMID
    chosen, log, _ = run_walk({"1": first, "2": second}, tmp=tmp_path, monkeypatch=monkeypatch)
    reasons = {e["pmid"]: e["reason"] for e in log}
    assert sorted(reasons.values()) == ["chosen", "excluded:near_duplicate_text"]


def test_other_language_and_bad_publication_type_and_short_abstract_are_replaced(monkeypatch, tmp_path):
    small(monkeypatch, 5)
    articles = {"1": article(1, LIST, language="fre"), "2": article(2, LIST, types=("Comment",)), "3": article(3, LIST, nct="NCT00000003")}
    chosen, log, _ = run_walk(articles, tmp=tmp_path, monkeypatch=monkeypatch)
    reasons = {e["pmid"]: e["reason"] for e in log}
    assert reasons["1"] == "not_english" and reasons["2"].startswith("publication_type") and len(chosen["S1"]) == 1


def test_shortfall_is_reported_not_filled(monkeypatch, tmp_path):
    small(monkeypatch, 5)
    articles = {"1": article(1, LIST, nct="NCT00000001"), "2": article(2, "No lists here.", nct="NCT00000002")}
    chosen, log, walked = run_walk(articles, tmp=tmp_path, monkeypatch=monkeypatch)
    lines = search.report(chosen, log, walked)
    assert len(chosen["S1"]) == 1 and "SHORTFALL" in lines[0]


def test_walk_never_runs_the_guard():
    source = open(search.__file__, encoding="utf-8").read()
    assert "inherit_denominators" not in source


def test_frame_counts_truncation_and_hashes_the_sorted_list(monkeypatch):
    fake = Fake({})
    fake.months = {"11": "2019-01", "5": "2019-01", "7": "2019-02"}
    monkeypatch.setattr(search, "LAST_MONTH", (2019, 2))
    frame = search.build_frame(fake)
    assert frame["pmids"] == ["5", "7", "11"] and frame["count"] == 3 and len(frame["sha256"]) == 64


def test_freeze_detects_a_changed_settings_block(monkeypatch, tmp_path):
    monkeypatch.setattr(search, "FOLDER", tmp_path)
    monkeypatch.setattr(search, "FROZEN_FILES", ["evals/safety_guard_fresh_detector.py"])
    assert search.freeze() and not search.freeze()
    assert search.verify_freeze()["settings"]["seed"] == search.SEED
    monkeypatch.setattr(search, "SEED", "other")
    try:
        search.verify_freeze()
        raise AssertionError("expected a refusal")
    except SystemExit as stop:
        assert "settings differ" in str(stop)
