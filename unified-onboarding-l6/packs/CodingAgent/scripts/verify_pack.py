#!/usr/bin/env python3
"""V3 Assertion-level Fact Checker, Capacity Gate, Loss Check, and Self-Invalidating Anchor Probe
for the CodingAgent V3 Knowledge Pack.
"""
import glob
import json
import os
import re
import subprocess
import sys

PACK = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = sys.argv[2] if len(sys.argv) > 2 else "/data/project/CodingAgent"
GEN = os.path.join(PACK, "generated")
FA = "servers/forge-agent"

errors = []
warnings = []
checked_links = checked_paths = checked_lines = checked_counts = checked_symbols = checked_anchors = checked_loss = 0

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

# 2. Source file anchors & line bounds
ROOT_PFX = ("servers/", "packages/", "scripts/", ".ci/", ".orange-ci.yml", "spec/", "Makefile", "AGENTS.md", "AGENT.md", ".gitmodules", ".gitignore")
FA_PFX = ("api/", "orchestration/", "runtime/", "capabilities/", "sandbox/", "platform/", "infra/", "domain/", "quality/", "internal/", "deploy/", "docs/", "main.go", "trpc_go.yaml", "trpc_env.go", "trpc_config_files_test.go", "embed_static.go", "goal_schema.go", "point_usage_schema.go")
DOCUMENTED_MISSING = {"packages/agent-cli/scripts/build-local.mjs"}
seen = set()
line_counts = {}
for rel, txt in all_md.items():
    for m in re.finditer(r"`([A-Za-z0-9_./-]+\.(?:go|ts|tsx|js|mjs|cjs|yaml|yml|json|sql|sh|ps1|md|py))(?::([0-9,-]+))?`", txt):
        ref, lspec = m.group(1), m.group(2)
        if "*" in ref or ref in DOCUMENTED_MISSING:
            continue
        if ref.startswith(ROOT_PFX):
            repo_rel = ref
        elif ref.startswith(FA_PFX):
            repo_rel = f"{FA}/{ref}"
        else:
            continue
        full = os.path.join(REPO, repo_rel)
        if repo_rel not in seen:
            seen.add(repo_rel)
            checked_paths += 1
            if not os.path.exists(full):
                errors.append(f"MISSING_REPO_PATH in {rel}: {repo_rel}")
                continue
        if lspec and os.path.isfile(full):
            if full not in line_counts:
                with open(full, "rb") as fh:
                    line_counts[full] = sum(1 for _ in fh)
            max_ln = line_counts[full]
            for num in re.findall(r"\d+", lspec):
                ln = int(num)
                checked_lines += 1
                if ln < 1 or ln > max_ln:
                    errors.append(f"LINE_OUT_OF_BOUNDS in {rel}: {repo_rel}:{ln} (max {max_ln})")

# 3. Tiered Capacity Budgets (V3 Spec Section 1.6)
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
    "repo-map.json", "hotspots.json", "errors-inventory.json", "forge-inventory.json",
    "services-ci-inventory.json", "dep-graph.json", "test-map.json", "findings.json", "index.json",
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
    if data.get("commit_sha") != head_sha:
        errors.append(f"STALE_COMMIT_SHA in generated/{jf}: {data.get('commit_sha')} != {head_sha}")

# 4. Count parity vs generated/*.json
e_inv = json.load(open(os.path.join(GEN, "errors-inventory.json"), encoding="utf-8"))
f_inv = json.load(open(os.path.join(GEN, "forge-inventory.json"), encoding="utf-8"))
s_inv = json.load(open(os.path.join(GEN, "services-ci-inventory.json"), encoding="utf-8"))
r_map = json.load(open(os.path.join(GEN, "repo-map.json"), encoding="utf-8"))
d_grp = json.load(open(os.path.join(GEN, "dep-graph.json"), encoding="utf-8"))
t_map = json.load(open(os.path.join(GEN, "test-map.json"), encoding="utf-8"))
f_anc = json.load(open(os.path.join(GEN, "findings.json"), encoding="utf-8"))

