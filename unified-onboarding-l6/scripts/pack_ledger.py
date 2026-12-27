"""Lossless local indexes. Summary budgets never apply to these rows."""
from __future__ import annotations

import gzip
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

VERSION = "v4.1"
SIZE = 1500


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def write_ledger(generated, name, commit, config, datasets):
    root = Path(generated) / name
    root.mkdir(parents=True, exist_ok=True)
    manifest = {"version": VERSION, "commit_sha": commit, "config": config,
                "counts": {}, "shards": []}
    for kind, rows in sorted(datasets.items()):
        manifest["counts"][kind] = len(rows)
        for i in range(0, len(rows), SIZE):
            group = rows[i:i + SIZE]
            body = b"".join(encode({"id": sha(encode([kind, row])), "value": row}) + b"\n" for row in group)
            # CPython 3.10 and 3.11 use different OS tags even on the same
            # host. Freeze the Unix tag used by the published v4.1 shards.
            raw = bytearray(gzip.compress(body, compresslevel=9, mtime=0))
            raw[9] = 3
            path = f"{kind}-{i // SIZE:05}.jsonl.gz"
            (root / path).write_bytes(raw)
            manifest["shards"].append({"kind": kind, "file": path, "count": len(group), "sha256": sha(raw)})
    raw = encode(manifest) + b"\n"
    (root / "manifest.json").write_bytes(raw)
    return {"path": name + "/manifest.json", "sha256": sha(raw), "version": VERSION, "counts": manifest["counts"]}


def read_ledger(generated, name, commit, reference, *, select=None):
    """Fail closed on a missing, substituted or stale manifest/shard, including unselected shards."""
    root = Path(generated) / name
    raw = (root / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    if (reference["path"] != name + "/manifest.json" or sha(raw) != reference["sha256"] or
            manifest["version"] != VERSION or manifest["commit_sha"] != commit or
            not manifest["counts"] or manifest["counts"] != reference["counts"]):
        raise ValueError(f"incomplete or stale {name} manifest")
    rows = {k: [] for k in manifest["counts"]}
    counts = dict.fromkeys(rows, 0)
    seen = set()
    for entry in manifest["shards"]:
        kind, path = entry["kind"], entry["file"]
        if path in seen or not re.fullmatch(r"[a-z0-9_]+-\d+\.jsonl\.gz", path) or not path.startswith(kind + "-"):
            raise ValueError(f"invalid {name} shard")
        seen.add(path)
        data = (root / path).read_bytes()
        if sha(data) != entry["sha256"]:
            raise ValueError(f"corrupt {name}/{path}")
        counts[kind] += entry["count"]
        if select is not None and kind not in select:
            continue
        group = gzip.decompress(data).splitlines()
        if len(group) != entry["count"]:
            raise ValueError(f"wrong count for {name}/{path}")
        for line in group:
            row = json.loads(line)
            if row["id"] != sha(encode([kind, row["value"]])):
                raise ValueError(f"wrong identity in {name}/{path}")
            rows[kind].append(row["value"])
    if counts != manifest["counts"]:
        raise ValueError(f"missing rows in {name}")
    return rows


def qualified(definition):
    return ".".join(filter(None, [definition["pkg"], definition.get("receiver"), definition["name"]]))


def test_links(go, python):
    """AST call candidates. A test name, a comment or a text substring is insufficient."""
    candidates = defaultdict(list)
    for definition in go.get("functions", []) + python["definitions"]:
        candidates[definition["name"]].append(definition)
    rows = []
    for test in go.get("tests", []) + python["tests"]:
        for call in test.get("calls", []):
            target = call["name"]
            name = target.split(".")[-1]
            if test["file"].endswith(".go"):
                matches = [f for f in candidates[name] if f["file"].endswith(".go") and
                           f["rel_dir"] == test["rel_dir"] and f["pkg"] in (test["pkg"], test["pkg"].removesuffix("_test"))
                           and (bool(f.get("receiver")) == ("." in target) or target == f["pkg"] + "." + name)]
                evidence = "same_package_call_name"
            else:
                matches = [f for f in candidates[name] if f["file"].endswith(".py") and
                           (qualified(f) == target or ("." in target and qualified(f).endswith("." + target)))]
                evidence = "python_import_call"
            if len(matches) == 1:
                f = matches[0]
                rows.append({"symbol": name, "qualified": qualified(f), "source": f["file"],
                             "file": test["file"], "test_id": qualified(test), "line": test["line"],
                             "call_line": call["line"], "assertion_lines": test.get("assertions", []),
                             "basis": evidence, "status": "candidate"})
    return rows


def save_index(pack, idx, compact):
    """Externalize the entire posting list before producing a bounded navigation view."""
    generated = Path(pack) / "generated"
    buckets = ("routes", "symbols", "guard_tests", "redis_keys", "env_vars", "doc_toc",
               "doc_has_exception_or_cross_repo")
    rows = {key: list(idx[key].items()) for key in buckets}
    pointer = write_ledger(generated, "postings", idx["commit_sha"], {"buckets": buckets}, rows)
    view = dict(idx, ledger=pointer, summary_only=True)
    while len(compact(view).encode()) > 24576 or compact(view).count("\n") > 740:
        key = max(buckets, key=lambda k: len(encode(view[k])))
        size = len(view[key])
        if not size:
            raise ValueError("index metadata exceeds budget")
        view[key] = dict(list(view[key].items())[:size // 2])
    (generated / "index.json").write_text(compact(view), encoding="utf-8")
    return view


def load_index(generated, commit):
    index = json.loads((Path(generated) / "index.json").read_text())
    if index.get("commit_sha") != commit:
        raise ValueError("stale index")
    if "ledger" in index or index.get("summary_only") or index.get("index_version") == VERSION:
        rows = read_ledger(generated, "postings", commit, index["ledger"])
        index.update({k: dict(v) for k, v in rows.items()})
    return index
