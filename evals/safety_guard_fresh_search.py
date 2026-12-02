"""Targeted fresh search for the denominator-guard test. Code only, no model call; the only network use is PubMed (esearch, efetch), approved in the frozen protocol.

  python -m evals.safety_guard_fresh_search freeze    write the write-once freeze file (hashes of code, guard, protocol and every setting below)
  python -m evals.safety_guard_fresh_search frame     verify the freeze, search PubMed month by month, save the frame (PMID list and hash)
  python -m evals.safety_guard_fresh_search walk      verify the freeze, walk the frame in seeded hash order, fetch batches, fill the strata quotas, write candidates.json once

The guard is never run here. Exclusions: every trial, PMID and abstract in earlier evaluation folders (identical text, near-duplicate text) plus chosen ones. Replacement happens only for
fetch, language, publication-type, abstract-length, exclusion and duplicate reasons, each recorded; never for what the guard might do. Shortfalls are reported, never filled from outside the frame."""
import hashlib
import json
import os
import re
import stat
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from evals.safety_guard_fresh_detector import classify
from evals.safety_overlap_check import NEAR_DUPLICATE, Seen, harvest_previous, normalize, overlap, shingles, text_hash
from trialtrace.parse.pubmed_parser import parse_article
from trialtrace.safety.safety_baseline import safety_sentence_spans

FOLDER = Path("evals/safety_guard_fresh")
SEED = "guard-fresh-20261202"
FIRST_MONTH, LAST_MONTH = (2019, 1), (2026, 10)
QUERY = ('randomized controlled trial[pt] AND hasabstract AND english[la] AND (adverse[tiab] OR safety[tiab] OR "side effects"[tiab] OR tolerab*[tiab]) '
         'NOT (erratum[pt] OR retracted publication[pt] OR comment[pt])')
RETMAX = 9999
BATCH = 200
MAX_ABSTRACTS = 20000
MIN_WORDS = 50
BAD_TYPES = {"Published Erratum", "Retraction of Publication", "Retracted Publication", "Expression of Concern", "Comment"}
QUOTAS = {"S1": 30, "S2": 8, "S3": 8, "S4": 8, "S5": 8, "S6": 15}
PER_TRIAL = {"S1": 1, "S2": 2, "S3": 2, "S4": 2, "S5": 2, "S6": 2}      # S1: one sentence per trial, so 30 sentences come from 30 trials
FROZEN_FILES = ["evals/safety_guard_fresh_detector.py", "tests/test_safety_guard_fresh_detector.py", "evals/safety_guard_fresh_search.py", "tests/test_safety_guard_fresh_search.py",
                "evals/safety_denominator_inherit_dev1.py", "tests/test_safety_denominator_inherit_dev1.py", "evals/safety_overlap_check.py", "trialtrace/safety/safety_baseline.py",
                "trialtrace/parse/pubmed_parser.py", "evals/safety_dev1_replay/candidate_lock.json", "docs/SAFETY_GUARD_FRESH_TEST_PROTOCOL.md"]


def settings_block():
    return {"seed": SEED, "first_month": FIRST_MONTH, "last_month": LAST_MONTH, "query": QUERY, "retmax": RETMAX, "batch": BATCH, "max_abstracts": MAX_ABSTRACTS, "min_words": MIN_WORDS,
            "bad_types": sorted(BAD_TYPES), "quotas": QUOTAS, "per_trial": PER_TRIAL, "near_duplicate": NEAR_DUPLICATE,
            "order": "sha256(seed + ':' + pmid) ascending; detector strata first match in the order S5, S3, S4, S2, S1; S6 only when no denominator item"}


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_once(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return False
    data = content if isinstance(content, bytes) else json.dumps(content, indent=1, ensure_ascii=False).encode("utf-8")
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)
    os.chmod(path, stat.S_IREAD)
    return True


def freeze():
    record = {"frozen_at": datetime.now(timezone.utc).isoformat(), "settings": settings_block(), "files": {name: sha_file(name) for name in FROZEN_FILES}}
    return save_once(FOLDER / "freeze.json", record)


def verify_freeze():
    path = FOLDER / "freeze.json"
    if not path.exists():
        raise SystemExit("no freeze file: run freeze first")
    record = json.loads(path.read_text(encoding="utf-8"))
    changed = [name for name, digest in record["files"].items() if sha_file(name) != digest]
    if changed:
        raise SystemExit(f"frozen files changed: {changed}")
    if record["settings"] != json.loads(json.dumps(settings_block())):
        raise SystemExit("settings differ from the freeze")
    return record


def months():
    year, month = FIRST_MONTH
    while (year, month) <= LAST_MONTH:
        yield year, month
        month += 1
        if month > 12:
            year, month = year + 1, 1


