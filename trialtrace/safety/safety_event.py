"""Resolve the event name an abstract uses to registry event rows, without losing any restriction.

The source wording is never changed. The registry rows it resolves to are recorded separately, with the basis.
Two names are the same event only when:
  - their event words are equal after spelling, plural and a few controlled equivalences, AND
  - their restrictions are equal: severity (severe, non-severe, moderate-to-severe), recurrence (multiple, recurrent),
    cause (treatment-related), confirmation or definition (confirmed, definite, protocol-defined), scope (major, new, any).
A restriction written next to the event in the quote counts even when the reader left it out of the term.
A broad name never resolves to a more specific registry row, and a specific name never resolves to a broader one.
No model is called. When no row, or more than one kind of row, fits, the answer is "unresolved" with the closest candidates."""
import re
from typing import Literal

from pydantic import BaseModel, Field

from trialtrace.contracts import SafetyEvent
from trialtrace.safety.safety_baseline import EVENT_TERMS

JOINED = {"non-severe": "nonsevere", "non severe": "nonsevere", "moderate-to-severe": "moderatetosevere", "moderate to severe": "moderatetosevere",
          "life-threatening": "lifethreatening", "non-fatal": "nonfatal", "non fatal": "nonfatal", "treatment-related": "treatmentrelated",
          "drug-related": "drugrelated", "device-related": "devicerelated", "protocol-defined": "protocoldefined",
          "treatment-emergent": "treatmentemergent", "treatment related": "treatmentrelated", "drug related": "drugrelated",
          "device related": "devicerelated", "protocol defined": "protocoldefined", "treatment emergent": "treatmentemergent"}
RESTRICTIONS = {"severe", "nonsevere", "mild", "moderate", "moderatetosevere", "lifethreatening", "fatal", "nonfatal", "major", "minor",
                "multiple", "recurrent", "repeated", "repeat", "second", "first", "treatmentrelated", "drugrelated", "devicerelated", "related",
                "confirmed", "definite", "probable", "possible", "protocoldefined", "symptomatic", "asymptomatic", "documented",
                "transient", "persistent", "new", "any", "all", "total", "treatmentemergent"}
IGNORED = {"the", "a", "an", "of", "in", "with", "and", "or", "to", "for", "serious", "adverse", "event", "events", "episode", "episodes",
           "occurrence", "occurrences", "incidence", "case", "cases", "ae", "aes", "patient", "patients", "reported", "grade", "grades"}
STOPS = {"and", "or", "vs", "versus", "while", "whereas", "but", "compared"}
SPELLING = [("aem", "em"), ("haem", "hem"), ("oed", "ed"), ("oea", "ea"), ("aes", "es"), ("oesoph", "esoph"), ("foet", "fet"), ("gynaec", "gynec"),
            ("leuc", "leuk"), ("paed", "ped")]
ADJECTIVES = {"hypoglycemic": "hypoglycemia", "hyperglycemic": "hyperglycemia", "anemic": "anemia"}
REGISTRY_ONLY_NOISE = {"tract"}                  # "upper respiratory tract infection" = "upper respiratory infection"
PHRASES = [({"heart", "failure"}, {"cardiac", "failure"}), ({"flush"}, {"flash"})]     # controlled equivalences (a word set replaced by another)


class EventResolution(BaseModel):
    status: Literal["resolved", "unresolved"]
    source_wording: str | None = None
    source_restrictions: list[str] = Field(default_factory=list)    # restrictions in the term and written beside it in the quote
    registry_terms: list[str] = Field(default_factory=list)
    basis: str | None = None                        # same_wording | equivalent_wording
    reason: str = ""
    candidates: list[dict] = Field(default_factory=list)            # closest registry rows that were NOT accepted, and why


def tokens(text: str) -> list[str]:
    text = text.lower()
    for old, new in JOINED.items():
        text = text.replace(old, new)
    return re.findall(r"[a-z]+", text)


def stem(word: str) -> str:
    for old, new in SPELLING:
        word = word.replace(old, new)
    word = ADJECTIVES.get(word, word)
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("aches"):
        return word[:-1]                            # headaches -> headache
    if word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]
    if word.endswith("s") and len(word) > 3 and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def restrictions_of(words: list[str]) -> set[str]:
    return {w for w in words if w in RESTRICTIONS}


def event_words(words: list[str]) -> frozenset[str]:
    """The words that say WHICH event it is."""
    found = {stem(w) for w in words if w not in RESTRICTIONS and w not in IGNORED}
    if found & {"respiratory", "urinary"}:
        found -= REGISTRY_ONLY_NOISE
    for before, after in PHRASES:
        if before <= found:
            found = (found - before) | after
    return frozenset(found)


