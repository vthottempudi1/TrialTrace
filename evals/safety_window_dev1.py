"""DEVELOPMENT window logic v1 (not product code, not part of the frozen v14 system). Same fail-closed rule as the frozen check; wider evidence.

Frozen rule: verify only when the number's own sentence states a window equal to the registry's single time frame; anything else stops.
What this adds, without weakening it:
  registry side: "Week N" / "Day 1 through Day 37" end points, sums written as "X plus Y", "total N weeks" labels and a duration list ("1 year, 6 month").
                 A time frame measured from treatment ("from first dose to 30 days after the last dose", "until last contact") has no fixed length: UNRESOLVED.
                 Several unrelated durations: UNRESOLVED.
  paper side:    the number's own sentence as before, then a safety sentence elsewhere in the abstract ("Safety was assessed through week 52") with its provenance
                 (sentence number and quote). Several different safety windows, treatment durations and efficacy time points never count.
Exact equality of the two durations in days is still required; 52 weeks and 12 months stay different."""
import re
from typing import Literal

from pydantic import BaseModel

from trialtrace.safety.safety_window import ATTACHED, WEEK_FORM, to_days

NUMBER = r"([0-9]+(?:\.[0-9]+)?)"
UNIT = r"(day|week|month|year)s?"
DURATION = re.compile(rf"{NUMBER}[- ]{UNIT}\b", re.IGNORECASE)
END_POINT = re.compile(rf"\b(?:up to|through|to|until|by)\s+(?P<unit>day|week|month|year)\s+{NUMBER}\b", re.IGNORECASE)
TOTAL_LABEL = re.compile(rf"(?:\(\s*(?:up to\s+)?{NUMBER}[- ]{UNIT}\s*\)|total(?: of)?\s+{NUMBER}[- ]{UNIT})", re.IGNORECASE)
SUM_JOIN = re.compile(rf"{NUMBER}[- ]{UNIT}\s*(?:plus|\+)\s*{NUMBER}[- ]{UNIT}", re.IGNORECASE)
WEEK_RANGE_PLUS = re.compile(rf"week\s+0\s*-\s*{NUMBER}\s*\+\s*{NUMBER}\s*{UNIT}", re.IGNORECASE)
DAY_RANGE = re.compile(rf"day\s+1\s+(?:through|to)\s+day\s+{NUMBER}|day\s+1\s+to\s+week\s+{NUMBER}", re.IGNORECASE)
DURATION_LIST = re.compile(rf"^\s*{NUMBER}\s*{UNIT}\s*,\s*{NUMBER}\s*{UNIT}\s*$", re.IGNORECASE)
RELATIVE = re.compile(r"first dose|first date|start of|from baseline|time from|signature|informed consent|last dose|last administration|discontinu|last contact|last visit|"
                      r"study completion|whichever|end of treatment|end of study|data cut|approximately \d+ years|\bafter\b|\bfollowing\b|postpartum|admission|insertion|discharge", re.IGNORECASE)
SAFETY_SENTENCE = re.compile(
    r"\b(?:safety|adverse events?|AEs|tolerability|toxicit\w*)\b[^.;]{0,80}?\b(?:assessed|monitored|evaluated|collected|recorded|reported|followed|analy[sz]ed|captured|measured)\b"
    r"[^.;]{0,50}?\b(?P<prep>through|up to|until|over|for|during|within|at|by)\s+(?:the\s+)?(?:first\s+)?(?:week\s+(?P<wnum>[0-9]+)|(?P<number>[0-9]+(?:\.[0-9]+)?)[- ](?P<unit>day|week|month|year)s?)\b"
    r"(?![- ]?(?:treatment|trial|study|period|duration|course|phase|extension|run|maintenance|induction))(?!\s+(?:after|following|post|from|of|before|prior))", re.IGNORECASE)
ANCHORED = re.compile(r"\s*(?:after|following|post|from|of|before|prior)\b", re.IGNORECASE)


def family(text):
    """calendar (months, years) or nominal (days, weeks) units. Calendar and nominal durations are linked only by protocol evidence, so unequal ones stay uncertain."""
    calendar = re.search(r"\b(?:month|year)s?\b", text or "", re.IGNORECASE)
    nominal = re.search(r"\b(?:day|week|wk)s?\b", text or "", re.IGNORECASE)
    return "mixed" if calendar and nominal else "calendar" if calendar else "nominal" if nominal else "unknown"


class Window(BaseModel):
    days: float | None
    code: str
    note: str = ""
    source: str = ""
    family: str = "unknown"
    kind: str = "interval"      # interval = collected through/up to/over a stretch; point = "at week N" (an assessment time point)


class DevWindowCheck(BaseModel):
    status: Literal["compatible", "differs", "unclear"]
    code: str
    reason: str
    paper: list[Window] = []
    registry: Window | None = None


def days(number, unit):
    return to_days(number, unit)


def registry_window_dev(time_frame):
    window = _registry_window_dev(time_frame)
    window.family = family(window.source)
    return window