def month_range(year, month):
    last = {1: 31, 2: 29 if year % 4 == 0 else 28, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}[month]
    return f"{year}/{month:02d}/01", f"{year}/{month:02d}/{last}"


def order_key(pmid):
    return hashlib.sha256(f"{SEED}:{pmid}".encode()).hexdigest()


class Network:
    """The only network access; replaced by a fake in tests. Each method returns (ok, bytes)."""

    def __init__(self):
        import httpx
        from evals.select_safety_v14 import Pacer
        from trialtrace.config import Settings
        self.http, self.settings, self.pacer = httpx.Client(timeout=90), Settings(), Pacer(min_gap=0.4)

    def get(self, path, params):
        import httpx
        if self.settings.ncbi_api_key is not None:
            params = dict(params, api_key=self.settings.ncbi_api_key.get_secret_value())

        def once():
            try:
                response = self.http.get(f"{self.settings.pubmed_base_url}/{path}", params=params)
            except httpx.HTTPError:
                return False, None, True
            return response.status_code == 200, response.content, response.status_code in (429, 500, 502, 503, 504)
        return self.pacer.call(once)


def build_frame(network):
    """PMIDs per month; a month with more than RETMAX hits is recorded as truncated."""
    frame, log = {}, []
    for year, month in months():
        low, high = month_range(year, month)
        params = {"db": "pubmed", "term": QUERY, "datetype": "pdat", "mindate": low, "maxdate": high, "retmax": RETMAX, "retmode": "json", "sort": "pub_date"}
        ok, body = network.get("esearch.fcgi", params)
        if not ok:
            log.append({"month": f"{year}-{month:02d}", "status": "fetch_failed"})
            continue
        result = json.loads(body)["esearchresult"]
        ids = [str(i) for i in result["idlist"]]
        log.append({"month": f"{year}-{month:02d}", "status": "ok", "count": int(result["count"]), "kept": len(ids), "truncated": int(result["count"]) > len(ids)})
        for pmid in ids:
            frame[pmid] = f"{year}-{month:02d}"
    pmids = sorted(frame, key=int)
    return {"pmids": pmids, "months": log, "count": len(pmids), "sha256": hashlib.sha256(",".join(pmids).encode()).hexdigest()}


def assess(record):
    """(paper or None, reasons) for one PubmedArticle element."""
    try:
        paper = parse_article(record)
    except Exception:
        return None, ["parser_rejected"]
    languages = [(e.text or "").strip().lower() for e in record.findall("MedlineCitation/Article/Language")]
    types = {(e.text or "").strip() for e in record.findall("MedlineCitation/Article/PublicationTypeList/PublicationType")}
    reasons = []
    if "eng" not in languages:
        reasons.append("not_english")
    if types & BAD_TYPES:
        reasons.append("publication_type:" + ",".join(sorted(types & BAD_TYPES)))
    if not paper.abstract:
        reasons.append("no_abstract")
    elif len(paper.abstract.split()) < MIN_WORDS:
        reasons.append("abstract_under_min_words")
    return paper, reasons


class TextIndex:
    """Near-duplicate lookup by shared 5-word shingles (same measure as the overlap rules, without comparing against every text)."""

    def __init__(self, texts=()):
        self.by_shingle, self.sizes = {}, []
        for text in texts:
            self.add(text)

    def add(self, text):
        found = shingles(text)
        self.sizes.append(len(found))
        for item in found:
            self.by_shingle.setdefault(item, []).append(len(self.sizes) - 1)

    def near(self, text):
        found = shingles(text)
        if not found:
            return False
        counts = {}
        for item in found:
            for doc in self.by_shingle.get(item, ()):
                counts[doc] = counts.get(doc, 0) + 1
        return any(count / min(len(found), self.sizes[doc]) >= NEAR_DUPLICATE for doc, count in counts.items() if self.sizes[doc])


def exclusion_reason(candidate, seen, index):
    """Same checks and order as Seen.reason, with the fast near-duplicate index."""
    if candidate.get("nct_id") and str(candidate["nct_id"]) in seen.ncts:
        return "same_trial"
    if str(candidate["pmid"]) in seen.pmids:
        return "same_pmid"
    if text_hash(candidate["abstract"]) in seen.hashes:
        return "same_text"
    if index.near(candidate["abstract"]):
        return "near_duplicate_text"
    return None


def trial_key(paper):
    """NCT ID when PubMed lists one, otherwise the normalized title (the owner re-checks trial identity at labelling)."""
    if paper.listed_nct_ids:
        return "nct:" + sorted(paper.listed_nct_ids)[0], "listed_nct"
    return "title:" + hashlib.sha256(normalize(paper.title or paper.pmid).encode()).hexdigest()[:16], "no_nct_title_key"


