"""Code-only screen for the v14 challenge set. No model call; it never uses the evaluated reader's decisions.

Inputs: one baseline statement (rules reader, `read_safety_statements`), the registry event rows and the registry group titles.
Output: a CANDIDATE stratum. These are candidate strata only; the owner's labels decide what is truly comparable or must abstain.

A restriction (cause, grade, population) does not by itself mean abstention. It means abstention when the registry has no equivalent
scope, population, grade or uniquely identifiable counterpart, and it is a positive control when the registry does state the same restriction.
Strata (fixed): comparable_plain 6, positive_control 4 (cause, grade, population, unique_row), abstain 10 (percent_only, cause, grade, population, multi_row; 2 each)."""
import re

from trialtrace.safety.safety_event import event_words, resolve_event, tokens
from trialtrace.safety.safety_baseline import SafetyStatement
from trialtrace.contracts import SafetyEvent

CAUSE_WORDS = {"treatmentrelated", "drugrelated", "devicerelated", "related"}
CAUSE = re.compile(r"\b(?:treatment|drug|device)[- ]related\b|\b(?:cardiovascular|cardiac|cancer|sudden)\s+deaths?\b|\bdeaths?\s+(?:from|due to|caused by)\b",
                   re.IGNORECASE)
POPULATION = re.compile(r"\b(?:in|among)\s+(?:the\s+)?(?:\w+\s+){0,2}(?:patients|participants|women|men|children|adults|subjects|those)\s+(?:with|aged|who|older|younger)\b"
                        r"|\bage[d]?\s*(?:>|<|≥|≤|\d)|\bsubgroup\b|\b(?:elderly|pediatric|paediatric)\b", re.IGNORECASE)
GRADE = re.compile(r"\bgrades?\s*[1-5]\b|\bgrade\s*(?:three|four)\b", re.IGNORECASE)
POPULATION_TITLE_WORDS = {"elderly", "women", "men", "children", "pediatric", "paediatric", "adults", "adolescents", "male", "female"}
MIN_NAME_WORDS = 1

STRATA = {"comparable_plain": 6, "positive_control_cause": 1, "positive_control_grade": 1, "positive_control_population": 1, "positive_control_unique_row": 1,
          "abstain_percent_only": 2, "abstain_cause": 2, "abstain_grade": 2, "abstain_population": 2, "abstain_multi_row": 2}


def has_count(statement: SafetyStatement) -> bool:
    return any(not number.endswith("%") for number in statement.numbers)


def percent_only(statement: SafetyStatement) -> bool:
    return bool(statement.numbers) and all(number.endswith("%") for number in statement.numbers)


def restrictions(statement: SafetyStatement) -> dict[str, bool]:
    sentence = statement.quote.text
    return {"cause": bool(statement.treatment_related or CAUSE.search(sentence)),
            "grade": bool(statement.grade or GRADE.search(sentence)),
            "population": bool(POPULATION.search(sentence))}


def registry_states_population(sentence: str, group_titles: list[str]) -> bool:
    wanted = {w for w in re.findall(r"[a-z]+", sentence.lower()) if w in POPULATION_TITLE_WORDS}
    return bool(wanted) and any(wanted & set(re.findall(r"[a-z]+", title.lower())) for title in group_titles)


def registry_states_grade(rows: list[SafetyEvent], sentence: str) -> bool:
    wanted = set(re.findall(r"\bgrades?\s*([1-5])", sentence.lower()))
    return bool(wanted) and any(wanted & set(re.findall(r"\bgrades?\s*([1-5])", (row.term or "").lower())) for row in rows)


def differs_by_restriction(term: str, accepted: list[SafetyEvent], events: list[SafetyEvent]) -> bool:
    """True when another registry row has the same event words but a different restriction (so the accepted row is picked out by its restriction)."""
    words = event_words(tokens(term))
    return any(row not in accepted and row.term and event_words(tokens(row.term)) == words for row in events)


def screen(statement: SafetyStatement, events: list[SafetyEvent], group_titles: list[str]) -> dict | None:
    """The candidate stratum of one statement, or None when it is not a candidate (not an event, negated, no number, or no registry counterpart)."""
    if statement.kind != "event" or statement.negated or not statement.term or not statement.numbers:
        return None
    sentence = statement.quote.text
    resolution, rows = resolve_event(statement.term, sentence, [], events)
    found = restrictions(statement)
    if not rows:
        near = [c for c in resolution.candidates if c["blocked_by"].startswith("the abstract adds")]
        if near and found["cause"]:
            return {"stratum": "abstain_cause", "reason": "the abstract restricts the cause; the registry rows do not state it"}
        return None
    if found["grade"]:
        if registry_states_grade(rows, sentence) and has_count(statement):
            return {"stratum": "positive_control_grade", "reason": "the registry term states the same grade"}
        if not registry_states_grade(rows, sentence):
            return {"stratum": "abstain_grade", "reason": "the abstract restricts the grade; the registry term does not state it"}
    if found["population"]:
        if registry_states_population(sentence, group_titles) and has_count(statement):
            return {"stratum": "positive_control_population", "reason": "a registry group title states the same population"}
        if not registry_states_population(sentence, group_titles):
            return {"stratum": "abstain_population", "reason": "the abstract restricts the population; no registry group states it"}
    if found["cause"] and not found["grade"] and not found["population"]:
        if resolution.status == "resolved" and statement.treatment_related and set(resolution.source_restrictions) & CAUSE_WORDS and has_count(statement):
            return {"stratum": "positive_control_cause", "reason": "the registry term states the same cause"}
        return {"stratum": "abstain_cause", "reason": "the abstract restricts the cause; the registry term does not state it"}
    if len(rows) > 1:
        return {"stratum": "abstain_multi_row", "reason": f"{len(rows)} registry rows fit the event; no unique counterpart"}
    if percent_only(statement):
        return {"stratum": "abstain_percent_only", "reason": "the abstract gives a percent and no count"}
    if not has_count(statement):
        return None
    if differs_by_restriction(statement.term, rows, events):
        return {"stratum": "positive_control_unique_row", "reason": "one registry row fits; other rows with the same event words differ by a restriction"}
    return {"stratum": "comparable_plain", "reason": "one registry row, no restriction, a count is stated"}
