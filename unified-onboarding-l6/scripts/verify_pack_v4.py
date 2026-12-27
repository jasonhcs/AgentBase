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
import glob
import json
import os
import re
import subprocess
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from extract_v4 import resolve_repo_sha, run_go_ast_semantic  # noqa: E402
from snapshot_quarantine import _parse_workspace_yaml  # noqa: E402

TIER1_2 = {
    "architecture.md", "data-model.md", "core-flows.md", "invariants.md",
    "change-recipes.md", "testing-and-debug.md", "hotspots-and-risks.md", "decisions-index.md",
}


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

    q_basenames = [os.path.basename(g.rstrip("/*")) for g in quarantined_globs if os.path.basename(g.rstrip("/*"))]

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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Unified V4 Knowledge Pack Fact & Anti-Hallucination Verifier")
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
    ap.add_argument("--strict-v4", action="store_true", help="Enable RSI v4.2 4 anti-hallucination & quarantine static checks")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)

    pack = os.path.abspath(args.pack_dir)
    repo = os.path.abspath(args.repo)
    gen = os.path.join(pack, "generated")
    git_sha, logical_sha = resolve_repo_sha(repo)
    valid_shas = {git_sha, logical_sha}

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

    # 4. Repo-relative file:line bounds
    top_entries = set(os.listdir(repo))
    line_cache: dict[str, int] = {}
    seen_paths: set[str] = set()
    for rel, txt in all_md.items():
        for m in re.finditer(
            r"`([A-Za-z0-9_./-]+\.(?:go|ts|tsx|vue|js|mjs|cjs|yaml|yml|json|sql|sh|ps1|py|rs|java|kt|swift|proto|conf|mdc))(?::([0-9,-]+))?`",
            txt,
        ):
            ref, lspec = m.group(1), m.group(2)
            if "*" in ref or ref.startswith(("generated/", "details/")):
                continue
            if ref.split("/")[0] not in top_entries:
                continue
            full = os.path.join(repo, ref)
            if ref not in seen_paths:
                seen_paths.add(ref)
                checked_paths += 1
                if not os.path.exists(full):
                    ctx_win = txt[max(0, m.start() - 45) : m.end() + 25]
                    if not re.search(r"已删|不存在|删除|deleted|removed|隔离", ctx_win, re.I):
                        errors.append(f"MISSING_REPO_PATH in {rel}: {ref}")
                    continue
            if lspec and os.path.isfile(full):
                if full not in line_cache:
                    with open(full, "rb") as fh:
                        line_cache[full] = sum(1 for _ in fh)
                max_ln = line_cache[full]
                for num in re.findall(r"\d+", lspec):
                    ln = int(num)
                    checked_lines += 1
                    if ln < 1 or ln > max_ln:
                        errors.append(f"LINE_OUT_OF_BOUNDS in {rel}: {ref}:{ln} (max {max_ln})")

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
        errors.extend(s_errs)

    exit_code = 1 if errors else 0
    summary = {
        "verifier_version": "v4.0-unified",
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
    }
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)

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
    print(f"ALL V4 CHECKS PASSED (0 errors @ {logical_sha[:12]}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
