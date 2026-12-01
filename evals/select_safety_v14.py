"""Selection runner for the v14 fresh draw: deterministic, resumable, and every decision written down. No model call.

  python -m evals.select_safety_v14           walk the frozen candidate order, fetch what is needed, fill B, A and C, write sets.json once

ELIGIBLE PAPER (precise). A PMID is an eligible paper of a trial when ALL hold:
  1. the registry record lists it under references with type RESULT;
  2. PubMed returned a record for it and the production parser accepted it;
  3. its language list contains "eng";
  4. none of its publication types is Published Erratum, Retraction of Publication, Retracted Publication, Expression of Concern or Comment;
  5. it has an abstract that is not empty;
  6. the abstract has at least 50 words (split on whitespace).
SMALLEST-PMID RULE. All RESULT PMIDs are evaluated, in ascending numeric order. The paper is the SMALLEST ELIGIBLE PMID: a smaller PMID that has
no abstract, is too short, or fails any other condition is recorded with its reason and passed over. The rule never reads safety content.
TRIAL ELIGIBILITY. The registry record has posted adverse-event results (eventGroups present) and at least one eligible paper.
FINAL DECISIONS. The first complete decision for a trial is written once to trials/<NCT>.json and never changed. A decision needs EVERY source
fetched: if the registry or any PubMed batch fails, nothing is decided; the attempt is counted, and after MAX_ATTEMPTS the trial is skipped
with reason fetch_failed_after_retries (also final). Retries therefore can never swap the paper."""
import argparse
import hashlib
import json
import os
import re
import stat
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from evals.safety_overlap_check import Seen, fill, harvest_previous
from evals.safety_v14_screen import STRATA, screen
from evals.safety_v14_verify import verify_order
from trialtrace.parse.pubmed_parser import parse_article
from trialtrace.safety.safety_baseline import read_safety_statements
from trialtrace.safety.safety_parser import parse_safety
from trialtrace.sources.raw_store import StoredRaw

FOLDER = Path("evals/safety_v14")
SELECTION = FOLDER / "selection"
MAX_ATTEMPTS = 3
MIN_WORDS = 50
BAD_TYPES = {"Published Erratum", "Retraction of Publication", "Retracted Publication", "Expression of Concern", "Comment"}
SIZES = {"B": 60, "A": 40, "C": 20}
PMID = re.compile(r"[0-9]{1,9}")


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def save_once(path, content, binary=False):
    """Write a file once, atomically, read-only. An existing file is never replaced."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(content if binary else json.dumps(content, indent=1).encode("utf-8"))
    os.replace(temporary, path)
    os.chmod(path, stat.S_IREAD)


class Pacer:
    """Polite, retrying network access. The registry allows about 50 requests a minute; a rate-limit or server answer is retried INSIDE one fetch with a growing wait,
    so a busy server does not use up a trial's counted attempts. Only when every retry fails does the fetch report failure."""

    def __init__(self, min_gap=1.5, retries=5, first_wait=5.0, longest_wait=90.0, sleep=None, clock=None):
        import time
        self.min_gap, self.retries, self.first_wait, self.longest_wait = min_gap, retries, first_wait, longest_wait
        self.sleep, self.clock, self.last = sleep or time.sleep, clock or time.monotonic, None
        self.waited = []

    def call(self, fetch):
        """fetch() -> (ok, body, retryable). Returns (ok, body)."""
        wait = self.first_wait
        for attempt in range(self.retries):
            if self.last is not None and self.clock() - self.last < self.min_gap:
                self.sleep(self.min_gap - (self.clock() - self.last))
            ok, body, retryable = fetch()
            self.last = self.clock()
            if ok or not retryable or attempt == self.retries - 1:
                return ok, body
            self.waited.append(wait)
            self.sleep(wait)
            wait = min(wait * 2, self.longest_wait)
        return False, None


class Fetcher:
    """The only network access. Replaced by a fake in tests. Each method returns (ok, bytes)."""

    def __init__(self):
        import httpx
        from trialtrace.config import Settings
        self.http, self.settings, self.pacer = httpx.Client(timeout=60), Settings(), Pacer()

    def registry(self, nct_id):
        from trialtrace.sources.registry import fetch_study

        def once():
            result = fetch_study(self.http, self.settings, nct_id)
            return result.status == "ok", result.body, result.status == "unavailable"
        return self.pacer.call(once)

    def pubmed(self, nct_id, pmids):
        from trialtrace.sources.pubmed import fetch_pubmed_records

        def once():
            result = fetch_pubmed_records(self.http, self.settings, nct_id, pmids)
            return result.status == "ok", result.body, result.status == "unavailable"
        return self.pacer.call(once)


def result_pmids(registry_json):
    references = registry_json.get("protocolSection", {}).get("referencesModule", {}).get("references", [])
    found = {ref["pmid"] for ref in references if ref.get("type") == "RESULT" and ref.get("pmid") and PMID.fullmatch(ref["pmid"])}
    return sorted(found, key=int)


def has_safety_results(registry_json):
    module = registry_json.get("resultsSection", {}).get("adverseEventsModule")
    return bool(module and module.get("eventGroups"))


