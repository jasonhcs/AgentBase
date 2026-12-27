import copy
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_records import AUTHORITY, digest, main, reconcile, validate_record


def prediction():
    return {
        "stage": "prediction", "business_id": "case-1", "version": "static-fixture-v1",
        "baseline": {"accepted": True}, "change": {"accepted": False},
        "prediction": {"baseline": "one write", "changed": "no write"},
        "forbidden": ["second write"], "unresolved": [], "source": "fixture.py:1",
        "assertions": [{"test_id": "test_ok", "anchor": "test_fixture.py:3", "checks": "accepted branch"}],
        "uncovered_test_gap": "rejection path", "counterexample": "flip accepted and count writes",
        "behavior_authority": "SPEC_CONFIRMED",
        "authority_basis": {"source": "fixture rule", "version": "v1", "scope": "fixture only"},
    }


def completed():
    r = prediction()
    frozen = digest(r)
    r.update(stage="final", prediction_sha256=frozen, receipt={
        "business_id": r["business_id"], "version": r["version"], "sha256": "a" * 64,
        "test_ids": ["test_rejection"], "prediction_sha256": frozen})
    return r, frozen


def test_every_field_required_and_freeze_bound(tmp_path):
    final, frozen = completed()
    for original in (prediction(), final):
        kwargs = dict(stage=original["stage"], prediction_sha256=frozen)
        assert validate_record(original, **kwargs)["prediction_sha256"] == frozen
        for field in original:
            missing = original.copy()
            del missing[field]
            with pytest.raises(ValueError):
                validate_record(missing, **kwargs)
        path = tmp_path / "record.json"
        path.write_text(json.dumps(original))
        assert main([original["stage"], str(path), "--frozen-sha256", frozen]) == 0
    for key in ("stage", "source", "behavior_authority", "unresolved", "assertions", "uncovered_test_gap"):
        with pytest.raises(ValueError):
            validate_record(dict(prediction(), **{key: None}), stage="prediction")
    for key, value in [("source", "../bad.py:9"), ("change", {"accepted": True}),
                       ("change", {"accepted": False, "extra": 1}), ("behavior_authority", "UNKNOWN"),
                       ("automatic_preserve", True), ("uncovered_gap", "conflict")]:
        with pytest.raises(ValueError):
            validate_record(dict(prediction(), **{key: value}), stage="prediction")
    for key in ("version", "scope", "source"):
        r = prediction()
        del r["authority_basis"][key]
        with pytest.raises(ValueError):
            validate_record(r, stage="prediction")
    for key in final["receipt"]:
        bad = copy.deepcopy(final)
        del bad["receipt"][key]
        with pytest.raises(ValueError):
            validate_record(bad, stage="final", prediction_sha256=frozen)
    with pytest.raises(ValueError):
        validate_record(final, stage="final")
    with pytest.raises(ValueError):
        validate_record(dict(final, counterexample="after the fact"), stage="final", prediction_sha256=frozen)


def test_authority_and_gaps():
    for authority, use in AUTHORITY.items():
        r = dict(prediction(), behavior_authority=authority)
        result = validate_record(r, stage="prediction")
        assert result["use"] == use
        assert result["preserve_eligible"] == (authority == "SPEC_CONFIRMED")
        assert result["requires_independent_verification"]
    assert not validate_record(dict(prediction(), unresolved=["intent"]), stage="prediction")["preserve_eligible"]
    r = prediction()
    r["uncovered_gap"] = r.pop("uncovered_test_gap")
    assert validate_record(r, stage="prediction")["prediction_sha256"] == digest(prediction())
    with pytest.raises(ValueError):
        validate_record(dict(prediction(), assertions=[]), stage="prediction")
    r = dict(prediction(), assertions=[], uncovered_test_gap="NO_ASSERTION: no native case")
    assert validate_record(r, stage="prediction")["record"]["counterexample"]


def test_reconcile_separates_first_submission_and_partial_shards(tmp_path):
    initial = dict(version="v1", business_ids=["first"], shard_plan={"entry": ["a"], "write": ["b"]})
    submission = tmp_path / "first.txt"
    submission.write_text("initial evidence")
    initial["submission_sha256"] = hashlib.sha256(submission.read_bytes()).hexdigest()
    frozen = digest(initial)
    files = [tmp_path / "initial.json", tmp_path / "shards.json"]
    files[0].write_text(json.dumps(initial))
    assert main(["initial", str(files[0]), "--submission", str(submission)]) == 0
    a = dict(side="entry", name="a", initial_sha256=frozen, business_ids=["first"], status="complete", unresolved=[], elapsed_ms=70)
    b = dict(a, side="write", name="b", business_ids=["additional"])
    result = reconcile(initial, frozen_sha256=frozen, shards=[a, b])
    assert result["initial"] == ["first"] and result["added_after_submission"] == ["additional"]
    assert result["verified"] is None and result["shard_elapsed_ms"] == 140
    files[1].write_text(json.dumps([a, b]))
    command = ["reconcile", str(files[0]), "--shards", str(files[1]), "--frozen-sha256", frozen,
               "--submission", str(submission)]
    assert main(command) == 0
    for bad in [[a], [a, dict(b, status="timeout")], [a, dict(b, unresolved=["dynamic"])]]:
        files[1].write_text(json.dumps(bad))
        assert main(command) == 1
    with pytest.raises(ValueError):
        reconcile(dict(initial, business_ids=["additional"]), frozen_sha256=frozen, shards=[a, b])
    with pytest.raises(ValueError):
        reconcile(initial, frozen_sha256=frozen, shards=[a, a, b])
    with pytest.raises(ValueError):
        reconcile(initial, frozen_sha256=frozen, shards=[dict(a, status="timeout"), a, b])
    files[1].write_text(json.dumps([a, b]))
    submission.write_text("late addition")
    assert main(command) == 1
