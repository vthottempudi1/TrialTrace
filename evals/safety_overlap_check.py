"""Overlap rules for the fresh safety draw (see the rules document). Pure logic: no model, no network.

A candidate is a dict with nct_id, pmid and abstract. In saved candidate order each one is either accepted or excluded with ONE recorded reason.
Checked in this order: trial identity (NCT), PMID, normalized-text hash, near-duplicate text; then the same checks against the fresh sets
already filled, so no trial, paper or text crosses sets."""
import hashlib
import json
import re
import unicodedata
from pathlib import Path

NEAR_DUPLICATE = 0.8        # word-shingle overlap that counts as the same text
SHINGLE = 5


def normalize(text):
    text = unicodedata.normalize("NFKC", str(text or "")).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def text_hash(text):
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def shingles(text):
    words = normalize(text).split()
    if len(words) < SHINGLE:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i:i + SHINGLE]) for i in range(len(words) - SHINGLE + 1)}


def overlap(a, b):
    first, second = shingles(a), shingles(b)
    if not first or not second:
        return 0.0
    return len(first & second) / min(len(first), len(second))


class Seen:
    """The trials, papers and texts already used (earlier development sets, or an already filled fresh set)."""

    def __init__(self):
        self.ncts, self.pmids, self.hashes, self.texts = set(), set(), set(), []

    def add(self, nct_id, pmid, abstract):
        if nct_id:
            self.ncts.add(str(nct_id))
        if pmid:
            self.pmids.add(str(pmid))
        if abstract:
            self.hashes.add(text_hash(abstract))
            self.texts.append(abstract)

    def reason(self, candidate):
        if str(candidate.get("nct_id")) in self.ncts:
            return "same_trial"
        if candidate.get("pmid") and str(candidate["pmid"]) in self.pmids:
            return "same_pmid"
        abstract = candidate.get("abstract")
        if abstract and text_hash(abstract) in self.hashes:
            return "same_text"
        if abstract and any(overlap(abstract, other) >= NEAR_DUPLICATE for other in self.texts):
            return "near_duplicate_text"
        return None


def harvest_previous(root="evals", skip=("safety_v14",), skip_prefixes=()):
    """Every nct_id, pmid and abstract in earlier evaluation folders (json and jsonl). The folders in `skip` (the fresh draw itself) are not earlier sets.
    `skip_prefixes` (posix paths) leaves out candidate-decision dumps: files of trials that were walked but never labelled or run are not earlier-set cases."""
    seen = Seen()
    for path in Path(root).rglob("*"):
        if path.suffix not in (".json", ".jsonl") or any(part in skip for part in path.parts) or path.as_posix().startswith(tuple(skip_prefixes)):
            continue
        try:
            text = path.read_text(encoding="utf-8")
            if path.suffix == ".jsonl":
                documents = [json.loads(line) for line in text.splitlines() if line.strip()]
            else:
                documents = [json.loads(text)]
        except (ValueError, OSError):
            continue
        for document in documents:
            walk(document, seen)
    return seen


def walk(node, seen):
    if isinstance(node, dict):
        if node.get("nct_id") or node.get("pmid") or node.get("abstract"):
            abstract = node.get("abstract") if isinstance(node.get("abstract"), str) else None
            seen.add(node.get("nct_id"), node.get("pmid"), abstract)
        for value in node.values():
            walk(value, seen)
    elif isinstance(node, list):
        for value in node:
            walk(value, seen)


def fill(candidates, previous, filled_sets, wanted, qualifies=lambda candidate: True):
    """Walk the candidates in saved order and fill one set. Returns (accepted, log).

    A candidate that does not qualify is logged and skipped. An overlap exclusion is logged with its reason and the next candidate is used,
    in order, until `wanted` are accepted or the candidates run out (then the shortfall is reported, never filled from outside the order).
    Every accepted candidate is added to `previous`, so a later set cannot reuse it."""
    accepted, log = [], []
    if wanted <= 0:
        return accepted, log
    for position, candidate in enumerate(candidates, start=1):       # candidates may be a lazy generator: nothing beyond the last needed one is fetched
        reason = previous.reason(candidate)
        for other in filled_sets:
            reason = reason or other.reason(candidate)
        if reason is None:
            verdict = qualifies(candidate)
            if verdict is not True:
                reason = verdict if isinstance(verdict, str) else "does_not_qualify"
        log.append({"position": position, "nct_id": candidate.get("nct_id"), "pmid": candidate.get("pmid"), "decision": reason or "accepted"})
        if reason is None:
            accepted.append(candidate)
            previous.add(candidate.get("nct_id"), candidate.get("pmid"), candidate.get("abstract"))
            if len(accepted) == wanted:
                break
    return accepted, log
