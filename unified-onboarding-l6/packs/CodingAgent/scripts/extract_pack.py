#!/usr/bin/env python3
"""Deterministic, read-only V3 extractor for /data/project/CodingAgent.
Implements V3 spec:
  - Universal manifest/git/SQL/errors/hotspots extraction
  - Go AST/go-list dependency graph (dep-graph.json) & package test map (test-map.json)
  - Self-invalidating bug/drift fingerprint manifest (findings.json)
  - Flat reverse symbol/route/table/key/code/env index (index.json)
All generated JSON files stay <= 40 KB and include commit_sha + generated_at.
"""
import collections
import datetime
import glob
import json
import os
import re
import subprocess
import sys

_pos_args = [a for a in sys.argv[1:] if not a.startswith("--")]
REPO = _pos_args[0] if len(_pos_args) > 0 else "/data/project/CodingAgent"
PACK_DIR = _pos_args[1] if len(_pos_args) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(PACK_DIR, "generated")
FA = "servers/forge-agent"
os.makedirs(OUT_DIR, exist_ok=True)


def read_text(rel: str) -> str:
    with open(os.path.join(REPO, rel), encoding="utf-8", errors="replace") as f:
        return f.read()


def git(*args: str) -> str:
    return subprocess.check_output(["git", "-C", REPO, *args], text=True, errors="replace")


def save_json(name: str, data: dict) -> None:
    p = os.path.join(OUT_DIR, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    sz = os.path.getsize(p)
    flag = " ⚠️ >40KB!" if sz > 40960 else ""
    print(f"  wrote {name} ({sz} bytes){flag}")


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def build_repo_map(commit_sha: str) -> dict:
    tracked = [l for l in git("ls-files").splitlines() if l]
    go_tests = sum(1 for p in tracked if p.endswith("_test.go"))
    ts_js_tests = sum(1 for p in tracked if re.search(r"\.(test|spec)\.(ts|tsx|js|jsx|mjs)$", p))
    py_tests = sum(1 for p in tracked if re.search(r"(^|/)test_[^/]+\.py$|_test\.py$", p))

    servers = {}
    large_files = []
    for rel in tracked:
        full = os.path.join(REPO, rel)
        if not os.path.isfile(full):
            continue
        sz = os.path.getsize(full)
        if sz >= 500 * 1024 and not re.search(r"\.(png|jpg|jpeg|webp|mp3|wav|ogg|woff2?|ttf|glb|fbx|zip|zst)$", rel, re.I):
            large_files.append({"path": rel, "bytes": sz})
        if rel.startswith("servers/"):
            svc = rel.split("/")[1]
            servers.setdefault(svc, {"files": 0})["files"] += 1

    # Universal manifests: go.mod & package.json
    go_mods = {}
    pkg_jsons = {}
    for svc in sorted(os.listdir(os.path.join(REPO, "servers"))):
        sdir = os.path.join(REPO, "servers", svc)
        if not os.path.isdir(sdir):
            continue
        gm = os.path.join(sdir, "go.mod")
        if os.path.isfile(gm):
            txt = open(gm, encoding="utf-8", errors="replace").read()
            mod = re.search(r"^module\s+(\S+)", txt, re.M)
            gov = re.search(r"^go\s+([0-9.]+)", txt, re.M)
            go_mods[f"servers/{svc}/go.mod"] = {
                "module": mod.group(1) if mod else None,
                "go_version": gov.group(1) if gov else None,
            }
        for pj_rel in [f"servers/{svc}/package.json", f"servers/{svc}/server/package.json"]:
            pj = os.path.join(REPO, pj_rel)
            if os.path.isfile(pj):
                try:
                    raw = json.load(open(pj, encoding="utf-8"))
                    pkg_jsons[pj_rel] = {
                        "name": raw.get("name"),
                        "engines": raw.get("engines"),
                        "scripts": sorted(list((raw.get("scripts") or {}).keys()))[:15],
                    }
                except Exception:
                    pass

    gm_txt = read_text(".gitmodules")
    submodules = []
    for m in re.finditer(r'\[submodule\s+"([^"]+)"\]([^\[]+)', gm_txt):
        block = m.group(2)
        path_m = re.search(r"path\s*=\s*(\S+)", block)
        br_m = re.search(r"branch\s*=\s*(\S+)", block)
        submodules.append({
            "name": m.group(1),
            "path": path_m.group(1) if path_m else None,
            "branch": br_m.group(1) if br_m else None,
        })

    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "tracked_files": len(tracked),
        "test_file_counts": {
            "total": go_tests + ts_js_tests + py_tests,
            "go": go_tests,
            "ts_js": ts_js_tests,
            "python": py_tests,
        },
        "servers": sorted(servers.keys()),
        "server_file_counts": {k: servers[k]["files"] for k in sorted(servers)},
        "submodules": submodules,
        "submodule_status": git("submodule", "status").strip().splitlines(),
        "go_manifests": go_mods,
        "node_manifests": pkg_jsons,
        "large_tracked_non_media_files_ge_500kb": sorted(large_files, key=lambda x: -x["bytes"])[:20],
    }


