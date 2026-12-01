"""Scoring equivalence (scoring version 3): harmless wording is treated as the same; meaning is never merged.

This is a SCORING rule for the evaluation scripts. It is separate from the product's registry resolution
(trialtrace/safety/safety_arm.py and safety_event.py), which decides what may be compared with the registry.

Treated as the same: capitals, spaces and thin spaces, plural or singular, word order ("10 mg of X" = "X 10 mg"), filler words
(group, patients, treatment), micro-gram spellings, spelling variants (anaemia = anemia), a few controlled wordings.
Never merged: a missing or different dose, regimen, phase or drug; severity (severe, non-severe, moderate-to-severe); recurrence
(multiple, recurrent); confirmation; population; cause; hierarchy (a broad name is not its subtype). Any extra or missing
content word makes two names different."""
import re
import unicodedata
from contextlib import contextmanager

ARM_FILLER = {"the", "a", "an", "of", "group", "groups", "arm", "arms", "cohort", "patient", "patients", "participant", "participants",
              "subject", "subjects", "treatment", "treated", "receiving", "received", "who"}
POPULATION_FILLER = {"the", "a", "an", "of", "patient", "patients", "those", "participant", "participants", "subject", "subjects",
                     "individual", "individuals", "people"}
TERM_FILLER = {"the", "a", "an", "of", "in", "with", "adverse", "event", "events"}      # episode, occurrence and case words stay: they carry the counting unit
UNITS = {"microg": "ug", "mcg": "ug", "microgram": "ug", "micrograms": "ug"}
SPELLING = [("aem", "em"), ("haem", "hem"), ("oed", "ed"), ("oea", "ea"), ("aes", "es"), ("oesoph", "esoph"), ("foet", "fet"),
            ("gynaec", "gynec"), ("leuc", "leuk"), ("paed", "ped")]
ADJECTIVES = {"hypoglycemic": "hypoglycemia", "hyperglycemic": "hyperglycemia", "anemic": "anemia"}
JOINED = {"non-severe": "nonsevere", "moderate-to-severe": "moderatetosevere", "moderate to severe": "moderatetosevere",
          "life-threatening": "lifethreatening", "non-fatal": "nonfatal", "treatment-related": "treatmentrelated",
          "treatment related": "treatmentrelated", "protocol-defined": "protocoldefined"}
CONTROLLED = [({"heart", "failure"}, {"cardiac", "failure"}), ({"flush"}, {"flash"})]


def words(text):
    text = unicodedata.normalize("NFKC", str(text)).lower().replace("μ", "u").replace("µ", "u")
    text = re.sub(r"\s+", " ", text)
    for old, new in JOINED.items():
        text = text.replace(old, new)
    return [UNITS.get(w, w) for w in re.findall(r"[a-z]+|[0-9]+(?:\.[0-9]+)?|\+", text)]


def stem(word):
    for old, new in SPELLING:
        word = word.replace(old, new)
    word = ADJECTIVES.get(word, word)
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("aches"):
        return word[:-1]
    if word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]
    if word.endswith("s") and len(word) > 3 and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def key(text, filler, term=False):
    if text is None:
        return None
    found = {stem(w) for w in words(text) if w not in filler}
    if term:
        if found & {"respiratory", "urinary"}:
            found -= {"tract"}
        for before, after in CONTROLLED:
            if before <= found:
                found = (found - before) | after
    return frozenset(found)


def arm_key(text):
    """Segments joined by and/plus/+/comma are kept apart, so each dose stays with its own drug in a multi-drug regimen."""
    if text is None:
        return None
    text = re.sub(r"(?<=\d),(?=\d{3})", "", str(text).lower())          # 1,000 mg is one number
    parts = re.split(r"\s+(?:and|plus)\s+|\s*\+\s*|,\s+", text)      # a comma splits arms only when a space follows
    return frozenset(key(part, ARM_FILLER) for part in parts if part.strip())


def arm_equal(gold, predicted):
    return arm_key(gold) == arm_key(predicted)


def population_equal(gold, predicted):
    return key(gold, POPULATION_FILLER) == key(predicted, POPULATION_FILLER)


def term_equal(gold, predicted):
    return key(gold, TERM_FILLER, term=True) == key(predicted, TERM_FILLER, term=True)


SEMANTIC_FIELDS = {"arm": arm_equal, "population": population_equal}


@contextmanager
def semantic_scoring(on=True):
    """Turn scoring version 3 on for a block (pairing by term and the arm and population fields)."""
    from evals import safety_v4_reference as reference
    before = reference.SCORING["semantic"]
    reference.SCORING["semantic"] = on
    try:
        yield
    finally:
        reference.SCORING["semantic"] = before
