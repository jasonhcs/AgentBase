"""Trusted evaluator intake for dual-track verification.

The evaluator (outside participant workspaces) calls freeze() separately at
each handoff, saves {"snapshot_id": ..., "events": [...]} privately and pins
its file SHA-256 outside the submission. Never derive a trust pin from a
participant-provided manifest. POSIX owner-only inboxes must use distinct
unprivileged UIDs for the target custodian, developer, A and B. No chmod,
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
READS = {
    "target": ["parent", "task"],
    "prediction": ["parent", "task"],
    "track_a": ["parent", "task"],
    "first_draft": ["parent", "task", "prediction"],
    "track_b": ["parent", "task", "anonymous_first_diff"],
    "final": ["parent", "task", "prediction", "first_draft", "diagnostics"],
}


def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def pinned_json(path, pin):
    p = Path(path)
    require(not p.is_symlink() and p.is_file() and p.stat().st_nlink == 1, "INVALID_PINNED_FILE")
    require(p.stat().st_uid == os.geteuid() and not p.stat().st_mode & 0o077, "UNPROTECTED_EVALUATOR_FILE")
    data = p.read_bytes()
    require(digest(data) == pin, "EXTERNAL_PIN_MISMATCH")
    return json.loads(data)


def _capture(role, path):
    require(role in ROLES, "UNKNOWN_ROLE")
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
                 latest_write_ns=max(writes), read_scope=READS[role])
    return event, content


def freeze(role, path):
    event, _ = _capture(role, path)
    return dict(event, sealed_ns=time.time_ns())


def collect(paths, custody, pin, snapshot_id):
    roots = [p.resolve() if p.is_dir() else p.resolve().parent for p in paths.values()]
    for i, root in enumerate(roots):
        for previous in roots[:i]:
            require(not root.is_relative_to(previous) and not previous.is_relative_to(root),
                    "OVERLAPPING_ROLES")
        require(not Path(custody).resolve().is_relative_to(root), "SHARED_CUSTODY")
    ledger = pinned_json(custody, pin)
    events = ledger["events"]
    require(ledger["snapshot_id"] == snapshot_id, "STALE_CUSTODY")
    roles = [e["role"] for e in events]
    require(roles in (list(ROLES), ["target", "track_a", "prediction", *ROLES[3:]]),
            "INVALID_FREEZE_ORDER")
    materials = {}
    owners = {}
    hashes = set()
    previous = 0
    for sealed in events:
        role = sealed["role"]
        event, content = _capture(role, paths[role])
        stamp = sealed["sealed_ns"]
        require(sealed == dict(event, sealed_ns=stamp), "STALE_OR_MIXED_SEAL")
        require(type(stamp) is int and previous < stamp <= time.time_ns()
                and max(event["latest_ctime_ns"], event["latest_write_ns"]) <= stamp, "INVALID_FREEZE_TIME")
        if role in ("first_draft", "track_b", "final"):
            require(min(event["earliest_ctime_ns"], event["earliest_write_ns"]) > previous,
                    "OUT_OF_ORDER_MATERIAL")
        previous = stamp
        if role in ("first_draft", "final"):
            require(owners["prediction"] == event["author_uid"], "WRONG_PATCH_AUTHOR")
        else:
            require(event["author_uid"] not in owners.values(), "SHARED_AUTHOR")
            owners[role] = event["author_uid"]
        if role in ("target", "track_a", "track_b"):
            for name, blob in content.items():
                if name != "manifest.json":
                    require(digest(blob) not in hashes, "REUSED_TEST_CONTENT")
                    hashes.add(digest(blob))
        materials[role] = content
    return materials, events
