#!/usr/bin/env python3
"""Unified multi-source session extractor for Brainmaxxing /ruminate.

Extracts user and assistant messages across:
  - Codex (including Orca & Noodle Codex sessions): ~/.codex/sessions/**/*.jsonl
  - Antigravity (including Orca Antigravity sessions): ~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl
  - Cursor (including Orca Cursor workspaces): ~/.cursor/projects/*/agent-transcripts/**/*.jsonl

Usage:
  extract-sessions.py --project Web /tmp/ruminate-web --batches 4 --limit-per-source 25
  extract-sessions.py --project CodingAgent /tmp/ruminate-ca --sources codex,antigravity,cursor
"""

import argparse
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path


def cwd_matches_project(cwd: str, project: str) -> bool:
    if not cwd:
        return False
    c = cwd.rstrip("/")
    if project == "Web":
        return (
            c == "/data/project/Web"
            or c.startswith("/data/project/Web/")
            or c == "/root/orca/workspaces/Web"
            or c.startswith("/root/orca/workspaces/Web/")
            or ("/worktrees/" in c and (c.endswith("/Web") or "/Web/" in c))
        )
    if project == "CodingAgent":
        return (
            c == "/data/project/CodingAgent"
            or c.startswith("/data/project/CodingAgent/")
            or c == "/root/orca/workspaces/CodingAgent"
            or c.startswith("/root/orca/workspaces/CodingAgent/")
            or ("/worktrees/" in c and (c.endswith("/CodingAgent") or "/CodingAgent/" in c))
        )
    return project in c


def cursor_dir_matches_project(dir_name: str, project: str) -> bool:
    if project == "Web":
        return (
            dir_name == "data-project-Web"
            or dir_name.startswith("data-project-Web-")
            or dir_name.startswith("root-orca-workspaces-Web-")
            or (dir_name.startswith("root--codex-worktrees-") and dir_name.endswith("-Web"))
        )
    if project == "CodingAgent":
        return (
            dir_name == "data-project-CodingAgent"
            or dir_name.startswith("data-project-CodingAgent-")
            or dir_name.startswith("root-orca-workspaces-CodingAgent-")
            or (dir_name.startswith("root--codex-worktrees-") and dir_name.endswith("-CodingAgent"))
        )
    return project in dir_name


def text_mentions_project(text: str, project: str) -> bool:
    if project == "Web":
        return (
            "/data/project/Web" in text
            or "/root/orca/workspaces/Web" in text
            or "/worktrees/" in text and "/Web" in text
        )
    if project == "CodingAgent":
        return (
            "/data/project/CodingAgent" in text
            or "/root/orca/workspaces/CodingAgent" in text
            or "/worktrees/" in text and "/CodingAgent" in text
        )
    return project in text


def date_in_range(mtime: float, from_date: date | None, to_date: date | None) -> bool:
    if not from_date and not to_date:
        return True
    mod = datetime.fromtimestamp(mtime).date()
    if from_date and mod < from_date:
        return False
    if to_date and mod > to_date:
        return False
    return True


def extract_codex_session(fpath: Path, project: str) -> list[str] | None:
    matched = False
    messages: list[str] = []
    try:
        with fpath.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                rec_type = d.get("type", "")
                payload = d.get("payload", {})
                if not isinstance(payload, dict):
                    continue
                if rec_type == "session_meta":
                    if cwd_matches_project(payload.get("cwd", ""), project):
                        matched = True
                    else:
                        return None
                    continue
                if not matched:
                    continue
                if rec_type == "response_item" and payload.get("type") == "message":
                    role = payload.get("role", "")
                    if role not in ("user", "assistant"):
                        continue
                    content = payload.get("content", [])
                    texts = []
                    if isinstance(content, str):
                        texts.append(content)
                    elif isinstance(content, list):
                        for item in content:
                            if isinstance(item, dict) and item.get("type") in ("input_text", "output_text", "text"):
                                texts.append(item.get("text", ""))
                    for t in texts:
                        clean = t.strip()
                        if not clean or len(clean) <= 10:
                            continue
                        if (
                            clean.startswith("<environment_context>")
                            or clean.startswith("<app-context>")
                            or clean.startswith("# AGENTS.md instructions")
                            or clean.startswith("<permissions instructions>")
                        ):
                            continue
                        prefix = "[USER]" if role == "user" else "[ASSISTANT]"
                        limit = 3000 if role == "user" else 800
                        messages.append(f"{prefix}: {clean[:limit]}")
    except OSError:
        return None
    return messages if (matched and messages) else None


USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
USER_QUERY_RE = re.compile(r"<user_query>\s*(.*?)\s*</user_query>", re.DOTALL)


def extract_antigravity_session(fpath: Path, project: str) -> list[str] | None:
    try:
        raw = fpath.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    if not text_mentions_project(raw, project):
        return None

    messages: list[str] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            continue
        rec_type = d.get("type", "")
        source = d.get("source", "")
        if rec_type == "USER_INPUT" or source == "USER_EXPLICIT":
            content = str(d.get("content", "")).strip()
            m = USER_REQ_RE.search(content)
            clean = m.group(1).strip() if m else content
            if len(clean) > 6:
                messages.append(f"[USER]: {clean[:3000]}")
        elif rec_type == "PLANNER_RESPONSE" and source == "MODEL":
            content = str(d.get("content") or d.get("response") or "").strip()
            if len(content) > 10:
                messages.append(f"[ASSISTANT]: {content[:800]}")

    # Require at least one explicit user turn (skip pure background subagent logs)
    if not any(m.startswith("[USER]:") for m in messages):
        return None
    return messages


