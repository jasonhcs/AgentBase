#!/usr/bin/env python3
"""Stage 2 -> 3 Bridge: Two-Stage Knowledge-Pack + 1-Hop Source & LSP/AST Context Resolver.

Solves the closed-book compression paradox identified in the 16-round RSI retrospective:
  - Stage 1 (Fast Routing, <=4 pack reads): Searches `AGENTS.md` + `generated/index.json` +
    `generated/test-map.json` + `generated/findings.json` to select the top 2 matching pack docs
    and extract relevant lines (Design Why, Bypasses, Guard Tests).
  - Stage 2 (1-Hop Live Source & Compiler Verification): Automatically resolves cited `path:line`
    anchors against the actual source repository (`±10` lines of real code), attaches Go AST
    interface implementations / 1-hop error-remap warnings, and queries `gopls symbols` when
    installed so the coding agent NEVER guesses helper remaps or branch conditions from prose!
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from extract_v4 import run_go_ast_semantic  # noqa: E402


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def query_gopls_file_symbols(repo: str, rel_file: str) -> list[str]:
    gopls = shutil.which("gopls") or ("/root/go/bin/gopls" if os.path.isfile("/root/go/bin/gopls") else None)
    if not gopls or not rel_file.endswith(".go"):
        return []
    full = os.path.join(repo, rel_file)
    if not os.path.isfile(full):
        return []
    try:
        out = subprocess.check_output([gopls, "symbols", full], cwd=repo, text=True, stderr=subprocess.DEVNULL, timeout=10)
        return [ln.strip() for ln in out.splitlines() if ln.strip()][:20]
    except Exception:
        return []


def resolve_two_stage_context(
    repo: str,
    pack_dir: str,
    query: str,
    *,
    max_docs: int = 2,
    max_source_hops: int = 4,
    context_radius: int = 10,
) -> dict[str, Any]:
    repo_abs = os.path.abspath(repo)
    pack_abs = os.path.abspath(pack_dir)
    pack_reads: list[str] = []

    def read_pack(rel: str) -> str:
        p = os.path.join(pack_abs, rel)
        if os.path.isfile(p):
            if rel not in pack_reads:
                pack_reads.append(rel)
            return _read(p)
        return ""

    _ = read_pack("AGENTS.md")
    idx_raw = read_pack("generated/index.json")
    idx = json.loads(idx_raw) if idx_raw else {}

    tokens = [t for t in re.split(r"[\s,/|:]+", query.strip()) if len(t) >= 2]
    doc_scores: dict[str, int] = {}

    for bucket in ("routes", "symbols", "redis_keys", "env_vars", "guard_tests"):
        bmap = idx.get(bucket, {})
        for k, doc_list in bmap.items():
            for tok in tokens:
                if tok.lower() == k.lower():
                    for d in doc_list:
                        doc_scores[d] = doc_scores.get(d, 0) + 10
                elif tok.lower() in k.lower():
                    for d in doc_list:
                        doc_scores[d] = doc_scores.get(d, 0) + 4

    for d, headings in idx.get("doc_toc", {}).items():
        if d == "AGENTS.md":
            continue
        joined_h = " ".join(headings).lower()
        for tok in tokens:
            if tok.lower() in joined_h or tok.lower() in d.lower():
                doc_scores[d] = doc_scores.get(d, 0) + 3

    if not doc_scores and os.path.isfile(os.path.join(pack_abs, "details/auto-explicit-truths.md")):
        doc_scores["details/auto-explicit-truths.md"] = 1

    selected_docs = [d for d, _ in sorted(doc_scores.items(), key=lambda kv: (-kv[1], kv[0]))[:max_docs]]

    matched_excerpts: list[dict[str, Any]] = []
    anchor_candidates: list[tuple[str, int]] = []
    anchor_re = re.compile(
        r"`([A-Za-z0-9_./-]+\.(?:go|ts|tsx|vue|js|mjs|py|rs|java|yaml|yml|sql))(?::(\d+))?(?:-\d+)?`"
    )

    for d in selected_docs:
        txt = read_pack(d)
        lines = txt.splitlines()
        hit_lines: list[str] = []
        for i, ln in enumerate(lines):
            if any(tok.lower() in ln.lower() for tok in tokens):
                win = lines[max(0, i - 1) : min(len(lines), i + 3)]
                snippet = "\n".join(win)
                hit_lines.append(snippet)
                for am in anchor_re.finditer(snippet):
                    rpath = am.group(1)
                    lno = int(am.group(2)) if am.group(2) else 1
                    if os.path.isfile(os.path.join(repo_abs, rpath)):
                        anchor_candidates.append((rpath, lno))
                if len(hit_lines) >= 6:
                    break
        matched_excerpts.append({
            "doc": d,
            "score": doc_scores.get(d, 0),
            "excerpts": hit_lines if hit_lines else lines[:18],
        })
        if not anchor_candidates:
            for am in anchor_re.finditer(txt):
                rpath = am.group(1)
                lno = int(am.group(2)) if am.group(2) else 1
                if os.path.isfile(os.path.join(repo_abs, rpath)):
                    anchor_candidates.append((rpath, lno))
                    if len(anchor_candidates) >= max_source_hops:
                        break

    # Fallback: if pack didn't carry a direct file:line for a symbol query, locate via Go AST or git grep
    sem = run_go_ast_semantic(repo_abs)
    matched_ast_funcs = []
    matched_error_remaps = []
    matched_impls = []
    for f in sem.get("functions", []):
        if any(tok.lower() in f["name"].lower() or tok.lower() in f["file"].lower() for tok in tokens):
            matched_ast_funcs.append(f)
            if len(anchor_candidates) < max_source_hops:
                anchor_candidates.append((f["file"], int(f["line"])))
            if len(matched_ast_funcs) >= 8:
                break
    for eb in sem.get("error_boundaries", []):
        if any(tok.lower() in eb["func"].lower() or tok.lower() in eb["file"].lower() for tok in tokens):
            matched_error_remaps.append(eb)
    for im in sem.get("implementations", []):
        if any(tok.lower() in im["interface"].lower() or tok.lower() in im["implementer"].lower() for tok in tokens):
            matched_impls.append(im)

    # Deduplicate and read 1-hop live source windows
    seen_anc: set[tuple[str, int]] = set()
    source_hops: list[dict[str, Any]] = []
    for rpath, lno in anchor_candidates:
        bucket_ln = (lno // 10) * 10
        if (rpath, bucket_ln) in seen_anc:
            continue
        seen_anc.add((rpath, bucket_ln))
        full = os.path.join(repo_abs, rpath)
        if not os.path.isfile(full):
            continue
        flines = _read(full).splitlines()
        s_idx = max(0, lno - 1 - context_radius)
        e_idx = min(len(flines), lno + context_radius)
        numbered = [f"{idx + 1}: {flines[idx]}" for idx in range(s_idx, e_idx)]
        source_hops.append({
            "file": rpath,
            "anchor_line": lno,
            "range": f"{s_idx + 1}-{e_idx}",
            "code": "\n".join(numbered),
            "gopls_symbols": query_gopls_file_symbols(repo_abs, rpath)[:10],
        })
        if len(source_hops) >= max_source_hops:
            break

    return {
        "resolver_version": "v4.0-two-stage",
        "query": query,
        "stage1_pack_reads_count": len(pack_reads),
        "stage1_pack_files_read": pack_reads,
        "stage1_matched_docs": matched_excerpts,
        "stage2_live_source_hops_count": len(source_hops),
        "stage2_live_source_hops": source_hops,
        "compiler_ast_matches": {
            "functions": matched_ast_funcs[:6],
            "interface_implementations": matched_impls[:6],
            "error_boundary_alerts": matched_error_remaps[:6],
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Two-stage V4 Knowledge Pack + 1-Hop Live Source/LSP Resolver")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pack", required=True)
    ap.add_argument("--query", required=True)
    ap.add_argument("--max-docs", type=int, default=2)
    ap.add_argument("--max-hops", type=int, default=4)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)

    bundle = resolve_two_stage_context(
        args.repo, args.pack, args.query, max_docs=args.max_docs, max_source_hops=args.max_hops
    )
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(bundle, fh, ensure_ascii=False, indent=2)
    print(json.dumps(bundle, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
