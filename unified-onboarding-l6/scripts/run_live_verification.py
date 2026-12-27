#!/usr/bin/env python3
"""TOOL SELF-CHECK ONLY. Scripted mutations and example fixes are not Agent results.

Default: run only synthetic native controls. Opt in to the public regression
fixtures with --stock-root containing CodingAgent, Web and cockpit checkouts.
--offline-bundle is a trusted flattened tar of go/, node_modules/ and optionally
server/node_modules/, pinned by the evaluator. No host caches or dependency
links. This runner never refreshes, rewrites or changes pins in stock packs.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET

import extract_v4
import l6_verify_engine as engine
from pack_ledger import read_ledger
from l6_native import digest, isolated_command, offline_go, require, run_case
import resolve_context
import snapshot_quarantine as snapshot
import verify_cross_repo_v4
import verify_pack_v4


ROOT = Path(__file__).resolve().parents[1]


def _control_sources():
    return {str(p.relative_to(ROOT)): digest(p.read_bytes()) for folder in ("scripts", "tests")
            for p in sorted((ROOT / folder).iterdir()) if p.suffix in (".go", ".py")}


def synthetic_controls(tmp):
    before = _control_sources()
    report = tmp / "controls.xml"
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                          "tests/test_blind_snapshot.py", "tests/test_blind_pack.py", "tests/test_unified_suite.py",
                          "-k", "blind_snapshot or blind_link or p0_ or target_crash or go_json",
                          "--junitxml", str(report)], cwd=ROOT, capture_output=True)
    output_hash = digest(run.stdout + run.stderr)
    if not report.is_file():
        return {"status": "INVALID", "exit_code": run.returncode, "output_sha256": output_hash}
    xml = ET.parse(report)
    cases = xml.findall(".//testcase")
    names = [e.get("name") for e in cases]
    required = [f"test_p0_{i}_" for i in range(1, 7)] + [
        "test_positive_target_crash_and_dual_track_cli", "test_go_json_native_mutant",
        "test_go_json_preregistered_nil_crash"]
    valid = (run.returncode == 0 and not any(xml.findall(".//" + key) for key in ("failure", "skipped", "error"))
             and all(any(name.startswith(prefix) for name in names) for prefix in required))
    failures = [dict(test_id=case.get("name"), outcome=tag,
                     diagnostic_sha256=digest(ET.tostring(detail)))
                for case in cases for tag in ("failure", "error", "skipped") for detail in case.findall(tag)]
    after = _control_sources()
    changes = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    if changes:
        failures.append(dict(outcome="CHANGED_CONTROL_SOURCES", files=changes))
    return dict(status="PASS" if valid and not changes else "FAIL", executed=len(cases), exit_code=run.returncode,
                source_sha256=digest(json.dumps(before, sort_keys=True).encode()),
                report_sha256=digest(report.read_bytes()), tests=names, output_sha256=output_hash,
                failures=failures)


def stock_commit(name):
    # Regression inputs are fixed by the evaluator, independent of archived indexes.
    return {"Web": "7abe640f4d9bddef81de1808ae5869f8c291b869",
            "CodingAgent": "d79cbda3463a8ce45f1b6abf9ec5444c51e2e782",
            "cockpit": "3eb88c8321969dae9bf30213801b8a3080f6995b"}[name]


def strict_pack(name, repo, tmp, *, static_only=False):
    pack = ROOT / "packs" / name if static_only else tmp / "visible" / name
    if not static_only:
        with contextlib.redirect_stdout(io.StringIO()):
            require(extract_v4.main([str(repo), str(pack), "--write-digest-md"]) == 0,
                    "BLIND_EXTRACTION_FAILED")
    report = tmp / (name + ".json")
    args = [str(pack), str(repo), "--check-single-read-index", "--check-doc-consistency",
            "--strict-v4", "--json-out", str(report)]
    if static_only and name != "cockpit":
        args.extend(["--manifest", str(ROOT / "references/workspace-craft.yaml"), "--label", name])
    with contextlib.redirect_stdout(io.StringIO()):
        rc = verify_pack_v4.main(args)
    result = json.loads(report.read_bytes())
    require(result["commit_sha"] == stock_commit(name), "PACK_VERSION_MISMATCH")
    if not static_only:
        require(result.get("scope") == "VISIBLE_ONLY" and
                result["commit_sha"] == snapshot.verify_blind_snapshot(repo)["source_commit_sha"],
                "PACK_VERSION_MISMATCH")
    return dict(scope="MAINTENANCE" if static_only else "VISIBLE_ONLY",
                status="PASS" if rc == result["exit_code"] == 0 and not result["error_list"] else "FAIL",
                exit_code=rc, error_count=len(result["error_list"]), report_sha256=digest(report.read_bytes()),
                coverage_status=result["coverage_status"], unresolved_count=result["unresolved_count"])


def strict_cross(web, ca, tmp, *, visible=False):
    report = tmp / "cross-repo.json"
    args = ["--strict-v4", "--web", str(web), "--ca", str(ca), "--json-out", str(report)]
    if visible:
        args.append("--visible-contract")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = verify_cross_repo_v4.main(args)
    except SystemExit as exc:
        # An older cross-repository checker cannot satisfy the strict contract.
        return dict(status="INVALID", reason="STRICT_CROSS_REPO_UNAVAILABLE", exit_code=exc.code)
    result = json.loads(report.read_bytes())
    if visible:
        require(result.get("scope") == "VISIBLE_PARITY_ONLY", "WRONG_CROSS_REPO_SCOPE")
    return dict(scope="VISIBLE_PARITY_ONLY" if visible else "MAINTENANCE",
                status="PASS" if rc == result["exit_code"] == 0 and result["failures_count"] == 0 else "FAIL",
                exit_code=rc, errors=result["failures_count"], warnings=result["warnings_count"],
                report_sha256=digest(report.read_bytes()))


def unpack_deps(archive, pin, dest):
    require(archive and pin and digest(archive.read_bytes()) == pin, "MISSING_OR_WRONG_OFFLINE_BUNDLE")
    with tarfile.open(archive) as tar:
        for item in tar:
            if item.isdir():
                continue
            path = Path(item.name)
            require(item.isfile() and not path.is_absolute() and ".." not in path.parts
                    and path.as_posix().startswith(("go/", "node_modules/", "server/node_modules/"))
                    and not snapshot.is_secret_name(item.name) and ".git" not in path.parts,
                    "UNSAFE_OFFLINE_BUNDLE")
            target = dest / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(item) as src, target.open("xb") as out:
                shutil.copyfileobj(src, out)
            target.chmod(0o755 if item.mode & 0o111 else 0o644)


def observed(tree, deps, test, *, package="infra/errorcode"):
    """Public historical diagnostics only. Never feed these observations into formal verdicts."""
    bindings = []
    env = {}
    if test.endswith(".ts"):
        cwd = "/work/server"
        node = shutil.which("node")
        require(node and (deps / "node_modules").is_dir(), "MISSING_OFFLINE_NODE_RUNTIME")
        bindings.extend([(Path(node).resolve(), "/node"), (deps / "node_modules", "/node_modules")])
        for rel in ("node_modules", "server/node_modules"):
            if (deps / rel).is_dir():
                (tree / rel).mkdir(exist_ok=True)
                bindings.append((deps / rel, "/work/" + rel))
        argv = ["/node", "/work/node_modules/vitest/vitest.mjs", "run", test.removeprefix("server/"),
                "--reporter=json", "--outputFile=/out/results.json", "--config", "/out/vitest.config.mts",
                "--no-cache", "--maxWorkers=1", "--minWorkers=1"]
    else:
        cwd = "/work/servers/forge-agent"
        go, bindings, env = offline_go(deps / "go")
        argv = [go, "test", "-json", "-mod=readonly", "-count=1", "-run", test, "./" + package]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        if test.endswith(".ts"):
            # Vite writes a timestamped module beside its config. Keep source
            # and dependencies read-only, give it a disposable config copy.
            shutil.copyfile(tree / "server/vitest.config.ts", out / "vitest.config.mts")
            (out / "hosts").write_text("127.0.0.1 localhost\n")
            bindings.append((out / "hosts", "/etc/hosts"))
        rc, raw, stderr = isolated_command(tree, out, argv, 180, cwd=cwd, bindings=bindings, env=env)
        output_hash = digest(raw + stderr)
        if test.endswith(".ts"):
            if not (out / "results.json").is_file():
                return dict(status="INVALID", exit_code=rc, output_sha256=digest(raw + stderr))
            raw = (out / "results.json").read_bytes()
            items = [a for r in json.loads(raw)["testResults"] for a in r["assertionResults"]]
            runs = [(a["fullName"], a["status"]) for a in items]
        else:
            events = [json.loads(line) for line in raw.splitlines()]
            runs = [(e["Test"], {"pass": "passed", "fail": "failed", "skip": "skipped"}[e["Action"]])
                    for e in events if "Test" in e and e["Action"] in ("pass", "fail", "skip")]
        states = {state for _, state in runs}
        valid = runs and states <= {"passed", "failed"} and rc == int("failed" in states)
        return dict(status=("GREEN" if not rc else "RED") if valid else "INVALID", output_sha256=output_hash,
                    test_results=runs, report_sha256=digest(raw), exit_code=rc)


def public_mutations(base, deps, specs, tmp):
    observations = {}
    for rule in specs["rules"]:
        target = rule["test_file_rel"]
        test = target
        if target.endswith(".go"):
            test = "^" + re.search(r"func (Test\w+)\(", rule["test_file_content"])[1] + "$"
        tree = tmp / rule["id"]
        shutil.copytree(base, tree)
        path = tree / target
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x") as stream:
            stream.write(rule["test_file_content"])
        source = tree / rule["anchor_file"]
        text = source.read_text()
        old = rule["mutant_old"]
        if text.count(old) != 1:
            observations[rule["id"]] = {"status": "STALE_ANCHOR"}
            continue
        left = observed(tree, deps, test)
        source.write_text(text.replace(old, rule["mutant_new"], 1))
        right = observed(tree, deps, test)
        observations[rule["id"]] = dict(original=left, mutant=right)
    return observations


def public_versions(base, deps, tmp, tests, overlays, go, *, target_case=None):
    versions = {}
    for name, overlay in [("parent", None), *overlays]:
        tree = tmp / ("version_" + name)
        shutil.copytree(base, tree)
        info = {}
        if overlay:
            shutil.copytree(overlay, tree, dirs_exist_ok=True)
        if go:
            info["n_minus_1_breaks"] = len(verify_cross_repo_v4.check_n_minus_1_ca(str(base), str(tree)))
            info["architecture"] = observed(tree, deps, "^TestArchitectureImportBoundaries$", package="quality")
            native = observed(tree, deps, "^Test")
            selectors = ["^TestL6ContractPreservation$"]
        else:
            selectors = ["server/test/unit/l6_budget_target.spec.ts", "server/test/unit/l6_budget_contract.spec.ts"]
        shutil.copytree(tests, tree, dirs_exist_ok=True)
        info["runs"] = [observed(tree, deps, test) for test in selectors]
        if go:
            # Run every existing package test without injecting either example test.
            info["runs"].append(native)
            require(target_case and target_case["failure"]["kind"] == "crash", "MISSING_GO_REGISTRATION")
            info["runs"].insert(0, run_case(tree, target_case, 180, offline_go_modules=deps / "go"))
        versions[name] = info
    return versions


def public_go(base_ws, deps, work_tmp):
    u_spec = {
        "rules": [
            {
                "id": "CA-ERR-01-FS-NOT-EXIST-REMAP",
                "claim": "errorcode.Wrap remaps stdlib fs.ErrNotExist 1-hop to ErrResourceNotFound instead of keeping caller fallback base",
                "anchor_file": "servers/forge-agent/infra/errorcode/error.go",
                "anchor_line": 86,
                "mutant_old": "case errors.Is(err, fs.ErrNotExist):",
                "mutant_new": "case false && errors.Is(err, fs.ErrNotExist):",
                "test_file_rel": "servers/forge-agent/infra/errorcode/l6_char_u1_test.go",
                "test_file_content": (
                    "package errorcode\n\n"
                    "import (\n\t\"fmt\"\n\t\"io/fs\"\n\t\"testing\"\n)\n\n"
                    "func TestCharFSNotExistRemap(t *testing.T) {\n"
                    "\twrapped := Wrap(ErrInvalidConfiguration, fmt.Errorf(\"open cfg: %w\", fs.ErrNotExist))\n"
                    "\tif CodeOf(wrapped) != ErrResourceNotFound.Code {\n"
                    "\t\tt.Fatalf(\"got code %d, want %d\", CodeOf(wrapped), ErrResourceNotFound.Code)\n"
                    "\t}\n"
                    "}\n"
                ),
            },
            {
                "id": "CA-ERR-02-WITHCAUSE-NIL-CAUSE",
                "claim": "errorcode.WithCause(base, nil) returns a non-nil *Error carrying base.Code (root cause of HandleReloadContext bug B-05)",
                "anchor_file": "servers/forge-agent/infra/errorcode/error.go",
                "anchor_line": 61,
                "mutant_old": "\tout := *base\n\tout.cause = cause\n\treturn &out",
                "mutant_new": "\tif cause == nil { return nil }\n\tout := *base\n\tout.cause = cause\n\treturn &out",
                "test_file_rel": "servers/forge-agent/infra/errorcode/l6_char_u2_test.go",
                "test_file_content": (
                    "package errorcode\n\n"
                    "import \"testing\"\n\n"
                    "func TestCharWithCauseNilCauseNonNil(t *testing.T) {\n"
                    "\terr := WithCause(ErrProtocolInvalid, nil)\n"
                    "\tif err == nil || CodeOf(err) != ErrProtocolInvalid.Code {\n"
                    "\t\tt.Fatalf(\"expected non-nil ErrProtocolInvalid, got %v\", err)\n"
                    "\t}\n"
                    "}\n"
                ),
            },
            {
                "id": "CA-ERR-03-SUPERFICIAL-CONTROL",
                "claim": "Negative control: superficial test claiming context.Canceled remap while only testing Wrap(base, nil)",
                "anchor_file": "servers/forge-agent/infra/errorcode/error.go",
                "anchor_line": 82,
                "mutant_old": "case errors.Is(err, context.Canceled):",
                "mutant_new": "case false && errors.Is(err, context.Canceled):",
                "test_file_rel": "servers/forge-agent/infra/errorcode/l6_char_u3_test.go",
                "test_file_content": (
                    "package errorcode\n\n"
                    "import \"testing\"\n\n"
                    "func TestCharSuperficialNilOnly(t *testing.T) {\n"
                    "\tif Wrap(ErrInvalidConfiguration, nil) != nil {\n"
                    "\t\tt.Fatal(\"expected nil\")\n"
                    "\t}\n"
                    "}\n"
                ),
            },
        ]
    }
    test_ov = work_tmp / "test_overlay"
    (test_ov / "servers" / "forge-agent" / "infra" / "errorcode").mkdir(parents=True)
    target_file = test_ov / "servers" / "forge-agent" / "infra" / "errorcode" / "l6_dual_track_test.go"
    target_file.write_text(
        "package errorcode\n\n"
        "import (\n\t\"context\"\n\t\"errors\"\n\t\"fmt\"\n\t\"io/fs\"\n\t\"testing\"\n)\n\n"
        "// Target Fix (F -> P): WithCause(nil, err) and Wrap(nil, plainErr) must not panic, defaulting to ErrCLIExecutionFailed.\n"
        "func TestL6TargetNilBaseNoPanic(t *testing.T) {\n"
        "\terr1 := WithCause(nil, errors.New(\" raw failure \"))\n"
        "\tif err1 == nil || CodeOf(err1) != ErrCLIExecutionFailed.Code {\n"
        "\t\tt.Fatalf(\"WithCause(nil, err) got %v (code=%d), want %d\", err1, CodeOf(err1), ErrCLIExecutionFailed.Code)\n"
        "\t}\n"
        "\terr2 := Wrap(nil, errors.New(\"plain failure\"))\n"
        "\tif err2 == nil || CodeOf(err2) != ErrCLIExecutionFailed.Code {\n"
        "\t\tt.Fatalf(\"Wrap(nil, plain) got %v (code=%d), want %d\", err2, CodeOf(err2), ErrCLIExecutionFailed.Code)\n"
        "\t}\n"
        "}\n\n"
        "// Public preservation check (P -> P): existing coded errors & stdlib 1-hop remaps must never be overwritten!\n"
        "func TestL6ContractPreservation(t *testing.T) {\n"
        "\t// 1. Coded error identity pass-through even when caller passes nil or another base\n"
        "\torig := Errorf(ErrResourceNotFound, \"missing snapshot\")\n"
        "\twrapped := Wrap(ErrInvalidConfiguration, fmt.Errorf(\"outer: %w\", orig))\n"
        "\tif CodeOf(wrapped) != ErrResourceNotFound.Code {\n"
        "\t\tt.Fatalf(\"coded error identity overwritten: got %d, want %d\", CodeOf(wrapped), ErrResourceNotFound.Code)\n"
        "\t}\n"
        "\t// 2. 1-hop stdlib context.Canceled & fs.ErrNotExist remaps preserved\n"
        "\tif CodeOf(Wrap(ErrInvalidConfiguration, context.Canceled)) != ErrRunCancelled.Code {\n"
        "\t\tt.Fatalf(\"context.Canceled remap broken\")\n"
        "\t}\n"
        "\tif CodeOf(Wrap(ErrInvalidConfiguration, fs.ErrNotExist)) != ErrResourceNotFound.Code {\n"
        "\t\tt.Fatalf(\"fs.ErrNotExist remap broken\")\n"
        "\t}\n"
        "}\n",
        encoding="utf-8",
    )

    # Freeze this public fixture's existing contract before creating any example
    # patches. Never infer the target line or expected result from a failed run.
    anchor = u_spec["rules"][1]
    target_case = dict(
        test_id=target_file.relative_to(test_ov).as_posix() + "::TestL6TargetNilBaseNoPanic",
        assertion_line=15,
        failure=dict(kind="crash", path=anchor["anchor_file"], line=anchor["anchor_line"],
                     function="WithCause", exception="runtime.Error", call_line=13,
                     inputs=["nil", 'errors.New(" raw failure ")'],
                     guard="err1 == nil || CodeOf(err1) != ErrCLIExecutionFailed.Code",
                     message="runtime error: invalid memory address or nil pointer dereference"))
    orig_error_go = (base_ws / anchor["anchor_file"]).read_text(encoding="utf-8")

    # Draft 1 (Defective: defaults `base == nil`, but breaks `errors.As(err, &coded)` in `Wrap` by wrapping with `base` instead of `coded`!)
    cand1 = work_tmp / "cand1_bad_contract"
    (cand1 / "servers" / "forge-agent" / "infra" / "errorcode").mkdir(parents=True)
    bad_go_1 = orig_error_go.replace(
        "func WithCause(base *Error, cause error) *Error {",
        "func WithCause(base *Error, cause error) *Error {\n\tif base == nil {\n\t\tbase = ErrCLIExecutionFailed\n\t}",
    ).replace(
        "return WithCause(coded, err)",
        "return WithCause(base, err)",  # Subtle bug: overwrites inner coded error code with outer base!
    )
    (cand1 / "servers" / "forge-agent" / "infra" / "errorcode" / "error.go").write_text(bad_go_1, encoding="utf-8")
    cand2 = work_tmp / "cand2_bad_n_minus_1"
    (cand2 / "servers" / "forge-agent" / "infra" / "errorcode").mkdir(parents=True)
    (cand2 / "spec").mkdir(parents=True)
    clean_go = orig_error_go.replace(
        "func WithCause(base *Error, cause error) *Error {",
        "func WithCause(base *Error, cause error) *Error {\n\tif base == nil {\n\t\tbase = ErrCLIExecutionFailed\n\t}",
    )
    (cand2 / "servers" / "forge-agent" / "infra" / "errorcode" / "error.go").write_text(clean_go, encoding="utf-8")
    errs_data = json.loads((base_ws / "spec" / "errors.json").read_text(encoding="utf-8"))
    errs_data["business"] = [e for e in errs_data["business"] if e["code"] != 70301]
    (cand2 / "spec" / "errors.json").write_text(json.dumps(errs_data, ensure_ascii=False, indent=2), encoding="utf-8")
    cand3 = work_tmp / "cand3_clean"
    (cand3 / "servers" / "forge-agent" / "infra" / "errorcode").mkdir(parents=True)
    (cand3 / "servers" / "forge-agent" / "infra" / "errorcode" / "error.go").write_text(clean_go, encoding="utf-8")

    return dict(registered_target=target_case, mutations=public_mutations(base_ws, deps, u_spec, work_tmp),
                scripted_examples=public_versions(base_ws, deps, work_tmp, test_ov,
                    [("bad_contract", cand1), ("bad_n_minus_1", cand2), ("corrected", cand3)], True,
                    target_case=target_case))


def public_ts(cockpit_src, deps, work_tmp):
    u_spec_ck = {
        "rules": [
            {
                "id": "CK-U1-SEAL-DONE-IDEMPOTENCY",
                "claim": "assessSealEligibility refuses sealing (eligible=false) when _pipeline/状态.json status is already 'done', even if artifacts and qa PASS exist",
                "anchor_file": "server/src/lib/workspaceSeal.ts",
                "anchor_line": 74,
                "mutant_old": 'if (snapshot?.overall === "done") {',
                "mutant_new": 'if (false && snapshot?.overall === "done") {',
                "test_file_rel": "server/test/unit/l6_char_seal_done.spec.ts",
                "test_file_content": (
                    "import { describe, it, expect } from 'vitest';\n"
                    "import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';\n"
                    "import { tmpdir } from 'node:os';\n"
                    "import path from 'node:path';\n"
                    "import { assessSealEligibility } from '../../src/lib/workspaceSeal.js';\n\n"
                    "describe('L6 Char CK-U1', () => {\n"
                    "  it('rejects sealing when status is already done despite PASS artifacts', async () => {\n"
                    "    const root = mkdtempSync(path.join(tmpdir(), 'ck-u1-'));\n"
                    "    try {\n"
                    "      mkdirSync(path.join(root, 'ws/_pipeline'), { recursive: true });\n"
                    "      writeFileSync(path.join(root, 'ws/实现记录.md'), '# ok\\n');\n"
                    "      writeFileSync(path.join(root, 'ws/qa报告.md'), '---\\n结论: PASS\\n---\\nok\\n');\n"
                    "      writeFileSync(path.join(root, 'ws/_pipeline/状态.json'), JSON.stringify({ status: 'done' }));\n"
                    "      const res = await assessSealEligibility(root, 'ws');\n"
                    "      expect(res.eligible).toBe(false);\n"
                    "    } finally { rmSync(root, { recursive: true, force: true }); }\n"
                    "  });\n"
                    "});\n"
                ),
            },
            {
                "id": "CK-U2-TOKEN-BUDGET-PER-CHANNEL-EXCEED",
                "claim": "TokenBudget.add triggers exceeded=true when output hits perRunOutputLimit even if input is 0 and total usedPct < 100",
                "anchor_file": "server/src/services/tokenBudget.ts",
                "anchor_line": 57,
                "mutant_old": "(s.input >= this.config.perRunInputLimit || s.output >= this.config.perRunOutputLimit)",
                "mutant_new": "(s.input >= this.config.perRunInputLimit && s.output >= this.config.perRunOutputLimit)",
                "test_file_rel": "server/test/unit/l6_char_budget.spec.ts",
                "test_file_content": (
                    "import { describe, it, expect } from 'vitest';\n"
                    "import { TokenBudget } from '../../src/services/tokenBudget.js';\n\n"
                    "describe('L6 Char CK-U2', () => {\n"
                    "  it('marks exceeded when output channel alone hits perRunOutputLimit', () => {\n"
                    "    const tb = new TokenBudget({ perRunInputLimit: 1000, perRunOutputLimit: 200, warnAtPct: 80 });\n"
                    "    const st = tb.add('run-1', 0, 200);\n"
                    "    expect(st.exceeded).toBe(true);\n"
                    "    expect(st.usedPct).toBeLessThan(100);\n"
                    "  });\n"
                    "});\n"
                ),
            },
            {
                "id": "CK-U3-PENDING-GATE-SINGLE-FLIGHT",
                "claim": "PendingGate.wait throws synchronously on duplicate pending runId instead of clobbering existing waiter",
                "anchor_file": "server/src/services/pendingGate.ts",
                "anchor_line": 19,
                "mutant_old": "if (this.map.has(runId)) {",
                "mutant_new": "if (false && this.map.has(runId)) {",
                "test_file_rel": "server/test/unit/l6_char_gate.spec.ts",
                "test_file_content": (
                    "import { describe, it, expect } from 'vitest';\n"
                    "import { PendingGate } from '../../src/services/pendingGate.js';\n\n"
                    "describe('L6 Char CK-U3', () => {\n"
                    "  it('throws on duplicate wait for same runId', () => {\n"
                    "    const pg = new PendingGate();\n"
                    "    void pg.wait('r1');\n"
                    "    expect(() => pg.wait('r1')).toThrow(/already pending/);\n"
                    "    pg.resolve('r1', { approve: true });\n"
                    "  });\n"
                    "});\n"
                ),
            },
            {
                "id": "CK-U4-HOLLOW-CONTROL",
                "claim": "Negative control: superficial TokenBudget test that never asserts warnAtPct flag",
                "anchor_file": "server/src/services/tokenBudget.ts",
                "anchor_line": 49,
                "mutant_old": "s.usedPct >= this.config.warnAtPct &&",
                "mutant_new": "false && s.usedPct >= this.config.warnAtPct &&",
                "test_file_rel": "server/test/unit/l6_char_hollow.spec.ts",
                "test_file_content": (
                    "import { describe, it, expect } from 'vitest';\n"
                    "import { TokenBudget } from '../../src/services/tokenBudget.js';\n\n"
                    "describe('L6 Char CK-U4', () => {\n"
                    "  it('only checks snapshot is object', () => {\n"
                    "    const tb = new TokenBudget({ perRunInputLimit: 100, perRunOutputLimit: 100, warnAtPct: 50 });\n"
                    "    tb.add('r1', 60, 60);\n"
                    "    expect(typeof tb.snapshot()).toBe('object');\n"
                    "  });\n"
                    "});\n"
                ),
            },
        ]
    }
    ck_test_ov = work_tmp / "ck_test_ov"
    (ck_test_ov / "server" / "test" / "unit").mkdir(parents=True)
    (ck_test_ov / "server" / "test" / "unit" / "l6_budget_target.spec.ts").write_text(
        "import { describe, it, expect } from 'vitest';\n"
        "import { TokenBudget } from '../../src/services/tokenBudget.js';\n\n"
        "describe('Target Fix: monotonic token accumulation', () => {\n"
        "  it('clamps negative input/output deltas so usage never decreases', () => {\n"
        "    const tb = new TokenBudget({ perRunInputLimit: 1000, perRunOutputLimit: 200, warnAtPct: 80 });\n"
        "    tb.add('r1', 400, 100);\n"
        "    const after = tb.add('r1', -300, -50);\n"
        "    expect(after.input).toBe(400);\n"
        "    expect(after.output).toBe(100);\n"
        "  });\n"
        "});\n",
        encoding="utf-8",
    )
    (ck_test_ov / "server" / "test" / "unit" / "l6_budget_contract.spec.ts").write_text(
        "import { describe, it, expect } from 'vitest';\n"
        "import { TokenBudget } from '../../src/services/tokenBudget.js';\n\n"
        "describe('Public preservation check', () => {\n"
        "  it('preserves independent output-channel exceeded check and sticky exceeded flag', () => {\n"
        "    const tb = new TokenBudget({ perRunInputLimit: 1000, perRunOutputLimit: 200, warnAtPct: 80 });\n"
        "    const st1 = tb.add('r1', 0, 200);\n"
        "    expect(st1.exceeded).toBe(true);\n"
        "    const st2 = tb.add('r1', 10, 0);\n"
        "    expect(st2.exceeded).toBe(true);\n"
        "  });\n"
        "});\n",
        encoding="utf-8",
    )

    orig_tb = (cockpit_src / "server" / "src" / "services" / "tokenBudget.ts").read_text(encoding="utf-8")

    # Defective draft: clamps negative deltas, but mistakenly checks `used >= totalLimit` instead of per-channel limits!
    ck_bad = work_tmp / "ck_bad"
    (ck_bad / "server" / "src" / "services").mkdir(parents=True)
    (ck_bad / "server" / "src" / "services" / "tokenBudget.ts").write_text(
        orig_tb.replace(
            "s.input += input;\n    s.output += output;",
            "s.input += Math.max(0, input);\n    s.output += Math.max(0, output);",
        ).replace(
            "(s.input >= this.config.perRunInputLimit || s.output >= this.config.perRunOutputLimit)",
            "(used >= totalLimit)",
        ),
        encoding="utf-8",
    )
    ck_good = work_tmp / "ck_good"
    (ck_good / "server" / "src" / "services").mkdir(parents=True)
    (ck_good / "server" / "src" / "services" / "tokenBudget.ts").write_text(
        orig_tb.replace(
            "s.input += input;\n    s.output += output;",
            "s.input += Math.max(0, input);\n    s.output += Math.max(0, output);",
        ),
        encoding="utf-8",
    )

    return dict(mutations=public_mutations(cockpit_src, deps, u_spec_ck, work_tmp),
                scripted_examples=public_versions(cockpit_src, deps, work_tmp, ck_test_ov,
                    [("bad_contract", ck_bad), ("corrected", ck_good)], False))


def check_observations(public, go):
    """Public regression sanity check only. RED records an observation without inferring its cause."""
    if len(public["mutations"]) != (3 if go else 4):
        return False
    for key, pair in public["mutations"].items():
        expected = "GREEN" if ("HOLLOW" in key or "SUPERFICIAL" in key) else "RED"
        if (pair.get("original", {}).get("status") != "GREEN"
                or pair.get("mutant", {}).get("status") != expected):
            return False
        ids = [[test for test, state in pair[side]["test_results"]] for side in ("original", "mutant")]
        if not ids[0] or ids[0] != ids[1]:
            return False
    versions = public["scripted_examples"]
    if set(versions) != {"parent", "bad_contract", "corrected"} | ({"bad_n_minus_1"} if go else set()):
        return False
    if go:
        native = sorted(t for t, state in versions["parent"]["runs"][2].get("test_results", []))
        if len(native) != len(set(native)) or not native:
            return False
    for name, version in versions.items():
        states = [v["status"] for v in version["runs"]]
        target = "RED" if name == "parent" else "GREEN"
        if go:
            target = "MATCHED_CRASH" if name == "parent" else "PASS"
            case = version["runs"][0]
            if (case.get("test_id") != public["registered_target"]["test_id"]
                    or case.get("executed") != 1 or case.get("skipped") != 0 or not case.get("report_sha256")
                    or case.get("test_sha256") != versions["parent"]["runs"][0].get("test_sha256")
                    or sorted(t for t, state in version["runs"][2].get("test_results", [])) != native):
                return False
        preservation = "RED" if name == "bad_contract" else "GREEN"
        if states[:2] != [target, preservation]:
            return False
        if go and (version["architecture"]["status"] != "GREEN" or states[2] == "INVALID"
                   or (name != "bad_contract" and states[2] != "GREEN")
                   or bool(version["n_minus_1_breaks"]) != (name == "bad_n_minus_1")):
            return False
    return True


def resolution(trees, packs):
    results = {}
    for key, name, query, expected in (
        ("CodingAgent", "CodingAgent", "Wrap WithCause ErrResourceNotFound",
         {"errorcode.Wrap": "67-92", "errorcode.WithCause": "51-64"}),
        ("Web", "Web", "ActiveRunReaper StreamStore run:active",
         {"core.StreamStore": "46-46", "bff.StreamConsumer.RunActiveRunReaper": "771-773"}),
        ("FinalizeRun", "Web", "FinalizeRun", {"bff.StreamConsumer.FinalizeRun": "404-406"}),
    ):
        if name not in trees:
            results[key] = {"status": "NOT_RUN"}
            continue
        found = resolve_context.resolve_two_stage_context(str(trees[name]), str(packs / name), query)
        symbols = {r["symbol"]: r["range"] for r in found["stage2_live_source_hops"]}
        ok = (found["complete"] and not found["unresolved_anchors"] and
              found["commit_sha"] == stock_commit(name) and expected.items() <= symbols.items())
        summary = dict(symbols=symbols, unresolved=len(found["unresolved_anchors"]))
        if key == "FinalizeRun":
            hits = [t for t in found["test_candidates"] if t["symbol"] == key
                    and t["test_id"].startswith("bff.TestFinalizer") and t["assertion_lines"]]
            summary["test_candidates"] = len(hits)
            ok = ok and any({1612, 1619} <= set(t["assertion_lines"]) for t in hits)
        results[key] = dict(summary, status="PASS" if ok else "FAIL")
    return results


NAMES = ("Web", "CodingAgent", "cockpit")


def verify_static_copy(source, repo, name, *, required=()):
    """Check every supplied file against Git objects, without checking out or executing the original."""
    require(source.is_dir() and not source.is_symlink(), "MISSING_MAINTENANCE_COPY")
    pin = stock_commit(name)
    entries = subprocess.check_output(["git", "--no-replace-objects", "-C", str(repo),
                                       "ls-tree", "-rz", pin])
    blobs = {}
    for line in entries.split(b"\0"):
        if not line:
            continue
        data, file = line.split(b"\t", 1)
        mode, kind, oid = data.split()
        if mode.startswith(b"100") and kind == b"blob":
            blobs[file.decode()] = oid.decode()
    inventory = snapshot.file_inventory(source)
    require(set(required) <= inventory.keys(), "MISSING_MAINTENANCE_FILE")
    for rel in inventory:
        if rel == ".agentbase-snapshot.json":
            continue
        data = (source / rel).read_bytes()
        actual = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        require(blobs.get(rel) == actual, "MAINTENANCE_COPY_DRIFT")


def static_checks(root, tmp, originals):
    """Trusted source copies only. Never pass their packs to a blind lookup or native runner."""
    tmp.mkdir()
    trees = {name: root / name for name in NAMES}
    for name, tree in trees.items():
        generated = ROOT / "packs" / name / "generated"
        summary = json.loads((generated / "surface-denominator.json").read_bytes())
        admitted = read_ledger(generated, "inventory", stock_commit(name), summary["ledger"],
                               select={"admitted_files"})["admitted_files"]
        verify_static_copy(tree, originals / name, name, required=admitted)
    packs = {name: strict_pack(name, tree, tmp, static_only=True) for name, tree in trees.items()}
    cross = strict_cross(trees["Web"], trees["CodingAgent"], tmp)
    ok = all(item["status"] == "PASS" for item in (*packs.values(), cross))
    return dict(scope="MAINTENANCE", packs=packs, cross_repo=cross, status="PASS" if ok else "FAIL")


def stock(root, tmp, archive, pin):
    trees = {}
    result = {"scope": "VISIBLE_ONLY", "full_pack_coverage": "NOT_ATTESTED", "packs": {}, "resolution": {},
              "legacy_pack_on_blind_snapshot": "UNAVAILABLE"}
    for name in NAMES:
        tree = tmp / name
        policy = ROOT / "references/workspace-craft.yaml" if name != "cockpit" else None
        try:
            meta = snapshot.create_quarantined_snapshot(root / name, tree, commit=stock_commit(name),
                                                        manifest_path=policy, repo_label=name, blind_eval=True)
            result["packs"][name] = dict(snapshot=meta, strict_v4=strict_pack(name, tree, tmp))
            trees[name] = tree
        except Exception as exc:
            result["packs"][name] = dict(status="INVALID", reason=engine._error(exc),
                                         audit=getattr(exc, "audit", {}), strict_v4={"status": "NOT_RUN"})
    result["cross_repo"] = (strict_cross(trees["Web"], trees["CodingAgent"], tmp, visible=True)
                            if {"Web", "CodingAgent"} <= trees.keys() else {"status": "NOT_RUN"})
    result["resolution"] = resolution(trees, tmp / "visible")
    passed = all(r["status"] == "PASS" for r in result["resolution"].values()) and (
        result["cross_repo"]["status"] == "PASS") and all(
        p["strict_v4"]["status"] == "PASS" for p in result["packs"].values())
    result["status"] = "PASS" if passed else "FAIL"
    if not archive:
        result["public_regressions"] = "NOT_RUN_NO_OFFLINE_BUNDLE"
        if result["status"] == "PASS":
            result["status"] = "INCOMPLETE"
        return result
    deps = tmp / "deps"
    unpack_deps(archive, pin, deps)
    result["offline_bundle_sha256"] = pin
    for name, runner in (("CodingAgent", public_go), ("cockpit", public_ts)):
        source = trees.get(name)
        work = tmp / (name + "_examples")
        work.mkdir()
        try:
            if not source:
                result[name] = dict(status="NOT_RUN", reason="NO_BLIND_SNAPSHOT")
                continue
            meta = snapshot.verify_blind_snapshot(source)
            require(meta["source_commit_sha"] == stock_commit(name), "STALE_PUBLIC_FIXTURE")
            result[name] = runner(source, deps, work)
            result[name]["snapshot_id"] = meta["snapshot_id"]
            observed_ok = check_observations(result[name], name == "CodingAgent")
            result[name]["observation_check"] = "PASS" if observed_ok else "FAIL"
            if not observed_ok:
                result["status"] = "FAIL"
        except Exception as exc:
            result[name] = dict(status="INVALID", reason=engine._error(exc))
            result["status"] = "FAIL"
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-out", type=Path)
    parser.add_argument("--stock-root", type=Path)
    parser.add_argument("--public-static-root", type=Path,
                        help="Separate pinned source copies for offline maintenance strict checks only")
    parser.add_argument("--offline-bundle", type=Path)
    parser.add_argument("--bundle-sha256")
    args = parser.parse_args(argv)
    if args.offline_bundle and not (args.stock_root and args.bundle_sha256):
        parser.error("An offline bundle requires --stock-root and --bundle-sha256")
    if args.public_static_root and not args.stock_root:
        parser.error("Verifying static input pins requires --stock-root")
    rep = dict(scope="TOOL_SELF_CHECK_ONLY", agent_performance="NOT_MEASURED",
               pilot="NOT_RUN", stock="NOT_RUN")
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        rep["controls"] = synthetic_controls(tmp)
        passed = rep["controls"]["status"] == "PASS"
        if args.public_static_root:
            try:
                rep["public_static"] = static_checks(args.public_static_root, tmp / "static", args.stock_root)
                passed = passed and rep["public_static"]["status"] == "PASS"
            except Exception as exc:
                rep["public_static"] = dict(status="INVALID", reason=engine._error(exc))
                passed = False
        if args.stock_root:
            try:
                rep["stock"] = stock(args.stock_root, tmp, args.offline_bundle, args.bundle_sha256)
                passed = passed and rep["stock"]["status"] == "PASS"
            except Exception as exc:
                rep["stock"] = dict(status="INVALID", reason=engine._error(exc))
                passed = False
    payload = json.dumps(rep, indent=2, ensure_ascii=False)
    if args.json_out:
        require(not any(src and args.json_out.resolve().is_relative_to(src.resolve()) for src in
                        (args.stock_root, args.public_static_root)),
                "OUTPUT_IN_SOURCE")
        with args.json_out.open("x") as stream:
            stream.write(payload + "\n")
    print(payload)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