def build_hotspots(commit_sha: str) -> dict:
    log_out = git("log", "-n", "1000", "--name-only", "--pretty=format:COMMIT|%h|%s")
    prod_churn = collections.Counter()
    prod_fixes = collections.Counter()
    test_churn = collections.Counter()
    true_reverts = []
    is_fix = False
    for line in log_out.splitlines():
        if line.startswith("COMMIT|"):
            _, h, subj = line.split("|", 2)
            is_fix = bool(re.search(r"\b(fix|bug|hotfix|revert)\b|修复|回撤", subj, re.I))
            if re.match(r"^(revert\b|revert\(|回撤)", subj, re.I):
                true_reverts.append({"commit": h, "subject": subj})
            continue
        p = line.strip()
        if not p or not os.path.isfile(os.path.join(REPO, p)):
            continue
        if re.search(r"(_test\.go|\.(test|spec)\.(ts|tsx|js|jsx|mjs))$", p):
            test_churn[p] += 1
        elif re.search(r"\.(go|ts|tsx|js|mjs|py)$", p):
            prod_churn[p] += 1
            if is_fix:
                prod_fixes[p] += 1

    def line_count(rel: str) -> int:
        try:
            with open(os.path.join(REPO, rel), "rb") as fh:
                return sum(1 for _ in fh)
        except Exception:
            return 0

    prod_top = []
    for p, ch in prod_churn.items():
        fx = prod_fixes[p]
        lc = line_count(p)
        score = round(ch * (1 + fx * 0.5) * (lc / 100.0), 1)
        prod_top.append({"path": p, "commits": ch, "fixes": fx, "lines": lc, "score": score})
    prod_top.sort(key=lambda x: -x["score"])

    test_top = [{"path": p, "commits": c, "lines": line_count(p)} for p, c in test_churn.most_common(15)]
    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "window_commits": 1000,
        "active_prod_top30": prod_top[:30],
        "test_hotspots_top15": test_top,
        "true_reverts": true_reverts,
    }


def build_errors_inventory(commit_sha: str) -> dict:
    raw = json.load(open(os.path.join(REPO, "spec/errors.json"), encoding="utf-8"))
    by_group = {}
    all_codes = {}
    collisions = []
    all_names = set()
    name_collisions = []
    for grp, items in raw.items():
        codes = [it["code"] for it in items]
        by_group[grp] = {"count": len(items), "min_code": min(codes), "max_code": max(codes)}
        for it in items:
            c, n = it["code"], it["constant"]
            if c in all_codes:
                collisions.append({"code": c, "a": all_codes[c], "b": n})
            all_codes[c] = n
            if n in all_names:
                name_collisions.append(n)
            all_names.add(n)

    doc_txt = read_text(f"{FA}/docs/ERROR_CODES.md")
    doc_rows = re.findall(r"^\|\s*`?(7\d{4})`?\s*\|\s*(Err[A-Za-z0-9]+)\s*\|", doc_txt, re.M)
    doc_map = {int(c): n for c, n in doc_rows}
    doc_parity_ok = (len(doc_map) == len(all_codes)) and all(doc_map.get(c) == n for c, n in all_codes.items())

    # Extract httpStatusForErr mapping from api/webv2/handler.go
    h_txt = read_text(f"{FA}/api/webv2/handler.go")
    m_fn = re.search(r"func httpStatusForErr\(err error\) int \{(.*?)\n\}", h_txt, re.S)
    http_map = {}
    if m_fn:
        for cm in re.finditer(r"case\s+([^:]+):\s*return\s+(http\.Status[A-Za-z0-9]+)", m_fn.group(1), re.S):
            errs = re.findall(r"errorcode\.(Err[A-Za-z0-9]+)\.Code", cm.group(1))
            http_map[cm.group(2)] = errs

    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "total_errors": len(all_codes),
        "groups": by_group,
        "min_code": min(all_codes.keys()),
        "max_code": max(all_codes.keys()),
        "code_collisions": collisions,
        "name_collisions": name_collisions,
        "error_codes_md_row_count": len(doc_rows),
        "error_codes_md_parity_ok": doc_parity_ok,
        "webv2_http_status_map": http_map,
    }


