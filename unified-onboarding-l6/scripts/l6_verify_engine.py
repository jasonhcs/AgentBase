#!/usr/bin/env python3
"""L6 tool checks. Evaluation authority, historical isolation and release are external.

See l6_custody for evaluator handoffs, l6_native for native test case fields,
and tests/test_unified_suite.py for a complete synthetic invocation. A tool
verdict never certifies a Pilot, an author, a deployment or independent QA.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from check_records import validate_record
from l6_custody import ARM_SPECS, canonical, collect, pinned_json
from l6_native import digest, relative, require, run_case
from snapshot_quarantine import (
    BLIND_METADATA, SOURCE_SUFFIXES, blind_exclusion, create_quarantined_snapshot,
    file_inventory, verify_blind_snapshot,
)


def _error(exc):
    return str(exc) if re.fullmatch(r"[A-Z0-9_]+", str(exc)) else "INVALID_OR_MISSING_INPUT"


def is_test_path(path):
    parts = path.lower().split("/")
    return (any(re.search(r"(^|[._-])(?:tests?|testdata|testcases?|testing|specs?|fixtures?|"
                          r"mocks?|snapshots?|goldens?|benchmarks?|stubs?|e2e|integration|"
                          r"pytest|conftest|unittest|jest|vitest|coverage|tox|nox)(?:$|[._-])", p)
                for p in parts)
            or parts[-1].startswith(("test", "pytest", "conftest", "sitecustomize", "usercustomize"))
            or parts[-1].endswith(("test.java", "tests.java", "test.cs", "test.kt", "test.php"))
            or parts[-1] in {"pyproject.toml", "setup.cfg", "setup.py", "package.json", "go.mod",
                             "go.sum", "go.work", "makefile", "dockerfile", "manage.py"})


def _production(path, allowed=None, *, parent):
    relative(path)
    require(not is_test_path(path), "PATCH_MODIFIED_TESTS")
    reason = blind_exclusion(path)
    # Only a file already vouched for in the audited parent can resolve a
    # product/evaluation name collision. A new candidate path has no such proof.
    require((not reason or (reason == "context_required" and (parent / path).is_file()))
            and not any(p.startswith(".") for p in path.split("/"))
            and Path(path).suffix.lower() in SOURCE_SUFFIXES | {".json"}
            and (allowed is None or path in allowed), "OUTSIDE_PRODUCTION_SCOPE")


def _parse_patch_paths(patch_text: str) -> list[str]:
    """Only accept unambiguous Git unified diff paths. Check both sides, even on deletion."""
    paths = set()
    for line in patch_text.splitlines():
        if line.startswith("diff --git "):
            names = line[11:].split()
            require(len(names) == 2, "AMBIGUOUS_PATCH_PATH")
        elif line.startswith(("--- ", "+++ ")):
            names = [line[4:].split("\t")[0]]
        elif line.startswith(("rename from ", "rename to ", "copy from ", "copy to ")):
            paths.add(relative(line.split(" ", 2)[2]))
            continue
        elif line.startswith(("diff ", "GIT binary patch", "Binary files ")) or re.search(
                r"^(?:(?:new|old|deleted) (?:file )?mode|index \S+) (?:120000|160000)", line):
            raise ValueError("UNSUPPORTED_PATCH_FORMAT")
        else:
            continue
        for name in names:
            if name != "/dev/null":
                paths.add(relative(name[2:] if name.startswith(("a/", "b/")) else name))
    require(paths, "EMPTY_PATCH")
    return sorted(paths)


def _candidate(parent, candidate, material, is_diff, allowed):
    previous = file_inventory(parent)
    if is_diff:
        require(len(material) == 1, "INVALID_PATCH")
        patch = next(iter(material.values()))
        declared = _parse_patch_paths(patch.decode())
    else:
        declared = sorted(material)
    for path in declared:
        _production(path, allowed, parent=parent)
    shutil.copytree(parent, candidate)
    if is_diff:
        # No index, Git metadata, inherited config or shell. git apply rejects
        # unsafe paths and handles renames/deletions consistently with Git.
        run = subprocess.run(["git", "apply", "--whitespace=nowarn", "-p1", "-"], input=patch,
                             cwd=candidate, capture_output=True, timeout=30,
                             env={"PATH": os.defpath, "GIT_CEILING_DIRECTORIES": str(candidate.parent),
                                  "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
        require(run.returncode == 0, "PATCH_APPLY_FAILED")
    else:
        for path, blob in material.items():
            out = candidate / path
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(blob)
    actual = file_inventory(candidate)
    changes = sorted(p for p in previous.keys() | actual.keys() if previous.get(p) != actual.get(p))
    for path in changes:
        _production(path, allowed, parent=parent)
    require(changes and set(changes).issubset(declared), "NO_CHANGE_OR_UNDECLARED_CHANGE")
    return changes, digest(canonical(actual))


def _parent(repo, dest, commit, manifest, label):
    source = Path(repo).resolve()
    if any((source / name).exists() for name in BLIND_METADATA) and not (source / ".git").exists():
        snap = verify_blind_snapshot(source)
        require(not commit or snap["source_commit_sha"] == commit, "STALE_SNAPSHOT")
        require(not manifest, "POLICY_MUST_BE_APPLIED_AT_EXPORT")
        shutil.copytree(source, dest, symlinks=True)
    else:
        snap = create_quarantined_snapshot(str(source), str(dest), commit=commit,
                                           manifest_path=manifest, repo_label=label, blind_eval=True)
    require(verify_blind_snapshot(dest) == snap, "INVALID_BLIND_SNAPSHOT")
    for name in BLIND_METADATA:
        (dest / name).unlink()
    return snap


def _contract(record, snapshot_id, parent, *, business_id=None):
    """The public prediction schema also applies at the evaluator boundary."""
    checked = validate_record(record, stage="prediction")
    item = checked["record"]
    require(item["version"] == snapshot_id and
            (business_id is None or item["business_id"] == business_id), "STALE_OR_MIXED_RECORD")
    path, line = item["source"].rsplit(":", 1)
    _production(path, parent=parent)
    require(int(line) <= len((parent / path).read_bytes().splitlines()), "INVALID_SOURCE_LINE")
    for assertion in item["assertions"]:
        path, line = assertion["anchor"].rsplit(":", 1)
        require(is_test_path(relative(path)) and
                int(line) <= len((parent / path).read_bytes().splitlines()), "INVALID_ASSERTION_ANCHOR")
    return checked


def _final_record(checked, evidence, test_ids):
    """Bind only actual replay evidence. Input declarations cannot supply a receipt."""
    item, frozen = checked["record"], checked["prediction_sha256"]
    receipt = dict(business_id=item["business_id"], version=item["version"],
                   sha256=digest(canonical(evidence)), test_ids=test_ids, prediction_sha256=frozen)
    final = dict(item, stage="final", prediction_sha256=frozen, receipt=receipt)
    return validate_record(final, stage="final", prediction_sha256=frozen)["record"]


def _run_with_tests(base, files, case, timeout):
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        shutil.copytree(base, tree)
        for name, blob in files.items():
            relative(name)
            require(is_test_path(name) and name.endswith((".py", "_test.go"))
                    and not blind_exclusion(name), "INVALID_TEST_OVERLAY")
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(blob)
        return run_case(tree, case, timeout)


def _rule(parent, rule, timeout):
    path = rule["anchor_file"]
    _production(path, parent=parent)
    source = (parent / path).read_bytes().decode()
    line = rule["anchor_line"]
    lines = source.splitlines(keepends=True)
    require(type(line) is int and 0 < line <= len(lines), "INVALID_ANCHOR")
    start = len("".join(lines[:line - 1]))
    old, new = rule["mutant_old"], rule["mutant_new"]
    require(isinstance(old, str) and old.strip() and isinstance(new, str) and old != new,
            "INVALID_MUTATION")
    offset = source.find(old, start)
    require(start <= offset < start + len(lines[line - 1]) and
            source.find(old, offset + 1, start + len(lines[line - 1])) == -1, "INVALID_ANCHOR")
    case = dict(rule["case"], anchor_file=path, anchor_line=line)
    require(is_test_path(case["test_id"].split("::")[0]), "INVALID_TEST_PATH")
    require(not ("test_command" in rule or "test_command" in case), "UNTRUSTED_COMMAND")
    require(case["failure"]["kind"] == "assertion" and case["failure"]["message"],
            "MISSING_ASSERTION_REGISTRATION")
    files = {}
    if "test_file_rel" in rule:
        name = rule["test_file_rel"]
        require(name == case["test_id"].split("::")[0], "WRONG_TEST_OVERLAY")
        files[name] = rule["test_file_content"].encode()
    original = _run_with_tests(parent, files, case, timeout)
    result = dict(original_run=original, mutant_run=None, mutant_killed=False)
    if not original["passed"]:
        return dict(result, verdict="HALLUCINATED_OR_BROKEN")
    with tempfile.TemporaryDirectory() as tmp:
        mutant = Path(tmp) / "mutant"
        shutil.copytree(parent, mutant)
        (mutant / path).write_bytes((source[:offset] + new + source[offset + len(old):]).encode())
        replay = _run_with_tests(mutant, files, case, timeout)
    result["mutant_run"] = replay
    if replay["status"] == "MATCHED_ASSERTION":
        return dict(result, mutant_killed=True, verdict="VERIFIED")
    return dict(result, verdict="SUPERFICIAL_TAUTOLOGY" if replay["passed"] else "INVALID_MUTANT_FAILURE")


def _index(records):
    entries = {}
    require(isinstance(records, list) and records, "EMPTY_DENOMINATOR_OR_SUBMISSION")
    for item in records:
        key = item["id"]
        require(isinstance(key, str) and key.strip() and key == key.strip() and key not in entries,
                "INVALID_OR_DUPLICATE_ID")
        entries[key] = item
    return entries


def verify_understanding(repo_dir, spec_data, *, denominator_file=None, denominator_sha256=None,
                         commit=None, manifest=None, label=None, timeout_sec=120):
    """The external evaluator pins independent identities and registrations, never submission totals."""
    rep = dict(engine="l6_understanding", scope="TOOL_CHECK_ONLY", all_verified=False, results=[], verified_rules=0)
    try:
        require(denominator_file and denominator_sha256, "MISSING_INDEPENDENT_DENOMINATOR")
        require(not Path(denominator_file).resolve().is_relative_to(Path(repo_dir).resolve()), "DENOMINATOR_IN_SOURCE")
        denom = pinned_json(denominator_file, denominator_sha256)
        expected = _index(denom["rules"])
        submitted = _index(spec_data["rules"])
        rep.update(total_rules=len(expected), denominator_sha256=denominator_sha256,
                   missing_ids=sorted(expected.keys() - submitted.keys()),
                   unexpected_ids=sorted(submitted.keys() - expected.keys()))
        require(not rep["unexpected_ids"], "UNEXPECTED_RULES")
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "parent"
            snap = _parent(repo_dir, parent, commit, manifest, label)
            rep["snapshot"] = snap
            require(denom["snapshot_id"] == spec_data["snapshot_id"] == snap["snapshot_id"],
                    "STALE_SNAPSHOT")
            for key, registration in expected.items():
                result = {"id": key}
                rep["results"].append(result)
                if key not in submitted:
                    result["verdict"] = "MISSING"
                    continue
                rule = submitted[key]
                try:
                    checked = _contract(rule["record"], snap["snapshot_id"], parent, business_id=key)
                    record = checked["record"]
                    authority = record["behavior_authority"]
                    require(record["source"] == f"{rule['anchor_file']}:{rule['anchor_line']}" and
                            authority == registration["behavior_authority"] and
                            record["authority_basis"] == registration["authority_basis"], "REGISTRATION_CONFLICT")
                    require(set(rule) <= {"id", "record", "claim", "anchor_file", "anchor_line",
                                          "mutant_old", "mutant_new", "case", "test_file_rel",
                                          "test_file_content"}, "UNEXPECTED_RULE_FIELD")
                    require(rule["claim"].strip() and all(
                        canonical(rule[k]) == canonical(registration[k]) for k in
                        ("claim", "anchor_file", "anchor_line",
                         "mutant_old", "mutant_new", "case")), "REGISTRATION_CONFLICT")
                    result.update(_rule(parent, rule, timeout_sec))
                    result["behavior_authority"] = authority
                    result["prediction_sha256"] = checked["prediction_sha256"]
                    result["preservation_eligible"] = checked["preserve_eligible"] and result["verdict"] == "VERIFIED"
                    result["intent_resolved"] = not record["unresolved"] and authority != "OBSERVED_LEGACY_PENDING_CONFIRM"
                    if result["verdict"] == "VERIFIED":
                        result["final_record"] = _final_record(checked, [result["original_run"], result["mutant_run"]],
                                                               [rule["case"]["test_id"]])
                except Exception as exc:
                    result.update(verdict="INVALID_RULE", reason=_error(exc))
        rep["verified_rules"] = sum(r["verdict"] == "VERIFIED" for r in rep["results"])
        rep["unverified_or_rejected_rules"] = len(expected) - rep["verified_rules"]
        rep["all_verified"] = (rep["verified_rules"] == len(expected) and
                               all(r["intent_resolved"] for r in rep["results"]))
    except Exception as exc:
        rep["reason"] = _error(exc)
    return rep


def _require_resolved(record):
    require(record["behavior_authority"] != "OBSERVED_LEGACY_PENDING_CONFIRM" and not record["unresolved"],
            "UNRESOLVED_AUTHORITY")


def _bundles(materials, snapshot_id, parent, *, arm="C"):
    require(isinstance(arm, str) and arm in ARM_SPECS, "INVALID_ARM")
    checked = None
    if arm == "C":
        require(len(materials["prediction"]) == 1, "INVALID_PREDICTION")
        checked = _contract(json.loads(next(iter(materials["prediction"].values()))), snapshot_id, parent)
        _require_resolved(checked["record"])
        roles = ("target", "track_a", "track_b")
    else:
        require("prediction" not in materials and "track_a" not in materials, "UNEXPECTED_C_ONLY_MATERIAL")
        roles = ("target", "track_b")
    suites, names, identifiers = {}, set(), set()
    for role in roles:
        files = materials[role].copy()
        info = json.loads(files.pop("manifest.json"))
        require(set(info) == {"role", "record", "cases"} | ({"production_paths"} if role == "target" else set())
                and info["role"] == role and info["cases"], "MISSING_OR_STALE_TRACK")
        contract = _contract(info["record"], snapshot_id, parent,
                             business_id=checked["record"]["business_id"] if checked is not None else None)
        if role == "target":
            # Only C has an independent developer prediction. A/B bind the
            # same contract schema directly to the custodian's target.
            if arm != "C":
                checked = contract
                _require_resolved(checked["record"])
            else:
                require(not contract["record"]["unresolved"] and all(
                    contract["record"][k] == checked["record"][k] for k in ("behavior_authority", "authority_basis")),
                    "CONFLICTING_AUTHORITY")
            require(isinstance(info["production_paths"], list), "MISSING_PRODUCTION_SCOPE")
            allowed = set(info["production_paths"])
            require(allowed and checked["record"]["source"].rsplit(":", 1)[0] in allowed, "MISSING_PRODUCTION_SCOPE")
            for path in allowed:
                _production(path, parent=parent)
        else:
            require(contract["preserve_eligible"], "UNCONFIRMED_PRESERVATION")
        cases = info["cases"]
        require({c["test_id"].split("::")[0] for c in cases} == set(files)
                and not names.intersection(files), "MISSING_OR_REUSED_TEST_FILE")
        names.update(files)
        for case in cases:
            require(case["test_id"] not in identifiers, "DUPLICATE_TEST_ID")
            require("test_command" not in case, "UNTRUSTED_COMMAND")
            identifiers.add(case["test_id"])
            if role == "target":
                require(case["failure"]["kind"] in ("assertion", "crash")
                        and case["failure"]["message"], "MISSING_TARGET_REASON")
                if case["failure"]["kind"] == "crash":
                    require(case["failure"]["path"] in allowed, "WRONG_CRASH_SCOPE")
            else:
                require("failure" not in case, "INVALID_TRACK_EXPECTATION")
        suites[role] = (files, cases)
    return suites, allowed, checked


def _replay(parent, candidate, suites, timeout):
    matrix = {}
    failures = []
    for role, (files, cases) in suites.items():
        matrix[role] = []
        for case in cases:
            left, right = [_run_with_tests(tree, files, case, timeout) for tree in (parent, candidate)]
            expected = "PASS" if role != "target" else "MATCHED_" + case["failure"]["kind"].upper()
            ok = (left["status"] == expected and right["status"] == "PASS"
                  and left["test_sha256"] == right["test_sha256"])
            matrix[role].append(dict(test_id=case["test_id"], parent=left, candidate=right,
                                     expected_parent=expected, passed=ok))
            if not ok:
                if right["status"] == "INVALID" and left["status"] == expected:
                    failures.append("INVALID_CANDIDATE_REPLAY")
                elif role == "target":
                    failures.append("TARGET_NOT_REPRODUCED" if left["status"] != expected else "TARGET_FIX_FAILED")
                else:
                    failures.append("INVALID_PARENT_CONTRACT" if not left["passed"] else "CONTRACT_REGRESSION")
    return dict(matrix=matrix, failures=failures, passed=not failures)


def _check_slots(arm, prediction_manifest, track_a_dir):
    require(isinstance(arm, str) and arm in ARM_SPECS, "INVALID_ARM")
    if arm == "C":
        require(prediction_manifest and track_a_dir, "MISSING_C_REQUIRED_SLOTS")
    else:
        require(prediction_manifest is None and track_a_dir is None, "UNEXPECTED_C_ONLY_SLOTS")


def verify_patch_dual_version(repo_dir, *, arm="C", prediction_manifest=None, track_a_dir=None,
                              track_b_dir, target_dir, first_draft, custody, custody_sha256,
                              patch_file=None, candidate_overlay_dir=None, timeout_sec=180,
                              commit=None, manifest=None, label=None):
    """Check both immutable drafts. The final draft cannot erase a failed first attempt."""
    rep = dict(engine="l6_patch", arm=arm, promoted=False, first_draft={"status": "NOT_RUN"},
               final={"status": "NOT_RUN"}, scope="TOOL_CHECK_ONLY")
    try:
        _check_slots(arm, prediction_manifest, track_a_dir)
        rep["feedback_limit"] = ARM_SPECS[arm]["feedback_limit"]
        require(bool(patch_file) != bool(candidate_overlay_dir), "AMBIGUOUS_CANDIDATE")
        paths = dict(track_b=Path(track_b_dir), target=Path(target_dir), first_draft=Path(first_draft),
                     final=Path(patch_file or candidate_overlay_dir))
        if arm == "C":
            paths.update(prediction=Path(prediction_manifest), track_a=Path(track_a_dir))
            require(paths["prediction"].is_file(), "INVALID_PREDICTION_PATH")
            require(paths["track_a"].is_dir(), "INVALID_MATERIAL_PATH")
        else:
            rep.update(prediction_sha256=None, record_prediction_sha256=None, final_record=None)
        require(target_dir and track_b_dir and first_draft and paths["target"].is_dir() and paths["track_b"].is_dir()
                and (paths["first_draft"].is_dir() or paths["first_draft"].is_file())
                and (paths["final"].is_file() if patch_file else paths["final"].is_dir()), "INVALID_MATERIAL_PATH")
        for path in [*paths.values(), Path(custody)]:
            require(not path.resolve().is_relative_to(Path(repo_dir).resolve()), "MATERIAL_IN_SOURCE")
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "parent"
            snap = _parent(repo_dir, parent, commit, manifest, label)
            rep["snapshot"] = snap
            materials, events = collect(paths, custody, custody_sha256, snap["snapshot_id"], expected_arm=arm)
            rep.update(custody_sha256=custody_sha256, seals=events)
            suites, allowed, checked = _bundles(materials, snap["snapshot_id"], parent, arm=arm)
            if arm == "C":
                rep["prediction_sha256"] = digest(next(iter(materials["prediction"].values())))
                rep["record_prediction_sha256"] = checked["prediction_sha256"]
            rep["behavior_authority"] = checked["record"]["behavior_authority"]
            rep["uncovered_test_gap"] = checked["record"]["uncovered_test_gap"]
            for stage in ("first_draft", "final"):
                tree = Path(tmp) / stage
                result = rep[stage]
                changed, tree_sha = _candidate(parent, tree, materials[stage], paths[stage].is_file(), allowed)
                result.update(status="EXECUTED", touched_production_files=changed, tree_sha256=tree_sha,
                              patch_sha256=next(e["sha256"] for e in events if e["role"] == stage))
                result.update(_replay(parent, tree, suites, timeout_sec))
                result["prediction_sha256"] = rep["prediction_sha256"]
                result["receipt_sha256"] = digest(canonical(result))
            # Refuse drift including re-permissioning while tests were running.
            collect(paths, custody, custody_sha256, snap["snapshot_id"], expected_arm=arm)
        # An invalid execution (timeout, skip, missing report, etc.) cannot
        # be replaced with a later draft. A valid first-draft regression is
        # independently retained even when the final draft corrects it.
        require(all(entry[side]["status"] != "INVALID"
                    for group in rep["first_draft"]["matrix"].values()
                    for entry in group for side in ("parent", "candidate")), "INVALID_FIRST_REPLAY")
        if arm == "C" and rep["final"]["passed"]:
            matrix = rep["final"]["matrix"]
            rep["final_record"] = _final_record(checked, matrix,
                [entry["test_id"] for group in matrix.values() for entry in group])
        rep["promoted"] = rep["final"]["passed"]
        rep["verdict"] = "TOOL_PASS" if rep["promoted"] else "VETO_" + rep["final"]["failures"][0]
    except Exception as exc:
        reason = _error(exc)
        if reason in {"UNRESOLVED_AUTHORITY", "UNCONFIRMED_PRESERVATION"}:
            # An unconfirmed observation cannot decide the fate of a patch.
            rep.update(verdict="UNVERIFIED", reason=reason)
        else:
            rep.update(verdict="VETO_" + reason, reason=reason)
    return rep


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcmd", required=True)
    understanding = sub.add_parser("verify-understanding")
    understanding.add_argument("--spec", required=True)
    understanding.add_argument("--denominator", dest="denominator_file", required=True)
    understanding.add_argument("--denominator-sha256", required=True, help="Independent evaluator pin")
    patch = sub.add_parser("verify-patch")
    patch.add_argument("--arm", choices=tuple(ARM_SPECS), required=True)
    patch.add_argument("--prediction-manifest", nargs="?", const="")
    patch.add_argument("--track-a-dir", nargs="?", const="")
    for flag in ("track-b-dir", "target-dir", "first-draft", "custody", "custody-sha256"):
        patch.add_argument("--" + flag, required=True)
    group = patch.add_mutually_exclusive_group(required=True)
    group.add_argument("--patch", dest="patch_file")
    group.add_argument("--candidate-overlay-dir")
    for cmd in (understanding, patch):
        cmd.add_argument("--repo", required=True, dest="repo_dir")
        cmd.add_argument("--commit")
        cmd.add_argument("--manifest")
        cmd.add_argument("--label")
        cmd.add_argument("--timeout", type=float, default=120, dest="timeout_sec")
        cmd.add_argument("--json-out")
    kwargs = vars(parser.parse_args(argv))
    output = kwargs.pop("json_out")
    if kwargs.pop("subcmd") == "verify-understanding":
        spec = Path(kwargs.pop("spec"))
        try:
            require(not spec.samefile(kwargs["denominator_file"]), "SHARED_DENOMINATOR")
            rep = verify_understanding(spec_data=json.loads(spec.read_bytes()), **kwargs)
        except (ValueError, OSError) as exc:
            rep = dict(all_verified=False, reason=_error(exc))
        ok = rep["all_verified"]
    else:
        try:
            _check_slots(kwargs["arm"], kwargs["prediction_manifest"], kwargs["track_a_dir"])
        except ValueError as exc:
            patch.error(str(exc))
        rep = verify_patch_dual_version(**kwargs)
        ok = rep["promoted"]
    payload = json.dumps(rep, ensure_ascii=False, indent=2)
    if output:
        dest = Path(output)
        require(not dest.resolve().is_relative_to(Path(kwargs["repo_dir"]).resolve()), "OUTPUT_IN_SOURCE")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("x") as stream:
            stream.write(payload + "\n")
    print(payload)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
