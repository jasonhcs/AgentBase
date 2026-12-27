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
import ast
import fnmatch
import hashlib
import json
import os
import re
from pathlib import Path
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
    if low_base.startswith(".env") or low_base.endswith((".pem", ".key", ".p12", ".pfx", ".keystore")):
        return True
    if low_base in ("id_rsa", "id_ed25519", "credentials.json", "secrets.json", "secrets.yaml", "secrets.yml", ".npmrc", ".pypirc"):
        return True
    if low_base in (".netrc", ".git-credentials", ".gitconfig", ".dockerconfigjson") or low_base.endswith((".jks", ".kdbx")):
        return True
    return (("secret" in low_base or "credential" in low_base)
            and Path(low_base).suffix not in SOURCE_SUFFIXES)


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


SOURCE_SUFFIXES = frozenset("""
.py .pyi .go .rs .c .cpp .cc .h .hpp .cs .java .scala .kt .swift .rb .php
.ts .tsx .js .jsx .mjs .cjs .vue .svelte .dart .ex .exs .lua .proto .sql
""".split())
BLIND_METADATA = (".agentbase-snapshot.json", "leakage_audit.json")
BLIND_NOISE = {d.lower() for d in DEFAULT_NOISE_DIRS} | {
    ".hg", ".svn", ".tox", ".cache", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".turbo", ".npm", ".yarn", ".pnpm-store", ".gocache", ".gomodcache", ".hypothesis",
    ".idea", ".vscode", ".ssh", ".aws", ".kube", "htmlcov", "shared_cache", "shared-cache",
    "logs", "artifacts", "gocache", "gomodcache", "site-packages",
}
AGENT_DOCS = {
    "agents.md", "agent.md", "claude.md", "gemini.md", "skill.md", ".cursorrules",
    ".cursor", ".codebuddy", ".agents", ".agent", ".codex", ".claude", ".windsurf",
    ".copilot", ".orca", "copilot-instructions.md", "agentbase", ".agentbase",
    "team_agent_context", "team_agent_context_sdk", ".aider", ".clinerules", ".skills",
}
# Commit pinning excludes all subsequent additions, regardless of their names.
# These rules also strip recognisable evaluation artefacts already in that commit.
BLIND_ARTIFACT = re.compile(
    r"(?:^|[._ -])(?:answer[-_]key|gold(?:en)?[-_](?:patch|answer)|"
    r"judge|grader|holdout|hidden[-_]?tests?|tests?[-_]?(?:hidden|post[-_]?patch|added|later|holdout|judge)|"
    r"post[-_]?(?:patch|hoc)[-_]?(?:regression[-_]?)?tests?|(?:added|post|new|extra|later|patch|private|oracle|eval)[-_]?(?:regression[-_]?)?tests?|"
    r"eval(?:uation)?s?|benchmarks?[-_]results?|scorecards?|"
    r"(?:old|business|repo|test|dep|knowledge|surface|code)[-_]?(?:graphs?|maps?|denominator)|"
    r"knowledge[-_]?packs?|business[-_]?coverage|ai[-_]?context|agent[-_]?(?:instructions|context)|"
    r"historical[-_]?(?:results?|scores?)|prior[-_]runs?|past[-_]runs?|shared[-_]?cache|评测|评估|答案|评委|旧图|业务图谱)"
    r"(?:$|[._ -])", re.I,
)


# Common product vocabulary is not sufficient evidence of evaluation material.
# Stronger artefact and explicit exclusion rules always take precedence.
PRODUCT_COLLISION = re.compile(
    r"(?:^|[._ -])(?:answers?|solutions?|receipts?|reports?|history)(?:$|[._ -])", re.I)
EVAL_CONTEXT = re.compile(
    r"(?:^|[._ -])(?:benchmark|grading|evaluation|eval|historical|assessment|scoring|"
    r"expected[-_]answers?|correct[-_]answers?|reference[-_](?:answer|solution)s?|"
    r"gold(?:en)?|rubric|ground[-_]truth|held[-_]?out|results?|scores?|"
    r"judge|answers?[-_]keys?)(?:$|[._ -])", re.I)
TEMPLATE_SUFFIXES = {".html", ".htm", ".jinja", ".jinja2", ".j2", ".tmpl", ".twig", ".hbs", ".txt"}