assertions = [
    ("data-model.md", r"精确总数：\*\*(\d+)\s*条\*\*", e_inv["total_errors"], "spec/errors.json total"),
    ("data-model.md", r"`business`：\*\*(\d+)\s*条\*\*", e_inv["groups"]["business"]["count"], "business errors"),
    ("data-model.md", r"`internal`：\*\*(\d+)\s*条\*\*", e_inv["groups"]["internal"]["count"], "internal errors"),
    ("data-model.md", r"`connection`：\*\*(\d+)\s*条\*\*", e_inv["groups"]["connection"]["count"], "connection errors"),
    ("data-model.md", r"全仓\s*(\d+)\s*张\s*MySQL", f_inv["canonical_sql_table_count"], "canonical SQL table count"),
    ("architecture.md", r"`domain/`（(\d+)\s*子包）", f_inv["domain_count"], "domain subpackages"),
    ("architecture.md", r"`infra/`（(\d+)\s*子包）", f_inv["infra_count"], "infra subpackages"),
    ("architecture.md", r"`quality/`（(\d+)\s*个\s*Go\s*文件）", f_inv["quality_file_count"], "quality go files"),
    ("core-flows.md", r"(\d+)\s*个\s*HMAC\s*委托域", len(f_inv["hmac_domains"]), "HMAC domains count"),
    ("testing-and-debug.md", r"共\s*\*\*(\d+)\*\*\s*个测试文件", r_map["test_file_counts"]["total"], "total test files"),
    ("testing-and-debug.md", r"(\d+)\s*个包\s*PASS", t_map["forge_agent_short_run_summary"]["pass_packages"], "short test pass packages"),
    ("testing-and-debug.md", r"(\d+)\s*个包\s*FAIL", t_map["forge_agent_short_run_summary"]["fail_packages"], "short test fail packages"),
    ("decisions-index.md", r"(\d+)\s*次真实\s*Revert", s_inv["true_revert_count"], "true revert count"),
    ("details/sibling-services-ci.md", r"根\s*`Makefile`（(\d+)\s*目标）", len(s_inv["root_makefile_targets"]), "root Makefile targets"),
    ("architecture.md", r"共\s*\*\*(\d+)\*\*\s*个内部\s*Go\s*包", d_grp["package_count"], "forge-agent Go packages"),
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
    (f"{FA}/runtime/agent/assembly.go", "RunProjectReview"),
    (f"{FA}/trpc_env.go", "trpcEnvDefaults"),
    (f"{FA}/trpc_config_files_test.go", "TestTRPCConfigAutomaticWebTarget"),
    (f"{FA}/runtime/agent/native_ui_finish_test.go", "TestNativeUIFinishRepairsAtMostOnceAndNeverGuardsExistingTurns"),
    (f"{FA}/orchestration/webv2/platform_proxy.go", "forbiddenSandboxHeaders"),
    (f"{FA}/orchestration/goal/production.go", "ResolveBudgetPausePolicy"),
    (f"{FA}/orchestration/goal/store/store.go", "retryLeaseTransaction"),
    (f"{FA}/runtime/context/manager.go", "maxUsageFeedbackEntries"),
    (f"{FA}/sandbox/cloudsandbox/ags_preview.go", "previewMaxSnapshots"),
    (f"{FA}/sandbox/cloudsandbox/gates_archive.go", "validateFileGate"),
    (f"{FA}/platform/platformpoints/client.go", "ErrPlatformPointsShortage"),
    (f"{FA}/capabilities/artexpert/catalog.go", "realistic-underwater"),
    (f"{FA}/api/internal/webauth/webauth.go", "MinKeyBytes"),
    (f"{FA}/orchestration/webv2/project_review.go", "agent-project-review-v4"),
    (f"{FA}/api/middleware/webinternalauth/webinternalauth.go", "lightgameai-internal-token"),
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
    window = "\n".join(lines[max(0, ln - 3):min(len(lines), ln + 2)])
    if not re.search(f["expect_regex"], window):
        errors.append(f"NEEDS_REVERIFY [{f['id']}]: {f['file']}:{ln} no longer matches /{f['expect_regex']}/")

# 7. V3 Automated Loss Check Gate (ensure critical extracted facts are surfaced in Markdown)
loss_items = []
for h in f_inv["hmac_domains"]:
    loss_items.append(("HMAC header", h["header"]))
for hdr in f_inv["platform_proxy_forbidden_headers"]:
    loss_items.append(("forbidden header", hdr))
for site in f_inv["skip_on_lane_callsites"]:
    loss_items.append(("SkipOnLane job", site["job"]))
for prof in f_inv["mobile_context_profiles"].keys():
    loss_items.append(("mobile profile", prof))
for cal in f_inv["trpc_go_yaml_callees"]:
    loss_items.append(("tRPC callee", cal.split(".")[-1]))
for tbls in f_inv["canonical_sql_tables_by_ddl"].values():
    for tbl in tbls:
        loss_items.append(("SQL table", tbl))
for fail in s_inv["head_fast_test_failures"]:
    loss_items.append(("HEAD failing test", fail["failing_test"].split(" + ")[0]))
# Guard against accidental prose regressions of previously verified high-signal anchors
for kind, token in [
    ("goalTransitions", "DRAFT → READY|CANCELLED"),
    ("imageinput shrink", "[80,85,70,55,40]"),
    ("langfuse redactor", "DefaultSecretRedactor"),
]:
    loss_items.append((kind, token))

for kind, token in loss_items:
    checked_loss += 1
    if token not in combined_md:
        errors.append(f"DROPPED_FACT ({kind}): `{token}` extracted in generated/ but missing from Markdown docs")

agents_lines = len(all_md["AGENTS.md"].splitlines())
print(
    f"V3 FACT CHECK SUMMARY: md_files={len(all_md)} agents_lines={agents_lines}/100 "
    f"links={checked_links} paths={checked_paths} line_bounds={checked_lines} "
    f"counts={checked_counts} symbols={checked_symbols} anchors={checked_anchors} loss_checks={checked_loss}"
)
if warnings:
    print(f"WARNINGS ({len(warnings)}):")
    for w in warnings:
        print("  -", w)
if errors:
    print(f"FAILED ({len(errors)} errors):")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print(f"ALL V3 CHECKS PASSED (0 errors, {checked_anchors}/{checked_anchors} anchors STILL_PRESENT @ {head_sha[:9]}).")
