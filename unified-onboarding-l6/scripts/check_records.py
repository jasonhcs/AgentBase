#!/usr/bin/env python3
"""Public, stdlib-only validation. No hidden denominator, execution or scoring."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

AUTHORITY = {
    "SPEC_CONFIRMED": "preserve_candidate",
    "OBSERVED_LEGACY_PENDING_CONFIRM": "observation_only",
    "KNOWN_DEFECT": "correction_target",
}
FIELDS = {
    "stage", "business_id", "version", "baseline", "change", "prediction",
    "forbidden", "source", "assertions", "uncovered_test_gap", "counterexample",
    "unresolved", "behavior_authority", "authority_basis",
}


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def keys(obj, fields):
    require(isinstance(obj, dict), "object required")
    require(set(obj) == fields, f"missing or unexpected fields {sorted(set(obj) ^ fields)}")


def strings(values, *, empty=False):
    return isinstance(values, list) and (empty or bool(values)) and all(map(text, values))


def anchor(item):
    if not text(item) or not re.fullmatch(r"[^:\s\\]+:[1-9]\d*", item):
        return False
    return not {"", ".", ".."}.intersection(item.split(":")[0].split("/"))


def validate_record(record, *, stage, prediction_sha256=None):
    """Validate one record against the requested stage and an externally frozen hash."""
    require(isinstance(record, dict) and stage in ("prediction", "final"), "invalid stage")
    r = record.copy()
    if "uncovered_gap" in r:
        gap = r.pop("uncovered_gap")
        require(r.setdefault("uncovered_test_gap", gap) == gap, "conflicting gap fields")
    final = stage == "final"
    keys(r, FIELDS | ({"receipt", "prediction_sha256"} if final else set()))
    require(r["stage"] == stage, "wrong stage")
    for name in ("business_id", "version", "counterexample", "uncovered_test_gap"):
        require(text(r[name]), name)
    require(strings(r["forbidden"]) and strings(r["unresolved"], empty=True), "forbidden / unresolved")
    require(anchor(r["source"]), "source must be a repository-relative path:line")
    baseline, change = r["baseline"], r["change"]
    require(isinstance(baseline, dict) and bool(baseline) and all(map(text, baseline)), "baseline")
    require(isinstance(change, dict) and len(change) == 1, "one changed condition required")
    key = next(iter(change))
    require(key in baseline and digest(baseline[key]) != digest(change[key]), "change must differ from baseline")
    keys(r["prediction"], {"baseline", "changed"})
    require(all(map(text, r["prediction"].values())), "prediction")
    authority = r["behavior_authority"]
    require(text(authority) and authority in AUTHORITY, "invalid behavior_authority")
    basis = r["authority_basis"]
    keys(basis, {"source", "version", "scope"})
    require(all(map(text, basis.values())), "authority_basis")
    assertions = r["assertions"]
    require(isinstance(assertions, list), "assertions")
    for item in assertions:
        keys(item, {"test_id", "anchor", "checks"})
        require(text(item["test_id"]) and anchor(item["anchor"]) and text(item["checks"]), "assertion")
    if not assertions:
        require(r["uncovered_test_gap"].startswith("NO_ASSERTION:") and
                text(r["uncovered_test_gap"].split(":", 1)[1]), "missing explicit assertion gap")
    else:
        require(not r["uncovered_test_gap"].startswith("NO_ASSERTION:"), "assertion gap contradicts evidence")

    prediction = {k: r[k] for k in FIELDS}
    prediction["stage"] = "prediction"
    frozen = digest(prediction)
    if final:
        require(frozen == prediction_sha256 == r["prediction_sha256"], "prediction changed or not bound")
        receipt = r["receipt"]
        keys(receipt, {"sha256", "test_ids", "business_id", "version", "prediction_sha256"})
        require(text(receipt["sha256"]) and re.fullmatch("[a-f0-9]{64}", receipt["sha256"]), "receipt digest")
        require(strings(receipt["test_ids"]) and len(set(receipt["test_ids"])) == len(receipt["test_ids"]),
                "receipt test_ids")
        require(all(receipt[k] == r[k] for k in ("business_id", "version", "prediction_sha256")), "receipt binding")
    return {"prediction_sha256": frozen, "record": r, "use": AUTHORITY[authority],
            "preserve_eligible": authority == "SPEC_CONFIRMED" and not r["unresolved"],
            "requires_independent_verification": True}


def reconcile(initial, *, frozen_sha256, shards):
    """Compare the worker's own post-submission shards. A manifest is frozen with the initial IDs."""
    keys(initial, {"version", "submission_sha256", "business_ids", "shard_plan"})
    require(text(initial["submission_sha256"]) and re.fullmatch("[a-f0-9]{64}", initial["submission_sha256"]),
            "initial submission digest")
    ids = initial["business_ids"]
    require(text(initial["version"]) and strings(ids) and len(set(ids)) == len(ids), "initial IDs")
    require(digest(initial) == frozen_sha256, "initial submission changed")
    plan = initial["shard_plan"]
    keys(plan, {"entry", "write"})
    require(all(strings(group) and len(group) == len(set(group)) for group in plan.values()), "shard plan")
    pending = {(side, name) for side, names in plan.items() for name in names}
    observed, gaps, seen = set(), [], set()
    elapsed_ms = 0
    require(isinstance(shards, list), "shards")
    for shard in shards:
        keys(shard, {"side", "name", "initial_sha256", "business_ids", "status", "unresolved", "elapsed_ms"})
        identity = (shard["side"], shard["name"])
        require(identity in pending and identity not in seen and shard["initial_sha256"] == frozen_sha256, "unplanned, duplicate or stale shard")
        seen.add(identity)
        require(type(shard["elapsed_ms"]) is int and shard["elapsed_ms"] >= 0, "elapsed_ms")
        elapsed_ms += shard["elapsed_ms"]
        require(shard["status"] in ("complete", "partial", "failed", "timeout"), "shard status")
        require(strings(shard["business_ids"], empty=True) and strings(shard["unresolved"], empty=True), "shard data")
        require(len(shard["business_ids"]) == len(set(shard["business_ids"])), "duplicate shard identity")
        if shard["status"] == "complete":
            pending.remove(identity)
        observed.update(shard["business_ids"])
        gaps.extend(shard["unresolved"])
    return {"initial": ids, "added_after_submission": sorted(observed.difference(ids)),
            "initial_only": sorted(set(ids).difference(observed)), "missing_or_failed": sorted(pending),
            "unresolved": gaps, "shards_complete": bool(observed) and not pending and not gaps,
            "shard_elapsed_ms": elapsed_ms, "verified": None}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["initial", "reconcile", "prediction", "final"])
    parser.add_argument("input", type=Path)
    parser.add_argument("--frozen-sha256")
    parser.add_argument("--shards", type=Path)
    parser.add_argument("--submission", type=Path)
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.input.read_text())
        if args.stage in ("initial", "reconcile"):
            first = args.stage == "initial"
            require(args.submission and args.submission.stat().st_size > 0, "missing first submission")
            require(hashlib.sha256(args.submission.read_bytes()).hexdigest() == data.get("submission_sha256"),
                    "submission changed")
            require(first or args.shards, "missing shards")
            result = reconcile(data, frozen_sha256=digest(data) if first else args.frozen_sha256,
                               shards=[] if first else json.loads(args.shards.read_text()))
            if first:
                result = {"initial_sha256": digest(data)}
        else:
            result = validate_record(data, stage=args.stage, prediction_sha256=args.frozen_sha256)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("shards_complete", True) else 1
    except (ValueError, OSError, TypeError, AttributeError) as exc:
        print(json.dumps({"invalid": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
