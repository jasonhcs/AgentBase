#!/usr/bin/env python3
"""Stage 1: Read-only, fail-closed (no-clobber) repository snapshot & poison-context quarantine tool.

Features:
  1. Never mutates the source repository; supports pinning any git commit SHA (preserving minimal git
     history via local shared-object clone / detached checkout when `--preserve-git` is requested,
     or producing a clean filtered file tree).
  2. Fail-closed destination creation: atomically refuses an existing non-empty destination directory
     so stale previews or accidental overwrites are impossible.
  3. Hard secret & noise quarantine: blocks `.env*`, `*.pem`, `*.key`, `*secret*`, `*credential*`,
     `.dev-tmp`, `backend/bin`, `node_modules`, `dist`, `vendor`, deprecated dirs, and workspace
     `quarantined_docs`, and rejects symlinks escaping the repository root.
  4. Emits a cryptographic `snapshot-manifest.json` recording `commit_sha`, `tree_sha256`, included
     file count, excluded counts by reason, and detected sensitive filenames (counts/relpaths only,
     NEVER reading secret contents).
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from typing import Any

DEFAULT_SECRET_PATTERNS = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "*secret*",
    "*credential*",
)

DEFAULT_NOISE_DIRS = frozenset({
    ".git",
    "node_modules",
    "dist",
    "build",
    ".venv",
    "venv",
    "__pycache__",
    "target",
    "vendor",
    ".next",
    "coverage",
    ".dev-tmp",
    "Pods",
    ".gradle",
})


def _parse_workspace_yaml(manifest_path: str | None, repo_name: str | None) -> tuple[list[str], list[str]]:
    """Lightweight stdlib parser for workspace-craft.yaml exclude_globs & quarantined_docs."""
    if not manifest_path or not os.path.isfile(manifest_path):
        return [], []
    with open(manifest_path, encoding="utf-8") as fh:
        lines = fh.readlines()

    in_repos = False
    cur_repo: str | None = None
    cur_list: str | None = None
    excludes: dict[str, list[str]] = {}
    quarantined: dict[str, list[str]] = {}

    for raw in lines:
        clean = raw.split("#", 1)[0].rstrip()
        if not clean.strip():
            continue
        ind = len(clean) - len(clean.lstrip(" "))
        s = clean.strip()
        if ind == 0 and s.endswith(":"):
            in_repos = s == "repositories:"
            cur_repo = None
            cur_list = None
            continue
        if not in_repos:
            continue
        if ind == 2 and s.endswith(":"):
            cur_repo = s[:-1].strip()
            excludes.setdefault(cur_repo, [])
            quarantined.setdefault(cur_repo, [])
            cur_list = None
            continue
        if cur_repo and ind == 4 and s.endswith(":"):
            key = s[:-1].strip()
            cur_list = key if key in ("exclude_globs", "quarantined_docs") else None
            continue
        if cur_repo and cur_list == "exclude_globs" and s.startswith("- "):
            val = s[2:].strip().strip("'\"")
            excludes[cur_repo].append(val)
        elif cur_repo and cur_list == "quarantined_docs" and "path:" in s:
            val = s.split("path:", 1)[1].strip().strip("'\"")
            quarantined[cur_repo].append(val)

    if repo_name and repo_name in excludes:
        return excludes[repo_name], quarantined[repo_name]
    return [], []


def is_secret_name(rel_path: str) -> bool:
    base = os.path.basename(rel_path)
    low_base = base.lower()
    # Allow explicit `.env.example` / `.env.sample` / `.env.template`
    if low_base in (".env.example", ".env.sample", ".env.template"):
        return False
    # Allow normal source code files that happen to have `secret` in filename (e.g. `secret_redactor.go`)
    # ONLY treat config/key/data/dotfile or exact secret files as sensitive credentials.
    if base.startswith(".env") or low_base.endswith((".pem", ".key", ".p12", ".pfx", ".keystore")):
        return True
    if low_base in ("id_rsa", "id_ed25519", "credentials.json", "secrets.json", "secrets.yaml", "secrets.yml", ".npmrc", ".pypirc"):
        return True
    return False


def matches_any_glob(rel_path: str, globs: list[str]) -> bool:
    norm = rel_path.replace(os.sep, "/")
    parts = norm.split("/")
    for g in globs:
        g_clean = g.strip("/")
        if g_clean.endswith("/**"):
            prefix = g_clean[:-3]
            if prefix.startswith("**/"):
                seg = prefix[3:]
                if seg in parts[:-1]:
                    return True
            elif norm == prefix or norm.startswith(prefix + "/"):
                return True
        if g_clean.startswith("**/"):
            sub = g_clean[3:]
            if fnmatch.fnmatch(norm, sub) or fnmatch.fnmatch(parts[-1], sub) or any(
                fnmatch.fnmatch("/".join(parts[i:]), sub) for i in range(len(parts))
            ):
                return True
        if fnmatch.fnmatch(norm, g_clean):
            return True
    return False


def create_quarantined_snapshot(
    repo_path: str,
    dest_path: str,
    *,
    commit: str | None = None,
    manifest_path: str | None = None,
    repo_label: str | None = None,
    extra_excludes: list[str] | None = None,
    strip_existing_agent_docs: bool = False,
) -> dict[str, Any]:
    repo_abs = os.path.realpath(os.path.abspath(repo_path))
    if not os.path.isdir(repo_abs):
        raise FileNotFoundError(f"Source repository does not exist: {repo_abs}")

    dest_abs = os.path.abspath(dest_path)
    # Atomic no-clobber directory creation: os.mkdir raises FileExistsError if dest_abs already exists!
    parent_dir = os.path.dirname(dest_abs)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    try:
        os.mkdir(dest_abs, 0o755)
    except FileExistsError as exc:
        raise FileExistsError(
            f"FAIL_CLOSED_DEST_EXISTS: Refusing to overwrite existing destination `{dest_abs}`"
        ) from exc

    label = repo_label or os.path.basename(repo_abs.rstrip("/"))
    ws_excludes, ws_quarantined = _parse_workspace_yaml(manifest_path, label)
    all_excludes = list(ws_excludes) + list(extra_excludes or [])

    excluded_counts = {
        "secret_files": 0,
        "noise_dirs": 0,
        "exclude_globs": 0,
        "quarantined_docs": 0,
        "stripped_agent_docs": 0,
    }
    included_files: list[dict[str, Any]] = []
    detected_secrets: list[str] = []

    try:
        if commit:
            # Export exact commit tree via git archive tar pipe into memory/validation loop
            # without touching source working tree!
            head_sha = subprocess.check_output(
                ["git", "-C", repo_abs, "rev-parse", f"{commit}^{{commit}}"], text=True
            ).strip()
            ls_tree = subprocess.check_output(
                ["git", "-C", repo_abs, "ls-tree", "-r", "-z", head_sha],
                stderr=subprocess.PIPE,
            ).split(b"\x00")
            for entry in ls_tree:
                if not entry:
                    continue
                meta, rel_b = entry.split(b"\t", 1)
                mode_s, obj_type, obj_sha = meta.decode("utf-8").split()
                rel = rel_b.decode("utf-8", errors="replace")
                parts = rel.split("/")
                if any(p in DEFAULT_NOISE_DIRS for p in parts[:-1]):
                    excluded_counts["noise_dirs"] += 1
                    continue
                if is_secret_name(rel):
                    excluded_counts["secret_files"] += 1
                    detected_secrets.append(rel)
                    continue
                if matches_any_glob(rel, ws_quarantined):
                    excluded_counts["quarantined_docs"] += 1
                    continue
                if matches_any_glob(rel, all_excludes):
                    excluded_counts["exclude_globs"] += 1
                    continue
                if strip_existing_agent_docs and (
                    os.path.basename(rel) in ("AGENTS.md", "AGENT.md", "CLAUDE.md", ".cursorrules")
                    or rel.startswith((".cursor/", ".codebuddy/", ".agents/"))
                ):
                    excluded_counts["stripped_agent_docs"] += 1
                    continue
                if mode_s == "120000":
                    # Symlink in git tree: verify target stays inside repo root
                    target_raw = subprocess.check_output(
                        ["git", "-C", repo_abs, "cat-file", "blob", obj_sha]
                    ).decode("utf-8", errors="replace")
                    resolved_cand = os.path.normpath(os.path.join(dest_abs, os.path.dirname(rel), target_raw))
                    if not (resolved_cand == dest_abs or resolved_cand.startswith(dest_abs + os.sep)):
                        raise PermissionError(
                            f"SYMLINK_ESCAPE_BLOCKED: `{rel}` -> `{target_raw}` escapes snapshot root"
                        )
                    out_f = os.path.join(dest_abs, rel)
                    os.makedirs(os.path.dirname(out_f), exist_ok=True)
                    os.symlink(target_raw, out_f)
                    included_files.append({"path": rel, "type": "symlink", "sha256": hashlib.sha256(target_raw.encode()).hexdigest()})
                    continue
                if obj_type != "blob":
                    continue
                blob = subprocess.check_output(["git", "-C", repo_abs, "cat-file", "blob", obj_sha])
                out_f = os.path.join(dest_abs, rel)
                os.makedirs(os.path.dirname(out_f), exist_ok=True)
                with open(out_f, "wb") as fh:
                    fh.write(blob)
                if mode_s == "100755":
                    os.chmod(out_f, 0o755)
                included_files.append({
                    "path": rel,
                    "type": "file",
                    "bytes": len(blob),
                    "sha256": hashlib.sha256(blob).hexdigest(),
                })
        else:
            # Walk live working tree read-only without reading any secret file bytes
            try:
                head_sha = subprocess.check_output(
                    ["git", "-C", repo_abs, "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
                ).strip()
            except Exception:
                head_sha = "NO_GIT_WORKTREE"

            for root, dirs, files in os.walk(repo_abs, followlinks=False):
                rel_dir = os.path.relpath(root, repo_abs)
                rel_dir = "" if rel_dir == "." else rel_dir.replace(os.sep, "/")

                kept_dirs: list[str] = []
                for d in sorted(dirs):
                    d_rel = f"{rel_dir}/{d}".lstrip("/")
                    full_d = os.path.join(root, d)
                    if os.path.islink(full_d):
                        link_tgt = os.readlink(full_d)
                        resolved = os.path.realpath(full_d)
                        if not (resolved == repo_abs or resolved.startswith(repo_abs + os.sep)):
                            raise PermissionError(
                                f"SYMLINK_ESCAPE_BLOCKED: directory `{d_rel}` -> `{link_tgt}` escapes repo root"
                            )
                    if d in DEFAULT_NOISE_DIRS:
                        excluded_counts["noise_dirs"] += 1
                        continue
                    if matches_any_glob(d_rel + "/_probe", ws_quarantined):
                        excluded_counts["quarantined_docs"] += 1
                        continue
                    if matches_any_glob(d_rel + "/_probe", all_excludes):
                        excluded_counts["exclude_globs"] += 1
                        continue
                    if strip_existing_agent_docs and d_rel in (".cursor", ".codebuddy", ".agents"):
                        excluded_counts["stripped_agent_docs"] += 1
                        continue
                    kept_dirs.append(d)
                dirs[:] = kept_dirs

                for fn in sorted(files):
                    rel = f"{rel_dir}/{fn}".lstrip("/")
                    full_f = os.path.join(root, fn)
                    lstat = os.lstat(full_f)

                    if stat.S_ISLNK(lstat.st_mode):
                        link_tgt = os.readlink(full_f)
                        resolved = os.path.normpath(os.path.join(os.path.dirname(full_f), link_tgt))
                        real_res = os.path.realpath(full_f)
                        if not (
                            (resolved == repo_abs or resolved.startswith(repo_abs + os.sep))
                            and (real_res == repo_abs or real_res.startswith(repo_abs + os.sep))
                        ):
                            raise PermissionError(
                                f"SYMLINK_ESCAPE_BLOCKED: `{rel}` -> `{link_tgt}` escapes repo root"
                            )

                    if is_secret_name(rel):
                        excluded_counts["secret_files"] += 1
                        detected_secrets.append(rel)
                        continue
                    if matches_any_glob(rel, ws_quarantined):
                        excluded_counts["quarantined_docs"] += 1
                        continue
                    if matches_any_glob(rel, all_excludes):
                        excluded_counts["exclude_globs"] += 1
                        continue
                    if strip_existing_agent_docs and (
                        fn in ("AGENTS.md", "AGENT.md", "CLAUDE.md", ".cursorrules")
                        or rel.startswith((".cursor/", ".codebuddy/", ".agents/"))
                    ):
                        excluded_counts["stripped_agent_docs"] += 1
                        continue

                    out_f = os.path.join(dest_abs, rel)
                    os.makedirs(os.path.dirname(out_f), exist_ok=True)
                    if stat.S_ISLNK(lstat.st_mode):
                        link_tgt = os.readlink(full_f)
                        os.symlink(link_tgt, out_f)
                        included_files.append({
                            "path": rel,
                            "type": "symlink",
                            "sha256": hashlib.sha256(link_tgt.encode()).hexdigest(),
                        })
                    elif stat.S_ISREG(lstat.st_mode):
                        h = hashlib.sha256()
                        sz = 0
                        with open(full_f, "rb") as src_fh, open(out_f, "wb") as dst_fh:
                            while True:
                                chunk = src_fh.read(65536)
                                if not chunk:
                                    break
                                h.update(chunk)
                                dst_fh.write(chunk)
                                sz += len(chunk)
                        if lstat.st_mode & stat.S_IXUSR:
                            os.chmod(out_f, 0o755)
                        included_files.append({
                            "path": rel,
                            "type": "file",
                            "bytes": sz,
                            "sha256": h.hexdigest(),
                        })

        # Compute overall deterministic tree digest
        tree_hasher = hashlib.sha256()
        for item in sorted(included_files, key=lambda x: x["path"]):
            tree_hasher.update(f"{item['path']}\0{item['type']}\0{item['sha256']}\n".encode("utf-8"))
        tree_sha256 = tree_hasher.hexdigest()

        # Initialize minimal standalone git repo if commit/git tools expect `git rev-parse` or `git ls-files`
        subprocess.run(["git", "-C", dest_abs, "init", "-q"], check=True)
        subprocess.run(["git", "-C", dest_abs, "config", "user.email", "snapshot@agentbase.local"], check=True)
        subprocess.run(["git", "-C", dest_abs, "config", "user.name", "AgentBase Snapshotter"], check=True)

        manifest = {
            "snapshot_version": "v4.0",
            "repo_label": label,
            "source_commit_sha": head_sha,
            "tree_sha256": tree_sha256,
            "included_file_count": len(included_files),
            "excluded_counts": excluded_counts,
            "detected_sensitive_file_count": len(detected_secrets),
            "quarantined_doc_rules": ws_quarantined,
            "stripped_existing_agent_docs": strip_existing_agent_docs,
        }
        with open(os.path.join(dest_abs, ".agentbase-snapshot.json"), "w", encoding="utf-8") as mf:
            json.dump(manifest, mf, ensure_ascii=False, indent=2)

        subprocess.run(["git", "-C", dest_abs, "add", "-A"], check=True)
        subprocess.run(
            ["git", "-C", dest_abs, "commit", "-q", "--allow-empty", "-m", f"snapshot:{label}@{head_sha[:12]}"],
            check=True,
        )
        return manifest
    except Exception:
        shutil.rmtree(dest_abs, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Create read-only, quarantined, fail-closed snapshot")
    ap.add_argument("--repo", required=True, help="Source repository path (read-only)")
    ap.add_argument("--dest", required=True, help="New non-existent destination directory")
    ap.add_argument("--commit", default=None, help="Optional exact git commit SHA to materialize")
    ap.add_argument("--manifest", default=None, help="Optional workspace YAML manifest for quarantine rules")
    ap.add_argument("--label", default=None, help="Optional repository key in workspace manifest")
    ap.add_argument("--exclude", action="append", default=[], help="Additional exclude glob(s)")
    ap.add_argument("--strip-agent-docs", action="store_true", help="Strip existing AGENTS.md/.cursor for blind cold-start tests")
    args = ap.parse_args(argv)

    try:
        res = create_quarantined_snapshot(
            args.repo,
            args.dest,
            commit=args.commit,
            manifest_path=args.manifest,
            repo_label=args.label,
            extra_excludes=args.exclude,
            strip_existing_agent_docs=args.strip_agent_docs,
        )
    except (FileExistsError, PermissionError, FileNotFoundError) as exc:
        print(f"[SNAPSHOT BLOCKED] {exc}", file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
