"""Resolve the group an abstract names to ONE registry group, with the evidence written down.

The source wording is never changed. The resolved registry group is stored separately, with the sentences that support it.
Dose, regimen, phase and population are preserved: a registry name that carries more than the abstract's wording is accepted
only when an abstract sentence states the missing words, and a phase word must also be in the claim sentence.
No model is called. When the evidence cannot identify exactly one group the answer is "unresolved" (or "combined")."""
import re
from typing import Literal

from pydantic import BaseModel, Field

from trialtrace.contracts import SafetyArm
from trialtrace.safety.safety_baseline import safety_sentence_spans

FILLER = {"the", "a", "an", "of", "group", "groups", "arm", "arms", "cohort", "patients", "participants", "recipients",
          "treatment", "treated", "receiving", "received", "who", "were", "was", "in", "on", "for"}
NEUTRAL = {"once", "daily", "twice", "day", "qd", "bid", "per", "oral", "orally"}      # schedule words that do not change which group it is
PHASE_WORDS = {"retreatment", "extension", "open", "label", "maintenance", "induction", "withdrawal", "washout", "rescue"}
UNITS = {"microg": "ug", "mcg": "ug", "microgram": "ug", "micrograms": "ug", "μg": "ug", "µg": "ug"}
UNIT_WORDS = {"mg", "ug", "g", "kg", "ml", "iu", "mmol", "units", "unit"}
QUALIFIERS = {"high", "higher", "low", "lower", "double", "standard", "single", "half", "full", "reduced", "initial", "loading",
              "mtx", "with", "without", "naive", "experienced", "diabetic", "nondiabetic", "elderly", "pediatric", "children", "adult", "adults",
              "men", "women", "male", "female"}
MAX_CONTEXT = 5
COMPARES = re.compile(r"\brespectively\b|\bvs\.?|\bversus\b|\bcompared (?:with|to)\b|\bthan\b", re.IGNORECASE)


class ArmResolution(BaseModel):
    status: Literal["resolved", "combined", "unresolved", "not_stated"]
    source_wording: str | None = None               # the group exactly as the abstract wrote it
    registry_group_id: str | None = None
    registry_title: str | None = None
    basis: str | None = None                        # exact_title | title_extension
    evidence_sentences: list[int] = Field(default_factory=list)     # abstract sentence numbers that support the resolution
    reason: str = ""


def words(text: str) -> list[str]:
    """Lower-case words and numbers; micro-gram spellings become one unit word."""
    text = text.lower().replace("μ", "u").replace("µ", "u")
    found = re.findall(r"[a-z]+|[0-9]+(?:\.[0-9]+)?", text)
    return [UNITS.get(word, word) for word in found]


def name_words(text: str) -> set[str]:
    text = re.sub(r"[0-9]+-(?=[a-z])", "", text.lower())            # "5-fluorouracil": the 5 is part of a drug name, not a dose
    return {w for w in set(words(text)) - FILLER if len(w) > 1 or w.isdigit()}


def critical(title_only: set[str]) -> set[str]:
    """The words a registry title adds that change WHICH group it is: a number, a unit, a phase or a dose/population qualifier.
    Other added words (a salt, "comparator", "all", a one-letter label) are registry wording and need no evidence."""
    return {w for w in title_only if is_number(w) or w in UNIT_WORDS or w in PHASE_WORDS or w in QUALIFIERS}


def is_number(word: str) -> bool:
    return word[0].isdigit()


def sentences_of(abstract: str) -> list[str]:
    return [abstract[a:b] for a, b in safety_sentence_spans(abstract)]


def sentences_naming(arm: str | None, abstract: str) -> list[dict]:
    """The abstract sentences that contain every content word of the group wording (kept on the statement as evidence)."""
    if not arm:
        return []
    wanted = name_words(arm)
    if not wanted:
        return []
    found = []
    for number, text in enumerate(sentences_of(abstract), start=1):
        if wanted <= set(words(text)):
            found.append({"sentence": number, "text": text.strip()})
    return found[:MAX_CONTEXT]


def split_combined(arm: str) -> list[str]:
    return [part.strip() for part in re.split(r"\s+(?:and|&)\s+|,\s*", arm) if part.strip()]


def exact_matches(wording: set[str], arms: list[SafetyArm]) -> list[SafetyArm]:
    return [arm for arm in arms if name_words(arm.title) == wording]


