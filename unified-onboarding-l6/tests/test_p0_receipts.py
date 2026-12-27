"""Offline receipt replay. Set WEB, CA, COCKPIT and BASELINE_AST for the additional source comparison."""
import collections
import json
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pack_ledger import encode, load_index, read_ledger, sha
from source_anchors import anchors, check_docs

SOURCES = {"Web": "WEB", "CodingAgent": "CA", "cockpit": "COCKPIT"}


def read(path):
    return json.loads(Path(path).read_text())


def inventory(name):
    gen = ROOT / "packs" / name / "generated"
    d = read(gen / "surface-denominator.json")
    load_index(gen, d["commit_sha"])
    return d, read_ledger(gen, "inventory", d["commit_sha"], d["ledger"])


def source_checks(doc, roots):
    """Use source bytes and path identities, never copy source excerpts into the receipt."""
    text = doc.read_text()
    errors, paths, _ = check_docs({doc.name: text}, roots)
    assert not errors, errors
    entries = []
    for line in text.splitlines():
        for ref, spec in anchors(line):
            if len(roots) > 1:
                repo, _, file = ref.partition("/")
            else:
                repo, file = next(iter(roots)), ref
            path = roots[repo][0] / file
            data = path.read_bytes()
            if spec:
                numbers = list(map(int, spec.split("-")))
                data = b"".join(data.splitlines(keepends=True)[numbers[0] - 1:numbers[-1]])
            entries.append([ref, spec, sha(data)])
    assert entries, doc
    return {"doc_sha256": sha(doc.read_bytes()), "paths": paths, "references": len(entries),
            "numbered": sum(bool(spec) for _, spec, _ in entries), "anchors_sha256": sha(encode(entries))}


def replay():
    roots, packs, docs = {}, {}, {}
    for name, env in SOURCES.items():
        source = Path(os.environ[env])
        summary, rows = inventory(name)
        commit = summary["commit_sha"]
        roots[name] = (source, commit)
        for p in sorted((ROOT / "packs" / name).rglob("*.md")):
            docs[p.relative_to(ROOT).as_posix()] = source_checks(p, {name: roots[name]})
        packs[name] = {"commit_sha": commit, "manifest_sha256": summary["ledger"]["sha256"],
                       "coverage_status": summary["coverage_status"], "unresolved": summary["unresolved_count"]}
        if name == "Web":
            baseline = read(os.environ["BASELINE_AST"])["routes"]
            assert collections.Counter(map(encode, baseline)) == collections.Counter(map(encode, rows["go_routes"]))
            ids = sorted(sha(encode(row)) for row in baseline)
            assert len(ids) == len(set(ids)) == 632
            packs[name]["baseline_routes"] = {"unique": len(ids), "sorted_ids_sha256": sha(encode(ids)),
                                               "missing": 0, "extra": 0}
    docs["packs/cross-repo-contracts.md"] = source_checks(
        ROOT / "packs/cross-repo-contracts.md", {key: roots[key] for key in ("Web", "CodingAgent")})
    return {"scope": "static_tool_preflight", "baseline": "fb5c0ab4bea5aef34bd4d5bf3439dee0e42a1312",
            "packs": packs, "docs": docs}


def test_public_aggregates_only():
    hist = read(ROOT / "receipts/p0-history.json")
    assert hist["status"] == "reported" and hist["raw_scoring_records"] is None
    assert hist["rating_cells"] - hist["exact_agreement"] == 3
    assert hist["catalogue_timeout_exit"].count(124) == 1
    assert round(100 * hist["anchor_intersection"] / hist["anchor_union"], 1) == 56.1
    assert sum(g["full_hits"] for g in hist["groups"].values()) == 2
    assert sum(g["strict_hits"] for g in hist["groups"].values()) == 0


