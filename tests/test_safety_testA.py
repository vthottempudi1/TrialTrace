"""Test A plumbing: folder wiring, guard disabled, content-blind draw in saved order, label-freeze order."""
import json

import pytest

from evals import safety_testA as testA
from evals.safety_overlap_check import Seen


def test_reused_v14_modules_are_pointed_at_the_test_a_folder():
    select, real, sheet = testA.use_test_a()
    assert select.SELECTION == testA.SELECTION and real.REAL == testA.FOLDER / "real" and real.LABELS == testA.FOLDER / "labelling"
    assert sheet.OUT == testA.FOLDER / "labelling" and sheet.SEED == testA.SEED_SHEET
    assert "Test A" in sheet.HEADER and "v14" not in sheet.HEADER.split("\n")[0]


def test_the_denominator_guard_is_not_loaded_by_test_a_code():
    assert testA.guard_is_not_imported()


def test_reader_files_are_the_ones_frozen_for_v14():
    assert testA.reader_unchanged_since_v14() == []


def test_the_scorer_definitions_are_the_prespecified_ones():
    assert "ALL target statements" in testA.JOINT_DEFINITION and testA.AIMS["recall_min"] == 0.90 and testA.SAMPLE_SIZE == 100


def candidate(number, state="selected", reason=None):
    nct = f"NCT{number:08d}"
    base = {"nct_id": nct, "pmid": str(1000 + number), "title": f"title {number}", "abstract": f"abstract text number {number} " + " ".join(f"w{number}x{i}" for i in range(60))}
    return base | {"state": "selected"} if state == "selected" else {"nct_id": nct, "pmid": None, "abstract": None, "state": "skipped", "skip_reason": reason}


def test_draw_takes_the_first_eligible_candidates_in_the_saved_order(monkeypatch, tmp_path):
    from evals import select_safety_v14 as select
    monkeypatch.setattr(testA, "FOLDER", tmp_path)
    monkeypatch.setattr(testA, "SELECTION", tmp_path / "selection")
    monkeypatch.setattr(testA, "SAMPLE_SIZE", 3)
    monkeypatch.setattr(testA, "verify", lambda *a, **k: None)
    order = [f"NCT{n:08d}" for n in (5, 3, 9, 1, 7, 2)]
    (tmp_path / "candidate_order.json").write_text(json.dumps(order))
    (tmp_path / "excluded_trials_snapshot.json").write_text(json.dumps({"database_trials": ["NCT00000009"], "earlier_set_trials": [], "guard_test_trials": [], "earlier_set_pmids": [], "earlier_set_text_hashes": []}))
    monkeypatch.setattr(testA, "earlier_sets", lambda: Seen())
    skipped = {3: "no_eligible_paper"}
    monkeypatch.setattr(select, "load_candidate", lambda nct, fetcher: candidate(int(nct[3:]), "skipped", skipped[int(nct[3:])]) if int(nct[3:]) in skipped else candidate(int(nct[3:])))
    monkeypatch.setattr(select, "Fetcher", lambda: None)
    testA.draw()
    sets = json.loads((tmp_path / "selection" / "sets.json").read_text())
    assert [c["nct_id"] for c in sets["sets"]["B"]] == ["NCT00000005", "NCT00000001", "NCT00000007"]       # 3 skipped (no paper), 9 excluded (database), then in order
    testA.draw()                                                                                         # a second run reproduces exactly


def test_label_freeze_refuses_once_a_model_run_exists(monkeypatch, tmp_path):
    monkeypatch.setattr(testA, "FOLDER", tmp_path)
    monkeypatch.setattr(testA, "verify", lambda *a, **k: None)
    (tmp_path / "real" / "run").mkdir(parents=True)
    monkeypatch.setattr("sys.argv", ["x", "labels", "--files", "a", "--provenance", "p", "--reviewers", "r"])
    with pytest.raises(SystemExit) as stop:
        testA.freeze_labels()
    assert "model run already exists" in str(stop.value)


def test_candidate_decision_dumps_are_not_earlier_set_cases(tmp_path):
    from evals.safety_overlap_check import harvest_previous
    folder = tmp_path / "evals"
    (folder / "setA").mkdir(parents=True)
    (folder / "walked").mkdir()
    (folder / "setA" / "cases.json").write_text(json.dumps([{"nct_id": "NCT00000001", "pmid": "11", "abstract": "used abstract text " * 5}]))
    (folder / "walked" / "log.json").write_text(json.dumps({"logs": [{"nct_id": f"NCT0000010{n}", "pmid": f"9{n}"} for n in range(5)]}))
    seen = harvest_previous(str(folder), skip=(), skip_prefixes=(str(folder / "walked").replace("\\", "/"),))
    assert seen.ncts == {"NCT00000001"} and seen.pmids == {"11"}


def test_the_walk_logs_of_v14_and_the_guard_test_are_listed_as_not_earlier_sets():
    assert "evals/safety_v14/selection/sets.json" in testA.NOT_EARLIER_SETS and "evals/safety_guard_fresh/candidates.json" in testA.NOT_EARLIER_SETS
    assert "evals/safety_v14/selection/trials/" in testA.NOT_EARLIER_SETS
