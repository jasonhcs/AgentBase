"""Offline reviewer-side controls. Only generated, unversioned synthetic sources are read."""
import copy
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import blind_pack
import extract_v4
import pack_ledger
import snapshot_quarantine as snapshot
import verify_pack_v4 as verify


STRICT = ["--strict-v4", "--check-single-read-index", "--check-doc-consistency", "--require-resolved"]
LEDGER, PIN = "--trusted-resolution-ledger", "--trusted-resolution-pin"
COMMIT = "a" * 40


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def compact(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def read(path):
    return json.loads(path.read_bytes())


def write(path, raw):
    path.write_bytes(raw)
    path.chmod(0o600)
    return [LEDGER, str(path), PIN, digest(raw)]


def cli(script, args, expected):
    cmd = [sys.executable, "-B", str(SCRIPTS / script), *map(str, args)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    print(json.dumps(dict(cmd=cmd, rc=result.returncode, stdout=result.stdout, stderr=result.stderr)))
    assert result.returncode == expected
    assert "Traceback" not in result.stderr
    return result.stdout + result.stderr


def run(pack, repo, report, options, expected=1, *, strict=STRICT, process=True):
    args = [str(pack), str(repo), *strict, "--json-out", str(report), *options]
    if process:
        output = cli("verify_pack_v4.py", args, expected)
        assert "synthetic-ref" not in output
    else:
        assert verify.main(args) == expected
    if not report.is_file():
        assert expected == 1
        return None
    result = read(report)
    print(json.dumps(result, sort_keys=True))
    assert result["exit_code"] == expected
    if expected:
        assert result["errors"] and result.get("trusted_adjudication_status") != "CLOSED_BY_TRUSTED_LEDGER"
    return result


def review(pack, repo):
    """Rebuild keys independently from compressed bytes in stored manifest order."""
    inventory = pack / "generated/inventory"
    manifest = (inventory / "manifest.json").read_bytes()
    entries = []
    for shard in json.loads(manifest)["shards"]:
        kind = shard["kind"]
        if kind not in ("python_unresolved", "go_unresolved"):
            continue
        data = (inventory / shard["file"]).read_bytes()
        for number, line in enumerate(gzip.decompress(data).splitlines(), 1):
            row = json.loads(line)
            assert row["id"] == digest(compact([kind, row["value"]]))
            entries.append(dict(
                ordinal=len(entries) + 1, kind=kind, shard_file=shard["file"], shard_sha256=digest(data),
                line_in_shard=number, record_id=row["id"], record_value_sha256=digest(compact(row["value"])),
                decision="ADJUDICATED_STATIC_BOUNDARY" if entries else "ADJUDICATED_NON_SURFACE_FALSE_POSITIVE",
                evidence_sha256=digest(compact(["fixture", len(entries)])), rationale_code="SYNTHETIC",
            ))
    return dict(schema="trusted-resolution-ledger/1", commit_sha=COMMIT,
                tree_sha256=read(repo / snapshot.BLIND_METADATA[0])["tree_sha256"],
                inventory_manifest_sha256=digest(manifest), runtime_sha256=digest(b"synthetic-runtime"),
                reviewer_signature_ref="synthetic-ref", entries=entries)


def extract_synthetic(repo, pack):
    # Construct a synthetic pinned snapshot without invoking any Git writes.
    files = snapshot.file_inventory(repo)
    meta = dict(snapshot_version="v4-blind-2", source_commit_sha=COMMIT, commit_sha=COMMIT,
                tree_sha256=digest(snapshot._encoded(files)),
                production_context=snapshot._product_context(repo, files, True))
    meta["snapshot_id"] = digest(snapshot._encoded(meta))
    audit = snapshot._encoded(meta)
    (repo / snapshot.BLIND_METADATA[1]).write_bytes(audit)
    (repo / snapshot.BLIND_METADATA[0]).write_bytes(snapshot._encoded(dict(meta, leakage_audit_sha256=digest(audit))))
    assert extract_v4.main([str(repo), str(pack)]) == 0


@pytest.fixture(scope="module")
def original(tmp_path_factory):
    root = tmp_path_factory.mktemp("original")
    repo, pack = root / "visible", root / "pack"
    repo.mkdir(mode=0o700)
    (repo / "sample.go").write_text("package sample\nfunc A(x string) { r.GET(x) }\n")
    (repo / "leaf.py").write_text('path("x", 未定义)\n')
    for name in ("left", "right"):
        (repo / (name + ".py")).write_text(f'path("{name}/", include("leaf"))\n')
    extract_synthetic(repo, pack)
    ledger = review(pack, repo)
    first, left, right = ledger["entries"]
    assert first["kind"] == "go_unresolved" and left["kind"] == right["kind"] == "python_unresolved"
    assert left["record_id"] == right["record_id"] and left["record_value_sha256"] == right["record_value_sha256"]
    rows = pack_ledger.read_ledger(pack / "generated", "inventory", COMMIT,
                                   read(pack / "generated/surface-denominator.json")["ledger"])
    assert [r["include_chain"] for r in rows["python_routes"]] == [["left.py"], ["right.py"]]
    assert "未定义" in rows["python_unresolved"][0]["reason"]
    baseline = snapshot.file_inventory(root)
    yield pack, repo, ledger
    assert snapshot.file_inventory(root) == baseline


@pytest.fixture
def sample(original):
    pack, repo, ledger = original
    return pack, repo, copy.deepcopy(ledger)


def test_native_then_trusted(sample, tmp_path):
    pack, repo, ledger = sample
    native = run(pack, repo, tmp_path / "native.json", [])
    assert native["error_list"] == ["UNRESOLVED_SURFACE: static closure unavailable"]
    raw = json.dumps(ledger, indent=2).encode() + b"\n"
    options = write(tmp_path / "external", raw)
    result = run(pack, repo, tmp_path / "trusted.json", options, 0)
    for summary in (native, result):
        assert summary["scope"] == "VISIBLE_ONLY"
        assert summary["coverage_status"] == "BLOCKED" and summary["unresolved_count"] == 3
    assert result["native_unresolved_blocked"] is True
    assert result["trusted_adjudication_status"] == "CLOSED_BY_TRUSTED_LEDGER"
    assert result["trusted_resolution_ledger_sha256"] == digest(raw)
    assert (result["adjudicated_count"], result["unadjudicated_count"], result["errors"]) == (3, 0, 0)
    for secret in ("synthetic-ref", "SYNTHETIC", ledger["runtime_sha256"], options[1],
                   ledger["entries"][0]["evidence_sha256"], ledger["entries"][0]["record_id"]):
        assert secret not in json.dumps(result)
    assert (tmp_path / "external").read_bytes() == raw


def test_blind_refuses_external_routes_and_index_only(sample, tmp_path):
    _, repo, _ = sample
    for extra in (["--runtime-routes", tmp_path / "never-created"], ["--index-only"]):
        output = cli("extract_v4.py", [repo, tmp_path / "fresh", *extra], 1)
        assert "INVALID_BLIND_INPUT" in output and not (tmp_path / "fresh").exists()


def test_neg1_pin_and_pairing(sample, tmp_path):
    pack, repo, ledger = sample
    path = tmp_path / "external"
    args = write(path, compact(ledger))
    wrong = ("1" if args[3][0] == "0" else "0") + args[3][1:]
    for options in (args[:2], args[2:], args[:3], [LEDGER, *args[2:]], args[:3] + [wrong],
                    args[:3] + [args[3].upper()], args + args, args + ["--index-only"]):
        assert run(pack, repo, tmp_path / "out", options) is None
    path.write_bytes(compact(ledger) + b"\n")
    assert run(pack, repo, tmp_path / "out", args) is None


def test_neg2_private_regular_external_only(sample, tmp_path):
    original_pack, original_repo, ledger = sample
    pack = shutil.copytree(original_pack, tmp_path / "pack")
    repo = shutil.copytree(original_repo, tmp_path / "repo")
    raw = compact(ledger)
    for root in (pack, repo):
        inside = root / "internal"
        assert run(pack, repo, tmp_path / "out", write(inside, raw)) is None
        inside.unlink()
    path = tmp_path / "external"
    alias = tmp_path / "alias"
    for name in (path, tmp_path, alias):
        assert run(pack, repo, tmp_path / "out", [LEDGER, str(name), PIN, digest(raw)]) is None
    args = write(path, raw)
    for mode in (0o400, 0o644, 0o700, 0o4600):
        path.chmod(mode)
        assert run(pack, repo, tmp_path / "out", args) is None
    path.chmod(0o600)
    alias.symlink_to(path)
    directory = tmp_path / "parent"
    directory.symlink_to(tmp_path, target_is_directory=True)
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo, 0o600)
    for name in (alias, directory / path.name, directory / ".." / tmp_path.name / path.name, fifo):
        assert run(pack, repo, tmp_path / "out", [LEDGER, str(name), *args[2:]]) is None
    os.link(path, tmp_path / "second")
    assert run(pack, repo, tmp_path / "out", args) is None


def rejected(pack, repo, tmp_path, ledger, process=True):
    result = run(pack, repo, tmp_path / "result", write(tmp_path / "external", compact(ledger)),
                 process=process)
    assert result["error_list"] == ["UNRESOLVED_SURFACE: static closure unavailable", "INVALID_TRUSTED_RESOLUTION"]
    assert result["native_unresolved_blocked"] and result["adjudicated_count"] == 0
    assert result["unadjudicated_count"] == result["unresolved_count"]
    return result


def test_neg3_collapsed_by_id(sample, tmp_path):
    pack, repo, ledger = sample
    ledger["entries"] = list({e["record_id"]: e for e in ledger["entries"]}.values())
    assert len(ledger["entries"]) == 2
    rejected(pack, repo, tmp_path, ledger)


def test_neg4_same_id_different_chains(sample, tmp_path):
    pack, repo, ledger = sample
    items = ledger["entries"]
    items[1], items[2] = items[2], items[1]
    rejected(pack, repo, tmp_path, ledger)
    items[1]["ordinal"], items[2]["ordinal"] = 2, 3
    rejected(pack, repo, tmp_path, ledger)


def reseal(pack, repo):
    (pack / blind_pack.BINDING).unlink()
    blind_pack.seal_pack(repo, pack, snapshot.verify_blind_snapshot(repo))


def republish(pack, repo, *, append=False, runtime=None, reverse=False, route_gap=None):
    gen = pack / "generated"
    surface = read(gen / "surface-denominator.json")
    rows = pack_ledger.read_ledger(gen, "inventory", COMMIT, surface["ledger"])
    config = read(gen / "inventory/manifest.json")["config"]
    if append:
        rows["python_unresolved"].append(dict(file="leaf.py", line=1, reason="additional"))
    if runtime:
        config["runtime_sha256"] = runtime
    if route_gap:
        rows[route_gap] = [["x", "f"]]
    ref = pack_ledger.write_ledger(gen, "inventory", COMMIT, config, rows)
    if reverse:
        path = gen / ref["path"]
        manifest = read(path)
        manifest["shards"].reverse()
        path.write_bytes(compact(manifest) + b"\n")
        ref["sha256"] = digest(path.read_bytes())
    for name in ("repo-map", "dep-graph", "test-map", "surface-denominator"):
        path = gen / (name + ".json")
        doc = read(path)
        doc["ledger"] = ref
        if append and name == "surface-denominator":
            doc["denominator_counts"]["python_unresolved"] += 1
            doc["unresolved_count"] += 1
        path.write_bytes(compact(doc))
    reseal(pack, repo)


def test_neg5_new_occurrence_in_consistent_copy(sample, tmp_path):
    original_pack, repo, ledger = sample
    pack = shutil.copytree(original_pack, tmp_path / "copy")
    republish(pack, repo, append=True)
    assert rejected(pack, repo, tmp_path, ledger)["unresolved_count"] == 4
    updated = review(pack, repo)
    updated["entries"].pop()
    rejected(pack, repo, tmp_path, updated, process=False)


@pytest.mark.parametrize("field,value", [
    ("decision", "PENDING"), ("decision", "BLOCKED"), ("evidence_sha256", ""),
    ("evidence_sha256", "q" * 64), ("rationale_code", "  "),
])
def test_neg6_incomplete_review(sample, tmp_path, field, value):
    pack, repo, ledger = sample
    ledger["entries"][0][field] = value
    rejected(pack, repo, tmp_path, ledger)


@pytest.mark.parametrize("field", ["commit_sha", "tree_sha256", "inventory_manifest_sha256", "shard_sha256"])
def test_neg7_binding_mismatch(sample, tmp_path, field):
    pack, repo, ledger = sample
    target = ledger if field in ledger else ledger["entries"][0]
    target[field] = "f" * len(target[field])
    rejected(pack, repo, tmp_path, ledger)


@pytest.mark.parametrize("missing,extra", [(True, False), (False, True), (True, True)])
def test_neg8_maintenance_runtime_differences(sample, tmp_path, missing, extra):
    original_pack, original_repo, _ = sample
    repo = shutil.copytree(original_repo, tmp_path / "maintenance")
    (repo / snapshot.BLIND_METADATA[1]).unlink()
    (repo / snapshot.BLIND_METADATA[0]).write_bytes(compact(dict(source_commit_sha=COMMIT,
        tree_sha256=read(original_repo / snapshot.BLIND_METADATA[0])["tree_sha256"])))
    routes = read(original_pack / "generated/surface-denominator.json")["entrypoints_sample"]["python_routes"]
    if extra:
        routes.pop()
    if missing:
        routes.append({"path": "z", "handler": "other"})
    runtime = tmp_path / "runtime"
    runtime.write_bytes(compact(dict(commit_sha=COMMIT, routes=routes)))
    pack = tmp_path / "pack"
    assert extract_v4.main([str(repo), str(pack), "--runtime-routes", str(runtime)]) == 0
    counts = read(pack / "generated/inventory/manifest.json")["counts"]
    assert (counts["missing_routes"], counts["extra_routes"]) == (int(missing), int(extra))
    ledger = review(pack, repo)
    ledger["runtime_sha256"] = digest(runtime.read_bytes())
    assert rejected(pack, repo, tmp_path, ledger)["scope"] == "MAINTENANCE"


def test_stored_order_and_reset_line_numbers(sample, tmp_path, monkeypatch):
    original_pack, repo, _ = sample
    pack = shutil.copytree(original_pack, tmp_path / "copy")
    monkeypatch.setattr(pack_ledger, "SIZE", 2)
    republish(pack, repo, append=True, reverse=True)
    ledger = review(pack, repo)
    assert [(e["kind"], e["line_in_shard"]) for e in ledger["entries"]] == [
        ("python_unresolved", 1), ("python_unresolved", 1), ("python_unresolved", 2), ("go_unresolved", 1)]
    assert run(pack, repo, tmp_path / "report", write(tmp_path / "external", compact(ledger)),
               0, process=False)["adjudicated_count"] == 4
    ledger["entries"].sort(key=lambda entry: entry["shard_file"])
    rejected(pack, repo, tmp_path, ledger, process=False)


def test_duplicate_locations_rejected(sample, tmp_path, monkeypatch):
    original_pack, repo, _ = sample
    pack = shutil.copytree(original_pack, tmp_path / "copy")
    monkeypatch.setattr(pack_ledger, "SIZE", 1)
    republish(pack, repo)
    ledger = review(pack, repo)
    assert ledger["entries"][1]["shard_sha256"] == ledger["entries"][2]["shard_sha256"]
    rejected(pack, repo, tmp_path, ledger, process=False)


def test_runtime_when_independently_present(sample, tmp_path):
    original_pack, repo, _ = sample
    pack = shutil.copytree(original_pack, tmp_path / "copy")
    republish(pack, repo, runtime=digest(b"other"))
    rejected(pack, repo, tmp_path, review(pack, repo), process=False)


@pytest.mark.parametrize("gap", ["missing_routes", "extra_routes"])
def test_route_gap_cannot_hide_even_in_bound_copy(sample, tmp_path, gap):
    original_pack, repo, _ = sample
    pack = shutil.copytree(original_pack, tmp_path / "copy")
    republish(pack, repo, route_gap=gap)
    result = rejected(pack, repo, tmp_path, review(pack, repo), process=False)
    assert result["scope"] == "VISIBLE_ONLY"


def test_no_spurious_closure_for_zero_gaps(tmp_path):
    repo, pack = tmp_path / "repo", tmp_path / "pack"
    repo.mkdir(mode=0o700)
    (repo / "sample.py").write_text("x = 1\n")
    extract_synthetic(repo, pack)
    assert run(pack, repo, tmp_path / "native", [], 0, process=False)["coverage_status"] == "STATIC_ONLY"
    args = write(tmp_path / "external", compact(review(pack, repo)))
    result = run(pack, repo, tmp_path / "out", args, process=False)
    assert result["error_list"] == ["NO_UNRESOLVED_SURFACE_TO_ADJUDICATE"]


def test_corrupt_inventory_rejected_before_adjudication(sample, tmp_path):
    original_pack, repo, ledger = sample
    pack = shutil.copytree(original_pack, tmp_path / "copy")
    path = pack / "generated/inventory" / ledger["entries"][0]["shard_file"]
    path.write_bytes(path.read_bytes() + b"\n")
    reseal(pack, repo)
    result = run(pack, repo, tmp_path / "out", write(tmp_path / "external", compact(ledger)), process=False)
    assert any(error.startswith("INCOMPLETE_LEDGER") for error in result["error_list"])
    assert result["unadjudicated_count"] is None


@pytest.mark.parametrize("key,bad", [
    ("ordinal", True), ("ordinal", 1.0), ("ordinal", "1"), ("ordinal", 2), ("kind", "python_unresolved"),
    ("shard_file", "other"), ("shard_sha256", "f" * 64), ("line_in_shard", True), ("line_in_shard", 2),
    ("record_id", "f" * 64), ("record_value_sha256", "f" * 64), ("decision", []), ("unexpected", "x"),
    ("rationale_code", False), ("rationale_code", "\n"), ("evidence_sha256", "F" * 64),
])
def test_typed_entry_fields(sample, tmp_path, key, bad):
    pack, repo, ledger = sample
    ledger["entries"][0][key] = bad
    rejected(pack, repo, tmp_path, ledger, process=False)


def test_malformed_or_ambiguous_input(sample, tmp_path):
    pack, repo, ledger = sample
    raw = compact(ledger)
    invalid = [
        b"[", b"[]", b"\xff", b"null", raw + raw, b'{"entries":[],' + raw[1:],
        raw.replace(b'"ordinal":1', b'"ordinal":1,"ordinal":1'),
        compact(dict(ledger, schema="trusted-resolution-ledger/2")), compact(dict(ledger, extra=True)),
        compact(dict(ledger, entries={})), compact(dict(ledger, runtime_sha256="")),
        compact(dict(ledger, runtime_sha256=123)), compact(dict(ledger, reviewer_signature_ref={})),
        compact(dict(ledger, reviewer_signature_ref="\t")), compact(dict(ledger, reviewer_signature_ref="")),
    ]
    for data in invalid:
        assert run(pack, repo, tmp_path / "out", write(tmp_path / "external", data), process=False) is None
    for key in ledger:
        data = compact({k: v for k, v in ledger.items() if k != key})
        assert run(pack, repo, tmp_path / "out", write(tmp_path / "external", data), process=False) is None
    del ledger["entries"][0]["evidence_sha256"]
    rejected(pack, repo, tmp_path, ledger, process=False)


def test_changed_ledger_during_read(sample, tmp_path, monkeypatch):
    pack, repo, ledger = sample
    path, replacement = tmp_path / "input", tmp_path / "new"
    options = write(path, compact(ledger))
    write(replacement, path.read_bytes())
    native_stat = os.fstat
    initial = path.stat()

    def swap_after_open(fd):
        info = native_stat(fd)
        if os.path.samestat(info, initial) and replacement.exists():
            replacement.replace(path)
        return info

    monkeypatch.setattr(os, "fstat", swap_after_open)
    assert run(pack, repo, tmp_path / "out", options, process=False) is None
    assert not replacement.exists() and path.read_bytes() == compact(ledger)


def test_report_alias_and_invalid_binding(sample, tmp_path):
    pack, repo, ledger = sample
    path = tmp_path / "external"
    raw = compact(ledger)
    options = write(path, raw)
    alias = tmp_path / "alias"
    alias.symlink_to(path)
    for name in (path, alias, repo / "report", pack / "report"):
        assert verify.main([str(pack), str(repo), *STRICT, "--json-out", str(name), *options]) == 1
        assert path.read_bytes() == raw
    damaged = shutil.copytree(pack, tmp_path / "damaged")
    (damaged / "AGENTS.md").write_text("changed")
    assert verify.main([str(damaged), str(repo), *STRICT, "--json-out", str(path), *options]) == 1
    assert path.read_bytes() == raw
    assert run(damaged, repo, tmp_path / "result", options, process=False)["error_list"] == [
        "INVALID_BLIND_SNAPSHOT_OR_PACK_BINDING"]


def test_full_gates_required_and_legacy_unchanged(sample, tmp_path):
    pack, repo, ledger = sample
    options = write(tmp_path / "external", compact(ledger))
    for flag in STRICT:
        flags = [f for f in STRICT if f != flag]
        assert run(pack, repo, tmp_path / "out", options, strict=flags, process=False) is None
    for extra in (["--allow-missing-json"], ["--tier0-max-lines", "999"]):
        assert run(pack, repo, tmp_path / "out", options + extra, process=False) is None
    legacy = run(pack, repo, tmp_path / "legacy", ["--t", "120"], 0, strict=STRICT[:-1], process=False)
    assert legacy["coverage_status"] == "BLOCKED" and "trusted_adjudication_status" not in legacy


def test_other_errors_survive_complete_ledger(sample, tmp_path):
    original_pack, repo, ledger = sample
    pack = shutil.copytree(original_pack, tmp_path / "copy")
    with (pack / "AGENTS.md").open("a") as f:
        f.write("\n全局唯一\n`sample.A()`\n[missing](gone.md)\n")
    gen = pack / "generated"
    with (gen / "index.json").open("a") as f:
        f.write("\n" * 751)
    surface = read(gen / "surface-denominator.json")
    surface["denominator_counts"]["python_unresolved"] += 1
    (gen / "surface-denominator.json").write_bytes(compact(surface))
    (gen / "hotspots.json").unlink()
    reseal(pack, repo)
    result = run(pack, repo, tmp_path / "result", write(tmp_path / "external", compact(ledger)))
    for gate in ("UNRESOLVED_SURFACE", "BROKEN_LINK", "SINGLE_READ_INDEX_EXCEEDED", "MISSING_V3_JSON",
                 "LEDGER_COUNT_MISMATCH", "DOC_GO_AST_ARITY_MISMATCH", "V4_UNSCOPED_UNIVERSAL_CLAIM"):
        assert any(e.startswith(gate) for e in result["error_list"])
    assert result["adjudicated_count"] == 0
