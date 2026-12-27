"""End-to-end static tool checks on disposable, non-project fixtures."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import extract_v4
import verify_pack_v4
from pack_ledger import read_ledger, load_index
from resolve_context import resolve_two_stage_context

COMMIT = "b" * 40


def write(path, text):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(text)


def setup(tmp_path):
    repo, pack = tmp_path / "renamed", tmp_path / "docs"
    write(repo / ".agentbase-snapshot.json", json.dumps({"source_commit_sha": COMMIT}))
    return repo, pack


def load(pack):
    gen = pack / "generated"
    view = json.loads((gen / "surface-denominator.json").read_text())
    assert all(p.stat().st_size <= 40960 for p in gen.glob("*.json"))
    return view, read_ledger(gen, "inventory", COMMIT, view["ledger"])


def verify(repo, pack):
    return verify_pack_v4.main([str(pack), str(repo), "--strict-v4", "--check-single-read-index"])


@pytest.mark.parametrize("package", ["rotated", "second_location"])
def test_python_tail_registration_and_reverse_lookup(tmp_path, package):
    repo, pack = setup(tmp_path)
    for i in range(400):
        write(repo / f"a{i:03}.py", "pass\n")
    module = repo / package
    write(module / "service.py", """from django.db import models
from django.dispatch import receiver
from celery import shared_task as job
from django.conf import settings
from requests import post as emit
class Row(models.Model):
    pass
@receiver(post_save)
def notify(sender, **kw):
    emit(settings.ENDPOINT)
@job(bind=True)
async def sync(self):
    self.retry()
@permission_required('add')
def store():
    Row.objects.create()
    sync.delay()
class Extension(AppConfig):
    pass
""")
    write(module / "leaf.py", """from django.urls import path as register
from .service import store
urlpatterns = [register('save/', store)]
""")
    write(module / "urls.py", f"""from django.urls import path, include
