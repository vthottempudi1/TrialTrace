import json

import pytest

from evals import safety_v14_verify as verify


def build(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "freeze"
    (folder / "system_snapshot").mkdir(parents=True)
    code = tmp_path / "code.py"
    code.write_text("x = 1")
    (folder / "system_snapshot" / "code.py").write_text("x = 1")
    system = {"tracked_code": {"code.py": verify.sha(code)}, "ignored_inputs": {}}
    (folder / "system_freeze.json").write_text(json.dumps(system))
    order = folder / "candidate_order.json"
    order.write_text("[1, 2]")
    record = {"system_freeze_sha256": verify.sha(folder / "system_freeze.json"), "file_hashes": {"candidate_order.json": verify.sha(order)}}
    (folder / "candidate_order_freeze.json").write_text(json.dumps(record))
    return folder, code, order


def test_unchanged_records_verify(tmp_path, monkeypatch):
    folder, _, _ = build(tmp_path, monkeypatch)
    assert verify.verify_order(folder)["file_hashes"]


def test_a_changed_frozen_file_stops_everything(tmp_path, monkeypatch):
    folder, code, _ = build(tmp_path, monkeypatch)
    code.write_text("x = 2")
    with pytest.raises(verify.FreezeChanged, match="changed after the system freeze: code.py"):
        verify.verify_system(folder)
    with pytest.raises(verify.FreezeChanged):
        verify.verify_order(folder)


def test_a_changed_or_missing_snapshot_copy_stops(tmp_path, monkeypatch):
    folder, _, _ = build(tmp_path, monkeypatch)
    (folder / "system_snapshot" / "code.py").write_text("tampered")
    with pytest.raises(verify.FreezeChanged, match="snapshot"):
        verify.verify_system(folder)


def test_a_changed_candidate_order_stops(tmp_path, monkeypatch):
    folder, _, order = build(tmp_path, monkeypatch)
    order.write_text("[2, 1]")
    with pytest.raises(verify.FreezeChanged, match="candidate_order.json"):
        verify.verify_order(folder)


def test_an_order_freeze_made_against_another_system_freeze_stops(tmp_path, monkeypatch):
    folder, _, _ = build(tmp_path, monkeypatch)
    record = json.loads((folder / "candidate_order_freeze.json").read_text())
    record["system_freeze_sha256"] = "0" * 64
    (folder / "candidate_order_freeze.json").write_text(json.dumps(record))
    with pytest.raises(verify.FreezeChanged, match="different system freeze"):
        verify.verify_order(folder)


def test_a_missing_record_stops(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(verify.FreezeChanged, match="missing freeze record"):
        verify.verify_system(tmp_path / "nothing")
