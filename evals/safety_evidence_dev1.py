"""DEVELOPMENT: evidence-enriched registry verification (separate from the abstract-only extraction workflow). Not product code, not frozen.

Workflow A (current product): the abstract alone. It extracts safety statements for human review and verifies only when the abstract itself supplies every element (same-sentence window,
count and denominator, definition, group). Anything else is recorded as uncertain.
Workflow B (this file): the same checks, but a missing element may be supplied by SOURCE-BOUND evidence from a captured full paper, a supplement or a reviewer's confirmation. Every item must carry
a verbatim quote that is found in the captured source text, and must be about the same group (and event) as the statement. The window requirement is not relaxed: the evidence must state a
safety-collection interval exactly equal to the registry's fixed window. An item that fails any test is ignored and the statement keeps whatever the abstract alone supports.

Evidence that permits verification: denominator (and count, when the abstract has a percent only) for this group and event in the safety analysis set; a window equal to the registry window;
for a restricted population, the population equal to the registry group's. Evidence that never permits it: a treatment duration, an assessment time point ("at week N"), another group, another event,
another analysis set, a window reached only by unit conversion, an unsourced reviewer note, a quote not in the source, conflicting values."""
import re
from typing import Literal

from pydantic import BaseModel

from evals.analyze_safety_v14_fields import words
from evals.safety_window_dev1 import SAFETY_SENTENCE, family, own_sentence_windows, registry_window_dev
from trialtrace.contracts import SafetyExtraction
from trialtrace.safety.safety_compare import compare_statement
from trialtrace.safety.safety_llm import ModelSafetyStatement

SAFETY_SETS = {"safety", "safety set", "safety population", "all treated", "treated"}


class Evidence(BaseModel):
    field: Literal["denominator", "count", "window", "population"]
    source_kind: Literal["abstract", "full_text", "supplement", "reviewer"]
    source_id: str
    quote: str
    value: str | int | float                  # the denominator or count, the window in days, or the population wording
    arm: str | None = None
    event: str | None = None
    analysis_set: str | None = None           # denominators only
    reviewer: str | None = None               # reviewer items only
    reviewed_at: str | None = None


class EvidenceResult(BaseModel):
    category: str
    reason_code: str
    used: list[str] = []
    ignored: list[str] = []


def normalize(text):
    return " ".join((text or "").split())


def same_words(a, b):
    return bool(words(a)) and words(a) == words(b)


def check_item(item, statement, sources):
    """None when the item may be used for this statement, otherwise the reason it is ignored."""
    source = sources.get(item.source_id)
    if source is None or normalize(item.quote) not in normalize(source):
        return "quote_not_in_source"
    if item.source_kind == "reviewer" and not (item.reviewer and item.reviewed_at):
        return "reviewer_not_identified"
    if item.field in ("denominator", "count", "population") and item.arm is not None and not same_words(item.arm, statement.arm):
        return "other_group"
    if item.field in ("denominator", "count") and item.event is not None and not same_words(item.event, statement.term or ""):
        return "other_event"
    if item.field in ("denominator", "count"):
        if str(item.value) not in re.sub(r"(?<=\d),(?=\d{3})", "", item.quote):
            return "value_not_in_quote"
        if item.field == "denominator" and normalize(item.analysis_set or "").lower() not in SAFETY_SETS:
            return "not_the_safety_analysis_set"
    if item.field == "window":
        found = {w.days for w in own_sentence_windows(item.quote) if w.kind == "interval"}
        match = SAFETY_SENTENCE.search(item.quote)
        if match:
            from evals.safety_window_dev1 import days
            found.add(days(match.group("wnum"), "week") if match.group("wnum") else days(match.group("number"), match.group("unit")))
        if len(found) != 1 or float(item.value) not in found:
            return "not_a_stated_collection_interval"
    if item.field == "population" and not words(str(item.value)) <= words(item.quote):
        return "value_not_in_quote"
    return None


def usable(evidence, field, statement, sources, ignored):
    good = []
    for number, item in enumerate(evidence):
        if item.field != field:
            continue
        reason = check_item(item, statement, sources)
        if reason:
            ignored.append(f"{field}#{number}:{reason}")
        else:
            good.append(item)
    return good


def verify_with_evidence(statement: ModelSafetyStatement, safety: SafetyExtraction, evidence: list[Evidence], sources: dict[str, str]):
    ignored, used = [], []
    updated = statement.model_copy(deep=True)

    for field, attribute in (("denominator", "denominator"), ("count", "count")):
        items = usable(evidence, field, statement, sources, ignored)
        values = {int(i.value) for i in items}
        own = getattr(statement, attribute)
        if len(values) > 1 or (values and own is not None and own not in values):
            return EvidenceResult(category="safety_unclear", reason_code=f"{field}_conflict", ignored=ignored), None
        if values and own is None:
            setattr(updated, attribute, values.pop())
            used.append(f"{field}:{items[0].source_id}")

    window_verified = False
    windows = usable(evidence, "window", statement, sources, ignored)
    if windows:
        registry = registry_window_dev(safety.time_frame)
        values = {float(w.value) for w in windows}
        if registry.days is None or len(values) > 1:
            return EvidenceResult(category="safety_unclear", reason_code="registry_window_unresolved" if registry.days is None else "window_evidence_conflict", ignored=ignored), None
        if values != {registry.days}:
            families = {family(w.quote) for w in windows} | {registry.family}
            if len(families) > 1 or "mixed" in families:       # calendar against nominal units: only protocol evidence could link them
                return EvidenceResult(category="safety_unclear", reason_code="duration_units_differ", ignored=ignored), None
            return EvidenceResult(category="safety_not_comparable", reason_code="window_evidence_differs", ignored=ignored), None
        window_verified = True
        used.append(f"window:{windows[0].source_id}")

    population_verified = False
    populations = usable(evidence, "population", statement, sources, ignored)
    if populations and statement.population:
        wanted = words(str(populations[0].value)) | words(statement.arm or "")
        if any(wanted <= words(arm.title) for arm in safety.arms) and words(str(populations[0].value)) == words(statement.population):
            population_verified = True
            used.append(f"population:{populations[0].source_id}")

    comparison = compare_statement(updated, safety, population_verified=population_verified, window_verified=window_verified)
    return EvidenceResult(category=comparison.category, reason_code=comparison.reason_code, used=used, ignored=ignored), comparison
