"""Trusted evaluator intake for dual-track verification.

The evaluator calls freeze(..., arm=arm) separately at each handoff, saves
snapshot_id, arm, feedback_limit and events privately and pins the resulting
file SHA-256 outside the submission. Supply expected_arm independently of
that file. POSIX owner-only inboxes must use distinct unprivileged UIDs for
the target custodian, developer and each applicable track author. No chmod,
copying or backfilling after freeze: ctime and path are part of the seal.
This checks the handoffs, not the history of external authoring sessions.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import time

from l6_native import digest, relative, require


ROLES = ("target", "prediction", "track_a", "first_draft", "track_b", "final")
ARM_SPECS = {
    "A": dict(feedback_limit=0, orders=(("target", "first_draft", "final", "track_b"),)),
    "B": dict(feedback_limit=1, orders=(("target", "first_draft", "track_b", "final"),)),
    "C": dict(feedback_limit=1, orders=(ROLES, ("target", "track_a", "prediction", *ROLES[3:]))),
}
READS = {
    "target": ["parent", "task"],
    "prediction": ["parent", "task"],
    "track_a": ["parent", "task"],
    "first_draft": ["parent", "task", "prediction"],
    "track_b": ["parent", "task", "anonymous_first_diff"],
    "final": ["parent", "task", "prediction", "first_draft", "diagnostics"],
}
READS_BY_ARM = {
    arm: {
        "target": READS["target"],
        "first_draft": ["parent", "task"],
        "track_b": READS["track_b"],
        "final": ["parent", "task", "first_draft"] + (["diagnostics"] if arm == "B" else []),
    }
    for arm in ("A", "B")
}
READS_BY_ARM["C"] = READS


def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def pinned_json(path, pin):
    p = Path(path)
    require(not p.is_symlink() and p.is_file() and p.stat().st_nlink == 1, "INVALID_PINNED_FILE")
    require(p.stat().st_uid == os.geteuid() and not p.stat().st_mode & 0o077, "UNPROTECTED_EVALUATOR_FILE")
    data = p.read_bytes()
    require(digest(data) == pin, "EXTERNAL_PIN_MISMATCH")
    return json.loads(data)


def _capture(role, path, *, arm="C"):
    require(isinstance(arm, str) and arm in READS_BY_ARM and isinstance(role, str) and role in READS_BY_ARM[arm],
            "INVALID_ROLE_FOR_ARM")
    path = Path(path).absolute()
    require(path == path.resolve(strict=True), "ALIASED_PATH")
    uid = path.stat().st_uid
    require(uid > 0 and uid != os.geteuid(), "NON_INDEPENDENT_OWNER")
    content = {}
    changes = []
    writes = []
    root = path if path.is_dir() else path.parent
    for item in [root, *sorted(root.rglob("*"))]:
        st = item.lstat()
        require(st.st_uid == uid and not st.st_mode & 0o077, "SHARED_READ_ACCESS")
        changes.append(st.st_ctime_ns)
        if stat.S_ISDIR(st.st_mode):
            continue
        require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "ALIASED_FILE")
        writes.append(st.st_mtime_ns)
        key = relative(item.relative_to(root).as_posix())
        content[key] = item.read_bytes()
        require(item.lstat().st_ctime_ns == st.st_ctime_ns, "CHANGED_DURING_CAPTURE")
    require(content and (path.is_dir() or set(content) == {path.name}), "MIXED_ROLE_MATERIAL")
    hashes = {key: digest(blob) for key, blob in content.items()}
    event = dict(role=role, author_uid=uid, path_sha256=digest(os.fsencode(path)),
                 sha256=digest(canonical(hashes)), earliest_ctime_ns=min(changes),
                 latest_ctime_ns=max(changes), earliest_write_ns=min(writes),
                 latest_write_ns=max(writes), read_scope=READS_BY_ARM[arm][role].copy())
    return event, content


def freeze(role, path, *, arm="C"):
    event, _ = _capture(role, path, arm=arm)
    return dict(event, sealed_ns=time.time_ns())


def collect(paths, custody, pin, snapshot_id, *, expected_arm="C"):
    ledger = pinned_json(custody, pin)
    require(isinstance(expected_arm, str) and expected_arm in ARM_SPECS and ledger.get("arm") == expected_arm,
            "ARM_MISMATCH")
    spec = ARM_SPECS[expected_arm]
    require(type(ledger.get("feedback_limit")) is int and ledger["feedback_limit"] == spec["feedback_limit"],
            "INVALID_FEEDBACK_POLICY")
    require(ledger["snapshot_id"] == snapshot_id, "STALE_CUSTODY")
    require(set(paths) == set(READS_BY_ARM[expected_arm]), "MISSING_OR_UNEXPECTED_ROLE_PATH")
    events = ledger.get("events")
    require(isinstance(events, list) and all(isinstance(e, dict) for e in events)
            and tuple(e.get("role") for e in events) in spec["orders"], "INVALID_FREEZE_ORDER")
    roots = [p.resolve() if p.is_dir() else p.resolve().parent for p in map(Path, paths.values())]
    for i, root in enumerate(roots):
        for previous in roots[:i]:
            require(not root.is_relative_to(previous) and not previous.is_relative_to(root),
                    "OVERLAPPING_ROLES")
        require(not Path(custody).resolve().is_relative_to(root), "SHARED_CUSTODY")
    materials = {}
    owners = {}
    hashes = set()
    previous = 0
    for sealed in events:
        role = sealed["role"]
        event, content = _capture(role, paths[role], arm=expected_arm)
        stamp = sealed.get("sealed_ns")
        require(canonical(sealed) == canonical(dict(event, sealed_ns=stamp)), "STALE_OR_MIXED_SEAL")
        require(type(stamp) is int and previous < stamp <= time.time_ns()
                and max(event["latest_ctime_ns"], event["latest_write_ns"]) <= stamp, "INVALID_FREEZE_TIME")
        if role in ("first_draft", "track_b", "final"):
            require(min(event["earliest_ctime_ns"], event["earliest_write_ns"]) > previous,
                    "OUT_OF_ORDER_MATERIAL")
        previous = stamp
        # C binds the developer at prediction. A/B first bind them at first_draft.
        if role == "final" or (role == "first_draft" and expected_arm == "C"):
            require(owners["developer"] == event["author_uid"], "WRONG_PATCH_AUTHOR")
        else:
            require(event["author_uid"] not in owners.values(), "SHARED_AUTHOR")
            owner = "developer" if role in ("prediction", "first_draft") else role
            owners[owner] = event["author_uid"]
        if role in ("target", "track_a", "track_b"):
            for name, blob in content.items():
                if name != "manifest.json":
                    require(digest(blob) not in hashes, "REUSED_TEST_CONTENT")
                    hashes.add(digest(blob))
        materials[role] = content
    return materials, events