urlpatterns = [path('v1/', include('{package}.leaf'))]
""")
    write(repo / "shadow.py", "def store():\n    pass\n")
    for i in range(25):
        write(repo / f"tests/test_a{i:03}.py", "def test_other():\n    pass\n")
    write(repo / "tests/test_z.py", f"from {package}.service import store as perform\ndef test_save():\n    assert perform() is None\n")
    write(repo / "settings.py", f"ROOT_URLCONF = '{package}.urls'\n")
    run = [str(repo), str(pack), "--require-resolved"]
    assert extract_v4.main(run) == 0
    view, rows = load(pack)
    assert view["coverage_status"] == "STATIC_ONLY"
    assert rows["python_routes"][0]["path"] == "v1/save/"
    assert rows["python_routes"][0]["target"] == f"{package}/service.py"
    for k in ("signals", "tasks", "enqueue", "config", "effects", "plugins", "guards", "models", "writes", "dependencies"):
        assert rows["python_" + k], k
    assert len(rows["python_test_files"]) == 26
    assert rows["test_links"] == [dict(symbol="store", qualified=f"{package}.service.store",
                                       source=f"{package}/service.py", file="tests/test_z.py",
                                       test_id="tests.test_z.test_save", line=2, call_line=3, assertion_lines=[3],
                                       basis="python_import_call", status="candidate")]
    result = resolve_two_stage_context(str(repo), str(pack), f"{package}.service.store")
    assert result["complete"]
    assert result["test_candidates"][0]["assertions"][0]["code"] == "assert perform() is None"
    assert "sync.delay()" in result["stage2_live_source_hops"][0]["code"]
    result = resolve_two_stage_context(str(repo), str(pack), "store")
    assert result["ambiguous_symbols"] and not result["complete"]
    result = resolve_two_stage_context(str(repo), str(pack), "shadow.store")
    assert not result["test_candidates"] and result["test_gap"]
    runtime = tmp_path / "runtime.json"
    write(runtime, json.dumps({"commit_sha": COMMIT, "routes": [{"path": "other", "handler": "store"}]}))
    assert extract_v4.main(run + ["--runtime-routes", str(runtime)]) == 1
    view, rows = load(pack)
    assert view["runtime_comparison"] == "MISMATCH" and rows["missing_routes"] and rows["extra_routes"]
    write(module / "urls.py", "urlpatterns = factory()\nurlpatterns.append(path(dynamic(), view))\n")
    assert extract_v4.main(run) == 1
    view, rows = load(pack)
    assert view["coverage_status"] == "BLOCKED"
    assert any(r["reason"] == "dynamic_urlpatterns" for r in rows["python_unresolved"])


def test_go_no_truncation_and_unresolved(tmp_path):
    repo, pack = setup(tmp_path)
    write(repo / "routes.go", "package app\n" + "\n".join(f"func Fn{i}() {{}}" for i in range(5001))
          + "\ntype Cache interface { Get(k int) string }\n"
          + "\n".join(f"type T{i} struct{{}}\nfunc (t T{i}) Get(k string) string {{return k}}" for i in range(301))
          + "\nfunc Register(){ mux.HandleFunc(config.Endpoint, Fn1) }\n")
    write(repo / "schema.sql", "CREATE TABLE IF\n" + "\n".join(f"CREATE TABLE z{i:02} (id int);" for i in range(41)))
    write(repo / "x.ts", 'import fs from "node:fs"; import path from "node:path"; const key="run:real";')
    for d in ("dist", "build", "out", ".next", "coverage"):
        write(repo / d / "noise.ts", 'app.get("/fake", cb); const key="build:fake";')
    write(repo / "noise.min.js", 'app.get("/fake", cb);')
    assert extract_v4.main([str(repo), str(pack), "--require-resolved"]) == 1
    view, rows = load(pack)
    assert view["coverage_status"] == "BLOCKED"
    assert not rows["go_implementations"] and len(rows["go_interface_candidates"]) == 301
    assert rows["go_functions"][5000]["name"] == "Fn5000"
    assert rows["go_unresolved"][0]["file"] == "routes.go"
    assert len(rows["tables"]) == 41 and "z40" in rows["tables"] and "IF" not in rows["tables"]
    assert rows["redis_keys"] == ["run:real"] and rows["ts_js_routes"] == []
    assert verify(repo, pack) == 0  # integrity and reachability are different checks
    assert verify_pack_v4.main([str(pack), str(repo), "--strict-v4", "--require-resolved"]) == 1
    summary = pack / "generated/surface-denominator.json"
    write(summary, json.dumps(dict(view, coverage_status="STATIC_ONLY", unresolved_count=0)))
    assert verify(repo, pack) == 1


def test_index_integrity_and_strict_anchors(tmp_path):
    repo, pack = setup(tmp_path)
    write(repo / "pkg/x.py", "def boundary():\n" + "    pass\n" * 30 + "    return True\n")
    write(pack / "details/map.md", f"# Map\n> `last_verified_commit`: `{COMMIT}`\n"
          + " ".join(f"`rare_{i}`" for i in range(2000)) + "\n`boundary` `pkg/x.py:1`")
    assert extract_v4.main([str(repo), str(pack)]) == 0
    gen = pack / "generated"
    index = load_index(gen, COMMIT)
    assert all(index["symbols"][f"rare_{i}"] == ["details/map.md"] for i in range(2000))
    assert (gen / "index.json").stat().st_size <= 24576
    assert verify(repo, pack) == 0
    doc = pack / "details/map.md"
    good = doc.read_text()
    for bad in [good.replace(COMMIT, "1" * 40), good.replace("pkg/x.py", "x.py"),
                good.replace("pkg/x.py:1", "../pkg/x.py:1"), good + "\n第 5 次 read_file 必须立即停手"]:
        write(doc, bad)
        assert verify(repo, pack) == 1
    write(doc, good.replace("pkg/x.py", "x.py"))
    bad_hit = resolve_two_stage_context(str(repo), str(pack), "boundary")
    assert bad_hit["unresolved_anchors"] and not bad_hit["complete"]
    write(doc, good)
    assert "return True" in resolve_two_stage_context(str(repo), str(pack), "boundary")["stage2_live_source_hops"][0]["code"]
    for name in ("postings", "inventory"):
        shard = next((gen / name).glob("*.gz"))
        raw = shard.read_bytes()
        for damaged in (False, True):
            if damaged:
                shard.write_bytes(raw + b"tamper")
            else:
                shard.unlink()
            assert verify(repo, pack) == 1
            assert not resolve_two_stage_context(str(repo), str(pack), "boundary")["complete"]
            shard.write_bytes(raw)


def test_native_success_still_requires_adjacent_counterexample(tmp_path):
    """Exercise the recorded gap with an independent public tool fixture."""
    import subprocess
    repo, pack = setup(tmp_path)
    module = repo / "gate.py"
    code = "def accept(flag, writes):\n    if flag:\n        writes.append(1)\n"
    write(module, code)
    native = "from gate import accept\n\ndef test_ok():\n    rows = []\n    accept(True, rows)\n    assert rows == [1]\n"
    write(repo / "test_native.py", native)
    assert extract_v4.main([str(repo), str(pack)]) == 0
    hit = resolve_two_stage_context(str(repo), str(pack), "gate.accept")
    assert hit["test_candidates"][0]["assertions"] == [{"line": 6, "code": "assert rows == [1]"}]
    assert hit["test_candidates"][0]["status"] == "candidate"

    def check(command):
        return subprocess.run([sys.executable, "-B", "-c", command], cwd=repo, text=True, capture_output=True)

    probe = "from gate import accept; rows=[]; accept(False, rows); assert not rows, 'rejected write'"
    for changed in (False, True):
        write(module, code.replace("if flag:", "if True:") if changed else code)
        assert check("from test_native import test_ok; test_ok()").returncode == 0
        result = check(probe)
        assert result.returncode == int(changed)
        if changed:
            assert "AssertionError: rejected write" in result.stderr


def test_qualified_symbol_and_no_false_fallback(tmp_path):
    repo, pack = setup(tmp_path)
    write(repo / "a/x.go", "package a\nfunc Unwrap() {}\nfunc Wrap() {}\n")
    write(repo / "b/x.go", "package b\nfunc Wrap() {}\n")
    assert extract_v4.main([str(repo), str(pack)]) == 0
    result = resolve_two_stage_context(str(repo), str(pack), "b.Wrap", max_source_hops=1)
    assert result["complete"] and result["stage2_live_source_hops"][0]["file"] == "b/x.go"
    qualified = resolve_two_stage_context(str(repo), str(pack), "a/x.go:a.Wrap")
    assert qualified["complete"] and qualified["stage2_live_source_hops"][0]["file"] == "a/x.go"
    result = resolve_two_stage_context(str(repo), str(pack), "Wrap")
    assert not result["complete"] and result["ambiguous_symbols"]
    assert len(result["stage2_live_source_hops"]) == 2
    result = resolve_two_stage_context(str(repo), str(pack), "bad/x.go:2")
    assert not result["complete"] and result["unresolved_anchors"] and not result["stage2_live_source_hops"]

def test_connections_preserve_source_identities(tmp_path):
    from python_surface import analyze_python
    file = "moved/jobs.py"
    write(tmp_path / file, """import sqlite3 as db
from sqlite3 import connect as open_database
db.connect(str(path))
open_database(path)
changed.connect(receiver=notify)
changed.connect(make_receiver())
unknown.connect(**args)
""")
    rows = analyze_python(tmp_path, [file])
    assert [(r["line"], r["classification"]) for r in rows["effects"]] == [
        (3, "database_connection"), (4, "database_connection")]
    assert [(r["line"], r["handler"]) for r in rows["signals"]] == [
        (5, "notify"), (6, "make_receiver"), (7, "")]
    assert [r["line"] for r in rows["unresolved"]] == [6, 7]