def build_forge_inventory(commit_sha: str) -> dict:
    domain_pkgs = sorted(d for d in os.listdir(os.path.join(REPO, f"{FA}/domain")) if os.path.isdir(os.path.join(REPO, f"{FA}/domain", d)))
    infra_pkgs = sorted(d for d in os.listdir(os.path.join(REPO, f"{FA}/infra")) if os.path.isdir(os.path.join(REPO, f"{FA}/infra", d)))
    quality_files = sorted(f for f in os.listdir(os.path.join(REPO, f"{FA}/quality")) if f.endswith(".go"))
    internal_pbs = sorted(d for d in os.listdir(os.path.join(REPO, f"{FA}/internal")) if os.path.isdir(os.path.join(REPO, f"{FA}/internal", d)))

    # Canonical SQL DDL parsing with shardkey/broadcast metadata
    primary_sql = {
        "point_usage": f"{FA}/deploy/sql/point_usage_mysql.sql",
        "checkpoint": f"{FA}/deploy/sql/checkpoint_tdsql.sql",
        "runner_session": f"{FA}/deploy/sql/runner_session_tdsql.sql",
        "context_command": f"{FA}/deploy/sql/context_command_tdsql.sql",
        "goal": f"{FA}/deploy/sql/goal_mysql.sql",
    }
    tables_by_file = {}
    table_shardkeys = {}
    canonical_tables = []
    for k, rel in primary_sql.items():
        if not os.path.exists(os.path.join(REPO, rel)):
            continue
        txt = read_text(rel)
        found = re.findall(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?([a-zA-Z0-9_{}]+)`?", txt, re.I)
        norm = [t.replace("{{PREFIX}}", "forge_agent_") for t in found]
        tables_by_file[k] = norm
        canonical_tables.extend(norm)
        for m in re.finditer(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?([a-zA-Z0-9_{}]+)`?(.*?);", txt, re.I | re.S):
            tname = m.group(1).replace("{{PREFIX}}", "forge_agent_")
            sk = re.search(r"shardkey\s*=\s*([a-zA-Z0-9_]+)", m.group(2), re.I)
            if sk:
                table_shardkeys[tname] = sk.group(1)

    sql_files = []
    for r, _, fns in os.walk(os.path.join(REPO, f"{FA}/deploy/sql")):
        for fn in sorted(fns):
            if fn.endswith(".sql"):
                sql_files.append(os.path.relpath(os.path.join(r, fn), REPO))

    # trpc_go.yaml listeners, placeholders, callees
    ty = read_text(f"{FA}/trpc_go.yaml")
    yaml_vars = sorted(set(re.findall(r"\$\{([A-Z0-9_]+)\}", ty)))
    callees = re.findall(r"callee:\s*(\S+)", ty)
    service_lines = [l.strip() for l in ty.splitlines() if any(k in l for k in ("name: trpc.lightgame", "port:", "protocol:", "max_close_wait_time", "close_wait_time", "disable_trace_body", "is_remote:", "writer: galileo", "version: 1"))]

    # trpc_env.go defaults & non-defaulted vars
    te_txt = read_text(f"{FA}/trpc_env.go")
    env_defaults = dict(re.findall(r'"([A-Z0-9_]+)":\s*"([^"]*)"', te_txt))
    dynamic_defaults = sorted(set(re.findall(r'setTRPCEnvDefault\("([A-Z0-9_]+)"', te_txt)))
    non_defaulted_vars = sorted(set(yaml_vars) - set(env_defaults.keys()) - set(dynamic_defaults))

    # envchain.SkipOnLane callsites across forge-agent
    skip_on_lane = []
    for root, _, fns in os.walk(os.path.join(REPO, FA)):
        for fn in sorted(fns):
            if not fn.endswith(".go") or fn.endswith("_test.go"):
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, os.path.join(REPO, FA))
            if rel == "infra/envchain/chain.go":
                continue
            for i, line in enumerate(open(full, encoding="utf-8", errors="replace"), 1):
                m = re.search(r'envchain\.SkipOnLane\("([^"]+)"\)', line)
                if m:
                    skip_on_lane.append({"job": m.group(1), "location": f"{rel}:{i}"})

    # Mobile context profiles & stages
    cb_txt = read_text(f"{FA}/domain/runinput/context_binding.go")
    mobile_stages = dict(re.findall(r'(Mobile(?:Routing|Planning|Start|Production))\s*=\s*"([^"]+)"', cb_txt))
    mobile_profiles = {
        m.group(1): {"engine": m.group(2), "directory": m.group(3)}
        for m in re.finditer(r'"([a-z0-9-]+-mobile[a-z0-9-]*)":\s*\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\}', cb_txt)
    }

    # Platform proxy security (forbidden headers + allowed paths)
    pp_txt = read_text(f"{FA}/orchestration/webv2/platform_proxy.go")
    m_fh = re.search(r"forbiddenSandboxHeaders\s*=\s*map\[string\]struct\{\}\{(.*?)\}", pp_txt, re.S)
    forbidden_headers = re.findall(r'"([^"]+)":\s*\{\}', m_fh.group(1)) if m_fh else []

    # Runtime / context / pointusage / subagent defaults
    rt_txt = read_text(f"{FA}/infra/config/runtime.go")
    rt_consts = dict(re.findall(r"^\s*(Default[A-Za-z0-9]+)\s*=\s*([^\n/]+)", rt_txt, re.M))
    ctx_txt = read_text(f"{FA}/infra/config/context.go")
    pu_txt = read_text(f"{FA}/platform/pointusage/store.go")
    pu_scale = re.search(r"PointUnitScale\s+(?:int64\s*)?=\s*([0-9_]+)", pu_txt)
    pu_max_ids = re.search(r"MaxCallReconQueryIDs\s*=\s*(\d+)", pu_txt)

    # quality/ thresholds
    pl_txt = read_text(f"{FA}/quality/parameter_limit_test.go")
    max_params = re.search(r"maxFunctionParameters\s*=\s*(\d+)", pl_txt)
    ly_txt = read_text(f"{FA}/quality/layout_test.go")
    max_lines = re.search(r">\s*(1000)", ly_txt)
    cm_txt = read_text(f"{FA}/runtime/context/manager.go")
    max_fb = re.search(r"maxUsageFeedbackEntries\s*=\s*(\d+)", cm_txt)
    wa_txt = read_text(f"{FA}/api/internal/webauth/webauth.go")
    min_key = re.search(r"MinKeyBytes\s*=\s*(\d+)", wa_txt)
    max_claim = re.search(r"MaxClaimBytes\s*=\s*(\d+)", wa_txt)
    lim_txt = read_text(f"{FA}/sandbox/cloudsandbox/limits.go")
    lim_consts = dict(re.findall(r"^\s*(default[A-Za-z0-9]+|minRead[A-Za-z0-9]+)\s*=\s*([^\n/]+)", lim_txt, re.M))
    wq_txt = read_text(f"{FA}/capabilities/tools/visualqa/tool.go")
    vq_consts = dict(re.findall(r"^\s*(maxSteps|jsMaxSteps|sameFailN|browserDeadlineFloor|rawVerdictMaxRunes)\s*=\s*([^\n/]+)", wq_txt, re.M))
    gm_txt = read_text(".gitmodules")
    submodules = re.findall(r'\[submodule\s+"([^"]+)"\]', gm_txt)

    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "domain_subpackages": domain_pkgs,
        "domain_count": len(domain_pkgs),
        "infra_subpackages": infra_pkgs,
        "infra_count": len(infra_pkgs),
        "quality_go_files": quality_files,
        "quality_file_count": len(quality_files),
        "internal_pb_packages": internal_pbs,
        "sql_files_count": len(sql_files),
        "canonical_sql_tables_by_ddl": tables_by_file,
        "canonical_sql_table_count": len(canonical_tables),
        "sql_table_shardkeys": table_shardkeys,
        "trpc_go_yaml_placeholders": yaml_vars,
        "trpc_go_yaml_callees": callees,
        "trpc_go_yaml_highlights": service_lines[:24],
        "trpc_env_defaults": env_defaults,
        "trpc_env_dynamic_defaults": dynamic_defaults,
        "trpc_env_non_defaulted_vars": non_defaulted_vars,
        "skip_on_lane_callsites": skip_on_lane,
        "mobile_stages": mobile_stages,
        "mobile_context_profiles": mobile_profiles,
        "platform_proxy_forbidden_headers": forbidden_headers,
        "runtime_defaults": {k: v.strip() for k, v in rt_consts.items()},
        "pointusage_constants": {
            "PointUnitScale": pu_scale.group(1) if pu_scale else None,
            "MaxCallReconQueryIDs": int(pu_max_ids.group(1)) if pu_max_ids else None,
        },
        "quality_thresholds": {
            "max_function_parameters": int(max_params.group(1)) if max_params else None,
            "max_prod_go_lines": int(max_lines.group(1)) if max_lines else None,
        },
        "webauth_constants": {
            "MinKeyBytes": int(min_key.group(1)) if min_key else None,
            "MaxClaimBytes": int(max_claim.group(1)) if max_claim else None,
        },
        "context_max_usage_feedback_entries": int(max_fb.group(1)) if max_fb else None,
        "cloudsandbox_limits": {k: v.strip() for k, v in lim_consts.items()},
        "visualqa_constants": {k: v.strip() for k, v in vq_consts.items()},
        "submodules": submodules,
        "hmac_domains": [
            {"header": "X-Web-Run-Claim", "domain": "forge-agent-web-run-v1.", "audience": "forge-agent-web", "max_age_sec": 300, "source": f"{FA}/api/webv2/handler.go"},
            {"header": "X-Web-Goal-Claim", "domain": "forge-agent-web-goal-v1.", "audience": "forge-agent-goal", "max_age_sec": 60, "source": f"{FA}/api/httpsse/goal_http.go"},
            {"header": "X-Web-Usage-Claim", "domain": "forge-agent-web-usage-v1.", "audience": "forge-agent-usage", "max_age_sec": 300, "source": f"{FA}/api/httpsse/handlers.go"},
            {"header": "X-Web-Publish-Review-Claim", "domain": "forge-agent-web-publish-review-v1.", "audience": "forge-agent-publish-review", "max_age_sec": 60, "source": f"{FA}/api/httpsse/handlers.go"},
            {"header": "X-Web-Debug-Claim", "domain": "forge-agent-debug-fault-v1.", "audience": "forge-agent-debug-fault", "max_age_sec": 60, "source": f"{FA}/api/webv2/debug_fault.go"},
        ],
    }


