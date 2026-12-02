"""Candidate detector for the targeted fresh test of the denominator guard (protocol: docs/SAFETY_GUARD_FRESH_TEST_PROTOCOL.md). Code only, no model call.

It sorts abstract sentences into SAMPLING strata by structure alone. It never runs the guard and never decides whether inheritance is justified (the owner's labels do).
A "denominator item" is "n [x%] of N" or "n/N" (N at least 10, n not above N), optionally followed by one bracket group. A "later value" is a percent outside every item.
Strata, first match wins in this order:
  S5 competing: two or more runs of denominator items with different denominator lists, plus a later value
  S3 subgroup: subgroup or population wording between the first item and the last later value (run of two or more items)
  S4 missing: an item is joined by vs/versus/and to a count-percent value that has no denominator of its own, plus a later value or the joined value itself
  S2 order: run of two or more items, later text names the arms in a different order from the run
  S1 eligible-looking: run of two or more items, later values, none of the above
  S6 negative control: percent values, no denominator item anywhere, a safety word
Otherwise None (not sampled)."""
import re

SIMPLE = r"(?:\[[^\]]*\]|\([^)]*\))"
DEN = re.compile(rf"(?<![\d.])(?P<count>\d[\d,]*)\s*{SIMPLE}?\s*(?:\bof\b|/)\s*(?P<den>\d[\d,]*)(?![\d.])(?:\s*{SIMPLE})?", re.IGNORECASE)
PERCENT = re.compile(r"(?<![\d.])\d+(?:\.\d+)?\s*%")
COUNT_PERCENT = re.compile(rf"(?<![\d.])\d[\d,]*\s*{SIMPLE}")
ARM = re.compile(r"\s*(?:(?:patients|participants|subjects|women|men|infants|children)\s+)?(?:with|in|receiving|taking|given|on|treated with)\s+(?:the\s+)?(?P<arm>[^,;()\[\]]+?)"
                 r"(?=\s*(?:\bvs\.?\s|\bversus\b|\band\s+\d|,|\)|;|$))", re.IGNORECASE)
SUBGROUP = re.compile(r"\b(?:men|women|male|female|elderly|children|subgroup|among|in those|in patients (?:with|who)|per-protocol|intention|ITT|safety population|analysis set|week \d+ analysis)\b",
                      re.IGNORECASE)
SAFETY_WORD = re.compile(r"\b(?:adverse|events?|reactions?|discontinu\w*|withdr\w*|death|deaths|serious|nausea|headache|infections?|toxicit\w*|side effects?)\b", re.IGNORECASE)
JOIN = re.compile(r"\b(?:vs\.?|versus|and)\b", re.IGNORECASE)
RUN_GAP = 40
STRATA = ("S1", "S2", "S3", "S4", "S5", "S6")


def normalize(sentence):
    return sentence.replace("·", ".").replace(" ", " ").replace(" ", " ")


def number(text):
    return int(text.replace(",", ""))


def items_in(text):
    """Denominator items as (start, end, count, denominator)."""
    found = []
    for match in DEN.finditer(text):
        count, den = number(match.group("count")), number(match.group("den"))
        if den >= 10 and count <= den:
            found.append((match.start(), match.end(), count, den))
    return found


def runs_of(items, text):
    """Consecutive items joined by a short gap with no list punctuation (a comma, semicolon or bracket ends the run)."""
    runs = []
    for item in items:
        gap = text[runs[-1][-1][1]:item[0]] if runs else ""
        if runs and len(gap) <= RUN_GAP and not re.search(r"[,;()\[\]]", gap):
            runs[-1].append(item)
        else:
            runs.append([item])
    return runs


def inside(position, items):
    return any(start <= position < end for start, end, _, _ in items)


def arm_names(text, run):
    """The arm wording after each item of a run (empty string when none)."""
    names = []
    for index, item in enumerate(run):
        stop = run[index + 1][0] if index + 1 < len(run) else len(text)
        match = ARM.match(text[item[1]:stop])
        names.append(re.sub(r"\s+", " ", match.group("arm")).strip().lower() if match else "")
    return names


def order_differs(text, run):
    names = arm_names(text, run)
    if len(run) < 2 or not all(names):
        return False
    after = text[run[-1][1]:].lower()
    positions = [after.find(name) for name in names]
    if any(p < 0 for p in positions):
        return False
    return positions != sorted(positions)


def joined_without_denominator(text, items):
    """An item joined by vs/versus/and to a count-percent value that carries no denominator."""
    for index, (_, end, _, _) in enumerate(items):
        for match in COUNT_PERCENT.finditer(text, end):
            if inside(match.start(), items):
                continue
            gap = text[end:match.start()]
            if len(gap) <= 60 and JOIN.search(gap) and not re.search(r"[,;()\[\]]", gap):
                return True
            break
    return False


def classify(sentence):
    """(stratum or None, features) for one sentence."""
    text = normalize(sentence)
    items = items_in(text)
    percents = [m for m in PERCENT.finditer(text) if not inside(m.start(), items)]
    features = {"items": len(items), "later_values": 0, "runs": 0}
    if not items:
        if PERCENT.search(text) and SAFETY_WORD.search(text) and not re.search(r"\bn\s*=\s*\d", text, re.IGNORECASE):
            return "S6", features
        return None, features
    first_end = items[0][1]
    later = [m for m in percents if m.start() >= first_end]
    features["later_values"] = len(later)
    runs = runs_of(items, text)
    features["runs"] = len(runs)
    big_runs = [r for r in runs if len(r) >= 2]
    if not later and not joined_without_denominator(text, items):
        return None, features
    if len({tuple(d for _, _, _, d in run) for run in big_runs}) >= 2 and later:
        return "S5", features
    if big_runs and later and SUBGROUP.search(text[big_runs[0][-1][1]:later[-1].start()]):
        return "S3", features
    if joined_without_denominator(text, items):
        return "S4", features
    if big_runs and later:
        if order_differs(text, big_runs[0]):
            return "S2", features
        return "S1", features
    return None, features
