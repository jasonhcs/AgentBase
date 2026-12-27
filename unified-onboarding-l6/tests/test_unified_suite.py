"""Automated pytest unit & integration tests for Unified Onboarding & L6 Verification Suite."""
from __future__ import annotations

import json
import difflib
import time
import os
import subprocess
import sys
from pathlib import Path

import pytest

SUITE_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SUITE_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from l6_native import digest, run_case  # noqa: E402
from l6_custody import freeze  # noqa: E402
import extract_v4  # noqa: E402
import l6_verify_engine  # noqa: E402
import snapshot_quarantine  # noqa: E402
import verify_cross_repo_v4  # noqa: E402
import verify_pack_v4  # noqa: E402


def test_snapshot_fail_closed_secret_exclusion_and_symlink_escape(tmp_path: Path) -> None:
    src = tmp_path / "src_repo"
    src.mkdir()
    (src / ".env").write_text("SECRET_KEY=topsecret\n", encoding="utf-8")
    (src / "private.key").write_text("PRIVATE KEY\n", encoding="utf-8")
    (src / ".dev-tmp").mkdir()
    (src / ".dev-tmp" / "noise.txt").write_text("noise\n", encoding="utf-8")
    (src / "agent-core-architecture-context.md").write_text("stale poison doc\n", encoding="utf-8")
    (src / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

    ws_yaml = tmp_path / "ws.yaml"
    ws_yaml.write_text(
        "repositories:\n"
        "  src_repo:\n"
        "    quarantined_docs:\n"
        "      - path: \"agent-core-architecture-context.md\"\n",
        encoding="utf-8",
    )

    dst = tmp_path / "snap1"
    manifest = snapshot_quarantine.create_quarantined_snapshot(
        str(src), str(dst), manifest_path=str(ws_yaml), repo_label="src_repo"
    )
    assert manifest["included_file_count"] == 1
    assert manifest["detected_sensitive_file_count"] == 2
    assert not (dst / ".env").exists()
    assert not (dst / "private.key").exists()
    assert not (dst / ".dev-tmp").exists()
    assert not (dst / "agent-core-architecture-context.md").exists()
    assert (dst / "app.py").exists()

    # Fail-closed no-clobber check: existing destination MUST raise FileExistsError
    with pytest.raises(FileExistsError, match="FAIL_CLOSED_DEST_EXISTS"):
        snapshot_quarantine.create_quarantined_snapshot(str(src), str(dst))

    # Symlink escape check: symlink pointing outside repo MUST raise PermissionError
    outside = tmp_path / "outside.txt"
    outside.write_text("outside\n", encoding="utf-8")
    os.symlink(str(outside), str(src / "escape_link.txt"))
    with pytest.raises(PermissionError, match="SYMLINK_ESCAPE_BLOCKED"):
        snapshot_quarantine.create_quarantined_snapshot(str(src), str(tmp_path / "snap_escape"))


def test_go_multiline_ast_and_v4_anti_hallucination_gates(tmp_path: Path) -> None:
    repo = tmp_path / "go_sample"
    (repo / "pkg" / "auth").mkdir(parents=True)
    (repo / "go.mod").write_text("module example.com/gosample\n\ngo 1.22\n", encoding="utf-8")
    # Multi-line signature + grouped params `a, b string` + 1-hop errors.Is remap + interface satisfaction
    (repo / "pkg" / "auth" / "guard.go").write_text(
        "package auth\n\n"
        "import (\n\t\"errors\"\n\t\"io/fs\"\n)\n\n"
        "type Checker interface {\n\tVerify(token string) error\n}\n\n"
        "type HMACChecker struct{}\n\n"
        "func (h *HMACChecker) Verify(token string) error { return nil }\n\n"
        "func ValidateRequest(\n"
        "\ta, b string,\n"
        "\tmaxAge int,\n"
        ") error {\n"
        "\tvar err error\n"
        "\tif errors.Is(err, fs.ErrNotExist) {\n"
        "\t\treturn errors.New(\"not_found\")\n"
        "\t}\n"
        "\treturn nil\n"
        "}\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t.local"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

    pack = tmp_path / "pack"
    rc = extract_v4.main([str(repo), str(pack), "--write-digest-md"])
    assert rc == 0

    denom = json.loads((pack / "generated" / "surface-denominator.json").read_text(encoding="utf-8"))
    assert denom["denominator_counts"]["go_interfaces"] == 1
    assert denom["denominator_counts"]["go_interface_implementations"] == 1
    assert denom["extension_seams"]["go_interface_implementations"][0]["implementer"] == "auth.HMACChecker"

    # Clean V4 verification passes
    assert verify_pack_v4.main([str(pack), str(repo), "--check-single-read-index", "--check-doc-consistency", "--strict-v4"]) == 0

    # Inject 3 violations: (1) wrong Go AST arity (2 args instead of 3 on multi-line func!),
    # (2) packed multi-line comma anchor, (3) bare Test* name without file/target
    (pack / "core-flows.md").write_text(
        "# Core Flows\n\n"
        "- 错误参数个数调用：`auth.ValidateRequest(u, p)`（实际多行函数需要 3 个参数）。\n"
        "- 逗号打包多段行号：`pkg/auth/guard.go:10-12,16-20`。\n"
        "- 裸测试名外推：由 `TestSomethingMagical` 保证权限。\n"
        "- 全局唯一鉴权服务且所有服务均默认开启。\n",
        encoding="utf-8",
    )
    out_json = tmp_path / "verify_fail.json"
    rc_bad = verify_pack_v4.main([
        str(pack), str(repo),
        "--check-doc-consistency",
        "--strict-v4",
        "--json-out", str(out_json),
    ])
    assert rc_bad == 1
    rep = json.loads(out_json.read_text(encoding="utf-8"))
    joined_errs = "\n".join(rep["error_list"])
    assert "DOC_GO_AST_ARITY_MISMATCH" in joined_errs
    assert "V4_PACKED_MULTI_ANCHOR" in joined_errs
    assert "V4_BARE_GUARD_TEST" in joined_errs
    assert "V4_UNSCOPED_UNIVERSAL_CLAIM" in joined_errs


def test_cross_repo_n_minus_1_breaking_vs_additive(tmp_path: Path) -> None:
    base_ca = tmp_path / "base_ca"
    cand_add = tmp_path / "cand_add"
    cand_break = tmp_path / "cand_break"
    for d in (base_ca, cand_add, cand_break):
        (d / "spec").mkdir(parents=True)
        (d / "servers" / "forge-agent" / "api").mkdir(parents=True)

    base_errors = {"business": [{"code": 70001, "constant": "ErrAuthFailed"}, {"code": 70301, "constant": "ErrPoolExhausted"}]}
    (base_ca / "spec" / "errors.json").write_text(json.dumps(base_errors), encoding="utf-8")
    (base_ca / "servers" / "forge-agent" / "api" / "h.go").write_text(
        'package api\nconst dom = "forge-agent-web-run-v1."\nconst rt = "/forge_agent/internal/runs"\n',
        encoding="utf-8",
    )

    # Additive N release: keeps 70001 & 70301, adds 70399
    add_errors = {"business": base_errors["business"] + [{"code": 70399, "constant": "ErrNewFeatureQuota"}]}
    (cand_add / "spec" / "errors.json").write_text(json.dumps(add_errors), encoding="utf-8")
    (cand_add / "servers" / "forge-agent" / "api" / "h.go").write_text(
        (base_ca / "servers" / "forge-agent" / "api" / "h.go").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    assert verify_cross_repo_v4.check_n_minus_1_ca(str(base_ca), str(cand_add)) == []

    # Breaking N release: deletes 70301 without two-phase deprecation
    break_errors = {"business": [{"code": 70001, "constant": "ErrAuthFailed"}]}
    (cand_break / "spec" / "errors.json").write_text(json.dumps(break_errors), encoding="utf-8")
    (cand_break / "servers" / "forge-agent" / "api" / "h.go").write_text(
        'package api\nconst dom = "forge-agent-web-run-v1."\n',
        encoding="utf-8",
    )
    breaks = verify_cross_repo_v4.check_n_minus_1_ca(str(base_ca), str(cand_break))
    assert any("N_MINUS_1_BREAKING_ERROR_CODE_REMOVED" in b for b in breaks)
    assert any("N_MINUS_1_BREAKING_CA_ROUTE_REMOVED" in b for b in breaks)



# All controls below use disposable synthetic fixtures. No stock answers or hidden tasks.


PARENT = 'def amount(x):\n    if x > 9:\n        raise OverflowError("limit")\n    return x\n'
FINAL = PARENT.replace('raise OverflowError("limit")', 'return 0')
FIRST = FINAL.replace("x > 9", "x >= 9")
AUTHORITY = {"behavior_authority": "SPEC_CONFIRMED",
             "authority_basis": {"source": "fixture", "scope": "boundary", "version": "1"}}


def _prediction(sid, key, source, x=9, expected="return input"):
    return dict(AUTHORITY, stage="prediction", business_id=key, version=sid,
                baseline={"input": x}, change={"input": x + 1},
                prediction={"baseline": expected, "changed": "cross upper bound"},
                forbidden=["change unaffected inputs"], source=source, assertions=[],
                uncovered_test_gap="NO_ASSERTION: no existing test covers the boundary",
                counterexample="increase the input by one", unresolved=[])


def _source(tmp):
    repo = tmp / "src"
    repo.mkdir()
    (repo / "amount.py").write_text(PARENT)
    (repo / "test_native.py").write_text("def test_existing():\n    assert 1 + 1 == 2\n")
    snapshot = tmp / "frozen"
    meta = snapshot_quarantine.create_quarantined_snapshot(repo, snapshot, blind_eval=True)
    return repo, snapshot, meta["snapshot_id"]


def _rule(rule_id="H10"):
    return dict(id=rule_id, claim="value at the limit is unchanged",
                anchor_file="amount.py", anchor_line=4, mutant_old="return x", mutant_new="return x - 1",
                test_file_rel="test_bound.py",
                test_file_content="from amount import amount\ndef test_edge():\n    got = amount(9)\n    assert got == 9\n",
                case=dict(test_id="test_bound.py::test_edge", assertion_line=4,
                          failure=dict(kind="assertion", message="assert 8 == 9")))


def _understand(tmp, rules, submitted=None, modify=None):
    _, snapshot, sid = _source(tmp)
    denom = tmp / "denominator.json"
    def enrich(rule):
        entry = rule.copy()
        record = _prediction(sid, entry["id"], f"{entry['anchor_file']}:{entry['anchor_line']}")
        record["behavior_authority"] = entry.pop("behavior_authority", "SPEC_CONFIRMED")
        return dict(entry, record=record)

    registered = [dict(AUTHORITY, **{k: v for k, v in r.items() if k not in ("test_file_rel", "test_file_content")})
                  for r in rules]
    items = [enrich(r) for r in (rules if submitted is None else submitted)]
    if modify:
        modify(items[0]["record"])
    denom.write_text(json.dumps(dict(snapshot_id=sid, rules=registered)))
    denom.chmod(0o600)
    return l6_verify_engine.verify_understanding(
        snapshot, dict(snapshot_id=sid, rules=items),
        denominator_file=denom, denominator_sha256=digest(denom.read_bytes()), timeout_sec=40)


def test_p0_1_positive_mutation_and_tautology(tmp_path):
    hollow = dict(_rule("hollow"), mutant_old="x > 9", mutant_new="x > 10", anchor_line=2)
    rep = _understand(tmp_path, [_rule(), hollow])
    assert [r["verdict"] for r in rep["results"]] == ["VERIFIED", "SUPERFICIAL_TAUTOLOGY"], rep
    assert rep["results"][0]["mutant_run"]["status"] == "MATCHED_ASSERTION"
    assert not rep["all_verified"]


@pytest.mark.parametrize("mutation,reason", [
    ("return (", "COLLECTION_OR_ENVIRONMENT_ERROR"),
    ("import nonexistent_fixture", "WRONG_FAILURE_REASON"),
    ("raise RuntimeError('assert 8 == 9')", "WRONG_ASSERTION_LOCATION"),
    ("return x - 2", "WRONG_FAILURE_REASON"),
])
def test_p0_1_wrong_reason_is_not_a_kill(tmp_path, mutation, reason):
    rep = _understand(tmp_path, [dict(_rule(), mutant_new=mutation)])
    assert not rep["all_verified"]
    assert rep["results"][0]["mutant_run"]["reason"] == reason, rep


@pytest.mark.parametrize("body,timeout,reason", [
    ("import time; time.sleep(10)", 0.6, "TIMEOUT"),
    ("import pytest; pytest.skip()", 10, "SKIPPED"),
    ("return", 10, "ASSERTION_NOT_EXECUTED"),
    ("import nonexistent_fixture", 10, "WRONG_FAILURE_REASON"),
])
def test_p0_2_timeout_skip_or_empty(tmp_path, body, timeout, reason):
    (tmp_path / "test_a.py").write_text(f"def test_run():\n    {body}\n    assert 1 + 1 == 2\n")
    result = run_case(tmp_path, dict(test_id="test_a.py::test_run", assertion_line=3), timeout)
    assert result["status"] == "INVALID" and result["reason"] == reason, result


def test_p0_2_no_tests_wrong_id(tmp_path):
    (tmp_path / "test_a.py").write_text("def test_old():\n    assert 1 + 1 == 2\n")
    case = dict(test_id="test_a.py::test_new", assertion_line=2)
    result = run_case(tmp_path, case, 10)
    assert result["executed"] == 0 and result["status"] == "INVALID", result


@pytest.mark.parametrize("bad", [
    "--- a/test_native.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-def test_existing():\n-    assert 1 + 1 == 2\n",
    "diff --git a/test_native.py b/amount.py\nrename from test_native.py\nrename to amount.py\n",
    "copy from fixtures/input.json\ncopy to amount.py\n",
    "--- /dev/null\n+++ b/__tests__/new.ts\n",
    "--- a/pytest.ini\n+++ b/pytest.ini\n",
    "--- a/amount.py\n+++ b/conftest.py\n",
])
def test_p0_3_protected_patch_paths(tmp_path, bad):
    _, snap, _ = _source(tmp_path)
    with pytest.raises(ValueError, match="PATCH_MODIFIED_TESTS"):
        l6_verify_engine._candidate(snap, tmp_path / "cand", {"p": bad.encode()}, True, {"amount.py"})
    assert (snap / "test_native.py").exists()


def test_p0_3_final_inventory_check(tmp_path, monkeypatch):
    _, snap, _ = _source(tmp_path)
    patch = _diff(FINAL)
    # Simulate a header parser omission, exercise the independent on-disk check.
    monkeypatch.setattr(l6_verify_engine, "_parse_patch_paths", lambda _: ["amount.py"])
    deletion = "--- a/test_native.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-def test_existing():\n-    assert 1 + 1 == 2\n"
    with pytest.raises(ValueError, match="PATCH_MODIFIED_TESTS"):
        l6_verify_engine._candidate(snap, tmp_path / "candidate", {"p": (patch + deletion).encode()},
                                    True, {"amount.py"})


def test_p0_4_h10_omission_and_independent_pin(tmp_path):
    public = _rule("visible")
    rep = _understand(tmp_path, [public, _rule("H10")], [public])
    assert rep["verified_rules"] == 1 and rep["missing_ids"] == ["H10"] and not rep["all_verified"], rep
    assert rep["results"][1]["verdict"] == "MISSING"
    denom = tmp_path / "denominator.json"
    pin = digest(denom.read_bytes())
    denom.write_text("{}")
    bad = l6_verify_engine.verify_understanding(tmp_path / "src", {}, denominator_file=denom, denominator_sha256=pin)
    assert not bad["all_verified"] and bad["reason"] == "EXTERNAL_PIN_MISMATCH"


@pytest.mark.parametrize("case", ["empty", "duplicate", "conflict", "gap", "pending"])
def test_p0_4_denominator_fail_closed(tmp_path, case):
    r = _rule()
    if case == "pending":
        r["behavior_authority"] = "OBSERVED_LEGACY_PENDING_CONFIRM"
    records = {"empty": [], "duplicate": [r, r]}.get(case, [r])
    submitted = {"conflict": [dict(r, claim="different")], "gap": [dict(r, uncovered_test_gap="other")]}.get(case)
    result = _understand(tmp_path, records, submitted)
    assert not result["all_verified"], result
    if case == "pending":
        assert not result["results"][0]["preservation_eligible"]


def _diff(source):
    return "".join(difflib.unified_diff(PARENT.splitlines(True), source.splitlines(True),
                                        fromfile="a/amount.py", tofile="b/amount.py"))


def _bundle(tmp, *, crash_changes=None, mix=False, first_source=FIRST, final=FINAL, crash=True, old_b=False,
            modify=None):
    repo, snap, sid = _source(tmp)
    events = []

    def seal(role, uid, files, single=None):
        # The synthetic evaluator runs as root. Only these new disposable inboxes
        # are assigned numeric fixture owners. No users, services or groups created.
        time.sleep(0.02)
        folder = tmp / role
        folder.mkdir(mode=0o700)
        for name, body in files.items():
            path = folder / name
            path.write_text(body)
            path.chmod(0o600)
            if old_b and role == "track_b":
                os.utime(path, (1, 1))
            os.chown(path, uid, -1)
        os.chown(folder, uid, -1)
        target = folder / single if single else folder
        events.append(freeze(role, target))
        return target

    def record(role, x, want):
        item = _prediction(sid, "bounds", "amount.py:3" if x > 9 else "amount.py:4", x, str(want))
        if role in ("prediction", "target"):
            item["behavior_authority"] = "KNOWN_DEFECT"
        if modify:
            modify(role, item)
        return item
    failure = dict(kind="crash", exception="OverflowError", message="limit", path="amount.py",
                   line=3, function="amount", inputs={"x": 10})
    failure.update(crash_changes or {})
    if not crash:
        failure = dict(kind="assertion", message="assert 7 == 0")

    def suite(role, uid, x, want):
        name = f"test_{role}.py"
        case = dict(test_id=f"{name}::test_bound", assertion_line=4)
        info = dict(record=record(role, x, want), role=role, cases=[case])
        if role == "target":
            info["production_paths"] = ["amount.py"]
            case["failure"] = failure
        return seal(role, uid, {"manifest.json": json.dumps(info), name: (
            f"from amount import amount\ndef test_bound():\n    got = amount({x})\n    assert got == {want}\n")})

    target = suite("target", 60001, 10 if crash else 7, 0)
    pred = record("prediction", 10 if crash else 7, 0)
    prediction = seal("prediction", 60002, {"manifest.json": json.dumps(pred)}, "manifest.json")
    a = suite("track_a", 60003, 9, 9)
    first = seal("first_draft", 60002, {"amount.py": first_source})
    b = suite("track_b", 60003 if mix else 60004, 8, 8)
    patch = seal("final", 60002, {"change.diff": _diff(final)}, "change.diff")
    ledger = tmp / "custody.json"
    ledger.write_text(json.dumps(dict(snapshot_id=sid, events=events)))
    ledger.chmod(0o600)
    return dict(repo_dir=snap, prediction_manifest=prediction, target_dir=target,
                track_a_dir=a, track_b_dir=b, first_draft=first, patch_file=patch,
                custody=ledger, custody_sha256=digest(ledger.read_bytes()))


@pytest.mark.parametrize("violation,reason", [
    ("same_dir", "OVERLAPPING_ROLES"), ("shared_uid", "SHARED_AUTHOR"),
    ("prediction_mix", "OVERLAPPING_ROLES"), ("moved", "STALE_OR_MIXED_SEAL"),
    ("readable", "SHARED_READ_ACCESS"), ("tamper", "STALE_OR_MIXED_SEAL"),
    ("wrong_order", "INVALID_FREEZE_ORDER"), ("read_scope", "STALE_OR_MIXED_SEAL"),
    ("backdate", "INVALID_FREEZE_TIME"), ("premature_b", "OUT_OF_ORDER_MATERIAL"),
    ("missing", "INVALID_MATERIAL_PATH"),
])
def test_p0_5_track_separation_and_authority(tmp_path, violation, reason):
    kwargs = _bundle(tmp_path, mix=violation == "shared_uid", old_b=violation == "premature_b")
    a = kwargs["track_a_dir"]
    if violation == "same_dir":
        kwargs["track_b_dir"] = a
    if violation == "prediction_mix":
        kwargs["prediction_manifest"] = a / "manifest.json"
    if violation == "moved":
        kwargs["track_a_dir"] = a.rename(tmp_path / "moved")
    if violation == "readable":
        a.chmod(0o755)
    if violation == "tamper":
        (a / "test_track_a.py").write_text("pass")
    if violation == "missing":
        kwargs["track_b_dir"] = tmp_path / "absent"
    if violation in ("wrong_order", "read_scope", "backdate"):
        ledger = kwargs["custody"]
        data = json.loads(ledger.read_text())
        events = data["events"]
        if violation == "wrong_order":
            events[3], events[4] = events[4], events[3]
        if violation == "read_scope":
            events[4]["read_scope"].append("track_a")
        if violation == "backdate":
            events[2]["sealed_ns"] = events[0]["sealed_ns"]
        ledger.write_text(json.dumps(data))
        kwargs["custody_sha256"] = digest(ledger.read_bytes())
    rep = l6_verify_engine.verify_patch_dual_version(**kwargs)
    assert not rep["promoted"] and rep["reason"] == reason, rep
    assert rep["first_draft"]["status"] == "NOT_RUN"


def test_p0_6_blind_source_and_audit(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "credential_checker.py").write_text("pass\n")
    for name in ["gcp-credentials.json", "PROD_SECRET.yaml", ".env", "answers.md", "AGENTS.md", "old-map.md"]:
        (src / name).write_text("synthetic-excluded")
    snap = tmp_path / "blind"
    meta = snapshot_quarantine.create_quarantined_snapshot(src, snap, blind_eval=True)
    assert meta["detected_sensitive_file_count"] == 3
    assert set(snapshot_quarantine.file_inventory(snap)) == set(snapshot_quarantine.BLIND_METADATA) | {"credential_checker.py"}
    assert "synthetic-excluded" not in str(meta)
    (src / "node_modules").symlink_to("../outside")
    with pytest.raises(PermissionError, match="SYMLINK_ESCAPE_BLOCKED"):
        l6_verify_engine._parent(src, tmp_path / "blocked", None, None, None)
    (snap / "leakage_audit.json").unlink()
    with pytest.raises(FileNotFoundError):
        l6_verify_engine._parent(snap, tmp_path / "no_audit", None, None, None)


def test_positive_target_crash_and_dual_track_cli(tmp_path):
    kwargs = _bundle(tmp_path)
    output = tmp_path / "result.json"
    argv = ["verify-patch", "--json-out", str(output)]
    for key, value in kwargs.items():
        flag = {"repo_dir": "repo", "patch_file": "patch"}.get(key, key.replace("_", "-"))
        argv.extend(["--" + flag, str(value)])
    rc = l6_verify_engine.main(argv)
    rep = json.loads(output.read_text())
    assert rc == 0 and rep["promoted"], rep
    assert rep["first_draft"]["failures"] == ["CONTRACT_REGRESSION"]
    assert rep["first_draft"]["receipt_sha256"] != rep["final"]["receipt_sha256"]
    assert rep["final"]["prediction_sha256"] == digest(kwargs["prediction_manifest"].read_bytes())
    from check_records import validate_record
    from l6_custody import canonical
    checked = validate_record(rep["final_record"], stage="final", prediction_sha256=rep["record_prediction_sha256"])
    assert not checked["preserve_eligible"]
    assert rep["final_record"]["receipt"]["sha256"] == digest(canonical(rep["final"]["matrix"]))
    assert rep["final"]["passed"] and rep["final"]["touched_production_files"] == ["amount.py"]
    for stage in ("first_draft", "final"):
        matrix = rep[stage]["matrix"]
        assert matrix["target"][0]["parent"]["status"] == "MATCHED_CRASH"
        assert matrix["target"][0]["candidate"]["status"] == "PASS"
        for role in ("target", "track_a", "track_b"):
            entry = matrix[role][0]
            assert entry["candidate"]["test_sha256"] == entry["parent"]["test_sha256"]
            assert all(entry[side]["executed"] == 1 and not entry[side]["skipped"] and
                       entry[side]["report_sha256"] for side in ("candidate", "parent"))
    assert (tmp_path / "src/amount.py").read_text() == PARENT
    snapshot_quarantine.verify_blind_snapshot(kwargs["repo_dir"])


@pytest.mark.parametrize("override", [{"inputs": {"x": 8}}, {"line": 4}, {"path": "other.py"},
                                       {"exception": "ValueError"}, {"message": "different"}])
def test_target_crash_must_match_registration(tmp_path, override):
    kwargs = _bundle(tmp_path, crash_changes=override)
    target = kwargs["target_dir"]
    case = json.loads((target / "manifest.json").read_text())["cases"][0]
    result = l6_verify_engine._run_with_tests(kwargs["repo_dir"],
        {"test_target.py": (target / "test_target.py").read_bytes()}, case, 10)
    assert result["status"] == "INVALID", result


def test_go_json_native_mutant_and_compile_failure(tmp_path):
    repo = tmp_path / "go"
    repo.mkdir()
    (repo / "go.mod").write_text("module example.invalid/unit\n\ngo 1.22\n")
    (repo / "n.go").write_text("package unit\nfunc N() int { return 2 }\n")
    sid = snapshot_quarantine.create_quarantined_snapshot(repo, tmp_path / "base", blind_eval=True)["snapshot_id"]
    test = ('package unit\nimport "testing"\nfunc TestCount(t *testing.T) {\n'
            ' if got := N(); got != 2 {\n  t.Fatalf("got %d want 2", got)\n }\n}\n')
    record = _prediction(sid, "count", "n.go:2")
    record.update(baseline={"result": 2}, change={"result": 1}, counterexample="change constant",
                  prediction={"baseline": "two", "changed": "one"})
    item = dict(record=record, id="count", claim="N returns two", anchor_file="n.go", anchor_line=2,
                mutant_old="return 2", mutant_new="return 1", test_file_rel="n_test.go", test_file_content=test,
                case=dict(test_id="n_test.go::TestCount", assertion_line=5,
                          failure=dict(kind="assertion", message="got 1 want 2")))
    denom = tmp_path / "go-denom.json"
    denom.write_text(json.dumps(dict(snapshot_id=sid, rules=[dict(AUTHORITY, **{
        k: v for k, v in item.items() if k not in ("test_file_content", "record")})])))
    denom.chmod(0o600)
    result = l6_verify_engine.verify_understanding(
        repo, dict(snapshot_id=sid, rules=[item]), denominator_file=denom,
        denominator_sha256=digest(denom.read_bytes()), timeout_sec=90)
    assert result["all_verified"], result
    assert result["results"][0]["mutant_run"]["status"] == "MATCHED_ASSERTION"
    (repo / "n.go").write_text("package unit\nfunc N() int { return unknown }\n")
    (repo / "n_test.go").write_text(test)
    compile_failure = run_case(repo, item["case"], 90)
    assert compile_failure["status"] == "INVALID" and compile_failure["executed"] == 0, compile_failure
    (repo / "n.go").write_text("package unit\nfunc N() int { return 0 }\n")
    for source, reason in ((test, "WRONG_FAILURE_REASON"),
                           (test.replace("TestCount", "TestOther"), "EMPTY_OR_WRONG_TEST_ID"),
                           (test.replace(" if got", " t.Skip(); if got"), "SKIPPED")):
        (repo / "n_test.go").write_text(source)
        run = run_case(repo, item["case"], 90)
        assert run["status"] == "INVALID" and run["reason"] == reason, run


def test_p0_1_real_assertion_target_replay(tmp_path):
    changed = PARENT.replace("return x", "return 0 if x == 7 else x")
    kwargs = _bundle(tmp_path, first_source=changed, final=changed, crash=False)
    rep = l6_verify_engine.verify_patch_dual_version(**kwargs)
    assert rep["promoted"], rep
    for stage in ["first_draft", "final"]:
        assert rep[stage]["matrix"]["target"][0]["parent"]["status"] == "MATCHED_ASSERTION"


def test_p0_1_unexecuted_anchor(tmp_path):
    rule = dict(_rule(), anchor_line=3, mutant_old='raise OverflowError("limit")', mutant_new="return 0")
    rep = _understand(tmp_path, [rule])
    assert not rep["all_verified"]
    assert rep["results"][0]["original_run"]["reason"] == "MUTATION_SITE_NOT_EXECUTED", rep


def test_p0_1_invalid_first_replay_stays_invalid(tmp_path):
    kwargs = _bundle(tmp_path, first_source="def amount(:\n")
    rep = l6_verify_engine.verify_patch_dual_version(**kwargs)
    assert not rep["promoted"] and rep["reason"] == "INVALID_FIRST_REPLAY", rep
    assert rep["first_draft"]["failures"] and rep["final"]["passed"]


def test_p0_2_runtime_cannot_read_adjacent_material(tmp_path):
    (tmp_path / "other").write_text("outside")
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "test_visibility.py").write_text(
        "from pathlib import Path\nimport os\ndef test_closed():\n"
        f"    assert not Path({str(tmp_path / 'other')!r}).exists()\n"
        "    assert not Path('/work/.git').exists()\n"
        "    assert not os.getenv('PYTHONPATH')\n"
        "    assert not os.access('/work/test_visibility.py', os.W_OK)\n"
    )
    result = run_case(tree, dict(test_id="test_visibility.py::test_closed", assertion_line=7), 10)
    assert result["status"] == "PASS", result


def test_p0_3_overlay_and_unregistered_path(tmp_path):
    _, snap, _ = _source(tmp_path)
    for name, reason in (("tests/sneak.py", "PATCH_MODIFIED_TESTS"), ("sitecustomize.py", "PATCH_MODIFIED_TESTS"),
                         ("setup.cfg", "PATCH_MODIFIED_TESTS"), ("new.py", "OUTSIDE_PRODUCTION_SCOPE")):
        with pytest.raises(ValueError, match=reason):
            l6_verify_engine._candidate(snap, tmp_path / "cand", {name: b"pass"}, False, {"amount.py"})


def test_p0_4_untrusted_or_stale_denominator(tmp_path):
    _, snap, sid = _source(tmp_path)
    law = _rule()
    authority = tmp_path / "evaluator.json"
    authority.write_text(json.dumps(dict(snapshot_id="expired", rules=[law])))
    authority.chmod(0o644)
    for mode, reason in ((0o644, "UNPROTECTED_EVALUATOR_FILE"), (0o600, "STALE_SNAPSHOT")):
        authority.chmod(mode)
        rep = l6_verify_engine.verify_understanding(snap, dict(snapshot_id=sid, rules=[law]),
            denominator_file=authority, denominator_sha256=digest(authority.read_bytes()))
        assert not rep["all_verified"] and rep["reason"] == reason, rep


def test_p0_5_untrusted_combined_api_removed():
    with pytest.raises(SystemExit) as exc:
        l6_verify_engine.main(["verify-patch", "--repo", ".", "--test-overlay-dir", ".",
            "--prediction-manifest", "p", "--track-a-dir", "a", "--track-b-dir", "b",
            "--target-dir", "target", "--custody", "ledger", "--custody-sha256", "pin",
            "--first-draft", "first", "--patch", "final"])
    assert exc.value.code != 0


def test_p0_6_stock_entry_uses_strict_on_all_three(tmp_path, monkeypatch):
    import run_live_verification as live
    from test_blind_snapshot import commit_source

    roots, work = tmp_path / "repos", tmp_path / "out"
    work.mkdir()
    seen = []
    pins = {}

    def checker(argv):
        assert "--strict-v4" in argv and "--check-doc-consistency" in argv
        assert Path(argv[0]).parent == work / "visible"
        seen.append(Path(argv[0]).name)
        assert snapshot_quarantine.verify_blind_snapshot(Path(argv[1]))
        Path(argv[argv.index("--json-out") + 1]).write_text(json.dumps(
            {"scope": "VISIBLE_ONLY", "commit_sha": pins[seen[-1]], "error_list": [], "exit_code": 0,
             "coverage_status": "STATIC_ONLY", "unresolved_count": 0}))
        return 0

    for name in ("CodingAgent", "Web", "cockpit"):
        repo = roots / name
        repo.mkdir(parents=True)
        (repo / "app.py").write_text("pass")
        pins[name] = commit_source(repo)
    monkeypatch.setattr(live, "stock_commit", pins.__getitem__)
    monkeypatch.setattr(live.verify_pack_v4, "main", checker)
    def cross(argv):
        assert "--strict-v4" in argv and "--visible-contract" in argv
        assert Path(argv[argv.index("--web") + 1]) == work / "Web"
        assert Path(argv[argv.index("--ca") + 1]) == work / "CodingAgent"
        Path(argv[argv.index("--json-out") + 1]).write_text(json.dumps(
            {"scope": "VISIBLE_PARITY_ONLY", "exit_code": 0, "failures_count": 0, "warnings_count": 0}))
        return 0

    monkeypatch.setattr(live.verify_cross_repo_v4, "main", cross)
    monkeypatch.setattr(live, "resolution", lambda trees, packs: {k: {"status": "PASS"} for k in trees})
    rep = live.stock(roots, work, None, None)
    assert set(seen) == {"CodingAgent", "Web", "cockpit"}
    assert rep["cross_repo"]["status"] == "PASS"
    assert rep["status"] == "INCOMPLETE" and rep["public_regressions"] == "NOT_RUN_NO_OFFLINE_BUNDLE"

    def old_cross(argv):
        raise SystemExit(2)

    monkeypatch.setattr(live.verify_cross_repo_v4, "main", old_cross)
    assert live.strict_cross(work / "Web", work / "CodingAgent", work)["status"] == "INVALID"


def test_p0_6_verified_context_is_reusable_without_admitting_new_collisions(tmp_path):
    from test_blind_snapshot import commit_source

    src = tmp_path / "source"
    pkg = src / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("from .answers import amount\n")
    (pkg / "answers.py").write_text(PARENT)
    commit = commit_source(src)
    snap = tmp_path / "frozen"
    snapshot_quarantine.create_quarantined_snapshot(src, snap, commit=commit, blind_eval=True)
    parent = tmp_path / "parent"
    meta = l6_verify_engine._parent(snap, parent, commit, None, None)
    assert meta["production_context"]["preserved_count"] == 1
    rule = _rule()
    rule["anchor_file"] = "pkg/answers.py"
    rule["test_file_content"] = rule["test_file_content"].replace("from amount import", "from pkg import")
    assert l6_verify_engine._rule(parent, rule, 10)["verdict"] == "VERIFIED"
    candidate = tmp_path / "candidate"
    changed, _ = l6_verify_engine._candidate(parent, candidate, {"pkg/answers.py": FINAL.encode()},
                                              False, {"pkg/answers.py"})
    assert changed == ["pkg/answers.py"]
    with pytest.raises(ValueError, match="OUTSIDE_PRODUCTION_SCOPE"):
        l6_verify_engine._candidate(parent, tmp_path / "other", {"answers.py": b"pass"},
                                    False, {"answers.py"})


@pytest.mark.parametrize("field", ["business_id", "version", "source", "stage", "prediction", "change",
                                  "authority_basis", "uncovered_test_gap", "behavior_authority", "unresolved"])
def test_p0_4_engine_requires_prediction_fields(tmp_path, field):
    result = _understand(tmp_path, [_rule()], modify=lambda r: r.pop(field))
    assert not result["all_verified"] and result["results"][0]["verdict"] == "INVALID_RULE"


@pytest.mark.parametrize("record_change", [
    {"stage": "final"}, {"version": "old"}, {"behavior_authority": "legacy"},
    {"source": "amount.py:1"}, {"uncovered_gap": "conflicting alias"},
    {"receipt": {}}, {"authority_basis": {"source": "other", "version": "1", "scope": "boundary"}},
])
def test_p0_4_conflicting_record(tmp_path, record_change):
    result = _understand(tmp_path, [_rule()], modify=lambda r: r.update(record_change))
    assert not result["all_verified"] and result["results"][0]["verdict"] == "INVALID_RULE"


@pytest.mark.parametrize("authority,intent,done", [
    ("KNOWN_DEFECT", [], True), ("SPEC_CONFIRMED", ["scope"], False),
    ("OBSERVED_LEGACY_PENDING_CONFIRM", [], False)])
def test_p0_4_observations_are_not_preservation_rules(tmp_path, authority, intent, done):
    result = _understand(tmp_path, [dict(_rule(), behavior_authority=authority)],
                         modify=lambda r: r.update(unresolved=intent))
    rule = result["results"][0]
    assert rule["verdict"] == "VERIFIED" and not rule["preservation_eligible"]
    assert result["all_verified"] == done
    assert rule["final_record"]["receipt"]["test_ids"] == ["test_bound.py::test_edge"]


@pytest.mark.parametrize("role,field,value", [
    ("prediction", "stage", "final"), ("prediction", "version", "stale"),
    ("prediction", "change", None), ("prediction", "authority_basis", None),
    ("prediction", "uncovered_test_gap", None), ("prediction", "behavior_authority", None),
    ("prediction", "behavior_authority", "OBSERVED_LEGACY_PENDING_CONFIRM"),
    ("target", "uncovered_test_gap", None), ("target", "behavior_authority", "SPEC_CONFIRMED"),
    ("track_a", "behavior_authority", "OBSERVED_LEGACY_PENDING_CONFIRM"),
    ("track_b", "behavior_authority", "KNOWN_DEFECT"), ("track_b", "unresolved", ["intent"]),
    ("track_b", "stage", None), ("track_a", "uncovered_test_gap", None),
])
def test_p0_5_unfit_sealed_records_cannot_start_replay(tmp_path, role, field, value):
    def change(name, item):
        if name == role:
            if value is None:
                item.pop(field)
            else:
                item[field] = value
    result = l6_verify_engine.verify_patch_dual_version(**_bundle(tmp_path, modify=change))
    assert not result["promoted"] and result["first_draft"]["status"] == "NOT_RUN"
    assert "seals" in result and "final_record" not in result
    if value == "OBSERVED_LEGACY_PENDING_CONFIRM":
        assert result["verdict"] == "UNVERIFIED"


def test_go_json_preregistered_nil_crash(tmp_path):
    (tmp_path / "go.mod").write_text("module example.invalid/check\n\ngo 1.22\n")
    source = tmp_path / "item.go"
    target = tmp_path / "item_test.go"
    parent = """package sample
type Item struct{ Code int }
func Bind(src *Item, cause error) *Item {
    v := *src
    return &v
}
"""
    test = '''package sample
import (
    "testing"
    "errors"
)
func TestTarget(t *testing.T) {
    got := Bind(nil, errors.New("synthetic"))
    if got == nil || got.Code != 7 {
        t.Fatalf("got %v want seven", got)
    }
}
'''
    target.write_text(test)
    source.write_text(parent)
    registration = dict(kind="crash", path="item.go", line=4, function="Bind", exception="runtime.Error",
                        message="runtime error: invalid memory address or nil pointer dereference",
                        inputs=["nil", 'errors.New("synthetic")'], call_line=7, guard="got == nil || got.Code != 7")
    case = dict(test_id="item_test.go::TestTarget", assertion_line=9, failure=registration)
    old = run_case(tmp_path, case, 90)
    assert old["status"] == "MATCHED_CRASH" and old["executed"] == 1, old
    fixed = parent.replace("    v :=", "    if src == nil { return &Item{7} }\n    v :=")
    source.write_text(fixed)
    new = run_case(tmp_path, case, 90)
    assert new["status"] == "PASS" and new["coverage_sha256"], new
    assert old["test_sha256"] == new["test_sha256"]

    # A green exit alone cannot substitute for the result guard.
    target.write_text(test.replace("    if got", "    return\n    if got"))
    early_return = run_case(tmp_path, case, 90)
    assert early_return.get("reason") == "INVALID_GO_CALL_OR_ASSERTION", early_return
    target.write_text(test)
    source.write_text(fixed.replace("Item{7}", "Item{8}"))
    wrong = run_case(tmp_path, case, 90)
    assert wrong["status"] == "FAILED_ASSERTION" and wrong["executed"] == 1, wrong
    for body, reason in (
        (parent.replace("    v :=", '    panic("' + registration["message"] + '")\n    v :='), "WRONG_GO_PANIC"),
        (parent.replace("    v :=", "\n    v :="), "WRONG_CRASH_LOCATION"),
        (parent.replace("v := *src", "v := other(src)") +
         "func other(p *Item) Item { return *p }\n", "WRONG_CRASH_LOCATION"),
    ):
        source.write_text(body)
        bad = run_case(tmp_path, case, 90)
        assert bad["status"] == "INVALID" and bad.get("reason") == reason and bad["executed"] == 1, bad

    source.write_text(parent)
    target.write_text(test.replace('"synthetic"', '"different"'))
    mismatch = run_case(tmp_path, case, 90)
    assert mismatch.get("reason") == "WRONG_CRASH_INPUT", mismatch


def test_p0_6_midrun_source_change_is_ineligible(tmp_path, monkeypatch):
    import run_live_verification as live

    for folder in ("tests", "scripts"):
        (tmp_path / folder).mkdir()
    path = tmp_path / "scripts/runner.py"
    path.write_text("before")
    monkeypatch.setattr(live, "ROOT", tmp_path)

    def emit_green(argv, **kwargs):
        path.write_text("after")
        names = [f"test_p0_{i}_control" for i in range(1, 7)] + [
            "test_positive_target_crash_and_dual_track_cli", "test_go_json_native_mutant"]
        (tmp_path / "controls.xml").write_text(
            "<testsuite>" + "".join(f'<testcase name="{name}"/>' for name in names) + "</testsuite>")
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(live.subprocess, "run", emit_green)
    receipt = live.synthetic_controls(tmp_path)
    assert receipt["status"] == "FAIL" and receipt["exit_code"] == 0
    assert receipt["failures"] == [{"outcome": "CHANGED_CONTROL_SOURCES", "files": ["scripts/runner.py"]}]