def fetch_batch(network, ids, index):
    cache = FOLDER / "sources" / f"batch_{index:05d}.xml"
    if cache.exists():
        return cache.read_bytes()
    ok, body = network.get("efetch.fcgi", {"db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
    if not ok:
        return None
    save_once(cache, body)
    return body


def walk(network, frame, previous):
    ordered = sorted(frame["pmids"], key=order_key)
    chosen, log = {s: [] for s in QUOTAS}, []
    taken, chosen_seen, per_trial, walked = Seen(), set(), {}, 0
    index = TextIndex(previous.texts)
    chosen_titles = []
    for start in range(0, len(ordered), BATCH):
        if walked >= MAX_ABSTRACTS or all(len(chosen[s]) >= QUOTAS[s] for s in QUOTAS):
            break
        ids = ordered[start:start + BATCH]
        body = fetch_batch(network, ids, start // BATCH)
        if body is None:
            log.append({"batch": start // BATCH, "reason": "fetch_failed", "pmids": ids})
            continue
        records = {a.findtext("MedlineCitation/PMID"): a for a in ET.fromstring(body).findall("PubmedArticle")}
        for pmid in ids:
            if walked >= MAX_ABSTRACTS or all(len(chosen[s]) >= QUOTAS[s] for s in QUOTAS):
                break
            walked += 1
            record = records.get(pmid)
            if record is None:
                log.append({"pmid": pmid, "reason": "no_pubmed_record"})
                continue
            paper, reasons = assess(record)
            if reasons:
                log.append({"pmid": pmid, "reason": ",".join(reasons)})
                continue
            key, how = trial_key(paper)
            candidate = {"nct_id": paper.listed_nct_ids[0] if paper.listed_nct_ids else None, "pmid": pmid, "abstract": paper.abstract}
            reason = exclusion_reason(candidate, previous, index) or exclusion_reason(candidate, taken, index)
            title = normalize(paper.title or "")
            if not reason and title and any(overlap(title, other) >= NEAR_DUPLICATE for other in chosen_titles):
                reason = "near_duplicate_title"
            if reason:
                log.append({"pmid": pmid, "reason": "excluded:" + reason})
                continue
            spans = safety_sentence_spans(paper.abstract)
            picks = []
            for number, (a, b) in enumerate(spans, start=1):
                sentence = paper.abstract[a:b]
                stratum, features = classify(sentence)
                if stratum is None or len(chosen[stratum]) + sum(1 for p in picks if p["stratum"] == stratum) >= QUOTAS[stratum]:
                    continue
                if per_trial.get((key, stratum), 0) + sum(1 for p in picks if p["stratum"] == stratum) >= PER_TRIAL[stratum]:
                    continue
                picks.append({"stratum": stratum, "sentence": number, "text": sentence, "features": features})
            if not picks:
                continue
            for pick in picks:
                per_trial[(key, pick["stratum"])] = per_trial.get((key, pick["stratum"]), 0) + 1
                chosen[pick["stratum"]].append({"pmid": pmid, "trial_key": key, "identity": how, "nct_ids": paper.listed_nct_ids, "title": paper.title, "year": paper.year,
                                                "sentence": pick["sentence"], "text": pick["text"], "features": pick["features"]})
            taken.add(candidate["nct_id"], pmid, paper.abstract)
            index.add(paper.abstract)
            chosen_titles.append(title)
            chosen_seen.add(pmid)
            log.append({"pmid": pmid, "reason": "chosen", "strata": sorted({p["stratum"] for p in picks})})
    return chosen, log, walked


def report(chosen, log, walked):
    lines = []
    for stratum, quota in QUOTAS.items():
        trials = {c["trial_key"] for c in chosen[stratum]}
        lines.append(f"{stratum}: {len(chosen[stratum])}/{quota} sentences from {len(trials)} trials" + ("  SHORTFALL" if len(chosen[stratum]) < quota else ""))
    lines.append(f"abstracts walked: {walked}; abstracts chosen: {sum(1 for e in log if e['reason'] == 'chosen')}")
    return lines


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "freeze":
        print("freeze written" if freeze() else "freeze already exists, unchanged")
        return
    verify_freeze()
    network = Network()
    if action == "frame":
        frame = build_frame(network)
        print("frame written" if save_once(FOLDER / "frame.json", frame) else "frame already exists, unchanged", frame["count"], frame["sha256"][:12])
    elif action == "walk":
        frame = json.loads((FOLDER / "frame.json").read_text(encoding="utf-8"))
        previous = harvest_previous(skip=("safety_guard_fresh",))
        chosen, log, walked = walk(network, frame, previous)
        save_once(FOLDER / "candidates.json", {"settings": settings_block(), "frame_sha256": frame["sha256"], "walked": walked, "chosen": chosen, "log": log})
        print("\n".join(report(chosen, log, walked)))
    else:
        raise SystemExit("action: freeze | frame | walk")


if __name__ == "__main__":
    main()