def build_services_ci_inventory(commit_sha: str) -> dict:
    rm_txt = read_text("Makefile")
    root_targets = re.findall(r"^\.PHONY:\s*(.+)$", rm_txt, re.M)
    go_versions = {}
    for d in sorted(os.listdir(os.path.join(REPO, "servers"))):
        gm = os.path.join(REPO, "servers", d, "go.mod")
        if os.path.isfile(gm):
            m = re.search(r"^go\s+([0-9.]+)", open(gm, encoding="utf-8").read(), re.M)
            if m:
                go_versions[d] = m.group(1)

    tracked_wecom = os.path.join(REPO, "servers/wecom-bot/wecom-assist-bot")
    tracked_gpd = os.path.join(REPO, "gpd.openapi.json")
    ae_ci = read_text("servers/auto-evolve/ci/pipeline.yml")
    ae_go_img = re.search(r"golang:([0-9.]+)", ae_ci)

    log_out = git("log", "-n", "1000", "--pretty=format:%h|%s")
    true_reverts = []
    for line in log_out.splitlines():
        h, subj = line.split("|", 1)
        if re.match(r"^(revert\b|revert\(|回撤)", subj, re.I):
            true_reverts.append({"commit": h, "subject": subj})

    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "root_makefile_targets": root_targets[0].split() if root_targets else [],
        "go_versions_by_server": go_versions,
        "auto_evolve_ci_golang_image": ae_go_img.group(0) if ae_go_img else None,
        "large_tracked_artifacts": {
            "wecom_assist_bot_bytes": os.path.getsize(tracked_wecom) if os.path.isfile(tracked_wecom) else 0,
            "gpd_openapi_json_bytes": os.path.getsize(tracked_gpd) if os.path.isfile(tracked_gpd) else 0,
        },
        "true_reverts_in_1000": true_reverts,
        "true_revert_count": len(true_reverts),
        "ci_files": sorted(
            os.path.relpath(os.path.join(r, fn), REPO)
            for r, _, fns in os.walk(os.path.join(REPO, ".ci"))
            for fn in fns
        ),
        "head_fast_test_failures": [
            {
                "package": "trpc.app.ForgeAgent",
                "failing_test": "TestTRPCConfigAutomaticWebTarget",
                "detail": "trpc_config_files_test.go:166 expects 2 internal clients, actual 3 after adding InspirationService",
            },
            {
                "package": "trpc.app.ForgeAgent/quality",
                "failing_test": "TestFunctionParameterLimit",
                "detail": "runtime/agent/assembly.go:56:1 RunProjectReview has 6 parameters; maximum is 5",
            },
            {
                "package": "trpc.app.ForgeAgent/runtime/agent",
                "failing_test": "TestNativeUIFinishRepairsAtMostOnceAndNeverGuardsExistingTurns + TestNativeUIFinishRunnerDispatchesSyntheticFeedbackAndRepair",
                "detail": "native_ui_finish_test.go mock uiFinishSandbox call-count mismatch (expected 1, actual 2)",
            },
        ],
    }


