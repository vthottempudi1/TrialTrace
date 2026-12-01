import pytest

from trialtrace.contracts import SafetyEvent
from trialtrace.safety.safety_event import resolve_event


def rows(*terms, kind="other"):
    return [SafetyEvent(nct_id="NCT00000001", content_hash="a" * 64, kind=kind, position=i, term=t) for i, t in enumerate(terms)]


def resolves(term, registry, quote=None, numbers=()):
    resolution, found = resolve_event(term, quote, list(numbers), rows(*registry))
    return resolution.status == "resolved", [r.term for r in found], resolution


# valid equivalents: same event words and the same restrictions
@pytest.mark.parametrize("term,registry", [
    ("Hypoglycaemia", ["Hypoglycemia"]),
    ("anaemia", ["Anemia"]),
    ("upper respiratory infection", ["Upper respiratory tract infection"]),
    ("urinary tract infection", ["Urinary tract infection"]),
    ("headaches", ["Headache"]),
    ("hot flushes", ["Hot flashes"]),
    ("Infusion-site reactions", ["Infusion site reaction"]),
    ("heart failure", ["Cardiac failure"]),
    ("oedema", ["Edema"]),
    ("diarrhoea", ["Diarrhea"]),
    ("moderate-to-severe hot flashes", ["Moderate to severe hot flashes"]),
    ("treatment-related nausea", ["Nausea, treatment related"]),
    ("neutropenia", ["Neutrophil count decreased"]),
])
def test_valid_equivalent_wording_resolves(term, registry):
    ok, found, resolution = resolves(term, registry)
    assert ok and found == registry and resolution.basis in ("same_wording", "equivalent_wording")


# negative examples: a restriction or a more specific/broader name must NOT resolve
@pytest.mark.parametrize("term,registry", [
    ("non-severe hypoglycaemic episodes", ["Hypoglycaemia"]),             # severity
    ("severe hypoglycaemia", ["Hypoglycaemia"]),
    ("confirmed hypoglycaemia", ["Hypoglycaemia"]),                       # confirmation
    ("Moderate-to-severe hot flashes", ["Hot flashes"]),                  # severity lost
    ("hot flashes", ["Moderate-to-severe hot flashes"]),                  # registry narrower
    ("multiple hypoglycemic events", ["Hypoglycaemia"]),                  # recurrence
    ("treatment-related nausea", ["Nausea"]),                             # cause
    ("major bleeding", ["Bleeding"]),                                     # scope
    ("bleeding", ["Major bleeding", "Minor bleeding"]),                   # broad name, specific rows
    ("Infusion-site reactions", ["Phlebitis"]),                           # broad name to a subtype
    ("heart failure", ["Cardiac failure congestive"]),                    # subtype
    ("leukaemia or myelodysplasia", ["Leukopenia"]),                      # look-alike
    ("AAA positive", ["antinuclear antibody positive", "DNA antibody positive"]),
    ("upper respiratory infection", ["Respiratory tract infection"]),     # upper dropped
    ("uterine leiomyoma", ["New uterine leiomyoma"]),                     # new
    ("substantial decrease in left ventricular ejection fraction", ["Cardiac failure congestive", "Cardiac arrest"]),
    ("severe episodes", ["Hypoglycaemia"]),                               # no event named
])
def test_restrictions_and_specificity_stop_a_resolution(term, registry):
    ok, found, resolution = resolves(term, registry)
    assert not ok and found == [] and resolution.status == "unresolved"


def test_restriction_beside_the_event_in_the_quote_counts_even_when_the_term_dropped_it():
    quote = "The percentage of women with moderate-to-severe hot flashes was 11% on 5 mg."
    ok, found, resolution = resolves("hot flashes", ["Hot flashes"], quote, [quote.index("11")])
    assert not ok and "moderatetosevere" in resolution.source_restrictions
    assert "moderatetosevere" in resolution.candidates[0]["blocked_by"]
    assert resolves("hot flashes", ["Moderate-to-severe hot flashes"], quote, [quote.index("11")])[0]


def test_recurrence_written_after_the_number_is_kept():
    quote = "Of 165 patients with hypoglycemia, 124 (75%) had multiple hypoglycemic events."
    ok, _, resolution = resolves("hypoglycemia", ["Hypoglycemia"], quote, [quote.index("124"), quote.index("75")])
    assert not ok and "multiple" in resolution.source_restrictions


def test_a_neighbouring_events_restriction_is_not_taken():
    quote = "Major bleeding occurred in 2.5% and minor bleeding in 1%."
    ok, _, resolution = resolves("minor bleeding", ["Minor bleeding"], quote, [quote.index("1%")])
    assert ok and resolution.source_restrictions == ["minor"]
    ok, _, resolution = resolves("Major bleeding", ["Major bleeding"], quote, [quote.index("2.5")])
    assert ok and resolution.source_restrictions == ["major"]


def test_several_matching_registry_rows_are_all_returned_for_the_caller_to_judge():
    ok, found, _ = resolves("pneumonia", ["Pneumonia", "Pneumonia"])
    assert ok and found == ["Pneumonia", "Pneumonia"]


def test_unresolved_gives_the_closest_candidates_and_why():
    ok, _, resolution = resolves("non-severe hypoglycaemic episodes", ["Hypoglycaemia", "Hypoglycaemic coma"])
    assert not ok
    assert resolution.candidates[0]["registry_term"] == "Hypoglycaemia" and "nonsevere" in resolution.candidates[0]["blocked_by"]
    assert "closest" in resolution.reason


def test_a_term_written_twice_uses_the_occurrence_next_to_its_number():
    quote = ("Fewer patients treated with saxagliptin experienced hypoglycaemia (3.5% vs. 38.4% with glipizide) "
             "or confirmed hypoglycaemia (0 vs. 9.1% with glipizide).")
    plain = resolves("hypoglycaemia", ["Hypoglycaemia"], quote, [quote.index("38.4")])
    assert plain[0] and plain[2].source_restrictions == []
    confirmed = resolves("confirmed hypoglycaemia", ["Hypoglycaemia"], quote, [quote.index("9.1")])
    assert not confirmed[0] and confirmed[2].source_restrictions == ["confirmed"]


def test_word_order_in_the_registry_does_not_matter():
    assert resolves("Acute renal failure", ["Renal failure acute"])[0]
    assert resolves("peripheral edema", ["Oedema Peripheral"])[0]