def assess(pmid, record):
    """(paper_or_None, reasons, details) for one PMID, from the parsed PubMed XML element (or None when PubMed returned nothing)."""
    if record is None:
        return None, ["no_pubmed_record"], {}
    try:
        paper = parse_article(record)
    except Exception:
        return None, ["parser_rejected"], {}
    languages = [(e.text or "").strip().lower() for e in record.findall("MedlineCitation/Article/Language")]
    types = [(e.text or "").strip() for e in record.findall("MedlineCitation/Article/PublicationTypeList/PublicationType")]
    words = len((paper.abstract or "").split())
    reasons = []
    if "eng" not in languages:
        reasons.append("not_english")
    if set(types) & BAD_TYPES:
        reasons.append("publication_type:" + ",".join(sorted(set(types) & BAD_TYPES)))
    if not paper.abstract or not paper.abstract.strip():
        reasons.append("no_abstract")
    elif words < MIN_WORDS:
        reasons.append(f"abstract_under_{MIN_WORDS}_words")
    return paper, reasons, {"languages": languages, "publication_types": types, "words": words}


def decide(nct_id, fetcher):
    """The final decision record of one trial, from the saved file when it exists, otherwise by fetching. None when it could not be decided yet."""
    path = SELECTION / "trials" / f"{nct_id}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    attempts_path = SELECTION / "attempts" / f"{nct_id}.txt"
    attempts = int(attempts_path.read_text()) if attempts_path.exists() else 0

    def failed(why):
        nonlocal attempts
        attempts += 1
        attempts_path.parent.mkdir(parents=True, exist_ok=True)
        attempts_path.write_text(str(attempts))
        if attempts >= MAX_ATTEMPTS:
            record = {"nct_id": nct_id, "state": "skipped", "skip_reason": "fetch_failed_after_retries", "detail": why, "attempts": attempts, "decided_at": now()}
            save_once(path, record)
            return record
        return None

    ok, body = fetcher.registry(nct_id)
    if not ok or body is None:
        return failed("registry")
    save_once(SELECTION / "sources" / "registry" / f"{nct_id}.json", body, binary=True)
    registry = json.loads(body)
    base = {"nct_id": nct_id, "registry_sha256": sha_bytes(body), "attempts": attempts + 1, "decided_at": now()}
    pmids = result_pmids(registry)
    if not has_safety_results(registry):
        record = {**base, "state": "skipped", "skip_reason": "no_posted_adverse_event_results", "result_pmids": pmids}
        save_once(path, record)
        return record
    if not pmids:
        record = {**base, "state": "skipped", "skip_reason": "no_result_pmid", "result_pmids": []}
        save_once(path, record)
        return record
    elements, pubmed_hashes = {}, []
    for start in range(0, len(pmids), 20):
        batch = pmids[start:start + 20]
        ok, xml = fetcher.pubmed(nct_id, batch)
        if not ok or xml is None:
            return failed("pubmed")
        save_once(SELECTION / "sources" / "pubmed" / f"{nct_id}_{start // 20}.xml", xml, binary=True)
        pubmed_hashes.append(sha_bytes(xml))
        for article in ET.fromstring(xml).findall("PubmedArticle"):
            found = (article.findtext("MedlineCitation/PMID") or "").strip()
            elements[found] = article
    papers, chosen = [], None
    for pmid in pmids:
        paper, reasons, details = assess(pmid, elements.get(pmid))
        eligible = paper is not None and not reasons
        papers.append({"pmid": pmid, "eligible": eligible, "reasons": reasons, **details})
        if eligible and chosen is None:
            chosen = paper
    record = {**base, "result_pmids": pmids, "pubmed_sha256": pubmed_hashes, "papers": papers}
    if chosen is None:
        record.update(state="skipped", skip_reason="no_eligible_paper")
    else:
        record.update(state="selected", selected_pmid=chosen.pmid, abstract_sha256=sha_bytes(chosen.abstract.encode("utf-8")),
                      replaced_pmids=[p["pmid"] for p in papers if int(p["pmid"]) < int(chosen.pmid)])
        save_once(SELECTION / "abstracts" / f"{nct_id}.json", {"nct_id": nct_id, "pmid": chosen.pmid, "title": chosen.title, "abstract": chosen.abstract})
    save_once(path, record)
    return record


class Pending(Exception):
    """A source could not be fetched yet. The run stops (never skips silently); running it again resumes, and the attempt is counted."""


def load_candidate(nct_id, fetcher):
    """A candidate dict for the overlap filler. A trial that could not be decided yet stops the run (Pending); a skipped one comes back with its reason."""
    record = decide(nct_id, fetcher)
    if record is None:
        raise Pending(nct_id)
    if record["state"] != "selected":
        return {"nct_id": nct_id, "pmid": None, "abstract": None, "state": "skipped", "skip_reason": record["skip_reason"]}
    saved = json.loads((SELECTION / "abstracts" / f"{nct_id}.json").read_text(encoding="utf-8"))
    return {"nct_id": nct_id, "pmid": saved["pmid"], "title": saved["title"], "abstract": saved["abstract"], "state": "selected"}