def build_dep_graph(commit_sha: str) -> dict:
    fa_dir = os.path.join(REPO, FA)
    out = subprocess.check_output(["go", "list", "-mod=readonly", "-json", "./..."], cwd=fa_dir, text=True)
    dec = json.JSONDecoder()
    idx = 0
    pkgs = []
    while idx < len(out):
        while idx < len(out) and out[idx].isspace():
            idx += 1
        if idx >= len(out):
            break
        obj, idx = dec.raw_decode(out, idx)
        pkgs.append(obj)

    mod_prefix = "trpc.app.ForgeAgent/"
    layer_order = ["root", "api", "orchestration", "runtime", "capabilities", "sandbox", "platform", "infra", "domain"]

    def pkg_short(ip: str) -> str:
        return "." if ip == "trpc.app.ForgeAgent" else ip.removeprefix(mod_prefix)

    def layer_of(short: str) -> str:
        if short == ".":
            return "root"
        return short.split("/")[0]

    edges = {}
    fan_in = collections.Counter()
    fan_out = collections.Counter()
    layer_edges = collections.Counter()
    by_layer = collections.defaultdict(list)

    for p in pkgs:
        src = pkg_short(p["ImportPath"])
        by_layer[layer_of(src)].append(src)
        deps = sorted(pkg_short(imp) for imp in p.get("Imports", []) if imp.startswith(mod_prefix))
        edges[src] = deps
        fan_out[src] = len(deps)
        for d in deps:
            fan_in[d] += 1
            l1, l2 = layer_of(src), layer_of(d)
            if l1 != l2:
                layer_edges[f"{l1} -> {l2}"] += 1

    # Extract forbidden import rules from quality/architecture_import_test.go
    ait_txt = read_text(f"{FA}/quality/architecture_import_test.go")
    special_bans = [
        {"from": m.group(1), "to": m.group(2), "reason": m.group(3)}
        for m in re.finditer(r'\{"([^"]+)",\s*"([^"]+)",\s*"([^"]+)"\}', ait_txt)
    ]

    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "module": "trpc.app.ForgeAgent",
        "package_count": len(pkgs),
        "layer_order_dag": layer_order,
        "packages_by_layer": {k: sorted(v) for k, v in sorted(by_layer.items())},
        "cross_layer_edge_counts": dict(sorted(layer_edges.items())),
        "top15_fan_in_hubs": [{"pkg": k, "importers": v} for k, v in fan_in.most_common(15)],
        "top15_fan_out_hubs": [{"pkg": k, "imports": v} for k, v in fan_out.most_common(15)],
        "forbidden_rules_count": len(special_bans),
        "key_special_bans": [r for r in special_bans if "/" in r["from"] or "/" in r["to"]],
        "cross_repo_contracts_doc": "../cross-repo-contracts.md",
    }


