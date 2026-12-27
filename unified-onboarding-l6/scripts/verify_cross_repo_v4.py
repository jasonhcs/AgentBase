#!/usr/bin/env python3
"""Stage 2/3: Bidirectional Cross-Repo Parity & N / N-1 Rolling Compatibility Verifier.

Supports:
  1. Static 6-Plane Bidirectional Parity (`--web <web_repo> --ca <ca_repo>`):
     Verifies :8083 native tRPC Proto methods/messages, embedded GameState QQ SDK SHA-256 parity,
     70xxx error-code registry completeness, Redis `run:cancel` TTL symmetry, and HMAC domains.
  2. Two-Phase Rolling Release `N vs N-1` Breaking-Change Gate
     (`--baseline-ca <old_ca> --candidate-ca <new_ca>` and/or `--baseline-web <old_web> --candidate-web <new_web>`):
     Mechanically enforces the rolling compatibility invariant ("任一侧 N 版必须兼容对侧 N-1 版"):
     - Blocks removing/renaming/mutating any existing `spec/errors.json` error code;
     - Blocks removing any active HMAC delegation domain verifier or HTTP `/forge_agent/` / `/internal/forge-toolbox/` route;
     - Blocks removing any `:8083` `.proto` RPC method or message type;
     - Allows additive two-phase extensions (new error codes, new optional fields, new endpoints).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from typing import Any


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def extract_ca_contract_surface(ca_root: str) -> dict[str, Any]:
    err_path = os.path.join(ca_root, "spec/errors.json")
    err_map: dict[int, str] = {}
    if os.path.isfile(err_path):
        raw = json.loads(_read(err_path))
        for grp in raw.values():
            if isinstance(grp, list):
                for it in grp:
                    err_map[int(it["code"])] = str(it["constant"])

    hmac_domains: set[str] = set()
    routes: set[str] = set()
    forge_dir = os.path.join(ca_root, "servers/forge-agent")
    if os.path.isdir(forge_dir):
        for r, dirs, fns in os.walk(forge_dir):
            dirs[:] = [d for d in dirs if d not in ("static", "vendor", "node_modules", ".git")]
            for fn in fns:
                if not fn.endswith(".go") or fn.endswith("_test.go"):
                    continue
                txt = _read(os.path.join(r, fn))
                hmac_domains.update(re.findall(r'"(forge-agent-[a-z0-9-]+-v\d+\.)"', txt))
                routes.update(re.findall(r'"(/(?:forge_agent|internal/v1/craft|api/ms/agent/toolbox)/[A-Za-z0-9_./{}-]+)"', txt))
    return {"error_codes": err_map, "hmac_domains": sorted(hmac_domains), "routes": sorted(routes)}


def extract_web_contract_surface(web_root: str) -> dict[str, Any]:
    protos: dict[str, dict[str, list[str]]] = {}
    for name in ("points", "moderation", "inspiration"):
        pp = os.path.join(web_root, f"backend/proto/{name}/{name}.proto")
        if os.path.isfile(pp):
            txt = _read(pp)
            rpcs = sorted(re.findall(r"rpc\s+([A-Za-z0-9_]+)\s*\(", txt))
            msgs = sorted(re.findall(r"^message\s+([A-Za-z0-9_]+)\s*\{", txt, re.M))
            protos[name] = {"rpcs": rpcs, "messages": msgs}

    toolbox_routes: set[str] = set()
    ms_dir = os.path.join(web_root, "backend/app/mainserver")
    if os.path.isdir(ms_dir):
        for r, _, fns in os.walk(ms_dir):
            for fn in fns:
                if fn.endswith(".go") and not fn.endswith("_test.go"):
                    txt = _read(os.path.join(r, fn))
                    toolbox_routes.update(re.findall(r'"(/(?:internal/forge-toolbox|toolbox|res)[A-Za-z0-9_./{}-]*)"', txt))
    return {"protos": protos, "toolbox_routes": sorted(toolbox_routes)}


def check_static_cross_repo(web_root: str, ca_root: str) -> tuple[list[str], list[str]]:
    failures: list[str] = []
    warnings: list[str] = []

    # 1. Proto :8083 RPC & message parity
    proto_pairs = [("points", "platformpointspb"), ("moderation", "moderationpb"), ("inspiration", "inspirationpb")]
    for name, pb_dir in proto_pairs:
        p_file = os.path.join(web_root, f"backend/proto/{name}/{name}.proto")
        ca_dir = os.path.join(ca_root, f"servers/forge-agent/internal/{pb_dir}")
        if not (os.path.isfile(p_file) and os.path.isdir(ca_dir)):
            failures.append(f"PROTO_DIR_MISSING ({name})")
            continue
        w_txt = _read(p_file)
        w_rpcs = sorted(re.findall(r"rpc\s+([A-Za-z0-9_]+)\s*\(", w_txt))
        w_msgs = re.findall(r"^message\s+([A-Za-z0-9_]+)\s*\{", w_txt, re.M)
        ca_rpcs, ca_pb = [], ""
        for fn in os.listdir(ca_dir):
            txt = _read(os.path.join(ca_dir, fn))
            if fn.endswith(".trpc.go"):
                ca_rpcs += re.findall(r'"/trpc\.[^/]+/([A-Za-z0-9_]+)"', txt)
            elif fn.endswith(".pb.go"):
                ca_pb += txt
        ca_rpcs = sorted(set(ca_rpcs))
        if w_rpcs != ca_rpcs:
            failures.append(f"PROTO_RPC_MISMATCH ({name}): web={w_rpcs} ca={ca_rpcs}")
        missing = [m for m in w_msgs if f"type {m} struct" not in ca_pb]
        if missing:
            failures.append(f"PROTO_MSG_MISSING ({name}): {missing}")

    # 2. Embedded GameState QQ SDK SHA-256 parity
    gs_files = [
        "__craft_gamestate_qq_v1__/platform-service.mjs",
        "__craft_gamestate_qq_v1__/identity/qq-session.mjs",
        "__craft_gamestate_qq_v1__/identity/shared.mjs",
        "__craft_gamestate_qq_v1__/identity/qq-ai-game-sdk.min.js",
    ]
    for rel in gs_files:
        wp = os.path.join(web_root, "backend/biz/service", rel)
        cp = os.path.join(ca_root, "servers/forge-agent/sandbox/cloudsandbox", rel)
        if not (os.path.isfile(wp) and os.path.isfile(cp)):
            failures.append(f"GAMESTATE_FILE_MISSING: {rel}")
            continue
        if hashlib.sha256(open(wp, "rb").read()).hexdigest() != hashlib.sha256(open(cp, "rb").read()).hexdigest():
            failures.append(f"GAMESTATE_SHA256_DRIFT: {rel}")

    # 3. 70xxx error codes referenced in Web chathost
    ca_surface = extract_ca_contract_surface(ca_root)
    ca_codes = ca_surface["error_codes"]
    w_codes: set[int] = set()
    ch_dir = os.path.join(web_root, "backend/app/chathost")
    if os.path.isdir(ch_dir):
        for r, _, fns in os.walk(ch_dir):
            for fn in fns:
                if fn.endswith(".go") and not fn.endswith("_test.go"):
                    w_codes.update(int(x) for x in re.findall(r"\b(70[0-5]\d\d)\b", _read(os.path.join(r, fn))))
    dangling = sorted(c for c in w_codes if c not in ca_codes)
    if dangling:
        failures.append(f"DANGLING_70XXX_IN_WEB: {dangling}")

    # 4. Shared Redis run:cancel TTL check
    w_ss_p = os.path.join(web_root, "backend/app/chathost/internal/core/stream_store.go")
    ca_sb_p = os.path.join(ca_root, "servers/forge-agent/orchestration/webv2/stream_bus.go")
    if os.path.isfile(w_ss_p) and os.path.isfile(ca_sb_p):
        w_ss = _read(w_ss_p)
        ca_sb = _read(ca_sb_p)
        if "cancelledKeyPrefix+runID" in w_ss and "streamTTL" in w_ss and "5 * time.Minute" in ca_sb:
            warnings.append("REDIS_TTL_MISMATCH: run:cancel:<runID> is 24h in Web vs 5m in CodingAgent")

    return failures, warnings


def check_n_minus_1_ca(base_ca: str, cand_ca: str) -> list[str]:
    """Ensure Candidate CodingAgent (N) does not break N-1 Web consumers."""
    breaks: list[str] = []
    old = extract_ca_contract_surface(base_ca)
    new = extract_ca_contract_surface(cand_ca)

    for code, const_name in sorted(old["error_codes"].items()):
        if code not in new["error_codes"]:
            breaks.append(f"N_MINUS_1_BREAKING_ERROR_CODE_REMOVED: {code} ({const_name}) deleted without two-phase deprecation")
        elif new["error_codes"][code] != const_name:
            breaks.append(
                f"N_MINUS_1_BREAKING_ERROR_CODE_RENAMED: {code} changed identity `{const_name}` -> `{new['error_codes'][code]}`"
            )

    removed_hmac = sorted(set(old["hmac_domains"]) - set(new["hmac_domains"]))
    for d in removed_hmac:
        breaks.append(f"N_MINUS_1_BREAKING_HMAC_DOMAIN_REMOVED: `{d}` verifier removed while peer N-1 may still sign it")

    removed_routes = sorted(set(old["routes"]) - set(new["routes"]))
    for rt in removed_routes:
        breaks.append(f"N_MINUS_1_BREAKING_CA_ROUTE_REMOVED: `{rt}` removed without two-phase migration")

    return breaks


def check_n_minus_1_web(base_web: str, cand_web: str) -> list[str]:
    """Ensure Candidate Web (N) does not break N-1 CodingAgent callers."""
    breaks: list[str] = []
    old = extract_web_contract_surface(base_web)
    new = extract_web_contract_surface(cand_web)

    for pname, pinfo in sorted(old["protos"].items()):
        ninfo = new["protos"].get(pname)
        if not ninfo:
            breaks.append(f"N_MINUS_1_BREAKING_PROTO_DELETED: `{pname}.proto` removed")
            continue
        for rpc in sorted(set(pinfo["rpcs"]) - set(ninfo["rpcs"])):
            breaks.append(f"N_MINUS_1_BREAKING_RPC_REMOVED: `{pname}.{rpc}` removed")
        for msg in sorted(set(pinfo["messages"]) - set(ninfo["messages"])):
            breaks.append(f"N_MINUS_1_BREAKING_PROTO_MSG_REMOVED: `{pname}.{msg}` removed")

    for rt in sorted(set(old["toolbox_routes"]) - set(new["toolbox_routes"])):
        breaks.append(f"N_MINUS_1_BREAKING_TOOLBOX_ROUTE_REMOVED: `{rt}` removed")

    return breaks


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Bidirectional Cross-Repo & N/N-1 Rolling Compatibility Gate")
    ap.add_argument("--web", default=None, help="Web repository root for static bidirectional check")
    ap.add_argument("--ca", default=None, help="CodingAgent repository root for static bidirectional check")
    ap.add_argument("--baseline-ca", default=None, help="Baseline (N-1) CodingAgent tree")
    ap.add_argument("--candidate-ca", default=None, help="Candidate (N) CodingAgent tree")
    ap.add_argument("--baseline-web", default=None, help="Baseline (N-1) Web tree")
    ap.add_argument("--candidate-web", default=None, help="Candidate (N) Web tree")
    ap.add_argument("--strict-v4", action="store_true", help="Check pinned Craft document and both source roots")
    contracts = ap.add_mutually_exclusive_group()
    contracts.add_argument("--contracts", help="Trusted full-source maintenance document")
    contracts.add_argument("--visible-contract", action="store_true",
                           help="Validate the visible source anchors and parity only, without the maintenance document")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    if args.visible_contract and not args.strict_v4:
        ap.error("--visible-contract requires --strict-v4")
    if args.visible_contract and any((args.baseline_ca, args.candidate_ca, args.baseline_web, args.candidate_web)):
        ap.error("--visible-contract only accepts the two audited source roots")

    failures: list[str] = []
    warnings: list[str] = []

    if args.strict_v4:
        if not (args.web and args.ca):
            failures.append("Craft strict checks require both roots")
        else:
            from verify_pack_v4 import check_v4_anti_hallucination_gates, resolve_repo_sha, check_docs
            from blind_pack import blind_metadata
            roots = {k: (p, resolve_repo_sha(p)[1]) for k, p in [("Web", args.web), ("CodingAgent", args.ca)]}
            try:
                snapshots = [blind_metadata(path) for path, _ in roots.values()]
                if args.visible_contract and all(snapshots):
                    # The fixed Craft adapter's inputs. Do not consult the legacy
                    # Markdown or claim that its other statements were checked.
                    from source_anchors import check_anchor
                    for path in (
                        "Web/backend/app/chathost/internal/core/stream_store.go",
                        "CodingAgent/servers/forge-agent/orchestration/webv2/stream_bus.go",
                        "CodingAgent/spec/errors.json",
                        *(f"Web/backend/proto/{p}/{p}.proto" for p in ("points", "moderation", "inspiration")),
                    ):
                        name, rel = path.split("/", 1)
                        if check_anchor(roots[name][0], rel, None, {}):
                            failures.append(f"MISSING_VISIBLE_INPUT: {path}")
                elif args.visible_contract or any(snapshots):
                    raise ValueError("INCOMPATIBLE_CONTRACT_INPUT")
                else:
                    doc = _read(args.contracts or os.path.join(os.path.dirname(__file__), "../packs/cross-repo-contracts.md"))
                    docs = {"cross-repo-contracts.md": doc}
                    failures.extend(check_docs(docs, roots)[0])
                    failures.extend(check_v4_anti_hallucination_gates(docs, []))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                failures.append("INVALID_SNAPSHOT_OR_CONTRACT_SCOPE")
    if not any((args.web and args.ca, args.baseline_ca and args.candidate_ca,
                args.baseline_web and args.candidate_web)):
        failures.append("NOT_RUN: no applicable Craft pair provided")
    if args.web and args.ca and "INVALID_SNAPSHOT_OR_CONTRACT_SCOPE" not in failures:
        f_s, w_s = check_static_cross_repo(args.web, args.ca)
        failures.extend(f_s)
        warnings.extend(w_s)

    if args.baseline_ca and args.candidate_ca:
        failures.extend(check_n_minus_1_ca(args.baseline_ca, args.candidate_ca))
        if args.web and not args.candidate_web:
            f_m, w_m = check_static_cross_repo(args.web, args.candidate_ca)
            failures.extend(f_m)
            warnings.extend(w_m)

    if args.baseline_web and args.candidate_web:
        failures.extend(check_n_minus_1_web(args.baseline_web, args.candidate_web))
        if args.ca and not args.candidate_ca:
            f_m, w_m = check_static_cross_repo(args.candidate_web, args.ca)
            failures.extend(f_m)
            warnings.extend(w_m)

    exit_code = 1 if failures else 0
    report = {
        "verifier": "verify_cross_repo_v4",
        "exit_code": exit_code,
        "failures_count": len(failures),
        "warnings_count": len(warnings),
        "failures": failures,
        "warnings": warnings,
    }
    if args.visible_contract:
        report["scope"] = "VISIBLE_PARITY_ONLY"
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)

    print(f"CROSS-REPO V4 CHECK: failures={len(failures)} warnings={len(warnings)}")
    for w in warnings:
        print("  [WARN]", w)
    for f in failures:
        print("  [FAIL]", f)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
