from evals.safety_overlap_check import Seen, fill, normalize, text_hash

A = "Serious adverse events occurred in 12 patients receiving the drug, and 4 receiving placebo during the 24 week treatment period."


def candidate(nct, pmid, abstract):
    return {"nct_id": nct, "pmid": pmid, "abstract": abstract}


def test_formatting_changes_do_not_hide_the_same_text():
    assert text_hash(A) == text_hash("  " + A.upper().replace(",", ";") + "\n")
    assert normalize("Two  words") == "two words"


def test_each_overlap_kind_is_caught_with_its_reason():
    previous = Seen()
    previous.add("NCT1", "100", A)
    assert previous.reason(candidate("NCT1", "999", "different text entirely")) == "same_trial"
    assert previous.reason(candidate("NCT2", "100", "different text entirely")) == "same_pmid"
    assert previous.reason(candidate("NCT2", "200", A.lower())) == "same_text"
    assert previous.reason(candidate("NCT2", "200", A + " One more sentence follows.")) == "near_duplicate_text"
    assert previous.reason(candidate("NCT2", "200", "A wholly different abstract about renal function and dialysis outcomes.")) is None


def test_exclusions_are_logged_in_order_and_the_next_candidate_replaces_them():
    previous = Seen()
    previous.add("NCT1", "100", A)
    items = [candidate("NCT1", "1", "x1"), candidate("NCT2", "100", "x2"),
             candidate("NCT3", "3", "kidney outcomes were studied here in detail over time"),
             candidate("NCT4", "4", "liver enzymes changed after the new regimen was started in the cohort")]
    accepted, log = fill(items, previous, [], 2)
    assert [c["nct_id"] for c in accepted] == ["NCT3", "NCT4"]
    assert [row["decision"] for row in log] == ["same_trial", "same_pmid", "accepted", "accepted"]


def test_a_trial_cannot_cross_into_a_second_fresh_set():
    first, second = Seen(), Seen()
    items = [candidate("NCT3", "3", "kidney outcomes were studied here in detail over time"),
             candidate("NCT4", "4", "liver enzymes changed after the new regimen was started")]
    fill(items[:1], first, [], 1)
    got_second, log = fill(items, second, [first], 2)
    assert [c["nct_id"] for c in got_second] == ["NCT4"] and log[0]["decision"] == "same_trial"


def test_a_shortfall_is_reported_not_filled_from_outside_the_order():
    accepted, log = fill([candidate("NCT3", "3", "kidney outcomes in detail")], Seen(), [], 5)
    assert len(accepted) == 1 and len(log) == 1


def test_candidates_that_do_not_qualify_are_logged_and_skipped():
    items = [candidate("NCT3", "3", "kidney outcomes in detail"), candidate("NCT4", "4", "liver enzymes changed")]
    accepted, log = fill(items, Seen(), [], 1, qualifies=lambda c: c["nct_id"] == "NCT4")
    assert [c["nct_id"] for c in accepted] == ["NCT4"] and log[0]["decision"] == "does_not_qualify"
