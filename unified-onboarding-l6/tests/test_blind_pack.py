"""Only material generated inside an audited boundary may feed blind lookups."""
import gzip
import json
from pathlib import Path
import shutil
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import extract_v4
import run_live_verification as live
import snapshot_quarantine as snapshot
from resolve_context import resolve_two_stage_context
from test_blind_snapshot import commit_source
from verify_pack_v4 import main as strict


def test_p0_6_visible_extraction_and_legacy_mismatch(tmp_path):
    marker = "EXCLUDED_CANARY_43c812"
    repo, tree, fresh, legacy = [tmp_path / name for name in ("origin", "export", "new", "legacy")]
    repo.mkdir()
    (repo / "AGENTS.md").write_text(marker)
    (repo / "old-graph.json").write_text(marker)
    (repo / ".env").write_text(marker)
    (repo / "visible.py").write_text("def compute(x):\n    return x + 1\n")
    pin = commit_source(repo)
    snapshot.create_quarantined_snapshot(repo, tree, commit=pin, blind_eval=True)
    (legacy / "generated").mkdir(parents=True)
    (legacy / "AGENTS.md").write_text(f"> `last_verified_commit`: `{pin}`\ncompute {marker}")
    (legacy / "generated/index.json").write_text(json.dumps(dict(commit_sha=pin, symbols={"compute": [marker]})))
    assert extract_v4.main([str(tree), str(legacy)]) == 1
    assert extract_v4.main([str(tree), str(legacy), "--index-only"]) == 1
    assert strict([str(legacy), str(tree), "--strict-v4"]) == 1
    old = resolve_two_stage_context(str(tree), str(legacy), "compute")
    assert not old["complete"] and not old["stage1_pack_files_read"] and marker not in json.dumps(old)
    assert old["unresolved_anchors"][0]["reason"] == "invalid_snapshot_or_pack_binding"

    # A surrounding checkout and pre-existing indexes are not discovery inputs.
    with pytest.raises(ValueError, match="NOT_A_CHECKOUT"):
        extract_v4.git(str(tree), "log")
    assert extract_v4.main([str(tree), str(fresh), "--write-digest-md"]) == 0
    for f in fresh.rglob("*"):
        if f.is_file():
            data = gzip.decompress(f.read_bytes()) if f.suffix == ".gz" else f.read_bytes()
            assert marker.encode() not in data and b"old-graph.json" not in data
    assert strict([str(fresh), str(tree), "--strict-v4"]) == 0
    assert resolve_two_stage_context(str(tree), str(fresh), "compute")["complete"]
    index = fresh / "generated/index.json"
    previous = index.read_bytes()
    shutil.copyfile(legacy / "generated/index.json", index)
    drift = resolve_two_stage_context(str(tree), str(fresh), "compute")
    assert not drift["complete"] and marker not in json.dumps(drift)
    assert strict([str(fresh), str(tree), "--strict-v4"]) == 1
    index.write_bytes(previous)
    (tree / "visible.py").unlink()
    assert strict([str(fresh), str(tree), "--strict-v4"]) == 1
    assert not resolve_two_stage_context(str(tree), str(fresh), "compute")["complete"]
    assert extract_v4.main([str(tree), str(tmp_path / "missing")]) == 1


def test_p0_6_maintenance_rejects_drift_at_same_pin(tmp_path, monkeypatch):
    repo, copy = tmp_path / "repo", tmp_path / "copy"
    repo.mkdir()
    (repo / "visible.py").write_text("value = 1\n")
    pin = commit_source(repo)
    monkeypatch.setattr(live, "stock_commit", lambda _: pin)
    copy.mkdir()
    shutil.copyfile(repo / "visible.py", copy / "visible.py")
    live.verify_static_copy(copy, repo, "example")
    (copy / "visible.py").write_text("value = 2\n")
    with pytest.raises(ValueError, match="MAINTENANCE_COPY_DRIFT"):
        live.verify_static_copy(copy, repo, "example")
    (copy / "visible.py").unlink()
    with pytest.raises(ValueError, match="MISSING_MAINTENANCE_FILE"):
        live.verify_static_copy(copy, repo, "example", required=["visible.py"])