def listed_name(words: list[str]) -> str | None:
    """The controlled-list name (EVENT_TERMS) of the whole phrase, if it is one of the listed spellings."""
    plain = " ".join(w for w in words)
    for name, spellings in EVENT_TERMS.items():
        if plain in [" ".join(tokens(s)) for s in spellings]:
            return name
    return None


def quote_restrictions(term: str, quote: str | None, number_positions: list[int]) -> set[str]:
    """Restrictions written right beside the event in the quote (3 words before it, 2 after it) or after its number (up to 6 words)."""
    if not quote:
        return set()
    found: set[str] = set()
    matches = list(re.finditer(re.escape(term), quote, re.IGNORECASE))
    if len(matches) > 1 and number_positions:
        # the term is written more than once ("hypoglycaemia ... or confirmed hypoglycaemia"): use the one next to this statement's number
        matches = [min(matches, key=lambda m: min(abs(m.start() - position) for position in number_positions))]
    for match in matches:
        before = tokens(quote[max(0, match.start() - 40):match.start()])
        found |= restrictions_of(trim_before(before)[-3:])
        found |= restrictions_of(tokens(quote[match.end():match.end() + 25])[:2])
    for position in number_positions:
        after = []
        for word in tokens(re.split(r"[;.]", quote[position:position + 90])[0]):
            if word in STOPS:
                break
            after.append(word)
        found |= restrictions_of(after[:6])
    return found


def trim_before(words: list[str]) -> list[str]:
    """Words before the event, cut at the last conjunction (so a neighbouring event's restriction is not taken)."""
    for index in range(len(words) - 1, -1, -1):
        if words[index] in STOPS:
            return words[index + 1:]
    return words


def describe_difference(source_words: frozenset[str], source_restr: set[str], row_words: frozenset[str], row_restr: set[str]) -> str:
    notes = []
    if source_restr - row_restr:
        notes.append("the abstract adds " + ", ".join(sorted(source_restr - row_restr)) + " which the registry term does not state")
    if row_restr - source_restr:
        notes.append("the registry term adds " + ", ".join(sorted(row_restr - source_restr)))
    if row_words - source_words:
        notes.append("the registry term is more specific (" + ", ".join(sorted(row_words - source_words)) + ")")
    if source_words - row_words:
        notes.append("the abstract names more (" + ", ".join(sorted(source_words - row_words)) + ")")
    return "; ".join(notes) or "different event words"


def resolve_event(term: str | None, quote: str | None, number_positions: list[int], events: list[SafetyEvent]) -> tuple[EventResolution, list[SafetyEvent]]:
    """The registry rows the event name resolves to (empty when unresolved), with the record of how."""
    if not term or not tokens(term):
        return EventResolution(status="unresolved", source_wording=term, reason="the statement names no event"), []
    source_all = tokens(term)
    source_words = event_words(source_all)
    source_restr = restrictions_of(source_all) | quote_restrictions(term, quote, number_positions)
    source_listed = listed_name(source_all)
    if not source_words:
        return EventResolution(status="unresolved", source_wording=term, source_restrictions=sorted(source_restr),
                               reason="the wording names no event, only a restriction or a generic word"), []
    accepted, candidates, basis = [], [], None
    for row in events:
        if not row.term:
            continue
        row_all = tokens(row.term)
        row_words, row_restr = event_words(row_all), restrictions_of(row_all)
        same_listed = source_listed is not None and source_listed == listed_name(row_all)
        if (row_words == source_words or same_listed) and row_restr == source_restr:
            accepted.append(row)
            same = " ".join(source_all) == " ".join(row_all)
            basis = "same_wording" if same and basis in (None, "same_wording") else "equivalent_wording"
        elif row_words & source_words and len(candidates) < 5:
            candidates.append({"registry_term": row.term, "kind": row.kind, "blocked_by": describe_difference(source_words, source_restr, row_words, row_restr)})
    if accepted:
        return EventResolution(status="resolved", source_wording=term, source_restrictions=sorted(source_restr), registry_terms=[r.term for r in accepted],
                               basis=basis, reason="same event words and the same restrictions"), accepted
    reason = "no registry row has the same event words and restrictions"
    if candidates:
        reason += "; closest: " + "; ".join(f'"{c["registry_term"]}" ({c["blocked_by"]})' for c in candidates[:3])
    return EventResolution(status="unresolved", source_wording=term, source_restrictions=sorted(source_restr), reason=reason, candidates=candidates), []