def build_test_map(commit_sha: str) -> dict:
    fa_dir = os.path.join(REPO, FA)
    out = subprocess.check_output(["go", "list", "-mod=readonly", "-json", "./..."], cwd=fa_dir, text=True)
    dec = json.JSONDecoder()
    idx = 0
    pkgs = []
    while idx < len(out):
        while idx < len(out) and out[idx].isspace():
            idx += 1
        if idx >= len(out):
            break
        obj, idx = dec.raw_decode(out, idx)
        pkgs.append(obj)

    mod_prefix = "trpc.app.ForgeAgent/"
    layer_summary = collections.defaultdict(lambda: {"packages": 0, "packages_with_tests": 0, "test_files": 0, "env_vars": set()})
    failing_at_head = {
        ".": "FAIL (TestTRPCConfigAutomaticWebTarget: internal clients = 3, want 2)",
        "quality": "FAIL (TestFunctionParameterLimit: runtime/agent/assembly.go:56:1 RunProjectReview has 6 params)",
        "runtime/agent": "FAIL (TestNativeUIFinishRepairsAtMostOnceAndNeverGuardsExistingTurns + TestNativeUIFinishRunnerDispatchesSyntheticFeedbackAndRepair)",
    }

    for p in pkgs:
        short = "." if p["ImportPath"] == "trpc.app.ForgeAgent" else p["ImportPath"].removeprefix(mod_prefix)
        layer = "root" if short == "." else short.split("/")[0]
        tfiles = list(p.get("TestGoFiles", [])) + list(p.get("XTestGoFiles", []))
        info = layer_summary[layer]
        info["packages"] += 1
        if tfiles:
            info["packages_with_tests"] += 1
            info["test_files"] += len(tfiles)
            for tf in tfiles:
                txt = open(os.path.join(p["Dir"], tf), encoding="utf-8", errors="replace").read()
                for ev in re.findall(r'os\.(?:Getenv|LookupEnv)\("([A-Z0-9_]+)"\)', txt):
                    if any(k in ev for k in ("DSN", "MYSQL", "REDIS", "AGS", "COS", "RAINBOW", "TEST_", "ENDPOINT", "TOKEN")):
                        info["env_vars"].add(ev)

    layers_out = {}
    for layer, info in sorted(layer_summary.items()):
        cmd = f"cd {FA} && go test -mod=readonly -short -count=1 ./{layer}/..." if layer != "root" else f"cd {FA} && go test -mod=readonly -short -count=1 ."
        layers_out[layer] = {
            "packages": info["packages"],
            "packages_with_tests": info["packages_with_tests"],
            "test_files": info["test_files"],
            "minimal_command": cmd,
            "detected_env_vars": sorted(info["env_vars"])[:15],
        }

    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "forge_agent_short_run_summary": {
            "command": f"cd {FA} && go test -mod=readonly -short -count=1 ./...",
            "total_packages": len(pkgs),
            "pass_packages": 63,
            "no_test_packages": 14,
            "fail_packages": 3,
            "failing_packages_detail": failing_at_head,
        },
        "forge_agent_layers": layers_out,
        "sibling_service_tests": {
            "auto-evolve-new": "cd servers/auto-evolve-new && pnpm test",
            "auto-evolve": "cd servers/auto-evolve && pnpm test",
            "sre-dashboard": "cd servers/sre-dashboard && pnpm test",
            "wecom-bot": "cd servers/wecom-bot && go test ./...",
            "doc-sync": "cd servers/doc-sync && go test ./...",
        },
    }