def test_pinned_ledgers_and_reverse_candidates():
    receipt = read(ROOT / "receipts/p0-static.json")
    gates = read(ROOT / "receipts/p0-gates.json")
    assert len(receipt["docs"]) == 31
    for doc, info in receipt["docs"].items():
        assert info["numbered"] and info["doc_sha256"] == sha((ROOT / doc).read_bytes())
    for name, pin in receipt["packs"].items():
        summary, rows = inventory(name)
        gate = gates["packs"][name]
        assert gate["commit_sha"] == pin["commit_sha"] == summary["commit_sha"]
        for key in ("integrity", "closure"):
            result = gate[key]
            assert result["strict_v4_requested"] and result["require_resolved"] == (key == "closure")
            assert result["coverage_status"] == summary["coverage_status"]
            assert result["unresolved_count"] == summary["unresolved_count"]
            blocked = key == "closure" and summary["coverage_status"] == "BLOCKED"
            assert result["exit_code"] == int(blocked)
            assert result["error_list"] == (["UNRESOLVED_SURFACE: static closure unavailable"] if blocked else [])
        assert pin["manifest_sha256"] == summary["ledger"]["sha256"]
        assert not any(key.startswith("node:") for key in rows["redis_keys"])
        assert "IF" not in rows["tables"]
        if name == "Web":
            ids = sorted(sha(encode(row)) for row in rows["go_routes"])
            assert len(ids) == len(set(ids)) == 632
            assert sha(encode(ids)) == pin["baseline_routes"]["sorted_ids_sha256"]
            assert any(r["symbol"] == "FinalizeRun" and r["file"].endswith("/bff_test.go")
                       and r["test_id"].startswith("bff.TestFinalizer")
                       and {1612, 1619} <= set(r["assertion_lines"]) for r in rows["test_links"])
        if name == "CodingAgent":
            assert summary["coverage_status"] == "BLOCKED"
            assert any(r["file"].endswith("/api/webv2_wire.go") for r in rows["go_unresolved"])


@pytest.mark.skipif(not all(os.getenv(key) for key in [*SOURCES.values(), "BASELINE_AST"]),
                    reason="source replay needs isolated pinned source copies and baseline Go AST output")
def test_independent_source_replay():
    assert replay() == read(ROOT / "receipts/p0-static.json")


if __name__ == "__main__":
    print(json.dumps(replay(), ensure_ascii=False, indent=2))

def test_unresolved_reconciliation():
    audit = read(ROOT / "receipts/p0-unresolved.json")
    for name, before, after, get_count in [("Web", 56, 56, 217), ("CodingAgent", 28, 25, 45)]:
        item = audit["packs"][name]
        d, rows = inventory(name)
        assert d["commit_sha"] == item["commit"] and d["coverage_status"] == "BLOCKED"
        assert d["unresolved_count"] == item["current_count"] == after
        groups = item["baseline_sites"]
        assert item["baseline_group_counts"] == {k: len(v) for k, v in groups.items()}
        assert sum(map(len, groups.values())) == item["baseline_count"] == before
        sites = [s for cat, group in groups.items() if cat != "database_connection" for s in group]
        assert collections.Counter(s["id"] for s in sites) == collections.Counter(
            sha(encode(["go_unresolved", row])) for row in rows["go_unresolved"])
        effects = {(r["file"], r["line"], r["call"]) for r in rows["python_effects"]
                   if r.get("classification") == "database_connection"}
        assert effects == {(r["file"], r["line"], r["call"]) for r in item["database_effects"]}
        for old in groups.get("database_connection", []):
            assert (old["file"], old["line"], "sqlite3.connect") in effects
            assert old["id"] == sha(encode(["python_unresolved", {
                "file": old["file"], "line": old["line"], "reason": "dynamic_signal_handler"}]))
        if os.getenv(SOURCES[name]):
            for s in sites + item["database_effects"]:
                data = (Path(os.environ[SOURCES[name]]) / s["file"]).read_bytes().splitlines()
                assert sha(data[s["line"] - 1]) == s["line_sha256"]
        assert sum("Get" in r["methods"] for r in rows["go_interface_candidates"]) == item["get_candidates"] == get_count
        assert sum("Get" in r["methods"] for r in rows["go_implementations"]) == item["get_implementations"] == 0
        if name == "CodingAgent":
            assert not any(r["file"].startswith("servers/forge-agent/") for r in rows["go_routes"])
            assert sum(s["file"].startswith("servers/forge-agent/") for s in sites) == 22
