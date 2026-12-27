"""Automated pytest unit & integration tests for Unified Onboarding & L6 Verification Suite."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SUITE_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SUITE_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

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


def test_l6_understanding_self_verification_and_dual_version_patch_replay(tmp_path: Path) -> None:
    repo = tmp_path / "mini_service"
    repo.mkdir()
    # Parent code has a bug: overflow integer PK crashes instead of returning ValueError("does_not_exist"),
    # while custom lookup_hook exceptions (like RuntimeError("db_date_overflow")) propagate out untouched.
    (repo / "relations.py").write_text(
        "MAX_PK = 2147483647\n\n"
        "def resolve_relation(pk_val, lookup_fn, is_admin=False):\n"
        "    if not is_admin and pk_val < 0:\n"
        "        raise PermissionError('negative_reserved_for_admin')\n"
        "    return lookup_fn(pk_val)\n",
        encoding="utf-8",
    )

    # 1. Test `verify-understanding` with 3 rules:
    #    - R1: Real guard rule + strong assertion -> VERIFIED
    #    - R2: Hallucinated rule -> HALLUCINATED_OR_BROKEN
    #    - R3: Tautological hollow test (Greenstand-style superficial check) -> SUPERFICIAL_TAUTOLOGY
    spec = {
        "rules": [
            {
                "id": "R1-REAL",
                "claim": "Non-admin negative pk_val raises PermissionError",
                "anchor_file": "relations.py",
                "anchor_line": 4,
                "mutant_old": "if not is_admin and pk_val < 0:",
                "mutant_new": "if False and not is_admin and pk_val < 0:",
                "test_file_rel": "test_char_r1.py",
                "test_file_content": (
                    "import pytest\nfrom relations import resolve_relation\n"
                    "def test_non_admin_neg():\n"
                    "    with pytest.raises(PermissionError):\n"
                    "        resolve_relation(-1, lambda x: x, is_admin=False)\n"
                ),
                "test_command": "pytest -q test_char_r1.py",
            },
            {
                "id": "R2-HALLUCINATION",
                "claim": "Hallucinated claim that pk_val == 0 raises KeyError",
                "anchor_file": "relations.py",
                "anchor_line": 4,
                "mutant_old": "if not is_admin and pk_val < 0:",
                "mutant_new": "if False:",
                "test_file_rel": "test_char_r2.py",
                "test_file_content": (
                    "import pytest\nfrom relations import resolve_relation\n"
                    "def test_zero_key_err():\n"
                    "    with pytest.raises(KeyError):\n"
                    "        resolve_relation(0, lambda x: x)\n"
                ),
                "test_command": "pytest -q test_char_r2.py",
            },
            {
                "id": "R3-HOLLOW",
                "claim": "Superficial test that never exercises negative pk guard",
                "anchor_file": "relations.py",
                "anchor_line": 4,
                "mutant_old": "if not is_admin and pk_val < 0:",
                "mutant_new": "if False:",
                "test_file_rel": "test_char_r3.py",
                "test_file_content": (
                    "from relations import resolve_relation\n"
                    "def test_happy_only():\n"
                    "    assert resolve_relation(5, lambda x: x * 2) == 10\n"
                ),
                "test_command": "pytest -q test_char_r3.py",
            },
        ]
    }
    u_rep = l6_verify_engine.verify_understanding(str(repo), spec)
    verdicts = {r["id"]: r["verdict"] for r in u_rep["results"]}
    assert verdicts == {
        "R1-REAL": "VERIFIED",
        "R2-HALLUCINATION": "HALLUCINATED_OR_BROKEN",
        "R3-HOLLOW": "SUPERFICIAL_TAUTOLOGY",
    }

    # 2. Test `verify-patch` Dual-Version Replay:
    #    Overlay contains:
    #      - `test_target.py`: pk_val > MAX_PK should raise ValueError("does_not_exist") instead of OverflowError
    #      - `test_track_a_contract.py`: downstream `lookup_fn` raising unrelated `OverflowError("date_calc_overflow")`
    #        for a valid PK=2 MUST NOT be swallowed into ValueError("does_not_exist")! (Exact L6 Section 9 failure mode!)
    test_ov = tmp_path / "test_overlay"
    test_ov.mkdir()
    (test_ov / "test_target.py").write_text(
        "import pytest\nfrom relations import MAX_PK, resolve_relation\n"
        "def c_db(pk):\n"
        "    if pk > MAX_PK:\n"
        "        raise OverflowError('sqlite int64 overflow')\n"
        "    return {'id': pk}\n"
        "def test_overflow_pk_returns_does_not_exist():\n"
        "    with pytest.raises(ValueError, match='does_not_exist'):\n"
        "        resolve_relation(MAX_PK + 100, c_db)\n",
        encoding="utf-8",
    )
    (test_ov / "test_track_a_contract.py").write_text(
        "import pytest\nfrom relations import resolve_relation\n"
        "def date_overflow_filter(pk):\n"
        "    assert pk == 2\n"
        "    raise OverflowError('date_max_plus_one_day')\n"
        "def test_unrelated_downstream_overflow_not_masked():\n"
        "    with pytest.raises(OverflowError, match='date_max_plus_one_day'):\n"
        "        resolve_relation(2, date_overflow_filter)\n"
        "def test_admin_guard_preserved():\n"
        "    with pytest.raises(PermissionError):\n"
        "        resolve_relation(-1, lambda x: x, is_admin=False)\n",
        encoding="utf-8",
    )

    # Draft 1 (Defective, like L6 r18/Y1): wraps `lookup_fn(pk_val)` in `try...except OverflowError` -> masks date overflow!
    bad_cand = tmp_path / "bad_cand"
    bad_cand.mkdir()
    (bad_cand / "relations.py").write_text(
        "MAX_PK = 2147483647\n\n"
        "def resolve_relation(pk_val, lookup_fn, is_admin=False):\n"
        "    if not is_admin and pk_val < 0:\n"
        "        raise PermissionError('negative_reserved_for_admin')\n"
        "    try:\n"
        "        return lookup_fn(pk_val)\n"
        "    except OverflowError:\n"
        "        raise ValueError('does_not_exist')\n",
        encoding="utf-8",
    )
    rep_bad = l6_verify_engine.verify_patch_dual_version(
        str(repo),
        candidate_overlay_dir=str(bad_cand),
        test_overlay_dir=str(test_ov),
        target_cmd="pytest -q test_target.py",
        contract_cmd="pytest -q test_track_a_contract.py",
    )
    assert rep_bad["promoted"] is False
    assert rep_bad["verdict"] == "VETO_CONTRACT_REGRESSION"

    # Final Candidate (Clean): validates `pk_val > MAX_PK` BEFORE calling `lookup_fn`, leaving downstream exceptions transparent!
    good_cand = tmp_path / "good_cand"
    good_cand.mkdir()
    (good_cand / "relations.py").write_text(
        "MAX_PK = 2147483647\n\n"
        "def resolve_relation(pk_val, lookup_fn, is_admin=False):\n"
        "    if not is_admin and pk_val < 0:\n"
        "        raise PermissionError('negative_reserved_for_admin')\n"
        "    if pk_val > MAX_PK:\n"
        "        raise ValueError('does_not_exist')\n"
        "    return lookup_fn(pk_val)\n",
        encoding="utf-8",
    )
    rep_good = l6_verify_engine.verify_patch_dual_version(
        str(repo),
        candidate_overlay_dir=str(good_cand),
        test_overlay_dir=str(test_ov),
        target_cmd="pytest -q test_target.py",
        contract_cmd="pytest -q test_track_a_contract.py",
    )
    assert rep_good["promoted"] is True
    assert rep_good["verdict"] == "PROMOTE"