def extract_cursor_session(fpath: Path) -> list[str] | None:
    messages: list[str] = []
    try:
        with fpath.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                role = d.get("role", "")
                if role not in ("user", "assistant"):
                    continue
                msg = d.get("message", {})
                if not isinstance(msg, dict):
                    continue
                content = msg.get("content", "")
                texts = []
                if isinstance(content, str):
                    texts.append(content)
                elif isinstance(content, list):
                    for item in content:
                        if isinstance(item, dict) and item.get("type") == "text":
                            texts.append(item.get("text", ""))
                for t in texts:
                    clean = t.strip()
                    if role == "user":
                        m = USER_QUERY_RE.search(clean)
                        if m:
                            clean = m.group(1).strip()
                    if len(clean) <= 6:
                        continue
                    prefix = "[USER]" if role == "user" else "[ASSISTANT]"
                    limit = 3000 if role == "user" else 800
                    messages.append(f"{prefix}: {clean[:limit]}")
    except OSError:
        return None
    return messages if messages else None


def collect_source_files(source: str, project: str, from_date: date | None, to_date: date | None, min_size: int) -> list[tuple[float, Path]]:
    candidates: list[tuple[float, Path]] = []
    if source == "codex":
        root = Path.home() / ".codex" / "sessions"
        if root.exists():
            for p in root.rglob("*.jsonl"):
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_size >= min_size and date_in_range(st.st_mtime, from_date, to_date):
                    candidates.append((st.st_mtime, p))
    elif source == "antigravity":
        root = Path.home() / ".gemini" / "antigravity" / "brain"
        if root.exists():
            for p in root.glob("*/.system_generated/logs/transcript.jsonl"):
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_size >= min_size and date_in_range(st.st_mtime, from_date, to_date):
                    candidates.append((st.st_mtime, p))
    elif source == "cursor":
        root = Path.home() / ".cursor" / "projects"
        if root.exists():
            for proj_dir in root.iterdir():
                if not proj_dir.is_dir() or not cursor_dir_matches_project(proj_dir.name, project):
                    continue
                t_dir = proj_dir / "agent-transcripts"
                if not t_dir.exists():
                    continue
                for p in t_dir.rglob("*.jsonl"):
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    if st.st_size >= min_size and date_in_range(st.st_mtime, from_date, to_date):
                        candidates.append((st.st_mtime, p))
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract Codex, Antigravity, and Cursor sessions for a project.")
    parser.add_argument("--project", required=True, help="Project name (Web or CodingAgent)")
    parser.add_argument("output_dir", help="Output directory for extracted texts and batch manifests")
    parser.add_argument("--sources", default="codex,antigravity,cursor",
                        help="Comma-separated sources: codex,antigravity,cursor (default: all)")
    parser.add_argument("--batches", type=int, default=4, help="Number of batch manifests (default: 4)")
    parser.add_argument("--from", dest="from_date", type=date.fromisoformat, help="Include sessions on/after YYYY-MM-DD")
    parser.add_argument("--to", dest="to_date", type=date.fromisoformat, help="Include sessions on/before YYYY-MM-DD")
    parser.add_argument("--min-size", type=int, default=1000, help="Minimum file size in bytes (default: 1000)")
    parser.add_argument("--limit-per-source", type=int, default=25, help="Max sessions per source (default: 25)")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    batches_dir = out_dir / "batches"
    batches_dir.mkdir(parents=True, exist_ok=True)

    sources = [s.strip().lower() for s in args.sources.split(",") if s.strip()]
    extracted_files: list[str] = []
    counts: dict[str, int] = {}

    for src in sources:
        candidates = collect_source_files(src, args.project, args.from_date, args.to_date, args.min_size)
        n = 0
        for _, fpath in candidates:
            if n >= args.limit_per_source:
                break
            if src == "codex":
                msgs = extract_codex_session(fpath, args.project)
                sid = fpath.stem
            elif src == "antigravity":
                msgs = extract_antigravity_session(fpath, args.project)
                sid = fpath.parent.parent.parent.name
            elif src == "cursor":
                msgs = extract_cursor_session(fpath)
                sid = fpath.stem
            else:
                continue
            if not msgs:
                continue
            idx = len(extracted_files)
            out_file = out_dir / f"{idx:03d}_{src}_{sid}.txt"
            header = f"# Source: {src} | Project: {args.project} | File: {fpath}\n\n"
            out_file.write_text(header + "\n\n".join(msgs) + "\n", encoding="utf-8")
            extracted_files.append(str(out_file))
            n += 1
        counts[src] = n

    summary = ", ".join(f"{k}={v}" for k, v in counts.items())
    print(f"Extracted {len(extracted_files)} total sessions for '{args.project}' ({summary}) -> {out_dir}", file=sys.stderr)

    num_batches = max(1, min(args.batches, len(extracted_files))) if extracted_files else 0
    for b in range(num_batches):
        batch_files = extracted_files[b::num_batches]
        (batches_dir / f"batch_{b}.txt").write_text("\n".join(batch_files) + "\n", encoding="utf-8")

    print(f"Created {num_batches} batch manifest(s) in {batches_dir}", file=sys.stderr)


if __name__ == "__main__":
    main()
