"""Fail-closed check of the safety-collection window. Not a window resolver: it only lets a verified category through when both sides state the same window.

The registry states one window for its adverse-event table (`time_frame`). The abstract's number is compared only when the abstract's own sentence states
a window that is the same duration. Anything else stops the comparison:
  - both windows stated, different durations      -> "differs"     (safety_not_comparable)
  - the abstract states no window, several windows, or a window tied only to treatment or follow-up
    duration; or the registry window is missing, has several durations or cannot be read   -> "unclear"   (safety_unclear)
Treatment duration or general follow-up is never taken as the safety-collection window ("12-week treatment period", "median follow-up of 2 years").
Only a window attached to the number itself counts ("At 12 weeks, ...", "through week 52", "within 30 days", "over 24 weeks")."""
import re
from typing import Literal

from pydantic import BaseModel

DAYS = {"day": 1.0, "week": 7.0, "month": 365.25 / 12, "year": 365.25}
UNIT = r"(?P<unit>day|week|month|year)s?"
NUMBER = r"(?P<number>[0-9]+(?:\.[0-9]+)?)"
# a window attached to the number: a leading preposition, then the duration, not followed by a treatment / trial / follow-up word
ATTACHED = re.compile(
    rf"\b(?:at|by|through|throughout|until|up to|within|over)\s+(?:the\s+)?(?:first\s+|last\s+)?{NUMBER}[- ]{UNIT}\b(?![- ]?(?:treatment|trial|study|period|follow|duration|course|phase|extension|run|maintenance|induction))",
    re.IGNORECASE)
WEEK_FORM = re.compile(rf"\b(?:at|by|through|until|to|up to)\s+(?P<unit>day|week|month|year)\s+{NUMBER}\b", re.IGNORECASE)
ANY_DURATION = re.compile(rf"{NUMBER}[- ]{UNIT}\b", re.IGNORECASE)


class WindowCheck(BaseModel):
    status: Literal["compatible", "differs", "unclear"]
    code: str
    reason: str
    paper_days: list[float] = []
    registry_days: float | None = None


def to_days(number: str, unit: str) -> float:
    return round(float(number) * DAYS[unit.lower()], 2)


def paper_windows(quote_text: str) -> list[float]:
    """Durations (in days) the sentence ties to the number. Treatment and follow-up durations are not windows."""
    found = [to_days(m.group("number"), m.group("unit")) for m in ATTACHED.finditer(quote_text)]
    found += [to_days(m.group("number"), m.group("unit")) for m in WEEK_FORM.finditer(quote_text)]
    return sorted(set(found))


def registry_window(time_frame: str | None) -> tuple[float | None, str]:
    """The one duration of the registry's adverse-event time frame, or None with the reason."""
    if not time_frame or not time_frame.strip():
        return None, "the registry gives no time frame for its adverse-event table"
    durations = sorted({to_days(m.group("number"), m.group("unit")) for m in ANY_DURATION.finditer(time_frame)})
    if len(durations) != 1:
        return None, f'the registry time frame "{time_frame.strip()}" does not state exactly one duration'
    return durations[0], ""


def check_window(quote_text: str | None, time_frame: str | None) -> WindowCheck:
    registry, why_not = registry_window(time_frame)
    windows = paper_windows(quote_text or "")
    if registry is None:
        return WindowCheck(status="unclear", code="registry_window_unavailable", reason=why_not + "; the numbers are not compared.", paper_days=windows)
    if not windows:
        return WindowCheck(status="unclear", code="paper_window_missing", registry_days=registry,
                           reason="The abstract sentence does not state a safety-collection window for this number (treatment or follow-up duration is not taken as one), "
                                  "so it cannot be shown to cover the registry's window. The numbers are not compared.")
    if len(windows) > 1:
        return WindowCheck(status="unclear", code="paper_window_ambiguous", paper_days=windows, registry_days=registry,
                           reason="The abstract sentence states more than one window. The numbers are not compared.")
    if windows[0] != registry:
        return WindowCheck(status="differs", code="window_differs", paper_days=windows, registry_days=registry,
                           reason=f"Different windows: the abstract states about {windows[0]:g} days, the registry table {registry:g} days. The numbers are not compared.")
    return WindowCheck(status="compatible", code="window_compatible", paper_days=windows, registry_days=registry, reason="Same stated window.")
