#!/usr/bin/env python3
"""Build bounded navigation summaries and a lossless ledger of static candidates."""
from __future__ import annotations

import argparse
from pathlib import Path
import collections
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from pack_ledger import VERSION, save_index, write_ledger, test_links, sha
from python_surface import analyze_python, is_test
from blind_pack import blind_metadata, check_pack, seal_pack
from snapshot_quarantine import DEFAULT_NOISE_DIRS, _parse_workspace_yaml, is_secret_name, matches_any_glob  # noqa: E402


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def git(repo: str, *args: str) -> str:
    # Never discover an enclosing checkout above an exported source tree.
    if not (Path(repo) / ".git").exists():
        raise ValueError("NOT_A_CHECKOUT")
    return subprocess.check_output(["git", "-C", repo, *args], text=True, errors="replace", stderr=subprocess.DEVNULL)


def read_text(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def resolve_repo_sha(repo: str) -> tuple[str, str]:
    """Return (git_head_sha, logical_source_sha). Honors `.agentbase-snapshot.json` if present."""
    git_sha = "NO_GIT"
    try:
        git_sha = git(repo, "rev-parse", "HEAD").strip()
    except Exception:
        pass
    snap_meta = os.path.join(repo, ".agentbase-snapshot.json")
    if os.path.isfile(snap_meta) and not os.path.islink(snap_meta):
        try:
            meta = json.loads(read_text(snap_meta))
            src_sha = meta.get("source_commit_sha") or git_sha
            return git_sha, src_sha
        except Exception:
            pass
    return git_sha, git_sha


def dump_compact_one_line_entries(data: dict[str, Any]) -> str:
    lines = ["{"]
    top_items = list(data.items())
    for i, (k, v) in enumerate(top_items):
        comma_top = "," if i < len(top_items) - 1 else ""
        k_json = json.dumps(k, ensure_ascii=False)
        if isinstance(v, dict) and v:
            lines.append(f"  {k_json}: {{")
            sub_items = list(v.items())
            for j, (sk, sv) in enumerate(sub_items):
                c2 = "," if j < len(sub_items) - 1 else ""
                lines.append(
                    f"    {json.dumps(sk, ensure_ascii=False)}: {json.dumps(sv, ensure_ascii=False, separators=(', ', ': '))}{c2}"
                )
            lines.append(f"  }}{comma_top}")
        elif isinstance(v, list) and v:
            lines.append(f"  {k_json}: [")
            for j, sv in enumerate(v):
                c2 = "," if j < len(v) - 1 else ""
                lines.append(f"    {json.dumps(sv, ensure_ascii=False, separators=(', ', ': '))}{c2}")
            lines.append(f"  ]{comma_top}")
        else:
            lines.append(f"  {k_json}: {json.dumps(v, ensure_ascii=False, separators=(', ', ': '))}{comma_top}")
    lines.append("}")
    return "\n".join(lines) + "\n"


def save_json(out_dir: str, name: str, data: dict[str, Any], *, compact: bool = False) -> int:
    p = os.path.join(out_dir, name)
    if compact and "ledger" in data and len(dump_compact_one_line_entries(data).encode()) > 40960:
        data = dict(data, summary_only=True)
        data.pop("test_links", None)
        data.pop("python_imports", None)
    if compact and "ledger" in data and len(dump_compact_one_line_entries(data).encode()) > 40960:
        # Keep manifest references and totals. Never silently cut a candidate list.
        data = {k: v for k, v in data.items() if k in ("commit_sha", "generated_at", "ledger",
                "denominator_counts", "unresolved_count", "coverage_status", "runtime_comparison", "reverse_index")}
        data["summary_only"] = True
    text = dump_compact_one_line_entries(data) if compact else (json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    sz = os.path.getsize(p)
    lc = text.count("\n")
    flag = " [WARN >40KB]" if sz > 40960 else ""
    print(f"  wrote {name} ({sz} bytes, {lc} lines){flag}")
    return sz


_tool_dir = tempfile.TemporaryDirectory(prefix="l6-ast-")


def get_go_ast_binary() -> str | None:
    if not shutil.which("go"):
        return None
    go_src = os.path.join(SCRIPT_DIR, "go_ast_semantic.go")
    if not os.path.isfile(go_src):
        return None
    src_hash = hashlib.sha256(Path(go_src).read_bytes()).hexdigest()[:12]
    bin_path = os.path.join(_tool_dir.name, f"agentbase_go_ast_semantic_{src_hash}")
    if not os.path.isfile(bin_path):
        env = dict(os.environ, GOWORK="off", GOFLAGS="", GOENV="off", GOPROXY="off",
                   GOTOOLCHAIN="local", GOCACHE=os.path.join(_tool_dir.name, "build"),
                   GOMODCACHE=os.path.join(_tool_dir.name, "modules"), CGO_ENABLED="0")
        res = subprocess.run(["go", "build", "-o", bin_path, go_src], cwd=_tool_dir.name,
                             env=env, capture_output=True, text=True)
        if res.returncode != 0:
            return None
    return bin_path


def run_go_ast_semantic(repo: str, files=None) -> dict[str, Any]:
    bin_path = get_go_ast_binary()
    if not bin_path:
        raise RuntimeError("Go AST analyzer unavailable")
    try:
        admitted = files if files is not None else list_clean_files(repo)[0]
        out = subprocess.check_output([bin_path, "-repo", repo, "-files-stdin"], text=True,
                                      input=json.dumps(admitted), timeout=120)
        return json.loads(out)
    except Exception as exc:
        raise RuntimeError("Go AST extraction failed") from exc


def list_clean_files(repo: str, manifest_path: str | None = None, repo_label: str | None = None) -> tuple[list[str], dict[str, int]]:
    label = repo_label or os.path.basename(os.path.abspath(repo).rstrip("/"))
    ws_excludes, ws_quarantined = _parse_workspace_yaml(manifest_path, label)
    quarantine_stats = {"secrets": 0, "noise_dirs": 0, "quarantined_docs": 0, "excluded_globs": 0}
    try:
        raw_files = [l for l in git(repo, "ls-files", "-z").split("\0") if l]
    except Exception:
        raw_files = []
        for r, dirs, fns in os.walk(repo):
            dirs[:] = [d for d in dirs if d not in DEFAULT_NOISE_DIRS]
            for fn in fns:
                raw_files.append(os.path.relpath(os.path.join(r, fn), repo).replace(os.sep, "/"))

    kept: list[str] = []
    for rel in raw_files:
        if rel in (".agentbase-snapshot.json", "leakage_audit.json"):
            continue
        parts = rel.split("/")
        if (any(p in DEFAULT_NOISE_DIRS or p in ("out", ".output", ".nuxt", ".cache", ".tox",
                                                "site-packages", "htmlcov") for p in parts[:-1])
                or re.search(r"(?:\.min\.(?:js|css)|\.map|\.bundle\.js|\.pyc)$", rel)
                or rel.startswith(".env")
                or os.path.islink(os.path.join(repo, rel))):
            quarantine_stats["noise_dirs"] += 1
            continue
        source = rel.endswith((".go", ".py", ".ts", ".tsx", ".js", ".vue"))
        if not source and (is_secret_name(rel) or re.search("secret|credential", rel, re.I)):
            quarantine_stats["secrets"] += 1
            continue
        if matches_any_glob(rel, ws_quarantined):
            quarantine_stats["quarantined_docs"] += 1
            continue
        excludes = [g for g in ws_excludes if not source or not re.search(r"secret|credential", g, re.I)]
        if matches_any_glob(rel, excludes):
            quarantine_stats["excluded_globs"] += 1
            continue
        if os.path.isfile(os.path.join(repo, rel)):
            kept.append(rel)
    return sorted(kept), quarantine_stats


def tarjan_scc(adj: dict[str, list[str]]) -> list[list[str]]:
    """Find strongly connected components with size > 1 (true dependency cycles)."""
    index_counter = [0]
    stack: list[str] = []
    lowlink: dict[str, int] = {}
    index: dict[str, int] = {}
    on_stack: set[str] = set()
    cycles: list[list[str]] = []

    sys_limit = sys.getrecursionlimit()
    if sys_limit < 5000:
        sys.setrecursionlimit(5000)

    def strongconnect(node: str) -> None:
        index[node] = index_counter[0]
        lowlink[node] = index_counter[0]
        index_counter[0] += 1
        stack.append(node)
        on_stack.add(node)

        for succ in adj.get(node, ()):
            if succ not in index:
                strongconnect(succ)
                lowlink[node] = min(lowlink[node], lowlink[succ])
            elif succ in on_stack:
                lowlink[node] = min(lowlink[node], index[succ])

        if lowlink[node] == index[node]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == node:
                    break
            if len(comp) > 1:
                cycles.append(sorted(comp))

    for v in sorted(adj.keys()):
        if v not in index:
            strongconnect(v)
    return cycles


def analyze_ts_js_and_python(repo: str, files: list[str]) -> dict[str, Any]:
    """Extract TS/JS/Vue & Python import graph, cycles (Tarjan SCC), routes, guards, and stores."""
    ts_files = [
        f for f in files
        if f.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue"))
        and not re.search(r"(\.(?:test|spec)\.|/__tests__/)", f)
    ]
    ts_set = set(ts_files)
    ts_adj: dict[str, list[str]] = {}
    ts_fan_in: collections.Counter[str] = collections.Counter()
    ts_fan_out: collections.Counter[str] = collections.Counter()
    ts_routes: list[dict[str, Any]] = []
    ts_guards: list[dict[str, Any]] = []

    imp_re = re.compile(r"""(?:from|import)\s*\(?['"]([^'"]+)['"]\)?""")
    route_re = re.compile(
        r"""\b(?:router|app|server|fastify)\.(get|post|put|delete|patch|use|all)\s*\(\s*['"`](/[^'"`\s)]*)['"`]""",
        re.I,
    )
    vue_route_re = re.compile(r"""\bpath\s*:\s*['"](/[^'"]*)['"]""")
    guard_re = re.compile(
        r"""\b(rateLimit|throttle|authenticate|requireAuth|verifyToken|checkPermission|accessControl|validate|cors|helmet|hmac)\b""",
        re.I,
    )

    def resolve_ts_import(src_rel: str, spec: str) -> str | None:
        if spec.startswith("@/"):
            # Common Vue/Vite `src/` alias
            parts = src_rel.split("/")
            if "src" in parts:
                src_idx = parts.index("src")
                base_cand = "/".join(parts[: src_idx + 1]) + "/" + spec[2:]
            else:
                base_cand = "src/" + spec[2:]
        elif spec.startswith("."):
            base_cand = os.path.normpath(os.path.join(os.path.dirname(src_rel), spec)).replace(os.sep, "/")
        else:
            return None

        for cand in (
            base_cand,
            base_cand + ".ts",
            base_cand + ".tsx",
            base_cand + ".vue",
            base_cand + ".js",
            base_cand + ".mjs",
            base_cand + "/index.ts",
            base_cand + "/index.js",
        ):
            if cand in ts_set:
                return cand
        return None

    for rel in ts_files:
        txt = read_text(os.path.join(repo, rel))
        deps: set[str] = set()
        for m in imp_re.finditer(txt):
            tgt = resolve_ts_import(rel, m.group(1))
            if tgt and tgt != rel:
                deps.add(tgt)
        sorted_deps = sorted(deps)
        ts_adj[rel] = sorted_deps
        ts_fan_out[rel] = len(sorted_deps)
        for d in sorted_deps:
            ts_fan_in[d] += 1

        for m in route_re.finditer(txt):
            ln = txt[: m.start()].count("\n") + 1
            ts_routes.append({"file": rel, "line": ln, "method": m.group(1).upper(), "path": m.group(2)})
        if "router" in rel.lower() or "routes" in rel.lower():
            for m in vue_route_re.finditer(txt):
                ln = txt[: m.start()].count("\n") + 1
                ts_routes.append({"file": rel, "line": ln, "method": "VIEW_ROUTE", "path": m.group(1)})
        for m in guard_re.finditer(txt):
            ln = txt[: m.start()].count("\n") + 1
            ts_guards.append({"file": rel, "line": ln, "guard": m.group(1)})

    ts_cycles = tarjan_scc(ts_adj)

    return {
        "ts_js": {
            "prod_files": len(ts_files),
            "cycle_count_tarjan_scc": len(ts_cycles),
            "cycles_sample": ts_cycles[:10],
            "cycles": ts_cycles,
            "top15_fan_in_hubs": [{"file": k, "importers": v} for k, v in ts_fan_in.most_common(15)],
            "top15_fan_out_hubs": [{"file": k, "imports": v} for k, v in ts_fan_out.most_common(15)],
            "routes": ts_routes,
            "guards": ts_guards,
            "dependencies": [{"file": k, "targets": v} for k, v in ts_adj.items()],
        },
        "python": analyze_python(repo, files),
    }


def extract_persistence_sinks(repo: str, files: list[str]) -> dict[str, Any]:
    sql_tables: set[str] = set()
    redis_keys: set[str] = set()
    table_re = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"']?([A-Za-z0-9_]+)[`\"']?", re.I)
    gorm_table_re = re.compile(r'func\s+\([^)]+\)\s+TableName\(\)\s+string\s*\{\s*return\s+"([A-Za-z0-9_]+)"')
    redis_re = re.compile(r'"([a-z][a-z0-9_]{1,24}:[a-zA-Z0-9_:{}-]{2,48})"')

    for rel in files:
        if (not rel.endswith((".sql", ".go", ".ts", ".py", ".prisma")) or is_test(rel)
                or rel.endswith("_test.go") or re.search(r"\.(?:test|spec)\.ts$", rel)):
            continue
        txt = read_text(os.path.join(repo, rel))
        for m in table_re.finditer(txt):
            if m.group(1).upper() not in {"IF", "NOT", "EXISTS", "SELECT"}:
                sql_tables.add(m.group(1))
        if rel.endswith(".go"):
            for m in gorm_table_re.finditer(txt):
                sql_tables.add(m.group(1))
        for m in redis_re.finditer(txt):
            val = m.group(1)
            if not val.startswith(("node:", "http:", "https:", "file:", "mailto:", "ip:", "polaris:")):
                redis_keys.add(val)

    return {
        "sql_or_orm_tables_count": len(sql_tables),
        "sql_or_orm_tables": sorted(sql_tables),
        "redis_or_prefixed_keys_count": len(redis_keys),
        "redis_or_prefixed_keys": sorted(redis_keys),
    }


def build_repo_map(repo: str, sha: str, files: list[str], q_stats: dict[str, int]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    go_tests = sum(1 for p in files if p.endswith("_test.go"))
    fe_tests = sum(1 for p in files if re.search(r"\.(test|spec)\.(ts|tsx|js|jsx|mjs|cjs)$", p))
    py_tests = sum(1 for p in files if re.search(r"(^|/)test_[^/]+\.py$|_test\.py$", p))

    top_dirs: collections.Counter[str] = collections.Counter()
    go_mods: dict[str, dict[str, Any]] = {}
    node_pkgs: dict[str, dict[str, Any]] = {}
    py_manifests: list[str] = []
    missing_go_sum: list[str] = []

    for rel in files:
        top_dirs[rel.split("/")[0] if "/" in rel else "."] += 1
        base = os.path.basename(rel)
        full = os.path.join(repo, rel)
        if base == "go.mod":
            txt = read_text(full)
            m_mod = re.search(r"^module\s+(\S+)", txt, re.M)
            m_go = re.search(r"^go\s+([0-9.]+)", txt, re.M)
            has_sum = os.path.isfile(os.path.join(os.path.dirname(full), "go.sum"))
            needs_sum = bool(re.search(r"^\s*require\b", txt, re.M))
            if needs_sum and not has_sum:
                missing_go_sum.append(os.path.dirname(rel) or ".")
            go_mods[rel] = {
                "module": m_mod.group(1) if m_mod else None,
                "go_version": m_go.group(1) if m_go else None,
                "has_go_sum": has_sum,
                "needs_go_sum": needs_sum,
            }
        elif base == "package.json":
            try:
                raw = json.loads(read_text(full))
                node_pkgs[rel] = {
                    "name": raw.get("name"),
                    "scripts": sorted(list((raw.get("scripts") or {}).keys())),
                }
            except Exception:
                pass
        elif base in ("pyproject.toml", "requirements.txt", "setup.py"):
            py_manifests.append(rel)

    rmap = {
        "extractor_version": "v4.0-unified",
        "generated_at": now_iso(),
        "commit_sha": sha,
        "clean_tracked_files": len(files),
        "quarantine_filtered_counts": q_stats,
        "top_dir_file_counts": dict(top_dirs.most_common(30)),
        "test_file_counts": {"total": go_tests + fe_tests + py_tests, "go": go_tests, "ts_js": fe_tests, "python": py_tests},
        "go_manifests": dict(sorted(go_mods.items())),
        "missing_go_sum_modules": sorted(set(missing_go_sum)),
        "node_manifests": dict(sorted(node_pkgs.items())),
        "python_manifests": py_manifests,
    }
    return rmap, go_mods


def build_hotspots(repo: str, sha: str, window: int) -> dict[str, Any]:
    try:
        log_out = git(repo, "log", "-n", str(window), "--name-only", "--pretty=format:COMMIT|%h|%s")
    except Exception:
        log_out = ""
    prod_churn: collections.Counter[str] = collections.Counter()
    prod_fixes: collections.Counter[str] = collections.Counter()
    test_churn: collections.Counter[str] = collections.Counter()
    true_reverts: list[dict[str, str]] = []
    is_fix = False
    for line in log_out.splitlines():
        if line.startswith("COMMIT|"):
            _, h, subj = line.split("|", 2)
            is_fix = bool(re.search(r"\b(fix|bug|hotfix|revert)\b|修复|回撤", subj, re.I))
            if re.match(r"^(revert\b|revert\(|回撤)", subj, re.I):
                true_reverts.append({"commit": h, "subject": subj})
            continue
        p = line.strip()
        if not p or not os.path.isfile(os.path.join(repo, p)):
            continue
        if re.search(r"(_test\.go|\.(test|spec)\.(ts|tsx|js|jsx|mjs|cjs)|_test\.py)$", p):
            test_churn[p] += 1
        elif re.search(r"\.(go|ts|tsx|vue|js|mjs|py|rs|java|kt|swift)$", p):
            prod_churn[p] += 1
            if is_fix:
                prod_fixes[p] += 1

    def lc(rel: str) -> int:
        try:
            with open(os.path.join(repo, rel), "rb") as fh:
                return sum(1 for _ in fh)
        except Exception:
            return 0

    prod_top = []
    for p, ch in prod_churn.items():
        fx = prod_fixes[p]
        lines = lc(p)
        score = round(ch * (1 + 0.5 * fx) * (lines / 100.0), 1)
        prod_top.append({"path": p, "commits": ch, "fixes": fx, "lines": lines, "score": score})
    prod_top.sort(key=lambda x: -x["score"])
    return {
        "generated_at": now_iso(),
        "commit_sha": sha,
        "window_commits": window,
        "active_prod_top25": prod_top[:25],
        "test_hotspots_top15": [{"path": p, "commits": c, "lines": lc(p)} for p, c in test_churn.most_common(15)],
        "true_reverts": true_reverts[:25],
    }


def _go_list_module(mod_dir: str, blind_root=None) -> list[dict[str, Any]]:
    args = ["list", "-e", "-mod=readonly", "-json", "./..."]
    if blind_root:
        # Never consult host module replacements, parent go.work, or shared
        # dependency caches when mapping a blind snapshot.
        from l6_native import isolated_command, offline_go
        with tempfile.TemporaryDirectory() as outdir, tempfile.TemporaryDirectory() as empty:
            go, bindings, env = offline_go(Path(empty))
            cwd = Path("/work") / Path(mod_dir).relative_to(blind_root)
            rc, data, _ = isolated_command(Path(blind_root), Path(outdir), [go, *args], 60,
                                           cwd=str(cwd), bindings=bindings, env=env)
            if rc or not data:
                raise ValueError("BLIND_GO_LIST_UNAVAILABLE")
            out = data.decode()
    else:
        try:
            out = subprocess.check_output(["go", *args], cwd=mod_dir, text=True,
                                          stderr=subprocess.DEVNULL, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return []
    dec = json.JSONDecoder()
    idx, pkgs = 0, []
    while idx < len(out):
        while idx < len(out) and out[idx].isspace():
            idx += 1
        if idx >= len(out):
            break
        obj, idx = dec.raw_decode(out, idx)
        pkgs.append(obj)
    return pkgs


def build_dep_and_test_maps(
    repo: str,
    sha: str,
    repo_map: dict[str, Any],
    files: list[str],
    go_mods: dict[str, dict[str, Any]],
    poly_info: dict[str, Any],
    *, blind=False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    dep_modules: dict[str, Any] = {}
    test_modules: dict[str, Any] = {}

    for gm_rel, info in sorted(go_mods.items()):
        mod_path = info.get("module")
        if not mod_path:
            continue
        mod_rel_dir = os.path.dirname(gm_rel) or "."
        mod_abs = os.path.join(repo, mod_rel_dir)
        pkgs = _go_list_module(mod_abs, repo if blind else None)
        pfx = mod_path + "/"
        fan_in: collections.Counter[str] = collections.Counter()
        fan_out: collections.Counter[str] = collections.Counter()
        layer_edges: collections.Counter[str] = collections.Counter()
        go_adj: dict[str, list[str]] = {}
        t_buckets: dict[str, dict[str, Any]] = collections.defaultdict(
            lambda: {"packages": 0, "packages_with_tests": 0, "test_files": 0}
        )

        for p in pkgs:
            ip = p.get("ImportPath", "")
            short = "." if ip == mod_path else ip.removeprefix(pfx)
            top = "root" if short == "." else short.split("/")[0]
            deps = [imp.removeprefix(pfx) for imp in p.get("Imports", []) if imp.startswith(pfx)]
            go_adj[short] = deps
            fan_out[short] = len(deps)
            for d in deps:
                fan_in[d] += 1
                t2 = d.split("/")[0]
                if top != t2:
                    layer_edges[f"{top} -> {t2}"] += 1
            tfiles = list(p.get("TestGoFiles", [])) + list(p.get("XTestGoFiles", []))
            tb = t_buckets[top]
            tb["packages"] += 1
            if tfiles:
                tb["packages_with_tests"] += 1
                tb["test_files"] += len(tfiles)

        if pkgs:
            dep_modules[mod_rel_dir] = {
                "module": mod_path,
                "package_count": len(pkgs),
                "cycle_count_tarjan_scc": len(tarjan_scc(go_adj)),
                "top15_fan_in_hubs": [{"pkg": k, "importers": v} for k, v in fan_in.most_common(15)],
                "top15_fan_out_hubs": [{"pkg": k, "imports": v} for k, v in fan_out.most_common(15)],
                "top20_cross_layer_edges": dict(layer_edges.most_common(20)),
            }
            test_modules[mod_rel_dir] = {
                layer: {
                    "packages": v["packages"],
                    "packages_with_tests": v["packages_with_tests"],
                    "test_files": v["test_files"],
                    "minimal_command": (
                        f"cd {mod_rel_dir} && go test -mod=readonly -short -count=1 ./{layer}/..."
                        if layer != "root"
                        else f"cd {mod_rel_dir} && go test -mod=readonly -short -count=1 ."
                    ),
                }
                for layer, v in sorted(t_buckets.items())
            }

    ts_summary = {
        k: poly_info["ts_js"][k]
        for k in ("prod_files", "cycle_count_tarjan_scc", "cycles_sample", "top15_fan_in_hubs", "top15_fan_out_hubs")
    }
    dep_graph = {
        "generated_at": now_iso(),
        "commit_sha": sha,
        "go_modules": dep_modules,
        "ts_js_graph": ts_summary,
        "python_imports": poly_info["python"]["dependencies"],
        "python_imports_index": "inventory/python_dependencies",
    }

    standalone_py_tests = [
        p for p in files if p.endswith(".py") and is_test(p)
    ]
    standalone_js_verify = [
        p for p in files if re.search(r"(verify|contract|parity|bundle).*\.(?:mjs|cjs|js|ts)$", os.path.basename(p), re.I)
    ]
    test_map = {
        "generated_at": now_iso(),
        "commit_sha": sha,
        "go_modules": test_modules,
        "standalone_python_tests": standalone_py_tests,
        "standalone_js_verify_or_test_scripts": standalone_js_verify,
        "node_test_scripts": {
            k: v["scripts"]
            for k, v in repo_map.get("node_manifests", {}).items()
            if any(w in s for s in v.get("scripts", []) for w in ("test", "check", "lint", "typecheck"))
        },
    }
    return dep_graph, test_map


def build_surface_denominator(
    sha: str,
    go_sem: dict[str, Any],
    poly_info: dict[str, Any],
    sinks: dict[str, Any],
) -> dict[str, Any]:
    """Build the auditable L6 business surface denominator & extension seam inventory."""
    go_routes = go_sem.get("routes", [])
    ts_routes = poly_info["ts_js"].get("routes", [])
    py_routes = poly_info["python"].get("routes", [])

    go_ifaces = go_sem.get("interfaces", [])
    go_impls = go_sem.get("implementations", [])
    go_err_bounds = go_sem.get("error_boundaries", [])
    err_remaps = [e for e in go_err_bounds if e.get("kind") == "error_remap_helper"]
    swallowed = [e for e in go_err_bounds if e.get("kind") != "error_remap_helper"]

    return {
        "generated_at": now_iso(),
        "commit_sha": sha,
        "denominator_counts": {
            "go_files_ast_parsed": go_sem.get("go_files_parsed", 0),
            "go_functions_and_methods": len(go_sem.get("functions", [])),
            "go_interfaces": len(go_ifaces),
            "go_interface_implementations": len(go_impls),
            "go_routes": len(go_routes),
            "go_interface_candidates": len(go_sem.get("interface_candidates", [])),
            **{"python_" + k: len(v) for k, v in poly_info["python"].items() if isinstance(v, list)},
            "ts_js_routes": len(ts_routes),
            "ts_js_guards": len(poly_info["ts_js"].get("guards", [])),
            "go_error_remap_helpers": len(err_remaps),
            "go_swallowed_error_candidates": len(swallowed),
            "sql_or_orm_tables": sinks["sql_or_orm_tables_count"],
            "redis_or_prefixed_keys": sinks["redis_or_prefixed_keys_count"],
        },
        "summary_only": True,
        "coverage_status": "BLOCKED" if go_sem.get("unresolved") or poly_info["python"]["unresolved"] else "STATIC_ONLY",
        "unresolved_count": len(go_sem.get("unresolved", [])) + len(poly_info["python"]["unresolved"]),
        "entrypoints_sample": {
            "go_routes": go_routes[:30],
            "ts_js_routes": ts_routes[:30],
            "python_routes": py_routes[:30],
        },
        "guards_and_middlewares": {
            "ts_js_guards": poly_info["ts_js"].get("guards", [])[:25],
            "python_guards": poly_info["python"].get("guards", [])[:25],
        },
        "extension_seams": {
            "go_interface_implementations": go_impls[:25],
            "python_subclasses": poly_info["python"].get("extension_classes", [])[:20],
        },
        "error_semantics": {
            "one_hop_error_remap_helpers": err_remaps[:25],
            "potential_swallowed_errors": swallowed[:20],
        },
        "persistence_sinks": {
            "tables": sinks["sql_or_orm_tables"][:40],
            "redis_keys": sinks["redis_or_prefixed_keys"][:40],
        },
    }


def build_explicit_truths_and_digest(
    repo: str,
    sha: str,
    files: list[str],
    denom: dict[str, Any],
    repo_map: dict[str, Any],
    test_map: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    norm_pat = re.compile(r"禁止|严禁|不得|必须|统一|唯一|只读|禁|MUST|NEVER|DO NOT|FORBIDDEN", re.I)
    rule_files: list[dict[str, Any]] = []
    for rel in files:
        base = os.path.basename(rel)
        if (rel.startswith(".cursor/rules/") and rel.endswith(".mdc")) or base in (".cursorrules", "CLAUDE.md"):
            txt = read_text(os.path.join(repo, rel))
            rules = []
            in_code = False
            for ln_no, line in enumerate(txt.splitlines(), 1):
                st = line.strip()
                if st.startswith("```"):
                    in_code = not in_code
                    continue
                if not in_code and st and not st.startswith(("---", "#")) and norm_pat.search(st):
                    norm_line = re.sub(r"\s+", " ", st)[:260]
                    rules.append(f"L{ln_no}: {norm_line}")
            if rules:
                rule_files.append({"path": rel, "rules": rules[:12]})

    guard_tests: list[dict[str, Any]] = []
    for rel in files:
        if rel.endswith("_test.go") and ("/quality/" in rel or re.search(r"(_guard_test|_config_test|architecture_.*_test|contract_test)\.go$", rel)):
            txt = read_text(os.path.join(repo, rel))
            tfuncs = re.findall(r"^func\s+(Test[A-Za-z0-9_]+)\s*\(", txt, re.M)
            skips_test = bool(re.search(r'!strings\.HasSuffix\(.*,\s*"_test\.go"\)', txt))
            if tfuncs:
                guard_tests.append({
                    "path": rel,
                    "tests": tfuncs[:8],
                    "skips_test_files": skips_test,
                })

    et = {
        "extractor_version": "v4.0-unified",
        "generated_at": now_iso(),
        "commit_sha": sha,
        "rule_files": rule_files[:15],
        "guard_tests": guard_tests[:35],
        "denominator_counts": denom["denominator_counts"],
        "one_hop_error_remap_helpers": denom["error_semantics"]["one_hop_error_remap_helpers"][:20],
        "interface_seams_sample": denom["extension_seams"]["go_interface_implementations"][:20],
    }

    # Render Tier 2.5 <= 240 lines digest Markdown
    counts = denom["denominator_counts"]
    md: list[str] = [
        "# 编译器级表面分母、显性规则与错误重映射自动摘要（V4 通用直抽）",
        "",
        f"> `last_verified_commit`: `{sha}` · `[Compiler-AST + Script]` 自动生成",
        "> **阅读与回源铁律**：遇到下列 1 跳错误包装函数或接口接缝时，改码前必须通过套件命令 resolve_context.py 或 `read_file` 回读目标锚点真实代码，严禁凭函数名字面外推。",
        "",
        "## 1. 工程静态候选摘要",
        f"- 未解析 {denom['unresolved_count']} 项。清单状态 {denom['coverage_status']}，不得据静态候选宣称业务覆盖。",
        f"- **洁净跟踪文件数**：`{repo_map['clean_tracked_files']}`（已自动隔离噪音/密钥/毒丸统计：`{repo_map['quarantine_filtered_counts']}`）",
        f"- **入口分母**：Go 路由 `{counts['go_routes']}` 条、TS/JS 路由 `{counts['ts_js_routes']}` 条、Python 路由 `{counts['python_routes']}` 条",
        f"- **类型与扩展接缝**：Go AST 解析 `{counts['go_files_ast_parsed']}` 文件 / `{counts['go_functions_and_methods']}` 函数方法 / `{counts['go_interfaces']}` 接口 / `{counts['go_interface_implementations']}` 组同包基础签名匹配（类型检查待做）",
        f"- **状态存储与守卫**：SQL/ORM 表 `{counts['sql_or_orm_tables']}` 张、Redis/前缀键 `{counts['redis_or_prefixed_keys']}` 类、1 跳错误重映射函数 `{counts['go_error_remap_helpers']}` 个",
        "",
    ]

    remaps = denom["error_semantics"]["one_hop_error_remap_helpers"]
    if remaps:
        md.append("## 2. 一跳错误重映射辅助函数预警（改码必回源核对分支）")
        for r in remaps[:18]:
            md.append(f"- `{r['file']}:{r['line']}` `{r['func']}` → 内部重映射调用：`{', '.join(r['detail'][:4])}`")
        md.append("")

    impls = denom["extension_seams"]["go_interface_implementations"]
    if impls:
        md.append("## 3. AST 同包基础签名候选（Track A 盲契约重点覆盖）")
        for im in impls[:18]:
            md.append(
                f"- 接口 `{im['interface']}` (`{im['iface_file']}`) ← 实现者 `{im['implementer']}` (`{im['impl_file']}`)"
            )
        md.append("")

    if guard_tests:
        md.append("## 4. 架构与契约守卫单测清单（附 Go 测试文件扫描范围）")
        for g in guard_tests[:20]:
            scope_tag = "跳过测试文件" if g["skips_test_files"] else "含测试或全文件"
            t_str = ", ".join(f"`{t}`" for t in g["tests"][:5])
            md.append(f"- `{g['path']}`（{scope_tag}）：{t_str}")
        md.append("")

    if rule_files:
        md.append("## 5. 仓内显性人工规范摘要（非自动脚本门禁）")
        for rf in rule_files[:8]:
            md.append(f"- **`{rf['path']}`** `[人工规范]`：")
            for rl in rf["rules"][:5]:
                md.append(f"  - {rl}")
        md.append("")

    js_v = test_map.get("standalone_js_verify_or_test_scripts", [])
    if js_v:
        md.append("## 6. 独立静态契约/巡检脚本")
        md.append("- " + "、".join(f"`{s}`" for s in js_v[:10]))

    if len(md) > 240:
        md = md[:238] + ["", "> *完整结构化账本见 `generated/surface-denominator.json` 与 `generated/explicit-truths.json`。*"]
    return et, "\n".join(md) + "\n"


def build_reverse_index(pack_dir: str, sha: str) -> dict[str, Any]:
    md_paths = sorted(glob.glob(os.path.join(pack_dir, "**", "*.md"), recursive=True))
    docs = {os.path.relpath(p, pack_dir).replace(os.sep, "/"): read_text(p) for p in md_paths}

    doc_toc: dict[str, list[str]] = {}
    routes, redis_keys, env_vars, guard_syms, symbols = (collections.defaultdict(set) for _ in range(5))
    has_cross_or_exc: dict[str, bool] = {}

    for rel, txt in docs.items():
        headings = [re.sub(r"\s+", " ", m.group(1).strip()) for m in re.finditer(r"^#{2,3}\s+(.+)$", txt, re.M)]
        doc_toc[rel] = headings
        has_cross_or_exc[rel] = bool(re.search(r"特例|豁免|绕过|跨仓|N-1|cross-repo|Fail-Open|Fail-Closed", txt, re.I))
        for m in re.finditer(r"(/(?:api|internal|v1|v2|forge_agent|ops|health|ws)[A-Za-z0-9_./{}:-]*)", txt):
            rt = m.group(1).rstrip(".,;:)`")
            if len(rt) >= 4:
                routes[rt].add(rel)
        for m in re.finditer(r"`([a-z][a-z0-9_]*:[A-Za-z0-9_:{}.<>|*[\]-]+)`", txt):
            if not m.group(1).startswith(("http:", "https:", "file:", "node:")):
                redis_keys[m.group(1)].add(rel)
        for m in re.finditer(r"\b([A-Z]{2,}_[A-Z0-9_]{2,})\b", txt):
            env_vars[m.group(1)].add(rel)
        for m in re.finditer(r"`(Test[A-Za-z0-9_]+|test_[A-Za-z0-9_]+|[A-Za-z0-9_/-]+_test\.go)`", txt):
            guard_syms[m.group(1)].add(rel)
        for m in re.finditer(r"`([A-Za-z_][A-Za-z0-9_.]*)`", txt):
            sym = m.group(1)
            if not sym.startswith("Test"):
                symbols[sym].add(rel)

    idx: dict[str, Any] = {
        "index_version": VERSION,
        "generated_at": now_iso(),
        "commit_sha": sha,
        "usage_protocol": "TWO-STAGE RETRIEVAL: Stage 1 read AGENTS.md + index.json + relevant docs as needed; Stage 2 ALWAYS jump 1-hop to cited source `path:line` anchors (via resolve_context.py or read_file) before editing code or answering conditional semantics.",
        "doc_toc": doc_toc,
        "doc_has_exception_or_cross_repo": has_cross_or_exc,
        "guard_tests": {k: sorted(v) for k, v in sorted(guard_syms.items())},
        "routes": {k: sorted(v) for k, v in sorted(routes.items())},
        "redis_keys": {k: sorted(v) for k, v in sorted(redis_keys.items())},
        "env_vars": {k: sorted(v) for k, v in sorted(env_vars.items())},
        "symbols": {k: sorted(v) for k, v in sorted(symbols.items())},
    }
    return idx


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Unified V4 Compiler-AST & Multi-Language Knowledge Pack Extractor")
    ap.add_argument("repo", help="Path to source repository or quarantined snapshot")
    ap.add_argument("pack_dir", help="Output knowledge pack directory")
    ap.add_argument("--manifest", default=None, help="Optional workspace quarantine YAML")
    ap.add_argument("--label", default=None, help="Optional repo label in workspace YAML")
    ap.add_argument("--index-only", action="store_true", help="Only rebuild generated/index.json")
    ap.add_argument("--window", type=int, default=500, help="Git commit window for hotspot churn")
    ap.add_argument("--write-digest-md", action="store_true", help="Write Tier 2.5 details/auto-explicit-truths.md")
    ap.add_argument("--runtime-routes", type=Path, help="Independent {commit_sha, routes:[{path,handler}]} JSON")
    ap.add_argument("--require-resolved", action="store_true", help="Exit 1 on unresolved candidates")
    args = ap.parse_args(argv)

    repo_abs = os.path.abspath(args.repo)
    pack_abs = os.path.abspath(args.pack_dir)
    out_dir = os.path.join(pack_abs, "generated")
    try:
        blind = blind_metadata(repo_abs)
        if blind:
            target = Path(pack_abs)
            if (target.exists() or target.is_symlink() or target.resolve().is_relative_to(Path(repo_abs).resolve())
                    or args.index_only or args.runtime_routes or args.manifest or args.label):
                raise ValueError("FRESH_BLIND_PACK_REQUIRED")
            target.mkdir(parents=True, mode=0o700)
        elif Path(pack_abs, "snapshot-binding.json").exists():
            check_pack(repo_abs, pack_abs)
    except (OSError, TypeError, KeyError, ValueError, AttributeError):
        print("INVALID_BLIND_INPUT: use the audited snapshot and a new output directory", file=sys.stderr)
        return 1
    os.makedirs(out_dir, exist_ok=True)
    _, logical_sha = resolve_repo_sha(repo_abs)

    if args.index_only and args.require_resolved:
        ap.error("--require-resolved needs a full extraction")
    if args.index_only:
        save_index(pack_abs, build_reverse_index(pack_abs, logical_sha), dump_compact_one_line_entries)
        return 0

    print(f"[V4 Unified Extractor] Analyzing {repo_abs} @ {logical_sha[:12]} -> {out_dir}")
    files, q_stats = list_clean_files(repo_abs, args.manifest, args.label)
    rmap, go_mods = build_repo_map(repo_abs, logical_sha, files, q_stats)
    hotspots = build_hotspots(repo_abs, logical_sha, args.window)

    go_sem = run_go_ast_semantic(repo_abs, files) if go_mods or any(f.endswith(".go") for f in files) else {}
    poly_info = analyze_ts_js_and_python(repo_abs, files)
    sinks = extract_persistence_sinks(repo_abs, files)

    dgrp, tmap = build_dep_and_test_maps(repo_abs, logical_sha, rmap, files, go_mods, poly_info, blind=bool(blind))
    denom = build_surface_denominator(logical_sha, go_sem, poly_info, sinks)
    py = poly_info["python"]
    links = test_links(go_sem, py)
    tmap["reverse_index"] = {"kind": "test_links", "count": len(links), "status": "candidate"}
    if len(links) <= 100:
        tmap["test_links"] = links
    else:
        tmap["summary_only"] = True
    datasets = {"go_" + k: v for k, v in go_sem.items() if isinstance(v, list)}
    datasets.update({"python_" + k: v for k, v in py.items() if isinstance(v, list)})
    datasets.update({"ts_js_" + k: v for k, v in poly_info["ts_js"].items() if isinstance(v, list)})
    datasets.update({"test_links": links, "tables": sinks["sql_or_orm_tables"],
                     "redis_keys": sinks["redis_or_prefixed_keys"],
                     "python_test_files": tmap["standalone_python_tests"],
                     "js_test_scripts": tmap["standalone_js_verify_or_test_scripts"],
                     "admitted_files": files, "repository": [{k: v for k, v in rmap.items() if k != "generated_at"}],
                     "go_modules": list(dgrp["go_modules"].items()),
                     "go_test_modules": list(tmap["go_modules"].items())})
    config = {"window": args.window, "label": args.label,
              "workspace_sha256": sha(Path(args.manifest).read_bytes()) if args.manifest else None}
    if args.runtime_routes:
        raw = args.runtime_routes.read_bytes()
        runtime = json.loads(raw)
        if runtime["commit_sha"] != logical_sha or not runtime["routes"]:
            raise ValueError("stale or empty runtime route manifest")
        config["runtime_sha256"] = sha(raw)
        def identities(records):
            return collections.Counter((r["path"], r["handler"]) for r in records)
        actual, detected = identities(runtime["routes"]), identities(py["routes"])
        datasets["missing_routes"] = sorted((actual - detected).elements())
        datasets["extra_routes"] = sorted((detected - actual).elements())
        denom["runtime_comparison"] = "MATCH" if actual == detected else "MISMATCH"
        if actual != detected:
            denom["coverage_status"] = "BLOCKED"
    pointer = write_ledger(out_dir, "inventory", logical_sha, config, datasets)
    for filename, summary in (("repo-map", rmap), ("dep-graph", dgrp), ("test-map", tmap),
                              ("surface-denominator", denom)):
        save_json(out_dir, filename + ".json", dict(summary, ledger=pointer), compact=True)
    save_json(out_dir, "hotspots.json", hotspots, compact=True)

    # Ensure findings.json exists if initializing a brand-new pack
    findings_p = os.path.join(out_dir, "findings.json")
    if not os.path.isfile(findings_p):
        auto_findings = []
        for idx_s, sw in enumerate(denom["error_semantics"]["potential_swallowed_errors"][:10], 1):
            fp = os.path.join(repo_abs, sw["file"])
            if os.path.isfile(fp):
                lines = read_text(fp).splitlines()
                ln = int(sw["line"])
                if 1 <= ln <= len(lines):
                    snippet = lines[ln - 1].strip()
                    tok = re.escape(snippet[:32]) if snippet else "_"
                    auto_findings.append({
                        "id": f"AUTO-ERR-{idx_s:02d}",
                        "file": sw["file"],
                        "line": ln,
                        "expect_regex": tok,
                        "kind": sw["kind"],
                        "note": f"AST detected in {sw['func']}: {', '.join(sw['detail'])}",
                    })
        save_json(out_dir, "findings.json", {"commit_sha": logical_sha, "findings": auto_findings}, compact=True)

    et, digest_md = build_explicit_truths_and_digest(repo_abs, logical_sha, files, denom, rmap, tmap)
    save_json(out_dir, "explicit-truths.json", et, compact=True)

    if args.write_digest_md:
        det_dir = os.path.join(pack_abs, "details")
        os.makedirs(det_dir, exist_ok=True)
        with open(os.path.join(det_dir, "auto-explicit-truths.md"), "w", encoding="utf-8") as fh:
            fh.write(digest_md)
        print(f"  wrote details/auto-explicit-truths.md ({len(digest_md.splitlines())} lines)")

    # Scaffold minimal Tier 0 AGENTS.md if brand-new pack doesn't have one yet
    agents_p = os.path.join(pack_abs, "AGENTS.md")
    if not os.path.isfile(agents_p):
        counts = denom["denominator_counts"]
        scaffold = [
            "# V4 可验证工程知识包导航",
            "",
            f"> `last_verified_commit`: `{logical_sha}` · 先独立封存无题卷，随后按需查本页、`generated/index.json` 和相关文档。 **必经套件命令 resolve_context.py 或 `read_file` 1 跳回源核实锚点代码**。",
            "> **防外推红线**：文档未明文写出内部条件或返回语义处，严禁凭函数名或 `Test*` 名称反推，须回源或标注 `UNVERIFIED`。",
            "",
            "## 自动盘点分母基线",
            f"- 洁净文件数：`{rmap['clean_tracked_files']}` ｜ Go 路由：`{counts['go_routes']}` ｜ TS/JS 路由：`{counts['ts_js_routes']}` ｜ Python 路由：`{counts['python_routes']}`",
            f"- Go 同包基础签名匹配：`{counts['go_interface_implementations']}` ｜ 1 跳错误重映射：`{counts['go_error_remap_helpers']}` ｜ 数据表/键：`{counts['sql_or_orm_tables']}` / `{counts['redis_or_prefixed_keys']}`",
            "",
            "## 核心入口索引",
            "- 显性规则与守卫：[generated/explicit-truths.json](generated/explicit-truths.json)",
            f"- 分片静态候选 {denom['coverage_status']}，未解析 {denom['unresolved_count']} 项。不能据此推定已覆盖。",

            "- 业务表面分母账本：`generated/surface-denominator.json`",
            "- 模块依赖与环检测图：`generated/dep-graph.json`",
            "- 最小测试命令映射：`generated/test-map.json`",
        ]
        with open(agents_p, "w", encoding="utf-8") as fh:
            fh.write("\n".join(scaffold) + "\n")
        print(f"  scaffolded AGENTS.md ({len(scaffold)} lines)")

    save_index(pack_abs, build_reverse_index(pack_abs, logical_sha), dump_compact_one_line_entries)
    if blind:
        seal_pack(repo_abs, pack_abs, blind)
    print("Static candidates:", denom["coverage_status"], "unresolved:", denom["unresolved_count"])
    return int(args.require_resolved and denom["coverage_status"] == "BLOCKED")


if __name__ == "__main__":
    sys.exit(main())
