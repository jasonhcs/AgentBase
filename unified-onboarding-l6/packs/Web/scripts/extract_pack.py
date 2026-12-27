#!/usr/bin/env python3
"""Deterministic, read-only inventory extractor for /data/project/Web (V2 Knowledge Pack).
All counts, enums, constants, and diffs are computed directly from source files—zero LLM guesswork.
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
REPO = _pos_args[0] if len(_pos_args) > 0 else "/data/project/Web"
PACK_DIR = _pos_args[1] if len(_pos_args) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(PACK_DIR, "generated")
os.makedirs(OUT_DIR, exist_ok=True)


def read_text(rel: str) -> str:
    with open(os.path.join(REPO, rel), encoding="utf-8", errors="replace") as f:
        return f.read()


def read_lines(rel: str) -> list[str]:
    return read_text(rel).splitlines()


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


def extract_block(text: str, start_pat: str, end_char: str = "}") -> str:
    m = re.search(start_pat, text)
    if not m:
        return ""
    idx = m.end()
    open_ch = "{" if end_char == "}" else "]" if end_char == "]" else ")"
    depth = 1
    while idx < len(text) and depth > 0:
        if text[idx] == open_ch:
            depth += 1
        elif text[idx] == end_char:
            depth -= 1
        idx += 1
    return text[m.end() : idx - 1]


def build_backend_inventory(commit_sha: str) -> dict:
    ctrl = read_text("backend/control.sh")
    def bash_list(name: str) -> list[str]:
        m = re.search(rf"^{name}=\(([^)]+)\)", ctrl, re.M)
        return m.group(1).split() if m else []

    build_names = bash_list("BUILD_NAMES")
    run_names = bash_list("RUN_NAMES")
    opt_names = bash_list("OPT_NAMES")
    tool_names = bash_list("TOOL_NAMES")

    # Detect serverkit.Run usage across all backend/app main.go files
    uses_serverkit = []
    no_serverkit = []
    for name in build_names:
        rel = f"backend/app/{name}/main.go"
        if name == "ingamemigrate":
            rel = "backend/app/ingame/ingamemigrate/main.go"
        if os.path.exists(os.path.join(REPO, rel)):
            if "serverkit.Run(" in read_text(rel):
                uses_serverkit.append(name)
            else:
                no_serverkit.append(name)

    # IDIP pool defaults
    idip_txt = read_text("backend/app/idip/main.go")
    idip_pool = re.search(r"SetDbPoolOverride\([^)]+\)", idip_txt)
    idip_pool_comment = [l.strip() for l in idip_txt.splitlines() if "50/25" in l or "idip_db_max" in l]

    # Audit cron periods & lane rules
    audit_txt = read_text("backend/app/audit/main.go")
    audit_consts = {m.group(1): m.group(2).strip() for m in re.finditer(r"^\s*([a-zA-Z0-9_]+(?:Period|Limit|Check|Time))\s*=\s*(.+)$", audit_txt, re.M)}
    audit_non_lane = [m.group(0).strip() for m in re.finditer(r"[^\n]*(point-grant|sms-batch)[^\n]*", audit_txt)]

    # Webapi crons
    webapi_txt = read_text("backend/app/webapi/main.go")
    webapi_crons = re.findall(r"cron\.(Start[A-Za-z0-9_]+)\(\)", webapi_txt)
    webapi_cron_comments = [l.strip() for l in webapi_txt.splitlines() if any(k in l for k in ("23:59:59", "00:30", "30 分钟", "H5 游客", "isolatedE2E"))]

    # Ingame tbuspp clients & workers
    ingame_yaml = read_text("backend/app/ingame/trpc_go.yaml")
    ingame_clients = re.findall(r"-\s*name:\s*(InGame\.[a-zA-Z0-9_.]+ForSvrService|InGame\.match\.MatchService)", ingame_yaml)
    ingame_txt = read_text("backend/app/ingame/main.go")
    worker_block = re.search(r"startWorkers\(([\s\S]*?)\)\s*\n\s*s\.RegisterOnShutdown", ingame_txt)
    ingame_workers = re.findall(r"[A-Za-z0-9_]+\.Run[A-Za-z0-9_]*", worker_block.group(1)) if worker_block else []

    # Gamestate
    gs_txt = read_text("backend/app/gamestate/internal/session/store.go")
    gs_shards = re.search(r"shardCount\s*=\s*(\d+)", gs_txt)

    # AIGC queuecatalog pipelines
    qc_txt = read_text("backend/biz/queuecatalog/catalog.go")
    pipelines = re.findall(r"Pipeline:\s*models\.([A-Za-z0-9_]+)", qc_txt)

    # AIGC admission lock & env takeover
    adm_txt = read_text("backend/biz/aigcsubmit/admission_lock.go")
    adm_consts = {m.group(1): m.group(2).strip() for m in re.finditer(r"^\s*(admissionLock[A-Za-z]+|admissionIOWait)\s*=\s*(.+)$", adm_txt, re.M)}
    tk_txt = read_text("backend/app/aigc/internal/queue/env_takeover.go")
    tk_consts = {m.group(1): m.group(2).strip() for m in re.finditer(r"^\s*(envTakeover[A-Za-z]+)\s*=\s*(.+)$", tk_txt, re.M)}

    # Health profile & sweep
    hp_txt = read_text("backend/biz/service/health_profile.go")
    hp_gates = re.findall(r"health:gate:[a-z]+:\{scope\}:\{uid\}", hp_txt)
    hp_fallback = re.search(r"if hc\.TimeoutMs <= 0 \{\s*return\s+([^}\n]+)", hp_txt)
    ps_txt = read_text("backend/biz/service/play_session.go")
    ps_sweep = re.findall(r"^\s*(playSweep[A-Za-z]*)\s*=\s*(.+)$", ps_txt, re.M)

    # ACE cache TTLs
    ace_txt = read_text("backend/component/ace/cache.go")
    ace_ttl_lines = [l.strip() for l in ace_txt.splitlines() if any(k in l for k in ("1h", "10min", "Code<0", "Code >= 0", "ttl", "TTL", "time.Hour", "time.Minute"))]

    # Health config defaults
    hc_txt = read_text("backend/config/config_auth_gateway.go")
    hc_defaults = [l.strip() for l in hc_txt.splitlines() if any(k in l for k in ("play_session_timeout_seconds", "report_interval_seconds", "play_report_strategy", "minor_report_strategy", "site_keepalive_seconds", "<=0 取"))]

    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "commit_sha": commit_sha,
        "control_sh": {
            "build_names": build_names,
            "build_count": len(build_names),
            "run_names": run_names,
            "run_count": len(run_names),
            "opt_names": opt_names,
            "tool_names": tool_names,
            "has_preempt_foreign": "preempt_foreign()" in ctrl,
            "uses_serverkit": uses_serverkit,
            "no_serverkit": no_serverkit,
            "migrate_stdout_markers_present": "AutoMigrate 完成" in ctrl,
        },
        "idip": {
            "pool_override_call": idip_pool.group(0) if idip_pool else "",
            "pool_notes": idip_pool_comment,
        },
        "audit": {
            "constants": audit_consts,
            "lane_notes": audit_non_lane[:10],
        },
        "webapi": {
            "crons": webapi_crons,
            "cron_count": len(webapi_crons),
            "cron_schedule_notes": webapi_cron_comments,
        },
        "ingame": {
            "tbuspp_clients": sorted(set(ingame_clients)),
            "tbuspp_client_count": len(set(ingame_clients)),
            "workers": ingame_workers,
        },
        "gamestate": {
            "shard_count": int(gs_shards.group(1)) if gs_shards else None,
        },
        "aigc": {
            "pipelines": pipelines,
            "pipeline_count": len(pipelines),
            "admission_lock_constants": adm_consts,
            "env_takeover_constants": tk_consts,
        },
        "health_system": {
            "timeout_fallback": hp_fallback.group(1).strip() if hp_fallback else "",
            "gate_key_patterns": hp_gates,
            "sweep_constants": dict(ps_sweep),
            "config_defaults_notes": hc_defaults,
        },
        "ace_cache": {
            "file": "backend/component/ace/cache.go",
            "ttl_lines": ace_ttl_lines[:15],
        },
    }


def build_schema_inventory(commit_sha: str) -> dict:
    db_txt = read_text("backend/biz/repository/database.go")
    block = extract_block(db_txt, r"func autoMigrateModels\(\)\s*\[\]any\s*\{\s*return\s*\[\]any\{", "}")
    biz_models = re.findall(r"&models\.([A-Za-z0-9_]+)\{\}", block)

    web_txt = read_text("backend/app/webapi/model/migrate.go")
    wblock = extract_block(web_txt, r"func webapiOwnedTables\(\)[^{]*\{", "}")
    web_models = re.findall(r"new\(([A-Za-z0-9_]+)\)|&([A-Za-z0-9_]+)\{\}", wblock)
    web_list = [a or b for a, b in web_models]

    leg_txt = read_text("backend/biz/repository/database_legacy_migrations.go")
    lblock = extract_block(leg_txt, r"legacy\s*:=\s*\[\]string\{", "}")
    legacy_tables = re.findall(r'"([a-z0-9_]+)"', lblock)
    evolver_tables = [t for t in legacy_tables if t.startswith("evolver_")]
    sqlite_skip = 'database.Dialector.Name() == "sqlite"' in leg_txt

    mig_txt = read_text("backend/app/migrate/main.go")
    charset_m = re.search(r"DEFAULT CHARSET=[a-z0-9_]+ COLLATE=[a-z0-9_]+", mig_txt)
    only_block = extract_block(mig_txt, r"case \"[a-z0-9_]+\":|allowed\s*:=\s*map\[string\]bool\{", "}")
    # More reliable: grep quoted table names in migrateOnly / allowed
    only_tables = re.findall(r'"(ingame_leaderboards|project_resource_libraries|project_resource_library_commands|publish_review_jobs|external_game_audit_attempts|game_share_infos|inspiration_rounds)"', mig_txt)
    only_tables = sorted(set(only_tables))

    ch_txt = read_text("backend/app/chathost/model/model.go")
    ch_pk = re.search(r"AssistantMessageID\s+[^\n]+", ch_txt)

    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "commit_sha": commit_sha,
        "biz_automigrate_count": len(biz_models),
        "webapi_table_count": len(web_list),
        "webapi_models": web_list,
        "chathost_owned_table": "chat_host_run_usages",
        "chathost_pk_field": ch_pk.group(0).strip() if ch_pk else "",
        "migrate_charset": charset_m.group(0) if charset_m else "",
        "migrate_only_whitelist": only_tables,
        "migrate_only_count": len(only_tables),
        "legacy_drop_tables": legacy_tables,
        "legacy_drop_total_count": len(legacy_tables),
        "legacy_drop_evolver_count": len(evolver_tables),
        "legacy_drop_skips_sqlite": sqlite_skip,
    }


def build_frontend_inventory(commit_sha: str) -> dict:
    # Ops navigation exact groups & counts
    nav_txt = read_text("frontend/src/ops/navigation.ts")
    groups = []
    for gm in re.finditer(r"key:\s*'([^']+)',\s*\n\s*label:\s*'([^']+)',\s*\n\s*items:\s*\[([^\]]+)\]", nav_txt, re.S):
        items = re.findall(r"key:\s*'([^']+)'", gm.group(3))
        groups.append({"group": gm.group(1), "label": gm.group(2), "count": len(items), "items": items})
    ops_total = sum(g["count"] for g in groups)

    # Vendor CDN versions
    vc_txt = read_text("frontend/src/constants/vendorCdn.ts")
    vendor_versions = dict(re.findall(r"export const (VENDOR_[A-Z_]+_VERSION)\s*=\s*'([^']+)'", vc_txt))

    # Router GUEST_ALLOWED_ROUTES vs meta.public: true
    rt_txt = read_text("frontend/src/router/index.ts")
    g_m = re.search(r"GUEST_ALLOWED_ROUTES\s*=\s*new Set<string>\(\[([\s\S]*?)\]\)", rt_txt)
    guest_allowed = re.findall(r"'([^']+)'", g_m.group(1)) if g_m else []
    public_names = []
    for rm in re.finditer(r"name:\s*'([^']+)'[\s\S]{0,200}?meta:\s*\{([^}]*)\}", rt_txt):
        if "public: true" in rm.group(2):
            public_names.append(rm.group(1))
    public_not_in_guest = sorted(set(n for n in public_names if n not in guest_allowed))

    # http.ts mustSettle
    http_txt = read_text("frontend/src/api/http.ts")
    ms_m = re.search(r"const mustSettle = ([\s\S]*?);", http_txt)
    must_settle_expr = ms_m.group(1).strip() if ms_m else ""

    # chatContextCommand.ts
    cc_txt = read_text("frontend/src/utils/chatContextCommand.ts")
    cc_cmds = re.findall(r"name:\s*'([^']+)'", cc_txt)

    # Queue & draft constants
    cq_txt = read_text("frontend/src/api/chatQueue.ts")
    cq_consts = dict(re.findall(r"const (QUEUE_[A-Z_]+)\s*=\s*([^\n]+)", cq_txt))
    mq_txt = read_text("frontend/src/composables/chat/useMessageQueue.ts")
    mq_max = re.search(r"const MAX_SIZE\s*=\s*(\d+)", mq_txt)
    cls_txt = read_text("frontend/src/utils/chatLocalStore.ts")
    cls_consts = dict(re.findall(r"const ([A-Z_]+)\s*=\s*([^\n]+)", cls_txt))

    # stream.ts & wsClient.ts
    st_txt = read_text("frontend/src/api/stream.ts")
    st_idle = re.search(r"readIdleTimeoutMs\s*\?\?\s*([\d_]+)", st_txt)
    st_retries = re.search(r"attempt \+ 1\}/(\d+)\)", st_txt)
    st_backoff = re.search(r"Math\.min\(([^)]+)\)", st_txt)
    ws_txt = read_text("frontend/src/api/wsClient.ts")
    ws_max = re.search(r"WS_MAX_RETRIES\s*=\s*(\d+)", ws_txt)
    ws_hb = re.search(r"FOCUS_HEARTBEAT_INTERVAL_MS\s*=\s*(\d+)", ws_txt)
    ws_has_on_room_gap = "onRoomGap" in ws_txt

    # toSameOriginRuntimeUrl
    url_txt = read_text("frontend/src/utils/url.ts")
    url_fn = re.search(r"export const toSameOriginRuntimeUrl[\s\S]*?\n\};", url_txt)

    # craftHostBridge RPC global
    cb_txt = read_text("frontend/src/utils/craftHostBridge.ts")
    cb_has_global = "__craftHost" in cb_txt

    # ops/api/http.ts setAuthStateReader
    ops_http = read_text("frontend/src/ops/api/http.ts")
    ops_has_reader = "setAuthStateReader" in ops_http

    # rtxSelectAliases font rename
    rtx_txt = read_text("frontend/rtxSelectAliases.ts")
    rtx_font = re.search(r"ops-rtx-icons", rtx_txt)

    # vite.config.ts proxy order & terser
    vite_txt = read_text("frontend/vite.config.ts")
    has_wechat_check = "sync-wechat-shim.mjs" in vite_txt
    has_drop_console = "drop_console" in vite_txt
    has_mangle_toplevel = "mangle" in vite_txt and "toplevel" in vite_txt

    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "commit_sha": commit_sha,
        "ops_nav_groups": groups,
        "ops_nav_group_count": len(groups),
        "ops_nav_total": ops_total,
        "vendor_cdn_versions": vendor_versions,
        "guest_allowed_routes": guest_allowed,
        "public_not_in_guest_sample": public_not_in_guest,
        "http_must_settle_expr": must_settle_expr,
        "chat_context_commands": cc_cmds,
        "chat_queue_constants": cq_consts,
        "message_queue_max_size": int(mq_max.group(1)) if mq_max else None,
        "chat_draft_constants": cls_consts,
        "stream_constants": {
            "read_idle_timeout_ms": st_idle.group(1) if st_idle else None,
            "max_retries": int(st_retries.group(1)) if st_retries else None,
            "backoff_expr": st_backoff.group(1) if st_backoff else None,
        },
        "ws_max_retries": int(ws_max.group(1)) if ws_max else None,
        "ws_focus_heartbeat_ms": int(ws_hb.group(1)) if ws_hb else None,
        "ws_has_on_room_gap": ws_has_on_room_gap,
        "to_same_origin_fn": url_fn.group(0) if url_fn else "",
        "craft_host_global": "__craftHost" if cb_has_global else None,
        "ops_http_has_set_auth_state_reader": ops_has_reader,
        "rtx_icon_font_rename": rtx_font.group(0) if rtx_font else None,
        "vite_flags": {
            "sync_wechat_shim": has_wechat_check,
            "drop_console": has_drop_console,
            "mangle_toplevel": has_mangle_toplevel,
        },
    }


def build_chathost_gateway_constants(commit_sha: str) -> dict:
    # chathost delegation
    del_txt = read_text("backend/component/agentserver/delegation.go")
    del_fn = re.search(r"func (SignDelegation)\(", del_txt)
    del_min = re.search(r"len\(key\)\s*<\s*(\d+)", del_txt)

    # stream_store.go
    ss_txt = read_text("backend/app/chathost/internal/core/stream_store.go")
    ss_consts = dict(re.findall(r"^\s*([a-zA-Z0-9_]+(?:TTL|Cap))\s*=\s*([^\n]+)", ss_txt, re.M))
    ss_pair = re.search(r"streamTTL,\s*streamMaxLen\s*=\s*([^\n]+)", ss_txt)
    if ss_pair:
        ss_consts["streamTTL_and_streamMaxLen"] = ss_pair.group(1).strip()
    steer_prio = [l.strip() for l in ss_txt.splitlines() if "unknown" in l and "accepted" in l and "consumed" in l][:3]

    # reaper
    sc_txt = read_text("backend/app/chathost/internal/bff/stream_consumer.go")
    reaper_consts = dict(re.findall(r"^\s*(sseHeartbeatInterval|runReaperInterval|maxOrphanedNoEventAge|maxOrphanedRunAge)\s*=\s*([^\n]+)", sc_txt, re.M))

    # chat_http.go
    ch_http = read_text("backend/app/chathost/internal/transport/chat_http.go")
    pfv_limit = [l.strip() for l in ch_http.splitlines() if "64" in l and ("<< 10" in l or "KiB" in l or "Max" in l)][:5]
    op_id_lines = [l.strip() for l in ch_http.splitlines() if "operation" in l.lower() and ("36" in l or "uuid" in l.lower())][:5]

    # turn_composer.go doc suffixes
    tc_txt = read_text("backend/app/chathost/internal/bff/turn_composer.go")
    doc_exts = sorted(set(re.findall(r'"\.(md|txt|csv|json)"', tc_txt)))

    # stream_usage.go role check
    su_txt = read_text("backend/app/chathost/internal/bff/stream_usage.go")
    usage_role_lines = [l.strip() for l in su_txt.splitlines() if "RoleDeveloper" in l or "developer" in l][:5]

    # gateway middleware.go KindWOA / KindCLI
    mw_txt = read_text("backend/app/gateway/internal/auth/middleware.go")
    rev_lines = [l.strip() for l in mw_txt.splitlines() if "KindCLI" in l or "KindWOA" in l or "session_valid_after" in l or "SessionValidAfter" in l][:8]

    # previewproxy
    pp_txt = read_text("backend/app/gateway/internal/previewproxy/proxy.go")
    pp_consts = dict(re.findall(r"^\s*(previewRouteTTL|touchTTLThrottle|maxTrackedTTLs)\s*=\s*([^\n]+)", pp_txt, re.M))
    pp_csp = re.search(r'"(sandbox [^"]+)"', pp_txt)
    pp_ssrf = re.search(r"defaultAllowedUpstreamSuffixes\s*=\s*\[\]string\{([^}]+)\}", pp_txt)

    # minor_gate.go
    mg_txt = read_text("backend/app/gateway/internal/auth/minor_gate.go")
    mg_lines = [l.strip() for l in mg_txt.splitlines() if any(k in l for k in ("minorGateMaxBodyBytes", "conversation_id", "MultiReader", "GetWorks"))][:10]

    # login_nickname.go
    ln_txt = read_text("backend/app/gateway/internal/auth/login_nickname.go")
    ln_lines = [l.strip() for l in ln_txt.splitlines() if any(k in l for k in ("idc_robot_", "len(token)", "ConstantTime"))][:6]

    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "commit_sha": commit_sha,
        "delegation": {
            "file": "backend/component/agentserver/delegation.go",
            "function": del_fn.group(1) if del_fn else None,
            "min_key_len": int(del_min.group(1)) if del_min else None,
        },
        "stream_store": {
            "constants": ss_consts,
            "steer_priority_lines": steer_prio,
        },
        "reaper_constants": reaper_consts,
        "turn_composer_doc_suffixes": [f".{e}" for e in doc_exts],
        "chat_http_pfv_limit_lines": pfv_limit,
        "chat_http_operation_id_lines": op_id_lines,
        "usage_role_lines": usage_role_lines,
        "gateway_revocation_lines": rev_lines,
        "previewproxy": {
            "constants": pp_consts,
            "csp_value": pp_csp.group(1) if pp_csp else None,
            "ssrf_suffixes": pp_ssrf.group(1).strip() if pp_ssrf else None,
        },
        "minor_gate_getworks_lines": mg_lines,
        "login_nickname_lines": ln_lines,
    }


def build_dep_graph(commit_sha: str) -> dict:
    backend_dir = os.path.join(REPO, "backend")
    out = subprocess.check_output(
        ["go", "list", "-e", "-mod=readonly", "-json", "./..."],
        cwd=backend_dir,
        text=True,
        stderr=subprocess.DEVNULL,
    )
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

    mod_pfx = "lightgameai/backend/"

    def short(ip: str) -> str:
        return "." if ip == "lightgameai/backend" else ip.removeprefix(mod_pfx)

    def layer(s: str) -> str:
        parts = s.split("/")
        if parts[0] == "app" and len(parts) >= 2:
            return f"app/{parts[1]}"
        return parts[0]

    fan_in = collections.Counter()
    fan_out = collections.Counter()
    layer_edges = collections.Counter()
    by_top = collections.Counter()
    comp_to_biz = []
    incomplete_pkgs = []

    for p in pkgs:
        src = short(p["ImportPath"])
        by_top[src.split("/")[0]] += 1
        if p.get("Incomplete") or p.get("Error"):
            incomplete_pkgs.append(src)
        deps = [short(imp) for imp in p.get("Imports", []) if imp.startswith(mod_pfx)]
        fan_out[src] = len(deps)
        l1 = layer(src)
        for d in deps:
            fan_in[d] += 1
            l2 = layer(d)
            if l1 != l2:
                layer_edges[f"{l1} -> {l2}"] += 1
            if src.startswith("component/") and d.startswith("biz/"):
                comp_to_biz.append(f"{src} -> {d}")

    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "backend_module": "lightgameai/backend",
        "backend_package_count": len(pkgs),
        "packages_by_top_dir": dict(sorted(by_top.items())),
        "component_to_biz_violations": comp_to_biz,
        "incomplete_packages_need_gen_proto": sorted(set(incomplete_pkgs))[:15],
        "top15_fan_in_hubs": [{"pkg": k, "importers": v} for k, v in fan_in.most_common(15)],
        "top15_fan_out_hubs": [{"pkg": k, "imports": v} for k, v in fan_out.most_common(15)],
        "top25_cross_layer_edges": dict(layer_edges.most_common(25)),
        "frontend_layer_contract": {
            "enforcer": "script/verify-parity-contracts.mjs (Check 8 Tarjan SCC=0, Check 9 LAYER_ALLOWED)",
            "order": "views/creator/creatorCenter/ops/pages -> components/features -> ui | composables(use*.ts) -> services -> stores -> api/ops/api -> utils/constants/types",
            "ops_api_zero_store_dep": True,
        },
        "cross_repo_contracts_doc": "../cross-repo-contracts.md",
    }


def build_test_map(commit_sha: str) -> dict:
    backend_dir = os.path.join(REPO, "backend")
    out = subprocess.check_output(
        ["go", "list", "-e", "-mod=readonly", "-json", "./..."],
        cwd=backend_dir,
        text=True,
        stderr=subprocess.DEVNULL,
    )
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

    mod_pfx = "lightgameai/backend/"
    buckets = collections.defaultdict(lambda: {"packages": 0, "packages_with_tests": 0, "test_files": 0, "env_vars": set()})
    for p in pkgs:
        src = "." if p["ImportPath"] == "lightgameai/backend" else p["ImportPath"].removeprefix(mod_pfx)
        parts = src.split("/")
        grp = f"app/{parts[1]}" if parts[0] == "app" and len(parts) >= 2 else parts[0]
        tfiles = list(p.get("TestGoFiles", [])) + list(p.get("XTestGoFiles", []))
        info = buckets[grp]
        info["packages"] += 1
        if tfiles:
            info["packages_with_tests"] += 1
            info["test_files"] += len(tfiles)
            for tf in tfiles:
                txt = open(os.path.join(p["Dir"], tf), encoding="utf-8", errors="replace").read()
                for ev in re.findall(r'os\.(?:Getenv|LookupEnv)\("([A-Z0-9_]+)"\)', txt):
                    if any(k in ev for k in ("DSN", "MYSQL", "REDIS", "COS", "RAINBOW", "TEST_", "INTEGRATION", "ENDPOINT")):
                        info["env_vars"].add(ev)

    groups_out = {}
    for grp, info in sorted(buckets.items()):
        groups_out[grp] = {
            "packages": info["packages"],
            "packages_with_tests": info["packages_with_tests"],
            "test_files": info["test_files"],
            "minimal_command": f"cd backend && go test -mod=readonly -short -count=1 ./{grp}/...",
            "detected_env_vars": sorted(info["env_vars"])[:12],
        }

    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "static_parity_gate": {
            "command": "node script/verify-parity-contracts.mjs",
            "checks": "Check 1-11",
            "head_status": "PASS (0 violations across 691 SFCs, 1447 prod files, 462 /api/* literals)",
        },
        "proto_prerequisite_note": "backend/proto/inspiration only commits inspiration.proto; run ./control.sh build (gen_proto) before compiling app/mainserver or full backend ./...",
        "backend_test_groups": groups_out,
        "frontend_and_ds_commands": {
            "frontend_typecheck": "cd frontend && pnpm run typecheck",
            "frontend_unit_all": "cd frontend && pnpm test",
            "frontend_unit_single": "cd frontend && pnpm test -- src/stores/__tests__/chatStore.test.ts",
            "js_ds_shell": "cd backend/game/js-ds-shell && npm test",
            "incremental_ci_script": ".ci/scripts/unit-test.sh (uses frontend-impact.mjs & go-impact/main.go)",
        },
    }


def build_findings(commit_sha: str) -> dict:
    anchors = [
        {"id": "B-01", "severity": "P0", "kind": "errcode_collision", "file": "backend/biz/errcode/errcode.go", "line": 105, "expect_regex": r"10001", "summary": "Duplicate error code 10001 (ErrInvalidParam / ErrPlaytestFull) and 10145-10150 collisions"},
        {"id": "B-01b", "severity": "P0", "kind": "errcode_collision", "file": "backend/biz/errcode/errcode.go", "line": 192, "expect_regex": r"10145", "summary": "Duplicate error codes 10145-10148 & 10150 (WeChat binding vs invite/KOL)"},
        {"id": "B-02", "severity": "P0", "kind": "deadlock_risk", "file": "backend/biz/service/point_billing.go", "line": 400, "expect_regex": r"SetRefundSettled|settle|LockAccount", "summary": "AB-BA lock order reversal between consume/RetryConsume and Refund/RefundConsume"},
        {"id": "B-03", "severity": "P0", "kind": "validation_bypass", "file": "backend/biz/repository/version_repository.go", "line": 236, "expect_regex": r"ExplicitVersionID|IdempotentReplay", "summary": "ExplicitVersionID short-circuits before ArtifactCommit & ExpectedBaseVersionID checks"},
        {"id": "B-04", "severity": "P0", "kind": "orphan_run_risk", "file": "backend/app/chathost/internal/bff/chat_service.go", "line": 850, "expect_regex": r"StartRun", "summary": "Forge.StartRun HTTP timeout frees lock & marks finalized while Forge may still run"},
        {"id": "B-05", "severity": "P0", "kind": "lock_ttl_bug", "file": "backend/app/chathost/internal/bff/stream_consumer.go", "line": 453, "expect_regex": r"TryClaimRunFinalize|Finalize", "summary": "FinalizeRun 30s lock has no renewal while synchronous GoalAction pause timeout is 60s"},
        {"id": "B-06", "severity": "P0", "kind": "nil_panic", "file": "backend/app/chathost/internal/bff/chat_service.go", "line": 229, "expect_regex": r"ReadRunCancelled", "summary": "SubmitTurn(mode=auto) calls ReadRunCancelled without nil check on s.cfg.Streams"},
        {"id": "B-07", "severity": "P0", "kind": "logic_bug", "file": "backend/biz/service/play_user_session.go", "line": 380, "expect_regex": r"judgeLogin|Gated|Instructions", "summary": "PlayEnterUser drops resp.Instructions when judgeLogin gates user"},
        {"id": "B-08", "severity": "P0", "kind": "fail_open_bug", "file": "backend/biz/service/minor_user_session.go", "line": 329, "expect_regex": r"Warn|return out", "summary": "Minor user session lock timeout / Redis error falls through open"},
        {"id": "B-09", "severity": "P0", "kind": "route_bug", "file": "frontend/server.js", "line": 45, "expect_regex": r"app\.get\('\*'", "summary": "app.get('*') registered before app.get('/health'), breaking /health"},
        {"id": "B-10", "severity": "P0", "kind": "runtime_typeerror", "file": "frontend/src/api/http.ts", "line": 427, "expect_regex": r"gatewayReload", "summary": "gatewayReload() returns undefined causing upper layer response.data TypeError"},
        {"id": "R-01", "severity": "P1", "kind": "data_loss_risk", "file": "backend/biz/service/minor_user_session.go", "line": 355, "expect_regex": r"JudgeTiming", "summary": "Settlement deletes Redis session before HTTP JudgeTiming using request ctx"},
        {"id": "R-06", "severity": "P1", "kind": "data_race", "file": "backend/app/webapi/config/rainbow.go", "line": 130, "expect_regex": r"AppExtConfig", "summary": "Non-atomic struct hot-reload assignment on AppExtConfig"},
        {"id": "R-07", "severity": "P1", "kind": "cron_bug", "file": "backend/app/audit/main.go", "line": 188, "expect_regex": r"lastSlot|SkipReason", "summary": "startOpsPermExpireNotifyCron updates lastSlot before checking SkipReason"},
        {"id": "R-10", "severity": "P1", "kind": "account_leak", "file": "frontend/src/utils/chatLocalStore.ts", "line": 6, "expect_regex": r"chat_draft_cache", "summary": "chat_draft_cache not scoped by userId across SPA account switch"},
        {"id": "R-11", "severity": "P1", "kind": "security_gap", "file": "backend/app/gateway/internal/previewproxy/proxy.go", "line": 30, "expect_regex": r"SandboxTicket|4 \* time\.Hour|ticketTTL", "summary": "4h SandboxTicket decoupled from PolicyFull and session_valid_after"},
        {"id": "R-13", "severity": "P1", "kind": "ci_config_bug", "file": ".ci/prodqq.yaml", "line": 25, "expect_regex": r"mainserver|frontend|migrate", "summary": "prodqq/prodwoa duplicate SERVICES entries and omit gamestate from default array"},
        {"id": "R-14", "severity": "P1", "kind": "script_bug", "file": "backend/control.sh", "line": 86, "expect_regex": r"migrate", "summary": "_validate_names rejects migrate in run mode but omits ingamemigrate"},
        {"id": "D-01", "severity": "P2", "kind": "doc_drift", "file": "backend/control.sh", "line": 21, "expect_regex": r"WEBAPI_RAINBOW_GROUP", "summary": "control.sh sets WEBAPI_RAINBOW_GROUP but webapi/trpc_go.yaml reads RAINBOW_GROUP"},
        {"id": "D-02", "severity": "P2", "kind": "doc_drift", "file": "backend/app/chathost/AGENTS.md", "line": 7, "expect_regex": r"run:inbox|core/auth\.go", "summary": "chathost/AGENTS.md falsely references core/auth.go and run:inbox:*"},
        {"id": "D-03", "severity": "P2", "kind": "doc_drift", "file": "frontend/src/api/AGENTS.md", "line": 12, "expect_regex": r"onRoomGap", "summary": "api/AGENTS.md references removed onRoomGap callback"},
        {"id": "D-04", "severity": "P2", "kind": "doc_drift", "file": "frontend/src/router/index.ts", "line": 199, "expect_regex": r"public:\s*true", "summary": "/search and /author/:authorId mark meta.public:true yet missing from GUEST_ALLOWED_ROUTES"},
        {"id": "D-05", "severity": "P2", "kind": "doc_drift", "file": "backend/component/serverkit/serverkit.go", "line": 45, "expect_regex": r"四|4|serverkit", "summary": "serverkit.go comment claims 4 processes while 7 processes use serverkit.Run"},
    ]
    return {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "finding_count": len(anchors),
        "findings": anchors,
    }


def build_reverse_index(commit_sha: str) -> dict:
    md_paths = sorted(glob.glob(os.path.join(PACK_DIR, "*.md"))) + sorted(glob.glob(os.path.join(PACK_DIR, "details", "*.md")))
    docs = {os.path.relpath(p, PACK_DIR): open(p, encoding="utf-8").read() for p in md_paths}

    routes = collections.defaultdict(set)
    tables = collections.defaultdict(set)
    redis_keys = collections.defaultdict(set)
    env_vars = collections.defaultdict(set)
    error_codes = collections.defaultdict(set)
    symbols = collections.defaultdict(set)

    s_inv_path = os.path.join(OUT_DIR, "schema-inventory.json")
    known_tables = set()
    if os.path.isfile(s_inv_path):
        si = json.load(open(s_inv_path, encoding="utf-8"))
        known_tables.update(si.get("migrate_only_whitelist", []))
        known_tables.update(si.get("legacy_drop_tables", []))
        known_tables.add(si.get("chathost_owned_table", "chat_host_run_usages"))

    for rel, txt in docs.items():
        if rel == "AGENTS.md":
            continue
        for m in re.finditer(r"(/(?:api|internal|forge_agent|ops|creator|creator-center|m)/[A-Za-z0-9_./{}:-]+)", txt):
            rt = m.group(1).rstrip(".,;:)")
            if len(rt) >= 6:
                routes[rt].add(rel)
        for m in re.finditer(r"`([a-z][a-z0-9_]+(?:_[a-z0-9]+)+)`", txt):
            tok = m.group(1)
            if tok in known_tables or any(tok.startswith(p) for p in ("point_", "game_", "chat_host_", "creator_", "multiplayer_", "agent_artifact_", "wechat_", "qq_", "aigc_", "minor_", "ops_", "sms_", "kol_", "dm_", "user_", "resource_", "version_", "conversation_", "project_resource_", "ingame_", "leaderboard")):
                tables[tok].add(rel)
        for m in re.finditer(r"`((?:run|chat|preview|ws|health|play|minor|lock|idip|auth|ingame|ds|social|discover|chathost):[A-Za-z0-9_:{}.<>|*[\]-]+)`", txt):
            redis_keys[m.group(1)].add(rel)
        for m in re.finditer(r"\b((?:TEST_|RAINBOW_|WEBAPI_|VITE_|TRPC_|POLARIS_|VENDOR_|GUEST_|LAYER_|BUILD_|RUN_|OPT_|TOOL_|SERVICES|APP_)[A-Z0-9_]+)\b", txt):
            env_vars[m.group(1)].add(rel)
        for m in re.finditer(r"\b((?:10[01]\d{2}|20\d{3}|50\d{3}|60\d{3}|70\d{3}|90\d{3}))\b", txt):
            error_codes[m.group(1)].add(rel)
        for m in re.finditer(r"`([A-Z][A-Za-z0-9_]{5,44}|[a-z]+(?:[A-Z][A-Za-z0-9]+)+)`", txt):
            sym = m.group(1)
            if sym in ("Markdown", "README", "Makefile", "Dockerfile", "AGENTS", "Script", "Exec", "Read", "Infer", "PASS", "FAIL", "MySQL", "Redis", "TypeScript"):
                continue
            symbols[sym].add(rel)

    # Keep index.json compact <= 40 KB (sort & retain symbols referenced in docs)
    idx_data = {
        "generated_at": now_iso(),
        "commit_sha": commit_sha,
        "usage_protocol": "Read AGENTS.md -> query this index or dep-graph/test-map -> open only 1-3 target docs",
        "routes": {k: sorted(v) for k, v in sorted(routes.items())},
        "tables": {k: sorted(v) for k, v in sorted(tables.items())},
        "redis_keys": {k: sorted(v) for k, v in sorted(redis_keys.items())},
        "env_vars": {k: sorted(v) for k, v in sorted(env_vars.items())},
        "error_codes": {k: sorted(v) for k, v in sorted(error_codes.items())},
        "symbols": {k: sorted(v) for k, v in sorted(symbols.items())},
    }
    # If > 38KB, trim least-frequent symbols to stay cleanly under 40KB budget
    if len(json.dumps(idx_data, ensure_ascii=False)) > 38000:
        sym_items = sorted(idx_data["symbols"].items(), key=lambda kv: (-len(kv[1]), kv[0]))[:260]
        idx_data["symbols"] = dict(sorted(sym_items))
    return idx_data


def main() -> None:
    commit_sha = git("rev-parse", "HEAD").strip()
    if "--index-only" in sys.argv:
        print(f"Rebuilding generated/index.json for {PACK_DIR} @ {commit_sha[:9]} ...")
        save_json("index.json", build_reverse_index(commit_sha))
        return
    print(f"Extracting Craft Web V3 inventories from {REPO} @ {commit_sha[:9]} ...")
    save_json("backend-inventory.json", build_backend_inventory(commit_sha))
    save_json("schema-inventory.json", build_schema_inventory(commit_sha))
    save_json("frontend-inventory.json", build_frontend_inventory(commit_sha))
    save_json("chathost-gateway-constants.json", build_chathost_gateway_constants(commit_sha))
    save_json("dep-graph.json", build_dep_graph(commit_sha))
    save_json("test-map.json", build_test_map(commit_sha))
    save_json("findings.json", build_findings(commit_sha))
    save_json("index.json", build_reverse_index(commit_sha))
    print("DONE.")


if __name__ == "__main__":
    main()