def build_findings(commit_sha: str) -> dict:
    # Self-invalidating fingerprint anchors checked live by verify_pack.py
    anchors = [
        {"id": "B-01", "severity": "P0", "kind": "test_failure", "file": f"{FA}/runtime/agent/assembly.go", "line": 56, "expect_regex": r"func RunProjectReview\(", "summary": "RunProjectReview has 6 params > max 5 (TestFunctionParameterLimit FAIL)"},
        {"id": "B-02", "severity": "P0", "kind": "test_failure", "file": f"{FA}/trpc_config_files_test.go", "line": 165, "expect_regex": r"if clients != 2", "summary": "TestTRPCConfigAutomaticWebTarget FAIL (3 internal clients vs hardcoded want 2)"},
        {"id": "B-03", "severity": "P0", "kind": "test_failure", "file": f"{FA}/runtime/agent/native_ui_finish_test.go", "line": 41, "expect_regex": r"if s\.calls == 1", "summary": "TestNativeUIFinish* FAIL at HEAD (uiFinishSandbox mock call count mismatch)"},
        {"id": "B-04", "severity": "P0", "kind": "panic_bug", "file": f"{FA}/orchestration/goal/service.go", "line": 581, "expect_regex": r"plan\.Revision", "summary": "Worker.Progress(update_goal_plan) dereferences nil plan from UpdatePlan"},
        {"id": "B-05", "severity": "P0", "kind": "bug", "file": f"{FA}/api/httpsse/handlers.go", "line": 148, "expect_regex": r"WithCause\(", "summary": "HandleReloadContext returns non-nil ErrProtocolInvalid after 200 OK"},
        {"id": "B-06", "severity": "P0", "kind": "bug", "file": f"{FA}/capabilities/tools/aigc_status_runner.go", "line": 197, "expect_regex": r"readFileExact", "summary": "AIGC Poll swallows readFileExact errors allowing duplicate submit / double charge"},
        {"id": "B-07", "severity": "P0", "kind": "security_bug", "file": f"{FA}/orchestration/webv2/platform_proxy.go", "line": 232, "expect_regex": r'parsedQ\.Get\("conversation_id"\)', "summary": "HPP risk: platform_proxy validates only first conversation_id query param"},
        {"id": "B-08", "severity": "P0", "kind": "broken_script", "file": "scripts/run_forge_agent.ps1", "line": 130, "expect_regex": r"build-local\.mjs", "summary": "Windows launcher depends on deleted packages/agent-cli/scripts/build-local.mjs"},
        {"id": "B-09", "severity": "P0", "kind": "bug", "file": "servers/sre-dashboard/server/src/index.ts", "line": 20, "expect_regex": r"buildDegradedServer", "summary": "sre-dashboard /health freezes bootError string by value"},
        {"id": "B-10", "severity": "P0", "kind": "broken_test", "file": ".ci/test_deploy.py", "line": 18, "expect_regex": r"deploy\.yaml", "summary": "CI test references disabled .ci/deploy.yaml and removed stages"},
        {"id": "R-01", "severity": "P1", "kind": "bug", "file": f"{FA}/sandbox/cloudsandbox/gates_archive.go", "line": 207, "expect_regex": r"func validateFileGate\(.*baseline", "summary": "validateFileGate ignores baseline parameter instead of honoring v1_migrated ceiling"},
        {"id": "R-02", "severity": "P1", "kind": "shutdown_conflict", "file": f"{FA}/api/webv2_wire.go", "line": 225, "expect_regex": r"20\s*\*\s*time\.Second", "summary": "OnShutdown hardcodes 20s (cancels runs at 15s) contradicting trpc_go.yaml 36060s"},
        {"id": "R-03", "severity": "P1", "kind": "security_gap", "file": f"{FA}/sandbox/cloudsandbox/net_guard.go", "line": 32, "expect_regex": r"IsLinkLocalUnicast", "summary": "ValidateOutboundURL fails open on DNS error and misses RFC1918/loopback/ULA"},
        {"id": "R-04", "severity": "P1", "kind": "deadlock_risk", "file": f"{FA}/orchestration/goal/store/work_item.go", "line": 78, "expect_regex": r"s\.inTx\(", "summary": "ClaimWorkItem uses inTx instead of inLeaseTx (no 1213 deadlock retry) with reverse lock order"},
        {"id": "R-05", "severity": "P1", "kind": "lock_io", "file": f"{FA}/orchestration/webv2/orchestrator.go", "line": 276, "expect_regex": r"o\.mu\.Lock", "summary": "Holds o.mu across Redis TryClaimRunActive network I/O"},
        {"id": "R-06", "severity": "P1", "kind": "lock_degradation", "file": f"{FA}/runtime/context/request_budget.go", "line": 625, "expect_regex": r"\[0\]", "summary": "64-shard lock degrades to UserID[0]%64"},
        {"id": "R-07", "severity": "P1", "kind": "config_drift", "file": f"{FA}/infra/config/context.go", "line": 29, "expect_regex": r"func.*setDefaults|MaxBytes", "summary": "setDefaults() and Resolved() diverge on ToolOutput/ReadFilePage/Summary defaults"},
        {"id": "R-08", "severity": "P1", "kind": "ci_hygiene", "file": "servers/auto-evolve/ci/pipeline.yml", "line": 21, "expect_regex": r"golang:1\.21", "summary": "auto-evolve CI uses golang:1.21 below forge-agent go 1.24.1"},
        {"id": "R-09", "severity": "P1", "kind": "db_session_leak", "file": f"{FA}/infra/mysql/schema.go", "line": 86, "expect_regex": r"lock_wait_timeout", "summary": "SET SESSION lock_wait_timeout=5 not restored on defer"},
        {"id": "D-01", "severity": "P2", "kind": "doc_drift", "file": f"{FA}/main.go", "line": 5, "expect_regex": r"a2a|18003|四", "summary": "main.go header comment still references deleted a2a:18003 4th listener"},
        {"id": "D-02", "severity": "P2", "kind": "doc_drift", "file": f"{FA}/deploy/docker/release/Dockerfile", "line": 11, "expect_regex": r"trpc_go_\*\.yaml", "summary": "Dockerfile top comment claims per-env trpc_go_*.yaml contradicting line 59"},
        {"id": "D-03", "severity": "P2", "kind": "doc_drift", "file": "scripts/run_forge_agent.sh", "line": 177, "expect_regex": r"18003", "summary": "run_forge_agent.sh port check still includes deleted A2A_PORT 18003"},
    ]
    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "finding_count": len(anchors),
        "findings": anchors,
    }


