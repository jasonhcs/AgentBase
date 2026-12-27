#!/usr/bin/env python3
"""V3 Assertion-level Fact Checker, Capacity Gate, Loss Check, and Self-Invalidating Anchor Probe
for the Craft Web V3 Knowledge Pack.
"""
import glob
import json
import os
import re
import subprocess
import sys

PACK = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = sys.argv[2] if len(sys.argv) > 2 else "/data/project/Web"
GEN = os.path.join(PACK, "generated")

errors = []
checked_links = checked_paths = checked_lines = checked_symbols = checked_counts = checked_anchors = checked_loss = 0

head_sha = subprocess.check_output(["git", "-C", REPO, "rev-parse", "HEAD"], text=True).strip()
md_files = sorted(glob.glob(os.path.join(PACK, "**/*.md"), recursive=True))
all_md = {os.path.relpath(p, PACK): open(p, encoding="utf-8").read() for p in md_files}
combined_md = "\n".join(all_md.values())

# 1. Internal markdown links
for rel, txt in all_md.items():
    base_dir = os.path.dirname(os.path.join(PACK, rel))
    for m in re.finditer(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)", txt):
        tgt = m.group(1)
        if tgt.startswith("http") or tgt.startswith("file://"):
            continue
        checked_links += 1
        if not os.path.exists(os.path.join(base_dir, tgt)):
            errors.append(f"BROKEN_LINK in {rel}: {tgt}")

# 2. Source file anchors & line range bounds
PREFIXES = (
    "backend/app/", "backend/biz/", "backend/component/", "backend/config/",
    "backend/control.sh", "backend/go.mod", "backend/proto/", "backend/game/",
    "frontend/src/", "frontend/public/", "frontend/vite.config.ts", "frontend/server.js",
    "frontend/package.json", "frontend/rtxSelectAliases.ts", "frontend/nginx",
    ".ci/", "script/verify-parity-contracts.mjs", "tools/",
)
seen_refs = set()
line_count_cache = {}
for rel, txt in all_md.items():
    for m in re.finditer(r"`([A-Za-z0-9_./-]+\.(?:go|ts|vue|js|mjs|yaml|yml|json|conf|sh|md|css|proto))(?::([0-9,-]+))?`", txt):
        ref, lspec = m.group(1), m.group(2)
        if not ref.startswith(PREFIXES) or "*" in ref:
            continue
        full = os.path.join(REPO, ref)
        if ref not in seen_refs:
            seen_refs.add(ref)
            checked_paths += 1
            if not os.path.exists(full):
                errors.append(f"MISSING_REPO_PATH in {rel}: {ref}")
                continue
        if lspec and os.path.isfile(full):
            if full not in line_count_cache:
                with open(full, "rb") as fh:
                    line_count_cache[full] = sum(1 for _ in fh)
            max_ln = line_count_cache[full]
            for num in re.findall(r"\d+", lspec):
                ln = int(num)
                checked_lines += 1
                if ln < 1 or ln > max_ln:
                    errors.append(f"LINE_OUT_OF_BOUNDS in {rel}: {ref}:{ln} (file has {max_ln} lines)")

# 3. V3 Tiered Capacity Budgets
TIER1_2 = {
    "architecture.md", "data-model.md", "core-flows.md", "invariants.md",
    "change-recipes.md", "testing-and-debug.md", "hotspots-and-risks.md", "decisions-index.md",
}
for rel, txt in all_md.items():
    lc = len(txt.splitlines())
    if rel == "AGENTS.md" and lc > 100:
        errors.append(f"CAPACITY_EXCEEDED Tier 0: {rel} has {lc} lines (>100)")
    elif rel in TIER1_2 and lc > 160:
        errors.append(f"CAPACITY_EXCEEDED Tier 1/2: {rel} has {lc} lines (>160)")
    elif rel.startswith("details/") and lc > 250:
        errors.append(f"CAPACITY_EXCEEDED Tier 2.5: {rel} has {lc} lines (>250)")

