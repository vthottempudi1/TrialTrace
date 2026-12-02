"""DEVELOPMENT guard (not product code): a later item of a list inherits the arm denominators stated in the list's first item, only when the list structure preserves them.

    nausea (293 [73%] of 404 with drug A vs 73 [37%] of 195 with drug B), vomiting (152 [38%] vs 25 [13%]), ...

Conditions, all required (otherwise nothing is inherited and the reader's empty denominator stands):
  - the first item states a denominator for every arm, in order, each followed by its arm wording (the anchor)
  - the later item's statements cover exactly those arms, in the same order
  - between the anchor and the later item there is no other denominator and no subgroup or analysis-population wording
  - the sentence has one denominator set (several different anchors: nothing is inherited)
  - the later item's value is found once in the sentence after the anchor
The anchor text and the text between it and the item are returned as the supporting span. Nothing here infers a denominator from enrolment."""
import re

from pydantic import BaseModel

from evals.safety_semantic_scoring import arm_equal

NUM = r"\d[\d,]*"
BRACKET = r"\s*[\[(][^\])]*[\])]"
ANCHOR_ITEM = re.compile(
    rf"(?P<count>{NUM})(?:{BRACKET})?\s*of\s*(?P<den>{NUM})(?:\s+(?:patients|participants|subjects|women|men|infants|children))?(?:{BRACKET})?"
    rf"\s*(?:(?:with|in|receiving|taking|given|on|treated with)\s+(?:the\s+)?(?P<arm>[^,;()\[\]]+?))?(?=\s*(?:\bvs\.?\s|\bversus\b|\band\s+(?=\d)|,|\)|;|$))", re.IGNORECASE)
SUBGROUP = re.compile(r"\b(?:men|women|male|female|elderly|children|subgroup|among|in those|in patients (?:with|who)|per-protocol|intention|ITT|safety population|analysis set|week \d+ analysis)\b", re.IGNORECASE)
ANY_DENOMINATOR = re.compile(rf"\bof\s+{NUM}\b|\bn\s*=\s*{NUM}", re.IGNORECASE)


class Inherited(BaseModel):
    index: int
    denominator: int
    anchor: str
    between: str


def normalize(sentence):
    return sentence.replace("·", ".").replace(" ", " ")


def anchor_groups(text):
    """Runs of at least two consecutive anchor items (denominator plus arm wording). Each: list of (denominator, arm, end offset)."""
    groups, current, last_end = [], [], None
    for match in ANCHOR_ITEM.finditer(text):
        item = (int(match.group("den").replace(",", "")), (match.group("arm") or "").strip(), match.end())
        gap = text[last_end:match.start()] if last_end is not None else ""
        if current and len(gap) <= 25:
            current.append(item)
        else:
            if len(current) >= 2:
                groups.append(current)
            current = [item]
        last_end = match.end()
    if len(current) >= 2:
        groups.append(current)
    return [g for g in groups if all(arm for _, arm, _ in g)]


def value_position(text, statement, after):
    """Where the statement's value stands after the anchor: "count [pct%]" when the count is a digit, else the percent alone; it must be found exactly once."""
    if statement.percent is None:
        return None
    spellings = {format(statement.percent, "g"), f"{statement.percent:.1f}", f"{statement.percent:.2f}"}
    patterns = []
    if statement.count is not None:
        patterns += [rf"(?<![\d.]){statement.count}\s*[\[(]\s*{re.escape(s)}\s*%" for s in spellings]
    found = set()
    for pattern in patterns:
        found |= {m.start() for m in re.finditer(pattern, text) if m.start() >= after}
    if not found:
        for spelling in spellings:
            found |= {m.start() for m in re.finditer(rf"(?<![\d.]){re.escape(spelling)}\s*%", text) if m.start() >= after}
    return found.pop() if len(found) == 1 else None


def inherit_denominators(sentence, statements):
    """statements: the reader statements of ONE abstract sentence (any order). Returns Inherited records for statements whose denominator may be inherited."""
    text = normalize(sentence)
    groups = anchor_groups(text)
    if not groups:
        return []
    if len({tuple(d for d, _, _ in g) for g in groups}) > 1:
        return []                                   # several denominator sets: the population may change between items
    anchor = groups[0]
    anchor_end = anchor[-1][2]
    arms = [arm for _, arm, _ in anchor]
    by_item = {}
    for index, statement in enumerate(statements):
        if statement.denominator is not None or statement.arm is None:
            continue
        by_item.setdefault((statement.kind, statement.term), []).append(index)
    result = []
    for members in by_item.values():
        positions = []
        for index in members:
            position = value_position(text, statements[index], anchor_end)
            if position is None:
                positions = None
                break
            positions.append((position, index))
        if not positions:
            continue
        positions.sort()
        slots = []
        for _, index in positions:
            matches = [j for j, arm in enumerate(arms) if arm_equal(arm, statements[index].arm) or arm_equal(statements[index].arm, arm)]
            if len(matches) != 1:
                slots = None
                break
            slots.append(matches[0])
        everyone = sorted(set(slots)) == list(range(len(arms))) if slots else False
        shared_value = len({p for p, _ in positions}) == 1                    # "in both groups": one value for all arms
        in_order = slots == list(range(len(arms)))
        if not slots or not everyone or len(slots) != len(arms) or not (in_order or shared_value):
            continue
        first, last = positions[0][0], positions[-1][0]
        between = text[anchor_end:last]
        if ANY_DENOMINATOR.search(between) or SUBGROUP.search(text[anchor_end:last]):
            continue
        for (_, index), slot in zip(positions, slots):
            denominator = anchor[slot][0]
            result.append(Inherited(index=index, denominator=denominator, anchor=text[:anchor_end][-160:], between=between[-160:]))
    return result