def registry_for(nct_id):
    body = (SELECTION / "sources" / "registry" / f"{nct_id}.json").read_bytes()
    stored = StoredRaw(nct_id=nct_id, url=f"https://clinicaltrials.gov/api/v2/studies/{nct_id}", retrieved_at=datetime.now(timezone.utc),
                       content_hash=sha_bytes(body), raw_file_path=f"data/raw/clinicaltrials/{nct_id}/{sha_bytes(body)}.json")
    return parse_safety(body, stored)


def baseline_statements(candidate):
    from trialtrace.parse.pubmed_parser import Paper
    return read_safety_statements(Paper(pmid=candidate["pmid"], title=candidate.get("title"), abstract=candidate["abstract"])).statements


def enriched(candidate):
    """Set A: the code-only baseline reader finds an event, serious or death statement with a number. No model."""
    return any(s.numbers and s.kind in ("event", "serious", "death") and not s.negated for s in baseline_statements(candidate))


def make_challenge_filter(picked):
    """Set C: the first statement (sentence order) whose candidate stratum still has room. `picked` records what was chosen and why."""
    taken = {name: 0 for name in STRATA}

    def qualifies(candidate):
        try:
            safety = registry_for(candidate["nct_id"])
        except Exception:
            return "registry_parse_failed"
        titles = [arm.title for arm in safety.arms]
        for statement in baseline_statements(candidate):
            found = screen(statement, safety.events, titles)
            if found and taken[found["stratum"]] < STRATA[found["stratum"]]:
                taken[found["stratum"]] += 1
                picked[candidate["nct_id"]] = {"stratum": found["stratum"], "reason": found["reason"], "sentence": statement.sentence, "term": statement.term}
                return True
        return "no_open_stratum"
    return qualifies, taken


def run(fetcher, order, previous):
    """Fill B, then A, then C, walking the saved order. Every accepted candidate is added to `previous`, so no trial, paper or text crosses sets."""
    def candidates():
        return (load_candidate(nct, fetcher) for nct in order)         # lazy: only what is needed is fetched, always in order

    def usable(candidate):
        return True if candidate["state"] == "selected" else candidate["skip_reason"]

    def for_enriched(candidate):
        if usable(candidate) is not True:
            return usable(candidate)
        return True if enriched(candidate) else "not_enriched"

    picked = {}
    challenge, taken = make_challenge_filter(picked)

    def for_challenge(candidate):
        return challenge(candidate) if usable(candidate) is True else usable(candidate)

    sets, logs = {}, {}
    sets["B"], logs["B"] = fill(candidates(), previous, [], SIZES["B"], usable)
    sets["A"], logs["A"] = fill(candidates(), previous, [], SIZES["A"], for_enriched)
    sets["C"], logs["C"] = fill(candidates(), previous, [], SIZES["C"], for_challenge)
    summary = {name: {"wanted": SIZES[name], "accepted": len(items), "shortfall": SIZES[name] - len(items)} for name, items in sets.items()}
    summary["C"]["strata_filled"] = taken
    return {"sets": {name: [{k: v for k, v in c.items() if k != "abstract"} | {"abstract_sha256": sha_bytes(c["abstract"].encode("utf-8"))} for c in items]
                     for name, items in sets.items()},
            "challenge_strata": picked, "logs": logs, "summary": summary}


def cross_set_check(record):
    """No trial or PMID in two sets (must be empty)."""
    seen, problems = {}, []
    for name, items in record["sets"].items():
        for item in items:
            for key in (("nct", item["nct_id"]), ("pmid", item["pmid"])):
                if key in seen and seen[key] != name:
                    problems.append({"item": key, "sets": [seen[key], name]})
                seen[key] = name
    return problems


def main():
    argparse.ArgumentParser().parse_args()
    verify_order()                  # both freeze records must still match before anything is fetched
    order = json.loads((FOLDER / "candidate_order.json").read_text(encoding="utf-8"))
    snapshot = json.loads((FOLDER / "excluded_trials_snapshot.json").read_text(encoding="utf-8"))
    previous = harvest_previous("evals")
    if sorted(previous.hashes) != snapshot["earlier_set_text_hashes"]:
        raise SystemExit("the earlier-set texts differ from the frozen snapshot; the draw is not reproducible")
    previous.ncts |= set(snapshot["database_trials"]) | set(snapshot["earlier_set_trials"])
    previous.pmids |= set(snapshot["earlier_set_pmids"])
    record = run(Fetcher(), order, previous)
    record["cross_set_problems"] = cross_set_check(record)
    target = SELECTION / "sets.json"
    if target.exists():
        if json.loads(target.read_text(encoding="utf-8"))["sets"] != json.loads(json.dumps(record["sets"])):
            raise SystemExit("re-run gave a different selection than the saved sets.json: determinism failure")
        print("sets.json reproduced exactly")
    else:
        save_once(target, record)
        print("wrote", target, record["summary"])


if __name__ == "__main__":
    main()