required_json = [
    "repo-map.json", "hotspots.json", "backend-inventory.json", "schema-inventory.json",
    "frontend-inventory.json", "chathost-gateway-constants.json",
    "dep-graph.json", "test-map.json", "findings.json", "index.json",
]
for jf in required_json:
    jp = os.path.join(GEN, jf)
    if not os.path.isfile(jp):
        errors.append(f"MISSING_GENERATED_JSON: {jf}")
        continue
    sz = os.path.getsize(jp)
    if sz > 40960:
        errors.append(f"CAPACITY_EXCEEDED Tier 3: generated/{jf} is {sz} bytes (>40960)")
    data = json.load(open(jp, encoding="utf-8"))
    if "commit_sha" in data and data.get("commit_sha") != head_sha:
        errors.append(f"STALE_COMMIT_SHA in generated/{jf}: {data.get('commit_sha')} != {head_sha}")

# 4. Count parity assertions against generated/*.json
b_inv = json.load(open(os.path.join(GEN, "backend-inventory.json"), encoding="utf-8"))
s_inv = json.load(open(os.path.join(GEN, "schema-inventory.json"), encoding="utf-8"))
f_inv = json.load(open(os.path.join(GEN, "frontend-inventory.json"), encoding="utf-8"))
r_map = json.load(open(os.path.join(GEN, "repo-map.json"), encoding="utf-8"))
d_grp = json.load(open(os.path.join(GEN, "dep-graph.json"), encoding="utf-8"))
f_anc = json.load(open(os.path.join(GEN, "findings.json"), encoding="utf-8"))

assertions = [
    ("architecture.md", r"(\d+)\s*个\**\s*`?OpsNavKey", f_inv["ops_nav_total"], "OpsNavKey total"),
    ("details/frontend-ops-runtime.md", r"合计\s*(\d+)\s*个\s*`OpsNavKey`", f_inv["ops_nav_total"], "OpsNavKey total in details"),
    ("hotspots-and-risks.md", r"ops/navigation\.ts`\s*有\s*\*\*(\d+)\s*项", f_inv["ops_nav_total"], "OpsNavKey total in drift table"),
    ("data-model.md", r"\*\*(\d+)\*\*\s*张\s*`evolver_\*`", s_inv["legacy_drop_evolver_count"], "evolver_* drop count"),
    ("details/backend-services.md", r"\*\*(\d+)\*\*\s*张\s*`evolver_\*`", s_inv["legacy_drop_evolver_count"], "evolver_* drop count in details"),
    ("data-model.md", r"\*\*(\d+)\*\*\s*模型", s_inv["biz_automigrate_count"], "biz autoMigrateModels count"),
    ("data-model.md", r"\*\*(\d+)\*\*\s*表", s_inv["webapi_table_count"], "webapiOwnedTables count"),
    ("details/backend-services.md", r"BUILD_NAMES`（共\s*\*\*(\d+)\*\*", b_inv["control_sh"]["build_count"], "BUILD_NAMES count"),
    ("details/backend-services.md", r"RUN_NAMES`（共\s*\*\*(\d+)\*\*", b_inv["control_sh"]["run_count"], "RUN_NAMES count"),
    ("core-flows.md", r"(\d+)\s*条静态\s*pipeline", b_inv["aigc"]["pipeline_count"], "AIGC pipeline count"),
    ("testing-and-debug.md", r"\*\*(\d+,\d+|\d+)\*\*\s*个测试文件", r_map["test_file_counts"]["total"], "Total test files"),
    ("AGENTS.md", r"Check\s*1–(\d+)", 11, "verify-parity-contracts check count"),
    ("architecture.md", r"共\s*\*\*(\d+)\*\*\s*个后端\s*Go\s*包", d_grp["backend_package_count"], "backend Go package count"),
]
for doc, pat, expected, label in assertions:
    checked_counts += 1
    m = re.search(pat, all_md[doc])
    if not m:
        errors.append(f"COUNT_PATTERN_MISSING ({label}) in {doc}: {pat}")
        continue
    actual = int(m.group(1).replace(",", ""))
    if actual != expected:
        errors.append(f"COUNT_MISMATCH ({label}) in {doc}: doc={actual} vs generated={expected}")