def _registry_window_dev(time_frame):
    """A fixed-length registry window in days, or None with the reason. Anything measured from treatment or with unrelated durations stays unresolved."""
    if not time_frame or not time_frame.strip():
        return Window(days=None, code="registry_none", note="the registry gives no time frame")
    text = " ".join(time_frame.split())
    match = WEEK_RANGE_PLUS.search(text)
    if match:
        return Window(days=round(days(match.group(1), "week") + days(match.group(2), match.group(3)), 2), code="registry_week_range_plus", source=match.group(0))
    match = DURATION_LIST.match(text)
    if match:
        total = days(match.group(1), match.group(2)) + days(match.group(3), match.group(4))
        return Window(days=round(total, 2), code="registry_duration_list", source=text)
    match = SUM_JOIN.search(text)
    if match and len(DURATION.findall(text)) == 2:
        total = days(match.group(1), match.group(2)) + days(match.group(3), match.group(4))
        return Window(days=round(total, 2), code="registry_sum", source=match.group(0))
    match = DAY_RANGE.search(text)
    if match:
        if match.group(1):
            return Window(days=days(match.group(1), "day"), code="registry_day_range", source=match.group(0))
        return Window(days=days(match.group(2), "week"), code="registry_day_to_week", source=match.group(0))
    labels = TOTAL_LABEL.findall(text)
    if labels:
        totals = {round(days(a or c, b or d), 2) for a, b, c, d in labels if (a or c)}
        if len(totals) == 1:
            return Window(days=totals.pop(), code="registry_total_label", source=text)
    ends = {round(days(number, unit), 2) for unit, number in END_POINT.findall(text)}
    plain = re.match(r"\s*up to\s+(?:day|week|month|year)\s+[0-9.]+", text, re.IGNORECASE)      # "Up to Week 98 (...)" as the whole statement
    labelled = re.search(r"\(\s*up to\s+(?:day|week|month|year)\s+[0-9.]+\s*\)", text, re.IGNORECASE)      # "(up to Week 156)" as an explicit total
    if len(ends) == 1 and (plain or labelled or not RELATIVE.search(text)):
        return Window(days=ends.pop(), code="registry_end_point", note="'up to Week N' read as a collection end point", source=text)
    durations = {days(m.group(1), m.group(2)) for m in DURATION.finditer(text)}
    if RELATIVE.search(text) and len(durations) != 1:
        return Window(days=None, code="registry_relative_to_treatment", note="measured from treatment or an event; no fixed length", source=text)
    if len(durations) == 1 and not RELATIVE.search(text):
        return Window(days=durations.pop(), code="registry_single_duration", source=text)
    if len(durations) == 1:
        return Window(days=None, code="registry_anchored", note="one duration measured from treatment or an event; no fixed length without the anchor", source=text)
    if not durations:
        return Window(days=None, code="registry_no_duration", note="no duration in days, weeks, months or years", source=text)
    return Window(days=None, code="registry_several_durations", note="several unrelated durations", source=text)


def own_sentence_windows(sentence):
    """Windows attached to the number's own sentence. An offset anchored to an event ("30 days after the last dose") is not a window length; "at week N" is a time point."""
    found = []
    for pattern in (ATTACHED, WEEK_FORM):
        for m in pattern.finditer(sentence):
            if ANCHORED.match(sentence[m.end():]):
                continue
            kind = "point" if m.group(0).lower().startswith("at ") else "interval"
            found.append(Window(days=days(m.group("number"), m.group("unit")), code="paper_same_sentence", source=m.group(0), kind=kind, family=family(m.group(0))))
    return found


def safety_sentence_windows(sentences, own_number):
    """Safety-collection windows stated in OTHER sentences, each with the sentence number and quote as provenance."""
    found = []
    for number, sentence in enumerate(sentences, start=1):
        if number == own_number:
            continue
        match = SAFETY_SENTENCE.search(sentence)
        if not match:
            continue
        value = days(match.group("wnum"), "week") if match.group("wnum") else days(match.group("number"), match.group("unit"))
        found.append(Window(days=value, code="paper_other_sentence", source=f"S{number}: {sentence.strip()[:200]}", kind="point" if match.group("prep").lower() == "at" else "interval", family=family(match.group(0)[match.start("prep") - match.start():])))
    return found


def check_window_dev(sentences, own_number, time_frame, accept_time_points=False):
    """Fail closed. "At week N" is an assessment time point; it counts only when another safety sentence explicitly states cumulative collection through the same time (both sentences recorded).
    A calendar duration and a nominal-week duration that are not exactly equal stay uncertain: only protocol evidence could link them."""
    registry = registry_window_dev(time_frame)
    own = own_sentence_windows(sentences[own_number - 1])
    linked = safety_sentence_windows(sentences, own_number)
    intervals = [w for w in own if w.kind == "interval"]
    if intervals:
        chosen = intervals
    elif own:
        linked_intervals = [w for w in linked if w.kind == "interval"]
        chosen = own + linked_intervals if linked_intervals else own
    else:
        chosen = linked
    if registry.days is None:
        return DevWindowCheck(status="unclear", code=registry.code, reason=registry.note, paper=chosen, registry=registry)
    if not chosen:
        return DevWindowCheck(status="unclear", code="paper_window_missing", reason="no safety-collection window stated for this number or in a linked safety sentence", registry=registry)
    if not accept_time_points and all(w.kind == "point" for w in chosen):
        return DevWindowCheck(status="unclear", code="paper_window_time_point", reason='"at week N" is an assessment time point, not a collection interval, and no linked sentence states cumulative collection', paper=chosen, registry=registry)
    distinct = sorted({w.days for w in chosen})
    if len(distinct) > 1:
        return DevWindowCheck(status="unclear", code="paper_window_ambiguous", reason="several different windows", paper=chosen, registry=registry)
    if distinct[0] != registry.days:
        units = {w.family for w in chosen} | {registry.family}
        if len(units) > 1 or "mixed" in units or "unknown" in units:
            return DevWindowCheck(status="unclear", code="duration_units_differ", reason="calendar and nominal durations differ; only protocol evidence could link them", paper=chosen, registry=registry)
        return DevWindowCheck(status="differs", code="window_differs", reason=f"abstract {distinct[0]:g} days, registry {registry.days:g} days", paper=chosen, registry=registry)
    return DevWindowCheck(status="compatible", code="window_compatible", reason="same stated window", paper=chosen, registry=registry)
