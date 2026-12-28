#!/usr/bin/env python3
"""Stage 2 (Verification): V4 Knowledge Pack Verifier & Anti-Hallucination Static Gate.

Preserves all V3.1 checks 1-9 AND adds three major V4 upgrades:
  1. Compiler-grade Go AST function & method call-arity checking (via `go_ast_semantic.go`),
     accurately verifying multi-line Go functions, receiver methods, grouped `a, b string` params,
     generics, and variadic `...` (eliminating V3's single-line regex blind spots).
  2. RSI v4.2 Four Anti-Hallucination & Quarantine Static Gates (`--strict-v4`):
     - `PACKED_MULTI_ANCHOR`: blocks comma-packed multi-range line anchors like `main.go:40-42,58-65,97`
     - `UNSCOPED_UNIVERSAL_CLAIM`: blocks unqualified global exclusives (`全局唯一`/`所有服务均`/`全仓仅`)
       lacking scope qualifiers (`本表`/`本模块`/`本服务`/`本包`) or `file:line` anchors
     - `BARE_GUARD_TEST`: blocks bare `TestXxx` claims lacking `*_test.go` path or `(checks:...)` targets
     - `QUARANTINED_POISON_CITED`: blocks positive citations of workspace-quarantined poison docs
  3. Snapshot-aware commit verification (matches `.agentbase-snapshot.json` `source_commit_sha` or `HEAD`).
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from pathlib import Path
import glob
import gzip
import json
import os
import re
import stat
import subprocess
import sys
from typing import Any
import zlib

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from extract_v4 import resolve_repo_sha, run_go_ast_semantic  # noqa: E402
from pack_ledger import encode, load_index, read_ledger, sha
from source_anchors import check_docs
from blind_pack import check_pack
from snapshot_quarantine import _parse_workspace_yaml  # noqa: E402

TIER1_2 = {
    "architecture.md", "data-model.md", "core-flows.md", "invariants.md",
    "change-recipes.md", "testing-and-debug.md", "hotspots-and-risks.md", "decisions-index.md",
}

_NATIVE_BLOCK = "UNRESOLVED_SURFACE: static closure unavailable"
_LEDGER_FIELDS = {"schema", "commit_sha", "tree_sha256", "inventory_manifest_sha256",
                  "runtime_sha256", "reviewer_signature_ref", "entries"}
_DECISIONS = {"ADJUDICATED_STATIC_BOUNDARY", "ADJUDICATED_NON_SURFACE_FALSE_POSITIVE"}


def _digest(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None


def _reference(value):
    return (type(value) is str and value.isprintable() and value == value.strip()
            and any(c.isalnum() for c in value))


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON field")
    return obj


def _strict_json(raw):
    def invalid_number(_):
        raise ValueError("nonfinite JSON number")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=invalid_number)


@contextmanager
def _external_parent(path, roots, *, create=False):
    """Walk the original components (including before '..') without following links."""
    parent = path.parent.resolve()
    if not path.name or any((parent / path.name).is_relative_to(root) for root in roots):
        raise ValueError("external file required")
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_PATH", os.O_RDONLY)
    fd = os.open(path.anchor or ".", flags)
    try:
        parts = path.parent.parts[1:] if path.anchor else path.parent.parts
        for i, part in enumerate(parts):
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create or ".." in parts[i:]:
                    raise
                os.mkdir(part, mode=0o700, dir_fd=fd)
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        if parent != path.parent.resolve(strict=True) or not os.path.samestat(os.fstat(fd), parent.stat()):
            raise ValueError("changed directory")
        yield fd
    finally:
        os.close(fd)


def _identity(info):
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1:
        raise ValueError("private regular file required")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read_trusted(args, roots):
    """The independent pin attests the exact input bytes, including the runtime digest.

    The blind pack has no independent runtime export. The trusted caller must
    check that digest against the frozen runtime and authenticate the reviewer,
    signature reference and evidence outside this verifier.
    """
    if (not all((args.strict_v4, args.check_single_read_index, args.check_doc_consistency,
                 args.require_resolved)) or args.allow_missing_json or args.tier0_max_lines > 120
            or len(args.trusted_resolution_ledger or []) != 1 or len(args.trusted_resolution_pin or []) != 1):
        raise ValueError("full verification and one ledger/pin pair required")
    name, pin = args.trusted_resolution_ledger[0], args.trusted_resolution_pin[0]
    if not _digest(pin) or os.path.basename(name) in ("", ".", "..") or args.json_out == "":
        raise ValueError("invalid ledger or pin")
    path = Path(name)
    with _external_parent(path, roots) as parent:
        before = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        expected = _identity(before)
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as f:
            if _identity(os.fstat(fd)) != expected:
                raise ValueError("changed ledger")
            raw = f.read()
            if _identity(os.fstat(fd)) != expected or len(raw) != before.st_size:
                raise ValueError("changed ledger")
    with _external_parent(path, roots) as parent:
        if _identity(os.stat(path.name, dir_fd=parent, follow_symlinks=False)) != expected or sha(raw) != pin:
            raise ValueError("changed or unpinned ledger")
    ledger = _strict_json(raw)
    if (type(ledger) is not dict or ledger.keys() != _LEDGER_FIELDS
            or ledger["schema"] != "trusted-resolution-ledger/1" or type(ledger["entries"]) is not list
            or type(ledger["commit_sha"]) is not str or not _digest(ledger["tree_sha256"])
            or not _digest(ledger["inventory_manifest_sha256"])
            or not _digest(ledger["runtime_sha256"]) or not _reference(ledger["reviewer_signature_ref"])):
        raise ValueError("invalid ledger")
    return ledger, before


def _check_resolution(ledger, blind, commit, surface, generated, actual_gaps, rows):
    """After full read_ledger validation, recover positions from the original shards."""
    if (not blind or not actual_gaps or type(surface["unresolved_count"]) is not int
            or rows.get("missing_routes") or rows.get("extra_routes")
            or surface.get("runtime_comparison") == "MISMATCH"
            or ledger["commit_sha"] != commit or ledger["tree_sha256"] != blind["tree_sha256"]
            or ledger["inventory_manifest_sha256"] != surface["ledger"]["sha256"]
            or len(ledger["entries"]) != actual_gaps):
        raise ValueError("scope or inventory mismatch")
    root = Path(generated) / "inventory"
    raw = (root / "manifest.json").read_bytes()
    manifest = _strict_json(raw)
    if sha(raw) != ledger["inventory_manifest_sha256"]:
        raise ValueError("changed manifest")
    for counts in (manifest["counts"], surface["ledger"]["counts"], surface["denominator_counts"]):
        if any(type(n) is not int or n < 0 for n in counts.values()):
            raise ValueError("invalid count")
    for metadata in (blind, surface, manifest["config"]):
        if "runtime_sha256" in metadata and metadata["runtime_sha256"] != ledger["runtime_sha256"]:
            raise ValueError("runtime mismatch")
    locations = set()
    for shard in manifest["shards"]:
        kind = shard["kind"]
        if kind not in ("go_unresolved", "python_unresolved"):
            continue
        data = (root / shard["file"]).read_bytes()
        if type(shard["count"]) is not int or sha(data) != shard["sha256"]:
            raise ValueError("changed shard")
        for line, body in enumerate(gzip.decompress(data).splitlines(), 1):
            row = _strict_json(body)
            location = (shard["sha256"], line)
            if location in locations or row["id"] != sha(encode([kind, row["value"]])):
                raise ValueError("invalid occurrence")
            entry = ledger["entries"][len(locations)]
            locations.add(location)
            # encode(value) is sorted compact UTF-8 JSON, without the wrapper or newline.
            key = dict(ordinal=len(locations), kind=kind, shard_file=shard["file"],
                       shard_sha256=shard["sha256"], line_in_shard=line,
                       record_id=row["id"], record_value_sha256=sha(encode(row["value"])))
            if (type(entry) is not dict or entry.keys() != key.keys() | {"decision", "evidence_sha256", "rationale_code"}
                    or any(type(entry[k]) is not type(v) or entry[k] != v for k, v in key.items())
                    or entry["decision"] not in _DECISIONS or not _digest(entry["evidence_sha256"])
                    or not _reference(entry["rationale_code"])):
                raise ValueError("invalid adjudication")
    if len(locations) != actual_gaps:
        raise ValueError("incomplete adjudication")


def _write_report(args, data, trusted):
    if not args.json_out:
        return
    path = Path(args.json_out)
    if not trusted:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
        return
    _, before, roots = trusted
    # Check the opened inode before truncating, including on an early failure.
    with _external_parent(path, roots, create=True) as parent:
        flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(path.name, flags, 0o600, dir_fd=parent)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or os.path.samestat(info, before):
                raise ValueError("unsafe report")
            out.truncate(0)
            out.write(data)


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _count_call_args(arg_str: str) -> int:
    s = arg_str.strip()
    if not s:
        return 0
    depth = 0
    count = 1
    in_str: str | None = None
    i = 0
    while i < len(s):
        ch = s[i]
        if in_str:
            if ch == "\\" and in_str != "`":
                i += 2
                continue
            if ch == in_str:
                in_str = None
        else:
            if ch in ("'", '"', "`"):
                in_str = ch
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth = max(0, depth - 1)
            elif ch == "," and depth == 0:
                count += 1
        i += 1
    return count


def extract_md_fact_anchors(md_docs: dict[str, str]) -> list[dict[str, Any]]:
    anchors: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, key: str, src: str, ln: int, disp: str) -> None:
        if (kind, key) not in seen:
            seen.add((kind, key))
            anchors.append({"kind": kind, "key": key, "display": disp, "source_file": src, "line": ln})

    for rel, txt in sorted(md_docs.items()):
        for ln_no, line in enumerate(txt.splitlines(), 1):
            st = line.strip()
            if not st or st.startswith(("> `last_verified_commit", "#")):
                continue
            for m in re.finditer(r"\[\s*-?\d+(?:\.\d+)?(?:\s*,\s*-?\d+(?:\.\d+)?)+\s*\]", line):
                norm_arr = re.sub(r"\s+", "", m.group(0))
                add("numeric_array", norm_arr, rel, ln_no, norm_arr)
            for m in re.finditer(r"`([^`\n]{2,80})`", line):
                span = m.group(1).strip()
                if re.match(r"^[A-Z][A-Z0-9_]{4,}$", span):
                    add("env_or_const", span, rel, ln_no, span)
                elif re.match(r"^/(?:api|internal|v1|v2|forge_agent|ops)/[A-Za-z0-9_./{}:*-]+$", span):
                    add("route", span, rel, ln_no, span)
                elif ":" in span and re.match(r"^[a-z][a-z0-9_]*:[A-Za-z0-9_:{}.<>|*[\]-]+$", span) and not span.startswith(("http:", "https:", "file:")):
                    add("redis_key", span, rel, ln_no, span)
                elif re.match(r"^(?:[A-Z][a-z]+[A-Z][A-Za-z0-9_]{3,}|[a-z]+[A-Z][A-Za-z0-9_]{5,})$", span):
                    add("code_symbol", span, rel, ln_no, span)
    return anchors


def check_md_regression_diff(prev_md: dict[str, str], cand_md: dict[str, str], allow: set[str]) -> tuple[int, list[dict[str, Any]]]:
    prev_anchors = extract_md_fact_anchors(prev_md)
    combined_raw = "\n".join(cand_md.values())
    combined_no_ws = re.sub(r"\s+", "", combined_raw)
    drops = []
    for anc in prev_anchors:
        k, key = anc["kind"], anc["key"]
        if key in allow or f"{k}:{key}" in allow:
            continue
        found = (key in combined_no_ws) if k == "numeric_array" else (key in combined_raw)
        if not found:
            drops.append(anc)
    return len(prev_anchors), drops


def check_go_ast_doc_consistency(all_md: dict[str, str], repo: str) -> list[str]:
    """Use compiler-grade Go AST (`go_ast_semantic.go`) to verify `pkg.Func(...)` arities in Markdown."""
    errs: list[str] = []
    sem = run_go_ast_semantic(repo)
    funcs = sem.get("functions", [])
    if not funcs:
        return errs

    go_funcs: dict[tuple[str, str], set[tuple[int, bool]]] = {}
    for f in funcs:
        if not f.get("receiver"):
            go_funcs.setdefault((f["pkg"], f["name"]), set()).add((int(f["param_count"]), bool(f["is_variadic"])))

    skip_ctx = re.compile(r"漂移|旧写法|禁止|严禁|误写|!=|≠|声称|反例")
    decl_type_re = re.compile(
        r"\b(?:string|int|int64|uint|bool|error|any|context\.Context|[A-Z][A-Za-z0-9_]*(?:Spec|Req|Opts|Config))\b"
    )
    for rel, txt in sorted(all_md.items()):
        for ln_no, line in enumerate(txt.splitlines(), 1):
            if skip_ctx.search(line):
                continue
            for m in re.finditer(r"`([a-z][a-z0-9_]*)\.([A-Z][A-Za-z0-9_]*)\(([^`\n]*)\)`", line):
                pkg, fname, arg_str = m.group(1), m.group(2), m.group(3).strip()
                if "..." in arg_str or "|" in arg_str or decl_type_re.search(arg_str):
                    continue
                arities = go_funcs.get((pkg, fname))
                if not arities:
                    continue
                n_args = _count_call_args(arg_str)
                ok = any(
                    (is_var and n_args >= p_cnt - 1) or (not is_var and n_args == p_cnt)
                    for p_cnt, is_var in arities
                )
                if not ok:
                    errs.append(
                        f"DOC_GO_AST_ARITY_MISMATCH in {rel}:{ln_no}: `{pkg}.{fname}({arg_str})` passes {n_args} arg(s), Go AST declares {sorted(arities)}"
                    )
    return errs


def check_v4_anti_hallucination_gates(
    all_md: dict[str, str],
    quarantined_globs: list[str],
) -> list[str]:
    """RSI v4.2 Four Anti-Hallucination & Quarantine Static Checks."""
    errs: list[str] = []
    packed_anchor_re = re.compile(
        r"`([A-Za-z0-9_./-]+\.(?:go|ts|tsx|vue|js|mjs|py|rs|java|yaml|yml|sql)):(\d+(?:-\d+)?(?:,\d+(?:-\d+)?)+)`"
    )
    unscoped_excl_re = re.compile(r"(全局唯一|全仓唯一|所有服务均|全部服务均|全仓仅)")
    scope_qual_re = re.compile(r"(本表|本模块|本服务|本包|本目录|本节|在\s*`[^`]+`\s*内|:[0-9]+)")
    bare_test_re = re.compile(r"`(Test[A-Z][A-Za-z0-9_]{3,})`")
    neg_or_meta_re = re.compile(r"(禁止|严禁|反例|不要|不得|勿|例如|示例)")

    q_basenames = [g.rstrip("/*") for g in quarantined_globs if g.rstrip("/*")]

    for rel, txt in sorted(all_md.items()):
        in_code = False
        for ln_no, line in enumerate(txt.splitlines(), 1):
            st = line.strip()
            if st.startswith("```"):
                in_code = not in_code
                continue
            if in_code or not st or st.startswith(">"):
                continue

            # 10A: Multi-range comma-packed anchors (`file.go:40-42,58-65,97`)
            if not neg_or_meta_re.search(line):
                for m in packed_anchor_re.finditer(line):
                    errs.append(
                        f"V4_PACKED_MULTI_ANCHOR in {rel}:{ln_no}: `{m.group(1)}:{m.group(2)}` packs multiple line ranges; bind one anchor per symbol"
                    )

            # 10B: Unscoped universal claims
            if unscoped_excl_re.search(line) and not neg_or_meta_re.search(line):
                if not scope_qual_re.search(line):
                    errs.append(
                        f"V4_UNSCOPED_UNIVERSAL_CLAIM in {rel}:{ln_no}: global exclusive claim lacks explicit scope qualifier or `path:line` anchor"
                    )

            # 10C: Bare `Test*` reference without `*_test.go` path or `(checks:...)` target
            if rel != "AGENTS.md" and not neg_or_meta_re.search(line):
                for m in bare_test_re.finditer(line):
                    tname = m.group(1)
                    if "_test." not in line and "checks:" not in line and "实测目标" not in line and "test.go" not in line:
                        errs.append(
                            f"V4_BARE_GUARD_TEST in {rel}:{ln_no}: bare `{tname}` cited without `*_test.go` file or verified target annotation"
                        )

            # 10D: Positive citation of quarantined poison docs
            for qb in q_basenames:
                if len(qb) >= 5 and qb in line:
                    if not re.search(r"废弃|严禁|停维|隔离|历史|禁读|quarantine|deprecated", line, re.I):
                        errs.append(
                            f"V4_QUARANTINED_POISON_CITED in {rel}:{ln_no}: cites quarantined asset `{qb}` without deprecation/quarantine warning"
                        )
    return errs


class _TrustedParser(argparse.ArgumentParser):
    def error(self, message):
        # Malformed trusted arguments are a gate failure. Do not echo inputs.
        raise ValueError("invalid trusted arguments")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    options = argv[:argv.index("--")] if "--" in argv else argv
    requested = any(arg.startswith("--tr") for arg in options)
    parser = _TrustedParser if requested else argparse.ArgumentParser
    ap = parser(description="Unified V4 Knowledge Pack Fact & Anti-Hallucination Verifier",
                allow_abbrev=not requested, add_help=not requested)
    ap.add_argument("pack_dir", help="Knowledge pack directory")
    ap.add_argument("repo", help="Source repository or quarantined snapshot path")
    ap.add_argument("--manifest", default=None, help="Optional workspace YAML manifest")
    ap.add_argument("--label", default=None, help="Optional repo label in workspace manifest")
    ap.add_argument("--tier0-max-lines", type=int, default=120, help="Tier 0 AGENTS.md line cap (default 120)")
    ap.add_argument("--allow-missing-json", action="store_true")
    ap.add_argument("--prev-snapshot", default=None)
    ap.add_argument("--allowlist-drops", default=None)
    ap.add_argument("--check-single-read-index", action="store_true")
    ap.add_argument("--check-doc-consistency", action="store_true")
    ap.add_argument("--require-resolved", action="store_true", help="Also block unresolved surface candidates")
    ap.add_argument("--strict-v4", action="store_true", help="Enable RSI v4.2 4 anti-hallucination & quarantine static checks")
    ap.add_argument("--json-out", default=None)
    # Keep legacy abbreviation resolution (e.g. --t for --tier0-max-lines).
    if requested or "--help" in options or "-h" in options:
        ap.add_argument("--trusted-resolution-ledger", action="append", metavar="PATH",
                        help="Reviewer only: external 0600 trusted-resolution-ledger/1 for a full strict blind check")
        ap.add_argument("--trusted-resolution-pin", action="append", metavar="SHA256",
                        help="Independent SHA-256 of the exact ledger bytes, required with the ledger")
    if not requested:
        return _verify(ap.parse_args(argv), None)
    try:
        args = ap.parse_args(argv)
        roots = tuple(Path(os.path.abspath(p)).resolve(strict=True) for p in (args.pack_dir, args.repo))
        ledger, before = _read_trusted(args, roots)
    except (OSError, ValueError, RuntimeError):
        print("INVALID_TRUSTED_RESOLUTION_INPUT")
        return 1
    try:
        return _verify(args, (ledger, before, roots))
    except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError, AttributeError,
            RuntimeError, zlib.error, re.error):
        print("TRUSTED_RESOLUTION_VERIFICATION_FAILED")
        return 1


def _verify(args, trusted) -> int:
    pack = os.path.abspath(args.pack_dir)
    repo = os.path.abspath(args.repo)
    gen = os.path.join(pack, "generated")
    _, logical_sha = resolve_repo_sha(repo)
    valid_shas = {logical_sha}
    try:
        blind = check_pack(repo, pack)
        if blind and (args.prev_snapshot or args.allowlist_drops or args.manifest):
            raise ValueError("EXTERNAL_BLIND_INPUT")
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError):
        reason = "INVALID_BLIND_SNAPSHOT_OR_PACK_BINDING"
        _write_report(args, json.dumps(dict(commit_sha=logical_sha, exit_code=1, errors=1,
            error_list=[reason], strict_v4_requested=args.strict_v4, require_resolved=args.require_resolved,
            coverage_status="NOT_CHECKED", unresolved_count=None)), trusted)
        print(reason)
        return 1

    md_files = sorted(glob.glob(os.path.join(pack, "**/*.md"), recursive=True))
    all_md = {os.path.relpath(p, pack).replace(os.sep, "/"): _read_text(p) for p in md_files}
    combined_md = "\n".join(all_md.values())

    errors: list[str] = []
    checked_links = checked_paths = checked_lines = checked_anchors = checked_loss = checked_md_diff = 0
    unauthorized_md_drops: list[dict[str, Any]] = []

    # 1. Internal Markdown links
    for rel, txt in all_md.items():
        base_dir = os.path.dirname(os.path.join(pack, rel))
        for m in re.finditer(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)", txt):
            tgt = m.group(1)
            if tgt.startswith(("http://", "https://", "file://", "mailto:")):
                continue
            checked_links += 1
            if not os.path.exists(os.path.join(base_dir, tgt)):
                errors.append(f"BROKEN_LINK in {rel}: {tgt}")

    # 2. Tiered Capacity Budgets
    if "AGENTS.md" not in all_md:
        errors.append("MISSING_TIER0: AGENTS.md not found")
    for rel, txt in all_md.items():
        lc = len(txt.splitlines())
        if rel == "AGENTS.md" and lc > args.tier0_max_lines:
            errors.append(f"CAPACITY_EXCEEDED Tier 0: {rel} has {lc} lines (>{args.tier0_max_lines})")
        elif rel in TIER1_2 and lc > 160:
            errors.append(f"CAPACITY_EXCEEDED Tier 1/2: {rel} has {lc} lines (>160)")
        elif rel.startswith("details/") and lc > 250:
            errors.append(f"CAPACITY_EXCEEDED Tier 2.5: {rel} has {lc} lines (>250)")

    # 3. Generated JSON budget & commit_sha freshness
    std_jsons = ["repo-map.json", "hotspots.json", "dep-graph.json", "test-map.json", "findings.json", "index.json"]
    if os.path.isdir(gen):
        for fn in sorted(os.listdir(gen)):
            if not fn.endswith(".json"):
                continue
            jp = os.path.join(gen, fn)
            sz = os.path.getsize(jp)
            if sz > 40960:
                errors.append(f"CAPACITY_EXCEEDED Tier 3: generated/{fn} is {sz} bytes (>40960)")
            data = json.loads(_read_text(jp))
            if "commit_sha" in data and data["commit_sha"] not in valid_shas:
                errors.append(f"STALE_COMMIT_SHA in generated/{fn}: {data['commit_sha']} not in {sorted(valid_shas)}")
            if fn == "index.json" and args.check_single_read_index:
                lc_idx = len(_read_text(jp).splitlines())
                if sz > 28672 or lc_idx > 750:
                    errors.append(f"SINGLE_READ_INDEX_EXCEEDED: generated/index.json is {sz}B, {lc_idx} lines")
    if not args.allow_missing_json:
        for fn in std_jsons:
            if not os.path.isfile(os.path.join(gen, fn)):
                errors.append(f"MISSING_V3_JSON: generated/{fn}")

    # 4. No suffix guessing. Only repository-root paths are accepted.
    doc_errors, checked_paths, checked_lines = check_docs(all_md, {"repo": (repo, logical_sha)},
                                                         strict=args.strict_v4)
    errors.extend(doc_errors)
    surface_status, unresolved_count, actual_gaps = "NOT_CHECKED", None, None
    if args.require_resolved or (args.strict_v4 and not args.allow_missing_json):
        try:
            index = load_index(gen, logical_sha)
            surface_path = Path(gen) / "surface-denominator.json"
            surface = _strict_json(surface_path.read_bytes()) if trusted else json.loads(surface_path.read_text())
            surface_status = surface.get("coverage_status", "NOT_CHECKED")
            unresolved_count = surface.get("unresolved_count")
            if args.require_resolved and surface_status != "STATIC_ONLY":
                errors.append(_NATIVE_BLOCK)
            if args.require_resolved or "ledger" in surface or "ledger" in index or surface.get("summary_only"):
                if "ledger" not in index:
                    raise ValueError("missing postings ledger")
                rows = read_ledger(gen, "inventory", logical_sha, surface["ledger"])
                actual_gaps = len(rows.get("go_unresolved", [])) + len(rows.get("python_unresolved", []))
                blocked = bool(actual_gaps or rows.get("missing_routes") or rows.get("extra_routes"))
                expected_status = "BLOCKED" if blocked else "STATIC_ONLY"
                if actual_gaps != unresolved_count or surface_status != expected_status:
                    errors.append("LEDGER_STATUS_MISMATCH: unresolved count or status changed")
                for k, count in surface["denominator_counts"].items():
                    kind = {"go_functions_and_methods": "go_functions", "go_interface_implementations": "go_implementations",
                            "sql_or_orm_tables": "tables", "redis_or_prefixed_keys": "redis_keys"}.get(k, k)
                    if kind in rows and len(rows[kind]) != count:
                        errors.append(f"LEDGER_COUNT_MISMATCH: {k}")
                for fn in ["test-map", "dep-graph", "repo-map"]:
                    if json.loads((Path(gen) / (fn + ".json")).read_text()).get("ledger") != surface["ledger"]:
                        errors.append(f"INCOMPLETE_LEDGER in {fn}")
        except (OSError, EOFError, ValueError, TypeError, KeyError) as exc:
            errors.append(f"INCOMPLETE_LEDGER: {exc}")

    # 5. Self-Invalidating Fingerprint Probe
    findings_p = os.path.join(gen, "findings.json")
    if os.path.isfile(findings_p):
        for f in json.loads(_read_text(findings_p)).get("findings", []):
            checked_anchors += 1
            fp = os.path.join(repo, f["file"])
            if not os.path.isfile(fp):
                errors.append(f"NEEDS_REVERIFY [{f['id']}]: file removed {f['file']}")
                continue
            lines = _read_text(fp).splitlines()
            ln = int(f["line"])
            win = "\n".join(lines[max(0, ln - 4) : min(len(lines), ln + 4)])
            if not re.search(f["expect_regex"], win):
                errors.append(f"NEEDS_REVERIFY [{f['id']}]: {f['file']}:{ln} no longer matches /{f['expect_regex']}/")

    # 6. Loss Check
    loss_p = os.path.join(gen, "loss-anchors.json")
    if os.path.isfile(loss_p):
        for item in json.loads(_read_text(loss_p)).get("anchors", []):
            checked_loss += 1
            if item["token"] not in combined_md:
                errors.append(f"DROPPED_FACT ({item.get('kind', 'anchor')}): `{item['token']}` missing")

    # 7. Previous snapshot regression diff
    if args.prev_snapshot:
        prev_pack = os.path.abspath(args.prev_snapshot)
        prev_md_files = sorted(glob.glob(os.path.join(prev_pack, "**/*.md"), recursive=True))
        prev_md = {os.path.relpath(p, prev_pack).replace(os.sep, "/"): _read_text(p) for p in prev_md_files}
        allow_keys: set[str] = set()
        if args.allowlist_drops and os.path.isfile(args.allowlist_drops):
            raw_a = json.loads(_read_text(args.allowlist_drops))
            allow_keys = set(raw_a if isinstance(raw_a, list) else raw_a.get("authorized_drops", []))
        checked_md_diff, unauthorized_md_drops = check_md_regression_diff(prev_md, all_md, allow_keys)
        for d in unauthorized_md_drops:
            errors.append(f"DROPPED_MD_FACT ({d['kind']} {d['source_file']}:{d['line']}): `{d['display']}`")

    # 9. Compiler-grade Go AST call-arity consistency
    doc_consistency_errors = 0
    if args.check_doc_consistency:
        dc_errs = check_go_ast_doc_consistency(all_md, repo)
        doc_consistency_errors = len(dc_errs)
        errors.extend(dc_errs)

    # 10. RSI v4.2 Anti-Hallucination & Quarantine static gates
    v4_strict_errors = 0
    if args.strict_v4:
        label = args.label or os.path.basename(repo.rstrip("/"))
        _, q_docs = _parse_workspace_yaml(args.manifest, label)
        s_errs = check_v4_anti_hallucination_gates(all_md, q_docs)
        v4_strict_errors = len(s_errs)
        errors.extend(err for err in s_errs if err not in errors)

    adjudication = {}
    if trusted:
        # All-or-nothing. Only the sole native unresolved gate may change exit status.
        native_blocked = _NATIVE_BLOCK in errors
        if errors == [_NATIVE_BLOCK]:
            try:
                _check_resolution(trusted[0], blind, logical_sha, surface, gen, actual_gaps, rows)
            except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError, zlib.error):
                errors.append("INVALID_TRUSTED_RESOLUTION")
            else:
                errors.pop()
        elif not errors:
            errors.append("NO_UNRESOLVED_SURFACE_TO_ADJUDICATE")
        adjudication = dict(
            native_unresolved_blocked=native_blocked,
            trusted_resolution_ledger_sha256=args.trusted_resolution_pin[0],
            trusted_adjudication_status="REJECTED" if errors else "CLOSED_BY_TRUSTED_LEDGER",
            adjudicated_count=0 if errors else actual_gaps,
            unadjudicated_count=actual_gaps if errors else 0,
        )

    exit_code = 1 if errors else 0
    summary = {
        "verifier_version": "v4.1",
        "scope": "VISIBLE_ONLY" if blind else "MAINTENANCE",
        "strict_v4_requested": args.strict_v4,
        "require_resolved": args.require_resolved,
        "coverage_status": surface_status,
        "unresolved_count": unresolved_count,
        "pack_dir": pack,
        "repo": repo,
        "commit_sha": logical_sha,
        "exit_code": exit_code,
        "errors": len(errors),
        "error_list": errors,
        "md_files": len(all_md),
        "checked_links": checked_links,
        "checked_paths": checked_paths,
        "checked_lines": checked_lines,
        "checked_anchors": checked_anchors,
        "checked_md_diff_anchors": checked_md_diff,
        "unauthorized_md_regression_drops": len(unauthorized_md_drops),
        "doc_consistency_errors": doc_consistency_errors,
        "v4_strict_errors": v4_strict_errors,
        **adjudication,
    }
    if args.json_out:
        _write_report(args, json.dumps(summary, ensure_ascii=False, indent=2), trusted)

    print(
        f"V4 UNIFIED VERIFY: md={len(all_md)} links={checked_links} paths={checked_paths} "
        f"lines={checked_lines} anchors={checked_anchors} ast_consistency_errs={doc_consistency_errors} "
        f"v4_strict_errs={v4_strict_errors}"
    )
    if errors:
        print(f"FAILED ({len(errors)} errors):")
        for e in errors[:40]:
            print("  -", e)
        return 1
    print(f"Pack integrity OK @ {logical_sha[:12]}. Surface: {surface_status}, unresolved: {unresolved_count}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
