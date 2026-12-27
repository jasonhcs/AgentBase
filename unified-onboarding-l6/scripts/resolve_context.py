#!/usr/bin/env python3
"""Rank live definitions, direct callees and original assertion candidates separately."""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from collections import defaultdict
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from extract_v4 import list_clean_files, resolve_repo_sha, run_go_ast_semantic
from pack_ledger import load_index, qualified, read_ledger, test_links
from python_surface import analyze_python
from source_anchors import anchors, check_anchor
from blind_pack import check_pack


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def rank(token, definition):
    name = definition["name"]
    full = qualified(definition)
    receiver = definition.get("receiver")
    aliases = [full, definition["file"] + ":" + full]
    if receiver:
        aliases += [receiver + "." + name, definition["pkg"] + ".(" + receiver + ")." + name]
    aliases += [definition["file"] + ":" + name]
    if token in aliases:
        return 0
    if token == name:
        return 1
    if "." in token or "/" in token or ":" in token:
        return 5
    if token.casefold() == name.casefold():
        return 2
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name).replace("_", " ")
    if token.casefold() in words.casefold().split() or name.endswith(token) and token[:1].isupper():
        return 3
    return 4 if token.casefold() in name.casefold() else 5


def resolve_two_stage_context(
    repo: str,
    pack_dir: str,
    query: str,
    *,
    max_docs: int = 2,
    max_source_hops: int = 4,
    context_radius: int = 10,
) -> dict[str, Any]:
    root, pack = Path(repo).resolve(), Path(pack_dir).resolve()
    gen = pack / "generated"
    commit = resolve_repo_sha(str(root))[1]
    tokens = list(dict.fromkeys(t for t in re.split(r"[\s,|]+", query) if t))
    unresolved, ambiguous, matched_docs, hops = [], [], [], []
    reads, admitted, index = [], None, {}
    result = {"resolver_version": "v4.1", "query": query, "commit_sha": commit,
              "stage1_pack_files_read": reads, "stage1_matched_docs": matched_docs,
              "stage2_live_source_hops": hops, "unresolved_anchors": unresolved,
              "ambiguous_symbols": ambiguous, "complete": False,
              "stage2_live_source_hops_count": 0, "stage1_pack_reads_count": 0}
    try:
        check_pack(root, pack)
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError):
        unresolved.append({"reason": "invalid_snapshot_or_pack_binding"})
        return result
    try:
        if (gen / "index.json").exists():
            index = load_index(gen, commit)
            reads.append("generated/index.json")
        if (gen / "surface-denominator.json").exists():
            summary = json.loads((gen / "surface-denominator.json").read_text())
            if "ledger" in summary or "ledger" in index or summary.get("summary_only"):
                if "ledger" not in index:
                    raise ValueError("missing postings index")
                data = read_ledger(gen, "inventory", commit, summary["ledger"], select={"admitted_files"})
                admitted = data["admitted_files"]
        elif (gen / "inventory").exists():
            raise ValueError("missing inventory summary")
    except (OSError, EOFError, ValueError, KeyError, TypeError) as exc:
        unresolved.append({"reason": "incomplete_ledger", "detail": str(exc)})
        return result
    if admitted is None:
        admitted = list_clean_files(str(root))[0]
    admitted = set(admitted)
    cache = {}
    lines = {}

    def read_source(file):
        if file not in lines:
            lines[file] = _read(str(root / file)).splitlines()
        return lines[file]

    def valid(file, spec, doc):
        reason = check_anchor(root, file, spec, cache)
        if reason or file not in admitted:
            unresolved.append({"file": file, "line": spec, "doc": doc, "reason": reason or "excluded"})
            return False
        return True

    scores = defaultdict(int)
    for bucket in ("symbols", "routes", "guard_tests", "redis_keys", "env_vars"):
        for key, docs in index.get(bucket, {}).items():
            for token in tokens:
                if token.casefold() in key.casefold():
                    for doc in docs:
                        scores[doc] += 10 if token == key else 1
    # Include matching text even when documents have no postings for a topic.
    docs = {}
    for path in sorted(pack.rglob("*.md")):
        if not path.resolve().is_relative_to(pack):
            continue
        rel = path.relative_to(pack).as_posix()
        text = _read(str(path))
        reads.append(rel)
        matched = [line for line in text.splitlines() if any(t.casefold() in line.casefold() for t in tokens)]
        if matched:
            scores[rel] += 1
            docs[rel] = matched
    cited = []
    for rel in sorted(docs, key=lambda d: (-scores[d], d)):
        if len(matched_docs) < max_docs:
            matched_docs.append({"doc": rel, "score": scores[rel], "excerpts": docs[rel]})
        for line in docs[rel]:
            for file, spec in anchors(line):
                if valid(file, spec, rel) and spec:
                    cited.append((file, int(spec.split("-")[0])))
    for file, spec in anchors(query):
        if valid(file, spec, "query") and spec:
            cited.insert(0, (file, int(spec.split("-")[0])))

    files = sorted(f for f in admitted if f.endswith((".py", ".go")) and (root / f).is_file()
                   and (root / f).resolve().is_relative_to(root))
    go = run_go_ast_semantic(str(root), files) if any(f.endswith(".go") for f in files) else {}
    python = analyze_python(root, files)
    defs = go.get("functions", []) + go.get("definitions", []) + python["definitions"]
    by_name = defaultdict(list)
    for f in defs:
        by_name[f["name"]].append(f)
    primary = []
    for token in tokens:
        if list(anchors(token)) or not re.fullmatch(r"(?:[\w./-]+\.(?:go|py):)?[\w.()]+", token):
            continue
        ranked = [(rank(token, f), f) for f in defs]
        best = min((r for r, _ in ranked), default=5)
        if best == 5:
            if not cited or token[:1].isupper() or "." in token:
                unresolved.append({"symbol": token, "reason": "no_definition"})
            continue
        matches = [f for r, f in ranked if r == best]
        if best == 4:
            unresolved.append({"symbol": token, "reason": "substring_only"})
        if len(matches) > 1:
            ambiguous.append({"symbol": token, "candidates": [f["file"] + ":" + qualified(f) for f in matches]})
        primary.extend((best, f) for f in matches)

    seen, selected, direct = set(), [], []
    def add(f, kind):
        key = (f["file"], f["line"], f["end_line"])
        if key in seen:
            return
        seen.add(key)
        if len(hops) >= max_source_hops:
            if kind == "definition":
                unresolved.append({"symbol": qualified(f), "reason": "display_limit"})
            return
        source = read_source(f["file"])
        start, end = f["line"], f["end_line"]
        if not 1 <= start <= end <= len(source):
            unresolved.append({"symbol": qualified(f), "reason": "out_of_bounds"})
            return
        hops.append({"file": f["file"], "anchor_line": start, "range": f"{start}-{end}",
                     "kind": kind, "symbol": qualified(f),
                     "code": "\n".join(f"{n}: {source[n - 1]}" for n in range(start, end + 1))})
        selected.append(f)

    for _, f in sorted(primary, key=lambda pair: pair[0]):
        add(f, "definition")
    if not primary and not unresolved:
        for file, line in cited:
            enclosing = [f for f in defs if f["file"] == file and f["line"] <= line <= f["end_line"]]
            if enclosing:
                add(min(enclosing, key=lambda f: f["end_line"] - f["line"]), "cited_definition")
            elif not file.endswith((".go", ".py")) and len(hops) < max_source_hops:
                add({"file": file, "pkg": "", "name": "", "line": max(1, line - context_radius),
                     "end_line": min(len(read_source(file)), line + context_radius)}, "context")
            else:
                unresolved.append({"file": file, "line": line, "reason": "no_enclosing_definition"})
    for f in list(selected):
        for call in f.get("calls", []):
            name = call["name"]
            candidates = by_name[name.split(".")[-1]]
            related = [c for c in candidates if qualified(c) == name or
                       ("." not in name and c["pkg"] == f["pkg"] and not c.get("receiver")) or
                       ("." in name and c.get("receiver") and c.get("receiver") == f.get("receiver")
                        and c["pkg"] == f["pkg"])]
            direct.append(dict(call, caller=qualified(f), targets=[qualified(c) for c in related]))
            if len(related) == 1:
                add(related[0], "direct_call")

    wanted = {(f["file"], qualified(f)) for f in selected}
    links = []
    for row in test_links(go, python):
        if (row["source"], row["qualified"]) not in wanted:
            continue
        source = read_source(row["file"])
        row["assertions"] = [{"line": n, "code": source[n - 1].strip()} for n in row["assertion_lines"]]
        links.append(row)
    if not hops and not unresolved:
        unresolved.append({"reason": "no_matching_definition_or_anchor"})
    result.update({
        "stage1_pack_reads_count": len(reads), "stage2_live_source_hops_count": len(hops),
        "direct_calls": direct, "test_candidates": links,
        "test_gap": None if links else "No unambiguous direct test call. Inspect adjacent branches independently.",
        "complete": bool(hops) and not unresolved and not ambiguous,
        "compiler_ast_matches": {
            "functions": selected,
            "interface_implementations": [im for im in go.get("implementations", [])
                                          if any(t in im["interface"] or t in im["implementer"] for t in tokens)],
            "error_boundary_alerts": [e for e in go.get("error_boundaries", [])
                                      if any(e["file"] == f["file"] and f["line"] <= e["line"] <= f["end_line"]
                                             for f in selected)]}})
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Two-stage V4 Knowledge Pack + 1-Hop Live AST Resolver")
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
    return 0 if bundle["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
