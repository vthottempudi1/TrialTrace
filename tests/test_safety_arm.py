from trialtrace.contracts import SafetyArm, SafetyExtraction
from trialtrace.compare.abstract_baseline import TextQuote
from trialtrace.safety.safety_arm import claim_binds_to_group, resolve_arm, sentences_naming
from trialtrace.safety.safety_compare import compare_statement
from trialtrace.safety.safety_llm import ModelSafetyStatement


def arm(position, title):
    return SafetyArm(nct_id="NCT00000001", content_hash="a" * 64, position=position, group_id=f"EG00{position}", title=title,
                     deaths_affected=0, deaths_at_risk=100, serious_affected=5, serious_at_risk=100)


def arms(*titles):
    return [arm(i, t) for i, t in enumerate(titles)]


def resolve(wording, registry, claim="", context=None, sentence=2):
    return resolve_arm(wording, sentence, claim, context or [], registry)


def test_exact_title_resolves_and_keeps_source_wording():
    result = resolve("Placebo group", arms("Drug X 5 mg", "Placebo"))
    assert result.status == "resolved" and result.registry_title == "Placebo" and result.source_wording == "Placebo group"
    assert result.basis == "exact_title"


def test_dose_from_another_sentence_is_recorded():
    abstract = "Patients received teriparatide 20 microg/day for 24 weeks. Headache occurred in 2% of patients on teriparatide."
    context = sentences_naming("teriparatide", abstract)
    result = resolve("teriparatide", arms("Teriparatide 20 μg/day", "Placebo"), "Headache occurred in 2% of patients on teriparatide.", context, 2)
    assert result.status == "resolved" and result.registry_title == "Teriparatide 20 μg/day"
    assert result.basis == "title_extension" and 1 in result.evidence_sentences


def test_registry_dose_not_stated_anywhere_stays_unresolved():
    result = resolve("tadalafil", arms("Tadalafil 5 mg", "Placebo"), "For tadalafil, headache occurred in 3.7%.", [], 3)
    assert result.status == "unresolved" and "5" in result.reason


def test_wrong_dose_is_not_resolved():
    result = resolve("drug X 40 mg", arms("Drug X 20 mg", "Placebo"), "Drug X 40 mg caused nausea.")
    assert result.status == "unresolved" and "40" in result.reason


def test_two_doses_fit_one_word_so_unresolved():
    result = resolve("tadalafil", arms("Tadalafil 5 mg", "Tadalafil 2.5 mg", "Placebo"), "tadalafil 5 mg and 2.5 mg", [])
    assert result.status == "unresolved" and "more than one" in result.reason


def test_wrong_regimen_phase_word_must_be_in_the_claim_sentence():
    registry = arms("Adalimumab retreatment")
    abstract = "Patients entered a retreatment period with adalimumab. Nine patients had serious adverse events."
    claim = "Nine patients had serious adverse events."
    result = resolve("adalimumab", registry, claim, sentences_naming("adalimumab", abstract), 2)
    assert result.status == "unresolved" and "retreatment" in result.reason
    stated = resolve("adalimumab", registry, "Nine patients had serious adverse events during adalimumab retreatment.", [], 2)
    assert stated.status == "resolved"


def test_exact_original_arm_is_not_confused_with_retreatment_arm():
    result = resolve("adalimumab", arms("Adalimumab", "Adalimumab retreatment"), "Adalimumab: 3 serious.")
    assert result.status == "resolved" and result.registry_title == "Adalimumab"


def test_generic_group_label_fitting_two_registry_arms_is_unresolved():
    registry = arms("Double-dose clopidogrel + high-dose aspirin", "Double-dose clopidogrel + low-dose aspirin", "Standard-dose clopidogrel + high-dose aspirin")
    result = resolve("double-dose group", registry, "Major bleeding occurred in 2.5% of the double-dose group.")
    assert result.status == "unresolved" and "more than one" in result.reason


def test_combined_groups_stay_combined():
    result = resolve("esomeprazole and placebo", arms("Esomeprazole", "Placebo"), "11 deaths in esomeprazole and placebo.")
    assert result.status == "combined" and result.registry_group_id is None


def test_population_in_registry_name_must_be_stated():
    registry = arms("Adalimumab with MTX", "Adalimumab without MTX")
    assert resolve("adalimumab", registry, "Six patients had serious events.").status == "unresolved"


def test_no_group_stated():
    assert resolve(None, arms("A", "B")).status == "not_stated"


def test_binding_single_registry_group_and_single_sentence_group():
    assert claim_binds_to_group("new pen", "No deaths were reported.", arms("New pen")) == "single_registry_group"
    registry = arms("Tadalafil 5 mg", "Placebo")
    assert claim_binds_to_group("tadalafil", "For tadalafil, headache occurred in 3.7%.", registry) == "same_sentence_single_group"
    assert claim_binds_to_group("tadalafil", "Headache occurred in 3.7% with tadalafil and 1% with placebo.", registry) is None
    assert claim_binds_to_group("tadalafil", "Headache occurred in 3.7%.", registry) is None


def statement(arm_text, quote_text, in_quote, context, attribution="target"):
    return ModelSafetyStatement(kind="event", term="headache", arm=arm_text, arm_in_quote=in_quote, percent=3.7, sentence=2,
                                quote=TextQuote(text=quote_text, start=0, end=len(quote_text)), attribution=attribution, arm_context=context)


def registry_for(*titles):
    return SafetyExtraction(status="ok", frequency_threshold=5.0, arms=arms(*titles), events=[])


def test_wrong_trial_claim_is_not_compared_even_when_the_group_resolves():
    context = [{"sentence": 1, "text": "Patients received tadalafil 5 mg."}]
    s = statement("tadalafil", "For tadalafil, headache occurred in 3.7%.", False, context, attribution="other")
    result = compare_statement(s, registry_for("Tadalafil 5 mg", "Placebo"))
    assert result.reason_code == "attribution_not_target" and result.arm_resolution is None


def test_comparison_records_resolution_and_evidence():
    context = [{"sentence": 1, "text": "Patients received tadalafil 5 mg daily."}]
    s = statement("tadalafil", "For tadalafil, headache occurred in 3.7%.", False, context)
    result = compare_statement(s, registry_for("Tadalafil 5 mg", "Placebo"))
    assert result.paper_arm == "tadalafil" and result.registry_arm == "Tadalafil 5 mg"
    assert result.arm_resolution["basis"] == "title_extension" and 1 in result.arm_resolution["evidence_sentences"]
    assert result.reason_code != "group_outside_quote"


def test_group_outside_quote_with_two_groups_in_the_sentence_still_stops():
    s = statement("glargine", "Episodes occurred in 41.7 and 14.4% of glargine and standard group participants, respectively.", False, [])
    result = compare_statement(s, registry_for("Glargine", "Standard care"))
    assert result.reason_code == "group_outside_quote"


def test_unresolved_group_gives_reason_in_the_comparison():
    s = statement("drug X 40 mg", "Drug X 40 mg caused headache in 3.7%.", True, [])
    result = compare_statement(s, registry_for("Drug X 20 mg", "Placebo"))
    assert result.reason_code == "group_name_unresolved" and "40" in result.reason