def resolve_arm(arm: str | None, claim_sentence: int | None, claim_text: str, context: list[dict], arms: list[SafetyArm]) -> ArmResolution:
    """context = sentences naming the group wording ({"sentence": n, "text": ...}); the claim sentence is always evidence too."""
    if arm is None:
        return ArmResolution(status="not_stated", reason="the abstract names no group for this statement")
    wording = name_words(arm)
    if not wording:
        return ArmResolution(status="unresolved", source_wording=arm, reason="the wording has no content word")

    exact = exact_matches(wording, arms)
    if len(exact) == 1:
        found = exact[0]
        return ArmResolution(status="resolved", source_wording=arm, registry_group_id=found.group_id, registry_title=found.title, basis="exact_title",
                             evidence_sentences=[claim_sentence] if claim_sentence else [], reason="same words as the registry title")
    if len(exact) > 1:
        return ArmResolution(status="unresolved", source_wording=arm, reason="the wording equals more than one registry title")

    parts = split_combined(arm)
    if len(parts) > 1:
        matched = [exact_matches(name_words(part), arms) for part in parts]
        if all(len(m) == 1 for m in matched) and len({m[0].group_id for m in matched}) == len(parts):
            return ArmResolution(status="combined", source_wording=arm, reason="names several registry groups together: " + "; ".join(m[0].title for m in matched))

    compatible = []
    for candidate in arms:
        title = name_words(candidate.title)
        if not title:
            continue
        paper_only = wording - title
        title_only = title - wording
        if wording <= title:
            compatible.append((candidate, title_only))
        elif title <= wording and paper_only <= NEUTRAL:
            compatible.append((candidate, set()))
        elif any(is_number(word) for word in paper_only) and (title & wording):
            return ArmResolution(status="unresolved", source_wording=arm, reason=f'the wording has a dose or number the registry group "{candidate.title}" does not ({", ".join(sorted(paper_only))})')
    if not compatible:
        return ArmResolution(status="unresolved", source_wording=arm, reason="no registry group has this wording")
    if len(compatible) > 1:
        return ArmResolution(status="unresolved", source_wording=arm, reason="the wording fits more than one registry group: " + "; ".join(c.title for c, _ in compatible))

    candidate, added = compatible[0]
    missing = critical(added)
    if not missing:
        return ArmResolution(status="resolved", source_wording=arm, registry_group_id=candidate.group_id, registry_title=candidate.title, basis="title_contains_wording",
                             evidence_sentences=[claim_sentence] if claim_sentence else [],
                             reason="the registry title adds only registry wording" + (f" ({', '.join(sorted(added))})" if added else ""))
    claim_words = set(words(claim_text))
    phase_missing = (missing & PHASE_WORDS) - claim_words
    if phase_missing:
        return ArmResolution(status="unresolved", source_wording=arm, reason=f'the registry group "{candidate.title}" is a phase or regimen ({", ".join(sorted(phase_missing))}) the claim sentence does not state')
    evidence = []
    options = [{"sentence": claim_sentence, "text": claim_text}] + list(context)
    for option in options:
        if option.get("sentence") is not None and missing | wording <= set(words(option["text"])) and option["sentence"] not in evidence:
            evidence.append(option["sentence"])
    if not evidence:
        return ArmResolution(status="unresolved", source_wording=arm,
                             reason=f'no abstract sentence states the words the registry group "{candidate.title}" adds ({", ".join(sorted(missing))})')
    return ArmResolution(status="resolved", source_wording=arm, registry_group_id=candidate.group_id, registry_title=candidate.title, basis="title_extension",
                         evidence_sentences=sorted(evidence), reason=f'abstract sentence(s) {sorted(evidence)} state the words the registry title adds ({", ".join(sorted(missing))})')


def claim_binds_to_group(arm: str | None, claim_text: str, arms: list[SafetyArm]) -> str | None:
    """Why the number can be tied to the group although the group is outside the event clause; None when it cannot.

    single_registry_group: the registry has one group, so the number cannot belong to another.
    same_sentence_single_group: the claim sentence names the group wording and no other registry group."""
    if len(arms) == 1:
        return "single_registry_group"
    if not arm or COMPARES.search(claim_text):
        return None                                 # a sentence that compares groups ("respectively", "vs") needs the order checked, not just the name
    sentence_words = set(words(claim_text))
    wording = name_words(arm)
    if not wording or not wording <= sentence_words:
        return None
    named = []
    for candidate in arms:
        title = name_words(candidate.title)
        if title and (title <= sentence_words or wording <= title):
            named.append(candidate.group_id)
    return "same_sentence_single_group" if len(set(named)) == 1 else None
