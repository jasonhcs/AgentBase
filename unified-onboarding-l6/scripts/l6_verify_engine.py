#!/usr/bin/env python3
"""Stage 3: L6 Executable Understanding Self-Verifier & Dual-Version Code-Change Verifier.

Two deterministic engines operating exclusively inside isolated `$TMPDIR` disposable workspaces
(zero mutation of source repositories, zero secret exposure):

1. `verify-understanding`: Answer-Key-Free Behavioral Understanding Proof
   - Given a list of claimed business rules (`understanding_spec.json`), each carrying:
       `id`, `claim`, `anchor_file`, `anchor_line`, `mutant_old`, `mutant_new`,
       `test_command`, and optional `test_file_rel` + `test_file_content`.
   - Step A (`Original-Green`): Runs `test_command` on the unmodified copy -> proves no hallucination.
   - Step B (`Anchor-Mutant-Red`): Mutates `mutant_old -> mutant_new` at `anchor_file:anchor_line`
     (within ±6 lines) and re-runs `test_command` -> MUST FAIL! If it stays green, flags
     `SUPERFICIAL_TAUTOLOGY` (catching hollow assertions that don't actually test the rule).

2. `verify-patch`: L6 Dual-Track, Dual-Version Isolated Code-Change Verification
   - Materializes TWO clean `$TMPDIR` trees (`parent` and `candidate`).
   - Enforces `--prod-only-patch` (rejects candidate diffs/overlays that tamper with test files).
   - Overlays the exact same Track A (pre-patch blind contract: delegation, unrelated error
     transparency, concurrency latch) + Track B (patch-aware differential) test files onto BOTH trees.
   - Verifies:
       * `target_cmd`: `FAIL` on `parent` (when `--expect-parent-target-fail` is set) -> `PASS` on `candidate` (`F -> P`);
       * `contract_cmd`: `PASS` on `parent` -> `PASS` on `candidate` (`P -> P`);
       * `gate_cmd`: `PASS` on `candidate` (architectural DAG, static parity, cross-repo `N / N-1`).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from snapshot_quarantine import DEFAULT_NOISE_DIRS, is_secret_name  # noqa: E402

TEST_FILE_RE = re.compile(
    r"(?:_test\.go|\.(?:test|spec)\.(?:ts|tsx|js|jsx|mjs|cjs)|(?:^|/)test_[^/]+\.py|_test\.py|/__tests__/)$"
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_test_path(rel_path: str) -> bool:
    norm = rel_path.replace(os.sep, "/")
    if "/__tests__/" in norm:
        return True
    return bool(
        re.search(r"(_test\.go|\.(?:test|spec)\.(?:ts|tsx|js|jsx|mjs|cjs)|(?:^|/)test_[^/]+\.py|_test\.py)$", norm)
    )


def copy_clean_sandbox(src_dir: str, dst_dir: str, link_node_modules: str | None = None) -> int:
    """Copy clean source files into a brand-new disposable sandbox directory (atomic no-clobber)."""
    src_abs = os.path.realpath(os.path.abspath(src_dir))
    os.mkdir(dst_dir, 0o755)
    copied = 0
    for root, dirs, files in os.walk(src_abs, followlinks=False):
        rel_d = os.path.relpath(root, src_abs)
        rel_d = "" if rel_d == "." else rel_d.replace(os.sep, "/")
        dirs[:] = [
            d for d in sorted(dirs)
            if d not in DEFAULT_NOISE_DIRS
            and not (rel_d.endswith("static/team_agent_context") and d in ("ue", "godot"))
        ]
        for fn in sorted(files):
            rel = f"{rel_d}/{fn}".lstrip("/")
            if is_secret_name(rel):
                continue
            full_s = os.path.join(root, fn)
            if os.path.islink(full_s) or not os.path.isfile(full_s):
                continue
            out_f = os.path.join(dst_dir, rel)
            os.makedirs(os.path.dirname(out_f), exist_ok=True)
            shutil.copy2(full_s, out_f)
            copied += 1

    if link_node_modules and os.path.isdir(link_node_modules):
        nm_dst = os.path.join(dst_dir, "node_modules")
        if not os.path.exists(nm_dst):
            os.symlink(os.path.abspath(link_node_modules), nm_dst)
    return copied


def run_shell(cmd: str, cwd: str, timeout_sec: int = 180) -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        res = subprocess.run(
            ["bash", "-lc", cmd],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        dt = round(time.monotonic() - t0, 3)
        combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
        return {
            "command": cmd,
            "exit_code": res.returncode,
            "passed": res.returncode == 0,
            "duration_sec": dt,
            "output_sha256": sha256_bytes(combined.encode("utf-8")),
            "output_tail": combined[-2500:],
        }
    except subprocess.TimeoutExpired as exc:
        dt = round(time.monotonic() - t0, 3)
        return {
            "command": cmd,
            "exit_code": 124,
            "passed": False,
            "duration_sec": dt,
            "output_sha256": sha256_bytes(str(exc).encode("utf-8")),
            "output_tail": f"TIMEOUT after {timeout_sec}s",
        }


def verify_understanding(
    repo_dir: str,
    spec_data: dict[str, Any],
    *,
    link_node_modules: str | None = None,
    timeout_sec: int = 120,
) -> dict[str, Any]:
    sandbox = os.path.join(tempfile.gettempdir(), f"agentbase_l6_understand_{uuid.uuid4().hex[:10]}")
    results: list[dict[str, Any]] = []
    try:
        copied = copy_clean_sandbox(repo_dir, sandbox, link_node_modules=link_node_modules)
        for rule in spec_data.get("rules", []):
            rid = rule["id"]
            claim = rule["claim"]
            anc_file = rule["anchor_file"]
            anc_line = int(rule["anchor_line"])
            m_old = rule["mutant_old"]
            m_new = rule["mutant_new"]
            t_cmd = rule["test_command"]
            tf_rel = rule.get("test_file_rel")
            tf_content = rule.get("test_file_content")

            created_tf: str | None = None
            prev_tf_bytes: bytes | None = None
            if tf_rel and tf_content is not None:
                tf_abs = os.path.join(sandbox, tf_rel)
                if os.path.isfile(tf_abs):
                    prev_tf_bytes = open(tf_abs, "rb").read()
                os.makedirs(os.path.dirname(tf_abs), exist_ok=True)
                with open(tf_abs, "w", encoding="utf-8") as fh:
                    fh.write(tf_content)
                created_tf = tf_abs

            anc_abs = os.path.join(sandbox, anc_file)
            try:
                if not os.path.isfile(anc_abs):
                    results.append({
                        "id": rid,
                        "claim": claim,
                        "verdict": "INVALID_ANCHOR",
                        "reason": f"Anchor file not found: {anc_file}",
                    })
                    continue

                orig_bytes = open(anc_abs, "rb").read()
                orig_lines = orig_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
                win_s = max(0, anc_line - 1 - 6)
                win_e = min(len(orig_lines), anc_line + 6)
                win_txt = "".join(orig_lines[win_s:win_e])

                if m_old not in win_txt:
                    results.append({
                        "id": rid,
                        "claim": claim,
                        "verdict": "INVALID_ANCHOR",
                        "reason": f"`{m_old}` not found near {anc_file}:{anc_line} (checked lines {win_s + 1}..{win_e})",
                    })
                    continue

                # Step A: Original-Green check
                orig_run = run_shell(t_cmd, sandbox, timeout_sec=timeout_sec)
                if not orig_run["passed"]:
                    results.append({
                        "id": rid,
                        "claim": claim,
                        "verdict": "HALLUCINATED_OR_BROKEN",
                        "original_run": orig_run,
                        "mutant_run": None,
                    })
                    continue

                # Step B: Single-point Anchor-Mutant-Red check
                mut_win = win_txt.replace(m_old, m_new, 1)
                mut_full = "".join(orig_lines[:win_s]) + mut_win + "".join(orig_lines[win_e:])
                try:
                    with open(anc_abs, "wb") as fh:
                        fh.write(mut_full.encode("utf-8"))
                    mut_run = run_shell(t_cmd, sandbox, timeout_sec=timeout_sec)
                finally:
                    with open(anc_abs, "wb") as fh:
                        fh.write(orig_bytes)

                mutant_killed = not mut_run["passed"]
                verdict = "VERIFIED" if mutant_killed else "SUPERFICIAL_TAUTOLOGY"
                results.append({
                    "id": rid,
                    "claim": claim,
                    "anchor": f"{anc_file}:{anc_line}",
                    "verdict": verdict,
                    "original_pass": True,
                    "mutant_killed": mutant_killed,
                    "original_run": orig_run,
                    "mutant_run": mut_run,
                })
            finally:
                if created_tf:
                    if prev_tf_bytes is not None:
                        with open(created_tf, "wb") as fh:
                            fh.write(prev_tf_bytes)
                    elif os.path.exists(created_tf):
                        os.remove(created_tf)

        verified_cnt = sum(1 for r in results if r["verdict"] == "VERIFIED")
        return {
            "engine": "l6_verify_understanding_v4",
            "repo": os.path.abspath(repo_dir),
            "sandbox_files_copied": copied,
            "total_rules": len(results),
            "verified_rules": verified_cnt,
            "unverified_or_rejected_rules": len(results) - verified_cnt,
            "all_verified": verified_cnt == len(results) and len(results) > 0,
            "results": results,
        }
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def _apply_overlay(src_overlay: str, dst_tree: str) -> list[str]:
    touched: list[str] = []
    ov_abs = os.path.abspath(src_overlay)
    for r, _, fns in os.walk(ov_abs):
        for fn in sorted(fns):
            full = os.path.join(r, fn)
            rel = os.path.relpath(full, ov_abs).replace(os.sep, "/")
            out_f = os.path.join(dst_tree, rel)
            os.makedirs(os.path.dirname(out_f), exist_ok=True)
            shutil.copy2(full, out_f)
            touched.append(rel)
    return touched


def _parse_patch_paths(patch_text: str) -> list[str]:
    paths: set[str] = set()
    for m in re.finditer(r"^\+\+\+\s+(?:b/)?([^\t\n]+)", patch_text, re.M):
        p = m.group(1).strip()
        if p != "/dev/null":
            paths.add(p)
    return sorted(paths)


def verify_patch_dual_version(
    repo_dir: str,
    *,
    patch_file: str | None = None,
    candidate_overlay_dir: str | None = None,
    test_overlay_dir: str | None = None,
    target_cmd: str,
    contract_cmd: str,
    gate_cmd: str | None = None,
    prod_only_patch: bool = True,
    expect_parent_target_fail: bool = True,
    link_node_modules: str | None = None,
    timeout_sec: int = 180,
) -> dict[str, Any]:
    if not patch_file and not candidate_overlay_dir:
        raise ValueError("Must specify either --patch or --candidate-overlay-dir")

    run_uid = uuid.uuid4().hex[:10]
    parent_tree = os.path.join(tempfile.gettempdir(), f"agentbase_l6_parent_{run_uid}")
    cand_tree = os.path.join(tempfile.gettempdir(), f"agentbase_l6_cand_{run_uid}")

    try:
        copy_clean_sandbox(repo_dir, parent_tree, link_node_modules=link_node_modules)
        copy_clean_sandbox(repo_dir, cand_tree, link_node_modules=link_node_modules)

        touched_prod_files: list[str] = []
        patch_sha = ""
        if patch_file:
            p_bytes = open(patch_file, "rb").read()
            patch_sha = sha256_bytes(p_bytes)
            p_text = p_bytes.decode("utf-8", errors="replace")
            touched_prod_files = _parse_patch_paths(p_text)
            if prod_only_patch:
                bad_test_edits = [p for p in touched_prod_files if is_test_path(p)]
                if bad_test_edits:
                    return {
                        "engine": "l6_verify_patch_v4",
                        "verdict": "VETO_PATCH_MODIFIED_TESTS",
                        "promoted": False,
                        "reason": f"Candidate patch modified test files under --prod-only-patch: {bad_test_edits}",
                        "patch_sha256": patch_sha,
                    }
            ap_res = subprocess.run(
                ["patch", "-p1", "--forward", "--batch", "-i", os.path.abspath(patch_file)],
                cwd=cand_tree,
                capture_output=True,
                text=True,
            )
            if ap_res.returncode != 0:
                return {
                    "engine": "l6_verify_patch_v4",
                    "verdict": "VETO_PATCH_APPLY_FAILED",
                    "promoted": False,
                    "reason": (ap_res.stdout + "\n" + ap_res.stderr).strip(),
                    "patch_sha256": patch_sha,
                }

        if candidate_overlay_dir:
            ov_files = _apply_overlay(candidate_overlay_dir, cand_tree)
            touched_prod_files.extend(ov_files)
            h = hashlib.sha256()
            for rel in sorted(ov_files):
                h.update(rel.encode("utf-8") + b"\0" + open(os.path.join(cand_tree, rel), "rb").read())
            patch_sha = h.hexdigest()
            if prod_only_patch:
                bad_test_edits = [p for p in ov_files if is_test_path(p)]
                if bad_test_edits:
                    return {
                        "engine": "l6_verify_patch_v4",
                        "verdict": "VETO_PATCH_MODIFIED_TESTS",
                        "promoted": False,
                        "reason": f"Candidate overlay modified test files under --prod-only-patch: {bad_test_edits}",
                        "patch_sha256": patch_sha,
                    }

        overlay_tests: list[str] = []
        test_overlay_sha = ""
        if test_overlay_dir:
            overlay_tests = _apply_overlay(test_overlay_dir, parent_tree)
            _apply_overlay(test_overlay_dir, cand_tree)
            th = hashlib.sha256()
            for rel in sorted(overlay_tests):
                th.update(rel.encode("utf-8") + b"\0" + open(os.path.join(parent_tree, rel), "rb").read())
            test_overlay_sha = th.hexdigest()

        # Execute identical target & contract checks on BOTH parent and candidate isolated trees
        parent_target = run_shell(target_cmd, parent_tree, timeout_sec=timeout_sec)
        cand_target = run_shell(target_cmd, cand_tree, timeout_sec=timeout_sec)

        parent_contract = run_shell(contract_cmd, parent_tree, timeout_sec=timeout_sec)
        cand_contract = run_shell(contract_cmd, cand_tree, timeout_sec=timeout_sec)

        gate_run: dict[str, Any] | None = None
        if gate_cmd:
            expanded_gate = gate_cmd.replace("{PARENT}", parent_tree).replace("{CANDIDATE}", cand_tree)
            gate_run = run_shell(expanded_gate, cand_tree, timeout_sec=timeout_sec)

        # Deterministic L6 Verdict Order
        if expect_parent_target_fail and parent_target["passed"]:
            verdict = "VETO_TARGET_NOT_REPRODUCED_ON_PARENT"
            promoted = False
        elif not cand_target["passed"]:
            verdict = "VETO_TARGET_FIX_FAILED"
            promoted = False
        elif not parent_contract["passed"]:
            verdict = "VETO_INVALID_CONTRACT_SUITE_ON_PARENT"
            promoted = False
        elif not cand_contract["passed"]:
            verdict = "VETO_CONTRACT_REGRESSION"
            promoted = False
        elif gate_run is not None and not gate_run["passed"]:
            verdict = "VETO_ARCHITECTURE_OR_CROSS_REPO_GATE_FAILED"
            promoted = False
        else:
            verdict = "PROMOTE"
            promoted = True

        return {
            "engine": "l6_verify_patch_v4",
            "verdict": verdict,
            "promoted": promoted,
            "patch_sha256": patch_sha,
            "test_overlay_sha256": test_overlay_sha,
            "touched_production_files": sorted(set(touched_prod_files)),
            "overlay_test_files": overlay_tests,
            "matrix": {
                "target_fix_F_to_P": {
                    "parent_passed": parent_target["passed"],
                    "candidate_passed": cand_target["passed"],
                },
                "contracts_P_to_P": {
                    "parent_passed": parent_contract["passed"],
                    "candidate_passed": cand_contract["passed"],
                },
                "architecture_and_n_minus_1_gate": (
                    {"candidate_passed": gate_run["passed"]} if gate_run is not None else None
                ),
            },
            "runs": {
                "parent_target": parent_target,
                "candidate_target": cand_target,
                "parent_contract": parent_contract,
                "candidate_contract": cand_contract,
                "candidate_gate": gate_run,
            },
        }
    finally:
        shutil.rmtree(parent_tree, ignore_errors=True)
        shutil.rmtree(cand_tree, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="L6 Understanding Self-Verifier & Dual-Version Patch Verifier")
    sub = ap.add_subparsers(dest="subcmd", required=True)

    p_u = sub.add_parser("verify-understanding", help="Run Original-Green + Anchor-Mutant-Red self-verification")
    p_u.add_argument("--repo", required=True)
    p_u.add_argument("--spec", required=True, help="JSON file defining business rules & anchor mutants")
    p_u.add_argument("--link-node-modules", default=None)
    p_u.add_argument("--timeout", type=int, default=120)
    p_u.add_argument("--json-out", default=None)

    p_p = sub.add_parser("verify-patch", help="Run L6 Parent vs Candidate dual-version isolated replay")
    p_p.add_argument("--repo", required=True)
    p_p.add_argument("--patch", default=None, help="Unified diff patch file")
    p_p.add_argument("--candidate-overlay-dir", default=None, help="Alternative directory of modified production files")
    p_p.add_argument("--test-overlay-dir", default=None, help="Directory of Track A + Track B test files applied to both versions")
    p_p.add_argument("--target-cmd", required=True, help="Target defect/feature check command")
    p_p.add_argument("--contract-cmd", required=True, help="Track A + Track B contract preservation command")
    p_p.add_argument("--gate-cmd", default=None, help="Optional static/arch/N-1 gate command ({PARENT} & {CANDIDATE} supported)")
    p_p.add_argument("--prod-only-patch", action="store_true", default=True)
    p_p.add_argument("--allow-test-edits-in-patch", action="store_true")
    p_p.add_argument("--allow-parent-target-pass", action="store_true", help="For pure refactor parity where parent also passes target")
    p_p.add_argument("--link-node-modules", default=None)
    p_p.add_argument("--timeout", type=int, default=180)
    p_p.add_argument("--json-out", default=None)

    args = ap.parse_args(argv)

    if args.subcmd == "verify-understanding":
        spec = json.loads(open(args.spec, encoding="utf-8").read())
        rep = verify_understanding(
            args.repo, spec, link_node_modules=args.link_node_modules, timeout_sec=args.timeout
        )
        ok = bool(rep["all_verified"])
    else:
        rep = verify_patch_dual_version(
            args.repo,
            patch_file=args.patch,
            candidate_overlay_dir=args.candidate_overlay_dir,
            test_overlay_dir=args.test_overlay_dir,
            target_cmd=args.target_cmd,
            contract_cmd=args.contract_cmd,
            gate_cmd=args.gate_cmd,
            prod_only_patch=not args.allow_test_edits_in_patch,
            expect_parent_target_fail=not args.allow_parent_target_pass,
            link_node_modules=args.link_node_modules,
            timeout_sec=args.timeout,
        )
        ok = bool(rep["promoted"])

    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=2)

    print(json.dumps({k: v for k, v in rep.items() if k != "runs"}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