class AmbiguousArtifact(ValueError):
    def __init__(self, paths):
        super().__init__("AMBIGUOUS_BLIND_ARTIFACT")
        self.audit = {"reason": str(self), "ambiguous_count": len(paths),
                      "path_sha256": sorted(_digest(p.encode()) for p in paths)}


def _collision_reason(parts):
    if not any(PRODUCT_COLLISION.search(p) for p in parts):
        return None
    leaf = Path(parts[-1])
    if (any(EVAL_CONTEXT.search(p) for p in parts)
            or (any(p in {"answers", "solutions"} for p in parts[:-1])
                and leaf.stem in {"answer", "answers", "solution", "solutions"})
            or leaf.suffix in {".md", ".rst", ".json", ".jsonl", ".xml", ".csv", ".log",
                               ".patch", ".diff", ".pdf", ".zip", ".tar", ".gz"}):
        return "evaluation_material"
    return "context_required"


# Only count references in code, never in comments, log messages or examples.
# Leave opaque slots for literal imports. Do not evaluate the source or load dependencies.
_LITERAL = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`""", re.S)


def _source_tokens(source):
    literals = {}

    def mask(match):
        token = match[0]
        if token.startswith("/"):
            return " "
        key = f"@{len(literals)}@"
        literals[key] = token[1:-1]
        return key

    return _LITERAL.sub(mask, source), literals


def _bodies(text, header):
    """Bound evidence to one function body or test call in the masked source."""
    for start in re.finditer(header, text, re.M):
        opening = start[0][-1]
        closing = {"(": ")", "{": "}"}[opening]
        depth = 1
        for i in range(start.end(), len(text)):
            depth += (text[i] == opening) - (text[i] == closing)
            if depth == 0:
                yield text[start.end():i]
                break


def _go_links(root, module, files, targets):
    """Connect Go declarations to package consumers or a native, asserting test."""
    match = re.search(r"(?m)^module\s+([^\s]+)", (root / module).read_text())
    if not match:
        return {}
    base = match[1].strip('"')
    deps = {p.parent: (Path(base) / p.parent.relative_to(module.parent)).as_posix() for p in targets}
    sources, tests, consumers = {}, {}, {dep: [] for dep in deps.values()}
    for p in files:
        test = p.name.endswith("_test.go")
        if test and p.parent not in deps:
            continue
        raw = (root / p).read_text(encoding="utf-8")
        if p.parent not in deps and base not in raw:
            continue
        text, literals = _source_tokens(raw)
        package = re.match(r"\s*package\s+(\w+)\b", text)
        if not package:
            continue
        pkg = package[1]
        imports = {}
        for block in re.findall(r"(?m)^import\s+(\([^)]*\)|[^\n]+)", text):
            for alias, key in re.findall(r"(?:(\w+)\s+)?(@\d+@)", block):
                imports[literals.get(key)] = alias
        if test:
            if "testing" not in imports:
                continue
            calls = set()
            unrelated = {alias or dep.rsplit("/", 1)[-1] for dep, alias in imports.items()
                         if dep and dep != deps[p.parent]}
            for case in _bodies(text, r"^func Test[A-Z_]\w*\(t \*testing\.T\)\s*\{"):
                if re.search(r"\bt\.(?:Fatalf?|Errorf?)\(", case) or any(
                        f"github.com/stretchr/testify/{a}" in imports and
                        re.search(rf"\b{a}\.\w+\(t,", case) for a in ("require", "assert")):
                    calls.update(name for obj, name in re.findall(r"\b(?:(\w+)\.)?(\w+)\s*[({]", case)
                                 if obj not in unrelated)
            if calls:
                tests.setdefault((p.parent, pkg.removesuffix("_test")), []).append((p, calls))
            continue
        for dep, alias in imports.items():
            if dep in consumers:
                consumers[dep].append((alias, text))
        if p.parent in deps and re.search(r"(?m)^func (?:\([^)]*\) )?\w+\(", text):
            names = set(re.findall(r"(?m)^(?:func|type)\s+(\w+)", text)) - {"init", "main", "_"}
            methods = re.findall(r"(?m)^func\s+\(\w+\s+\*?(\w+)\)\s+(\w+)\(", text)
            refs = set(re.findall(r"(?<!\.)\b(\w+)\s*[({]", text))
            sources[p] = (pkg, names, methods, refs)

    proof = {}
    for p, (pkg, names, methods, _) in sources.items():
        symbols = names | {m for _, m in methods}
        for test, refs in tests.get((p.parent, pkg), ()):
            if refs & symbols:
                proof[test] = "go_native_test"
                proof[p] = "go_tested_declaration"
        if p not in targets:
            continue
        for other, (owner, declarations, _, refs) in sources.items():
            if p != other and p.parent == other.parent and pkg == owner and (
                    names & refs or any(t in declarations for t, _ in methods)):
                proof[p] = "go_package_reference"
                break
        for alias, text in consumers[deps[p.parent]]:
            if {n for n in names if n[0].isupper()}.intersection(
                    re.findall(rf"\b{re.escape(alias or pkg)}\.(\w+)\s*[({{]", text)):
                proof[p] = "go_import_reference"
                break
    return proof


def _ts_links(root, module, files, targets):
    """Match named imports, actual calls and exported functions inside one package."""
    package = json.loads((root / module).read_bytes())
    if not isinstance(package, dict) or not package.get("name"):
        return {}
    sources, links = {}, []
    for p in files:
        text, literals = _source_tokens((root / p).read_text(encoding="utf-8"))
        imports = {literals.get(k): names.strip() for names, k in
                   re.findall(r"(?m)^import\s+(\w+|\{[^}]*\})\s+from\s+(@\d+@)", text)}
        if p.name.endswith((".test.ts", ".spec.ts")):
            if imports.get("node:assert/strict") != "assert":
                continue
            runners = re.findall(r"\b(?:it|test)\b", imports.get("node:test", ""))
            text = "\n".join(case for fn in runners for case in _bodies(text, rf"(?<!\.)\b{fn}\(")
                             if re.search(r"\bassert\.\w+\(", case))
            role = "ts_native_test"
        else:
            sources[p] = set(re.findall(r"(?m)^export (?:async )?function (\w+)\(", text))
            main = next(_bodies(text, r"^(?:async )?function main\(\)[^{;\n]*\{"), None)
            role = "ts_import_reference"
            if main and re.search(r"(?m)^main\(\)", text):
                role, text = "ts_entry_point", main
        called = set(re.findall(r"(?<!\.)\b(\w+)\(", text))
        for dep, names in imports.items():
            if not dep or not dep.startswith(("./", "../")) or not names.startswith("{"):
                continue
            rel = Path(os.path.normpath(p.parent / dep))
            target = rel.with_suffix(".ts") if rel.suffix == ".js" else rel
            if target not in targets and p not in targets:
                continue
            links.append((p, role, target, called.intersection(n.strip() for n in names[1:-1].split(","))))
    proof = {}
    for p, role, target, called in links:
        if p != target and called.intersection(sources.get(target, ())):
            if role != "ts_native_test":
                proof[target] = "ts_import_reference"
            if role != "ts_import_reference":
                proof[p] = role
    return proof


def _linked_sources(root, inventory, collisions):
    """Find witnesses only in retained files under the same pinned module boundary."""
    proofs = {}
    for suffix, marker, inspect in ((".go", "go.mod", _go_links), (".ts", "package.json", _ts_links)):
        targets = {Path(p) for p in collisions if p.endswith(suffix)}
        if not targets:
            continue
        modules = {}
        for p in (Path(p) for p in inventory if p.endswith(suffix)):
            owner = next((d / marker for d in p.parents if (d / marker).as_posix() in inventory), None)
            if owner:
                modules.setdefault(owner, set()).add(p)
        for module, files in modules.items():
            if files & targets:
                try:
                    proofs.update(inspect(root, module, sorted(files), files & targets))
                except (UnicodeError, json.JSONDecodeError):
                    continue
    return proofs


def _product_context(root: Path, inventory, pinned: bool) -> dict:
    """Confirm collisions from retained, same-version neighbours without executing imports."""
    preserved, unresolved = {}, []
    collisions = [p for p in inventory if blind_exclusion(p) == "context_required"]
    linked = _linked_sources(root, inventory, collisions) if pinned else {}
    parsed = {}

    def syntax(path):
        key = path.as_posix()
        if key not in inventory:
            return None
        if key not in parsed:
            try:
                parsed[key] = ast.parse((root / path).read_bytes())
            except (ValueError, SyntaxError, UnicodeError):
                parsed[key] = None
        return parsed[key]

    def imported(path):
        # Either spelling of a local relative import in a sibling module.
        for sibling in (root / path.parent).glob("*.py"):
            rel = sibling.relative_to(root)
            if rel == path or rel.name.startswith("test_") or rel.name.endswith("_test.py"):
                continue
            tree = syntax(rel)
            if tree is not None:
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and node.level == 1:
                        if (node.module == path.stem or
                                (not node.module and any(n.name == path.stem for n in node.names))):
                            return True
        return False

    def package(path):
        # Require a real package boundary and a second module defining behaviour.
        if syntax(path / "__init__.py") is None:
            return False
        for sibling in (root / path).glob("*.py"):
            tree = syntax(sibling.relative_to(root))
            if tree and any(isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                            for n in tree.body):
                return True
        return False

    def evidence(path):
        if not pinned:
            return None
        parents = {p.lower() for p in path.parts[:-1]}
        suffix = path.suffix.lower()
        if suffix == ".py":
            tree = syntax(path)
            if tree is None:
                return None
            if imported(path):
                return "relative_import"
            if PRODUCT_COLLISION.search(path.name) and re.search(r"answers?|solutions?", path.stem, re.I):
                return None
            if package(path.parent):
                return "python_package"
            if path.name == "apps.py" and any(isinstance(node, ast.ClassDef)
                                               and node.bases for node in tree.body):
                return "application_registration"
        if path.stem.lower() in {"answers", "answer", "solution", "solutions"}:
            return None
        if suffix in {".go", ".ts"}:
            if parents & {"answers", "solutions", "testdata", "fixtures"}:
                return None
            if re.search(r"(?:^|[._ -])(?:answers?|solutions?)(?:$|[._ -])", path.stem, re.I):
                if linked.get(path) not in {"go_import_reference", "ts_import_reference"}:
                    return None
            return linked.get(path)
        if suffix in TEMPLATE_SUFFIXES and parents.intersection({"templates", "views", "layouts"}):
            text = (root / path).read_text(errors="replace")
            if re.search(r"{{.+?}}|{%.*?%}|<[a-zA-Z][^>]*>", text, re.S):
                return "template_structure"
        if (parents.intersection({"static", "locale", "assets"}) and not PRODUCT_COLLISION.search(path.name)
                and any(package(p) for p in path.parents)):
            return "package_asset"
        return None

    for rel in collisions:
        proof = evidence(Path(rel))
        if proof:
            preserved[_digest(rel.encode())] = proof
        else:
            unresolved.append(rel)
    if unresolved:
        raise AmbiguousArtifact(unresolved)
    return {"preserved_count": len(preserved), "evidence_by_path_sha256": preserved}


def blind_exclusion(rel: str) -> str | None:
    parts = rel.lower().split("/")
    if any(p in BLIND_NOISE or p.endswith((".pyc", ".pyo", ".tsbuildinfo")) for p in parts):
        return "noise_dirs"
    if any(p in AGENT_DOCS or p.endswith(".instructions.md") or fnmatch.fnmatch(p, "agents*.md") for p in parts):
        return "stripped_agent_docs"
    if (any(p.startswith(".env") for p in parts) or is_secret_name(parts[-1])
            or (Path(parts[-1]).suffix not in SOURCE_SUFFIXES and any(is_secret_name(p) for p in parts[:-1]))):
        return "secret_files"
    if any(p in BLIND_METADATA or BLIND_ARTIFACT.search(p) for p in parts):
        return "evaluation_material"
    return _collision_reason(parts)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _encoded(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def _raise_walk_error(error: OSError) -> None:
    raise error


def file_inventory(root: Path, *, skip_metadata: bool = False) -> dict[str, tuple[int, str]]:
    """Fingerprint regular files and executable bits. No links or special files."""
    inventory = {}
    for base, dirs, files in os.walk(root, onerror=_raise_walk_error):
        for name in dirs + files:
            path = Path(base) / name
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                continue
            if not stat.S_ISREG(mode) or path.stat().st_nlink != 1:
                raise PermissionError("UNSAFE_LINK_OR_SPECIAL_FILE")
            rel = path.relative_to(root).as_posix()
            if not (skip_metadata and rel in BLIND_METADATA):
                inventory[rel] = (mode & 0o111, _digest(path.read_bytes()))
    return inventory


def verify_blind_snapshot(root: Path) -> dict:
    inventory = file_inventory(root, skip_metadata=True)
    meta, audit = [(root / f).read_bytes() for f in BLIND_METADATA]
    result = json.loads(meta)
    expected = json.loads(audit)
    if (not inventory or result.get("snapshot_version") != "v4-blind-2"
            or any(blind_exclusion(p) not in (None, "context_required") for p in inventory)
            or result.get("production_context") != _product_context(
                root, inventory, result.get("source_commit_sha") != "NO_GIT_WORKTREE")
            or result.get("tree_sha256") != _digest(_encoded(inventory))
            or result.get("leakage_audit_sha256") != _digest(audit)
            or result != dict(expected, leakage_audit_sha256=_digest(audit))
            or expected.get("snapshot_id") != _digest(_encoded(
                {k: v for k, v in expected.items() if k != "snapshot_id"}))):
        raise ValueError("INVALID_BLIND_SNAPSHOT")
    return result


def _blind_snapshot(src: Path, dest: Path, commit: str | None, excludes: list[str],
                    quarantine: list[str]) -> dict:
    counts = dict.fromkeys(("noise_dirs", "secret_files", "stripped_agent_docs", "exclude_globs",
                            "quarantined_docs", "evaluation_material", "internal_symlinks"), 0)

    def accept(rel: str, directory: bool = False) -> bool:
        if "\\" in rel or any(p in ("", ".", "..") for p in rel.split("/")):
            raise ValueError("INVALID_SNAPSHOT_PATH")
        reason = blind_exclusion(rel)
        if reason == "context_required":
            reason = None  # defer until the filtered package/import graph is available
        if directory and reason == "secret_files" and not Path(rel).name.lower().startswith(".env"):
            reason = None  # inspect child names, keeping source such as credentials/validator.py
        for pattern_list, key in ((quarantine, "quarantined_docs"), (excludes, "exclude_globs")):
            if not reason and any(matches_any_glob(p.as_posix(), pattern_list)
                                  for p in (Path(rel), *Path(rel).parents)):
                reason = key
        if reason:
            counts[reason] += 1
        return not reason

    def check_link(rel: str, target: str) -> None:
        # Do not re-create even internal links. A target could itself be filtered.
        if (os.path.isabs(target) or "\\" in target
                or not Path(os.path.normpath(src / Path(rel).parent / target)).is_relative_to(src)):
            raise PermissionError("SYMLINK_ESCAPE_BLOCKED")
        counts["internal_symlinks"] += 1

    def write(rel: str, data: bytes, executable: bool) -> None:
        path = dest / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
        path.chmod(0o755 if executable else 0o644)

    head = "NO_GIT_WORKTREE"
    if (src / ".git").is_symlink():
        raise PermissionError("SYMLINK_ESCAPE_BLOCKED")
    if commit or (src / ".git").exists():
        git = ["git", "--no-replace-objects", "-C", str(src)]
        if Path(subprocess.check_output(git + ["rev-parse", "--show-toplevel"], text=True).strip()) != src:
            raise ValueError("SOURCE_MUST_BE_REPOSITORY_ROOT")
        head = subprocess.check_output(git + ["rev-parse", "--verify", "--end-of-options",
                                              (commit or "HEAD") + "^{commit}"], text=True).strip()
        if commit and head != commit:
            raise ValueError("FULL_COMMIT_SHA_REQUIRED")
        entries = subprocess.check_output(git + ["ls-tree", "-r", "-z", head]).split(b"\0")
        with subprocess.Popen(git + ["cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as batch:
            try:
                for entry in entries:
                    if not entry:
                        continue
                    meta, raw = entry.split(b"\t", 1)
                    mode, kind, oid = meta.split()
                    rel = raw.decode()
                    if mode != b"120000" and not accept(rel):
                        continue
                    if kind != b"blob":
                        raise ValueError("UNMATERIALIZED_SUBMODULE")
                    batch.stdin.write(oid + b"\n")
                    batch.stdin.flush()
                    sha, typ, size = batch.stdout.readline().split()
                    blob = batch.stdout.read(int(size))
                    if sha != oid or typ != kind or len(blob) != int(size) or batch.stdout.read(1) != b"\n":
                        raise ValueError("INVALID_GIT_BLOB")
                    if mode == b"120000":
                        check_link(rel, blob.decode())
                    else:
                        write(rel, blob, mode == b"100755")
            finally:
                batch.stdin.close()
        if batch.returncode:
            raise ValueError("GIT_EXPORT_FAILED")
    else:
        # Unversioned input is useful for synthetic tool controls only.
        for root, dirs, files in os.walk(src, onerror=_raise_walk_error):
            for name in list(dirs) + files:
                path = Path(root) / name
                rel = path.relative_to(src).as_posix()
                if path.is_symlink():
                    check_link(rel, os.readlink(path))
                    if not path.resolve().is_relative_to(src):
                        raise PermissionError("SYMLINK_ESCAPE_BLOCKED")
                    if name in dirs:
                        dirs.remove(name)
                elif not accept(rel, directory=name in dirs):
                    if name in dirs:
                        dirs.remove(name)
                elif name in files:
                    st = path.lstat()
                    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                        raise PermissionError("UNSAFE_LINK_OR_SPECIAL_FILE")
                    write(rel, path.read_bytes(), bool(st.st_mode & stat.S_IXUSR))

    inventory = file_inventory(dest)
    if not inventory:
        raise ValueError("EMPTY_BLIND_SNAPSHOT")
    audit = {
        "snapshot_version": "v4-blind-2", "source_commit_sha": head, "commit_sha": head,
        "tree_sha256": _digest(_encoded(inventory)), "included_file_count": len(inventory),
        "excluded_counts": counts, "detected_sensitive_file_count": counts["secret_files"],
        "stripped_existing_agent_docs": True, "contact_history": "NOT_RUN",
        "production_context": _product_context(dest, inventory, head != "NO_GIT_WORKTREE"),
        "policy_sha256": _digest(_encoded([sorted(excludes), sorted(quarantine)])),
    }
    audit["snapshot_id"] = _digest(_encoded(audit))
    (dest / BLIND_METADATA[1]).write_bytes(_encoded(audit))
    manifest = dict(audit, leakage_audit_sha256=_digest(_encoded(audit)))
    (dest / BLIND_METADATA[0]).write_bytes(_encoded(manifest))
    return verify_blind_snapshot(dest)


def create_quarantined_snapshot(
    repo_path: str,
    dest_path: str,
    *,
    commit: str | None = None,
    manifest_path: str | None = None,
    repo_label: str | None = None,
    extra_excludes: list[str] | None = None,
    strip_existing_agent_docs: bool = False,
    blind_eval: bool = False,
) -> dict[str, Any]:
    repo_abs = os.path.realpath(os.path.abspath(repo_path))
    if not os.path.isdir(repo_abs):
        raise FileNotFoundError(f"Source repository does not exist: {repo_abs}")

    dest_abs = os.path.abspath(dest_path)
    if Path(dest_abs).resolve().is_relative_to(repo_abs):
        raise PermissionError("DEST_INSIDE_SOURCE")
    if blind_eval and manifest_path:
        import yaml  # optional, only needed for a supplied workspace policy
        with open(manifest_path, encoding="utf-8") as stream:
            policy = yaml.safe_load(stream)["repositories"][repo_label or os.path.basename(repo_abs)]
        # Historical broad globs also match normal source such as secret_redactor.go.
        # Apply those via is_secret_name and preserve explicit project exclusions.
        ws_excludes = [g for g in policy.get("exclude_globs", [])
                       if g.lower() not in ("**/*secret*", "**/*credential*", "*secret*", "*credential*")]
        ws_quarantined = [d["path"] if isinstance(d, dict) else d for d in policy.get("quarantined_docs", [])]
    else:
        ws_excludes, ws_quarantined = _parse_workspace_yaml(manifest_path, repo_label or os.path.basename(repo_abs))
    # Atomic no-clobber directory creation: os.mkdir raises FileExistsError if dest_abs already exists!
    parent_dir = os.path.dirname(dest_abs)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    try:
        os.mkdir(dest_abs, 0o700 if blind_eval else 0o755)
    except FileExistsError as exc:
        raise FileExistsError(
            f"FAIL_CLOSED_DEST_EXISTS: Refusing to overwrite existing destination `{dest_abs}`"
        ) from exc

    label = repo_label or os.path.basename(repo_abs.rstrip("/"))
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
        if blind_eval:
            return _blind_snapshot(Path(repo_abs), Path(dest_abs), commit, all_excludes, ws_quarantined)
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
    ap.add_argument("--blind-eval", action="store_true", help="Export pinned tree without .git and emit redacted leakage audit")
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
            blind_eval=args.blind_eval,
        )
    except AmbiguousArtifact as exc:
        print(json.dumps(exc.audit, sort_keys=True), file=sys.stderr)
        return 1
    except Exception as exc:
        reason = str(exc) if re.fullmatch(r"[A-Z_]+", str(exc)) else type(exc).__name__
        print(f"[SNAPSHOT BLOCKED] {reason}", file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