# 5. Exact symbol existence checks
symbol_checks = [
    ("backend/component/agentserver/delegation.go", "SignDelegation"),
    ("backend/component/ace/cache.go", "VerifyTextCached"),
    ("backend/component/cos/url.go", "BuildTmpPath"),
    ("backend/biz/service/health_profile.go", "healthRequestTimeout"),
    ("backend/app/idip/main.go", "SetDbPoolOverride"),
    ("backend/app/gateway/internal/auth/minor_gate.go", "minorGateAllowsGetWorks"),
    ("backend/app/gateway/internal/previewproxy/proxy.go", "maxTrackedTTLs"),
    ("backend/app/chathost/internal/transport/chat_http.go", "maxProjectFeatureVersionBytes"),
    ("backend/app/chathost/internal/bff/stream_usage.go", "RoleDeveloper"),
    ("frontend/src/api/http.ts", "mustSettle"),
    ("frontend/src/utils/chatContextCommand.ts", "exactContextCommand"),
    ("frontend/src/api/wsClient.ts", "WS_MAX_RETRIES"),
    ("frontend/src/api/wsClient.ts", "FOCUS_HEARTBEAT_INTERVAL_MS"),
    ("frontend/src/ops/api/http.ts", "setAuthStateReader"),
    ("frontend/src/utils/craftHostBridge.ts", "__craftHost"),
    ("frontend/rtxSelectAliases.ts", "ops-rtx-icons"),
    ("frontend/src/constants/vendorCdn.ts", "VENDOR_XLSX_VERSION"),
]
for rel, sym in symbol_checks:
    checked_symbols += 1
    txt = open(os.path.join(REPO, rel), encoding="utf-8", errors="replace").read()
    if sym not in txt:
        errors.append(f"MISSING_SYMBOL: {sym} not found in {rel}")

# 6. V3 Self-Invalidating Fingerprint Probe (findings.json)
for f in f_anc["findings"]:
    checked_anchors += 1
    fp = os.path.join(REPO, f["file"])
    if not os.path.isfile(fp):
        errors.append(f"NEEDS_REVERIFY [{f['id']}]: file removed {f['file']}")
        continue
    lines = open(fp, encoding="utf-8", errors="replace").read().splitlines()
    ln = f["line"]
    window = "\n".join(lines[max(0, ln - 4):min(len(lines), ln + 4)])
    if not re.search(f["expect_regex"], window):
        errors.append(f"NEEDS_REVERIFY [{f['id']}]: {f['file']}:{ln} no longer matches /{f['expect_regex']}/")

# 7. V3 Automated Loss Check Gate
loss_items = [
    ("build process", p) for p in b_inv["control_sh"]["build_names"]
] + [
    ("migrate -only table", t) for t in s_inv["migrate_only_whitelist"]
] + [
    ("proto prerequisite", "backend/proto/inspiration"),
    ("cross-repo link", "cross-repo-contracts.md"),
    ("index protocol", "generated/index.json"),
    ("dep-graph view", "generated/dep-graph.json"),
    ("test-map view", "generated/test-map.json"),
    ("findings view", "generated/findings.json"),
]
for kind, token in loss_items:
    checked_loss += 1
    if token not in combined_md:
        errors.append(f"DROPPED_FACT ({kind}): `{token}` missing from Markdown docs")

# 8. Stale V1 forbidden numbers guard
for rel, txt in all_md.items():
    if re.search(r"31\s*个?\s*`?OpsNavKey|12\s*张\s*`?evolver_\*", txt):
        errors.append(f"STALE_V1_ERROR_DETECTED in {rel}")

agents_lines = len(all_md["AGENTS.md"].splitlines())
print(
    f"V3 FACT CHECK SUMMARY: md_files={len(all_md)} agents_lines={agents_lines}/100 "
    f"links={checked_links} paths={checked_paths} line_bounds={checked_lines} "
    f"counts={checked_counts} symbols={checked_symbols} anchors={checked_anchors} loss_checks={checked_loss}"
)
if errors:
    print(f"FAILED ({len(errors)} errors):")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print(f"ALL V3 CHECKS PASSED (0 errors, {checked_anchors}/{checked_anchors} anchors STILL_PRESENT @ {head_sha[:9]}).")