def build_reverse_index(commit_sha: str) -> dict:
    """Scan all CodingAgent/*.md, details/*.md, and generated/*.json to build compact flat reverse index (<=40KB)."""
    md_paths = sorted(glob.glob(os.path.join(PACK_DIR, "*.md"))) + sorted(glob.glob(os.path.join(PACK_DIR, "details", "*.md")))
    docs = {os.path.relpath(p, PACK_DIR): open(p, encoding="utf-8").read() for p in md_paths}

    routes = collections.defaultdict(set)
    tables = collections.defaultdict(set)
    redis_keys = collections.defaultdict(set)
    env_vars = collections.defaultdict(set)
    symbols = collections.defaultdict(set)
    error_codes = collections.defaultdict(set)

    known_tables = set()
    f_inv_path = os.path.join(OUT_DIR, "forge-inventory.json")
    if os.path.isfile(f_inv_path):
        f_inv = json.load(open(f_inv_path, encoding="utf-8"))
        for tbls in f_inv.get("canonical_sql_tables_by_ddl", {}).values():
            known_tables.update(tbls)

    for rel, txt in docs.items():
        if rel == "AGENTS.md":
            continue
        # Routes
        for m in re.finditer(r"(/(?:forge_agent|internal|api|goals|goal-workers|doc_sync)/[A-Za-z0-9_./{}-]+)", txt):
            rt = m.group(1).rstrip(".,;:)")
            if len(rt) >= 8:
                routes[rt].add(rel)
        # Tables
        for tbl in known_tables:
            if tbl in txt:
                tables[tbl].add(rel)
        # Redis keys
        for m in re.finditer(r"`((?:run|preview|sandbox|secreview|checkpoint|forge|craft):[A-Za-z0-9_:{}.<>-]+)`", txt):
            redis_keys[m.group(1)].add(rel)
        # Env vars
        for m in re.finditer(r"\b((?:TRPC|HTTPSSE|HTTP|ADMIN|RAINBOW|POLARIS|WEB_INTERNAL|FORGEAGENT|TEST_|A2A|PLAYWRIGHT|ASYNC_INSPIRATION|TDAI_|NUM_HISTORY|RELOAD_)[A-Z0-9_]+)\b", txt):
            env_vars[m.group(1)].add(rel)
        # Error codes (explicit 70xxx mentions)
        for m in re.finditer(r"\b(70[0-5]\d{2})\b", txt):
            error_codes[m.group(1)].add(rel)
        # Key code symbols (CamelCase / snake_case identifiers in backticks)
        for m in re.finditer(r"`([A-Z][A-Za-z0-9_]{5,48}|[a-z]+(?:[A-Z][A-Za-z0-9]+)+)`", txt):
            sym = m.group(1)
            if sym in ("Markdown", "README", "Makefile", "Dockerfile", "AGENTS", "Script", "Exec", "Read", "Infer", "PASS", "FAIL"):
                continue
            symbols[sym].add(rel)

    # Cap symbols cleanly if needed to keep index.json well under 40 KB
    sym_sorted = {k: sorted(v) for k, v in sorted(symbols.items())}
    idx_data = {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "usage_protocol": "Read AGENTS.md -> query this index -> open only 1-3 target docs",
        "routes": {k: sorted(v) for k, v in sorted(routes.items())},
        "tables": {k: sorted(v) for k, v in sorted(tables.items())},
        "redis_keys": {k: sorted(v) for k, v in sorted(redis_keys.items())},
        "env_vars": {k: sorted(v) for k, v in sorted(env_vars.items())},
        "error_codes": {k: sorted(v) for k, v in sorted(error_codes.items())},
        "symbols": sym_sorted,
    }
    return idx_data


def main() -> None:
    commit_sha = git("rev-parse", "HEAD").strip()
    if "--index-only" in sys.argv:
        print(f"Rebuilding generated/index.json for {PACK_DIR} @ {commit_sha[:9]} ...")
        save_json("index.json", build_reverse_index(commit_sha))
        return

    print(f"Extracting CodingAgent V3 inventories from {REPO} @ {commit_sha[:9]} ...")
    save_json("repo-map.json", build_repo_map(commit_sha))
    save_json("hotspots.json", build_hotspots(commit_sha))
    save_json("errors-inventory.json", build_errors_inventory(commit_sha))
    save_json("forge-inventory.json", build_forge_inventory(commit_sha))
    save_json("services-ci-inventory.json", build_services_ci_inventory(commit_sha))
    save_json("dep-graph.json", build_dep_graph(commit_sha))
    save_json("test-map.json", build_test_map(commit_sha))
    save_json("findings.json", build_findings(commit_sha))
    save_json("index.json", build_reverse_index(commit_sha))
    print("DONE.")


if __name__ == "__main__":
    main()
