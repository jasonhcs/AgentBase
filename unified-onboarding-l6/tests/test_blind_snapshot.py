"""Synthetic snapshot controls. No external checkout or real credentials."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import snapshot_quarantine as snapshot


def commit_source(src):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(src), *args], text=True).strip()
    git("init", "-q")
    git("add", "-f", ".")
    git("-c", "user.name=fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture")
    return git("rev-parse", "HEAD")


@pytest.mark.parametrize("pinned", [False, True])
def test_blind_snapshot(tmp_path, pinned):
    src, dest = tmp_path / "sample", tmp_path / "snapshot"
    kept = ["app.py", "src/secret_redactor.go", "src/CredentialStore.ts", "credentials/validator.py", "tests/test_native.py"]
    dropped = [".env.example", "prod_secret.yaml", "gcp-Credentials.json", "credentials/settings.json", "private.key",
               "docs/old-graph.md", "eval/results.json", "judge/hidden.py", "report.md",
               "old/business-map.json", "test-map.json", "answers/solution.py", "test_added_tests.py",
               "more/.agents/skill.md", "more/AGENTS.md", "nested/.cache/x", "node_modules/i",
               "extra_tests/x.py", "dist/app.js", "custom/a.py", "poison.md"]
    for rel in kept + dropped:
        path = src / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture" if rel in kept else "excluded-marker")
    (src / "alias").symlink_to("private.key")
    policy = tmp_path / "policy.yaml"
    policy.write_text("repositories:\n  sample:\n    exclude_globs: ['custom/**', '**/*secret*']\n"
                      "    quarantined_docs:\n      - path: poison.md\n")
    args = [sys.executable, str(SCRIPTS / "snapshot_quarantine.py"), "--blind-eval",
            "--manifest", str(policy), "--repo", str(src), "--dest", str(dest)]
    if pinned:
        sha = commit_source(src)
        args.extend(["--commit", sha])
        (src / "tests/test_later.py").write_text("post-pin")
        (src / "app.py").write_text("changed")
    rep = json.loads(subprocess.check_output(args))
    assert rep == snapshot.verify_blind_snapshot(dest)
    assert rep["source_commit_sha"] == (sha if pinned else "NO_GIT_WORKTREE")
    assert len(rep["snapshot_id"]) == len(rep["tree_sha256"]) == 64
    assert rep["detected_sensitive_file_count"] == 5
    assert set(snapshot.file_inventory(dest)) == set(kept) | set(snapshot.BLIND_METADATA)
    assert not (dest / ".git").exists()
    assert all((dest / rel).read_text() == "fixture" for rel in kept)
    assert "excluded-marker" not in str(rep) and str(src) not in str(rep)
    assert (src / "app.py").read_text() == ("changed" if pinned else "fixture")
    assert (src / "private.key").read_text() == "excluded-marker"
    with pytest.raises(PermissionError, match="DEST_INSIDE_SOURCE"):
        snapshot.create_quarantined_snapshot(src, src / "nested/out", blind_eval=True)
    (dest / "app.py").write_text("changed")
    with pytest.raises(ValueError, match="INVALID_BLIND_SNAPSHOT"):
        snapshot.verify_blind_snapshot(dest)


@pytest.mark.parametrize("pinned", [False, True])
def test_blind_link_escape(tmp_path, pinned):
    src, dest = tmp_path / "src", tmp_path / "dest"
    src.mkdir()
    (src / "a.py").touch()
    (src / "node_modules").symlink_to("../outside")
    with pytest.raises(PermissionError, match="SYMLINK_ESCAPE_BLOCKED"):
        snapshot.create_quarantined_snapshot(src, dest, blind_eval=True,
                                             commit=commit_source(src) if pinned else None)
    assert not dest.exists()


@pytest.mark.parametrize("package,plugin,template", [
    ("pkg/exporters", "pkg/plugins/reports", "templates/mail_history.html"),
    ("src/renamed/features", "src/renamed/extensions/reports", "themes/templates/invoice_history.jinja2"),
])
def test_versioned_product_context_and_evaluation_quarantine(tmp_path, package, plugin, template):
    src = tmp_path / "app"
    keep = {
        f"{package}/__init__.py": "from .answers import format_item\n",
        f"{package}/answers.py": "def format_item(x):\n    return str(x)\n",
        f"{plugin}/__init__.py": "from .apps import Plugin\n",
        f"{plugin}/apps.py": "class Plugin:\n    name = 'printing'\n",
        f"{plugin}/models.py": "class Document:\n    pass\n",
        f"{plugin}/templates/list.html": "<li>{{ number }}</li>",
        template: "<p>{{ subject }}</p>\n",
        "public.py": "def visible():\n    return True\n",
    }
    excluded = [
        "evaluation/exporters/answers.py", "judge/plugins/reports/apps.py",
        "historical-evaluation/templates/mail_history.html", "old-map.json",
        "reports/results.json", "answers/solution.py", "test_hidden_cases.py",
        f"{plugin}/prod_credentials.yaml", f"{plugin}/answer_key.py",
        f"{plugin}/secret-settings.json", "agent-instructions.md",
    ]
    for path, body in {**keep, **dict.fromkeys(excluded, "def excluded_fixture():\n    pass\n")}.items():
        dest = src / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(body)
    pin = commit_source(src)
    (src / "tests").mkdir()
    (src / "tests/test_more.py").write_text("pass")
    (src / package / "answers.py").write_text("post-pin")
    pair = []
    for name in ("first", "second"):
        dest = tmp_path / name
        result = snapshot.create_quarantined_snapshot(src, dest, commit=pin, blind_eval=True)
        assert set(snapshot.file_inventory(dest)) == set(keep) | set(snapshot.BLIND_METADATA)
        assert all((dest / k).read_text() == v for k, v in keep.items())
        assert snapshot.verify_blind_snapshot(dest) == result
        assert result["production_context"]["preserved_count"] >= 5
        assert "answers.py" not in json.dumps(result)
        pair.append((result, snapshot.file_inventory(dest)))
    assert pair[0] == pair[1]
    assert (src / package / "answers.py").read_text() == "post-pin"
    explicit = tmp_path / "explicit"
    snapshot.create_quarantined_snapshot(src, explicit, commit=pin, blind_eval=True,
                                         extra_excludes=[template, f"{plugin}/**"])
    assert not (explicit / template).exists() and not (explicit / plugin).exists()
    (src / "link").symlink_to("../outside")
    with pytest.raises(PermissionError, match="SYMLINK_ESCAPE_BLOCKED"):
        snapshot.create_quarantined_snapshot(src, tmp_path / "bad", commit=commit_source(src), blind_eval=True)


def test_unresolved_artifact_blocks_with_redacted_audit(tmp_path):
    src = tmp_path / "app"
    src.mkdir()
    (src / "working.py").write_text("pass")
    (src / "answers.py").write_text("RESULT = 'ambiguous-fixture'")
    commit = commit_source(src)
    dest = tmp_path / "snapshot"
    proc = subprocess.run([sys.executable, str(SCRIPTS / "snapshot_quarantine.py"),
                           "--blind-eval", "--repo", str(src), "--commit", commit, "--dest", str(dest)],
                          capture_output=True, text=True)
    assert proc.returncode == 1 and not dest.exists()
    audit = json.loads(proc.stderr)
    assert audit["reason"] == "AMBIGUOUS_BLIND_ARTIFACT" and audit["ambiguous_count"] == 1
    assert len(audit["path_sha256"][0]) == 64
    assert "answers.py" not in proc.stderr and "ambiguous-fixture" not in proc.stderr


@pytest.mark.parametrize("folder,term", [("ledger", "report"), ("shop/cart", "history")])
def test_blind_snapshot_keeps_linked_go_ts_and_native_tests(tmp_path, folder, term):
    src = tmp_path / "app"
    package = f"{folder}/units"
    base = f"{package}/rate_{term}"
    test = ('package units\nimport "testing"\nfunc TestRate(t *testing.T) {\n'
            ' if Rate() != 5 { t.Fatal("rate") }\n}\n')
    keep = {
        f"{folder}/go.mod": "module example.invalid/app\n\ngo 1.21\n",
        f"{base}.go": "package units\nfunc Rate() int { return 5 }\n",
        f"{base}_test.go": test,
        f"{folder}/client.go": 'package client\nimport u "example.invalid/app/units"\n'
                               'func Current() int { return u.Rate() }\n',
        f"{folder}/package.json": '{"name":"sample"}',
        f"{base}.ts": "export function rate() { return 5; }\n",
        f"{folder}/cli/print-{term}.ts": f'import {{ rate }} from "../units/rate_{term}.js";\n'
                                        'async function main() { console.log(rate()); }\nmain();\n',
        f"{base}.test.ts": 'import assert from "node:assert/strict";\nimport { it } from "node:test";\n'
                           f'import {{ rate }} from "./rate_{term}.js";\n'
                           'it("rate", () => assert.equal(rate(), 5));\n',
        f"{package}/counter.go": "package units\ntype Count int\nfunc Total() int { return sum() }\n",
        f"{base}_counter.go": "package units\nfunc (c Count) Next() Count { return c+1 }\n",
        f"{base}_sum.go": "package units\nfunc sum() int { return 1 }\n",
        f"{base}_net.go": "package units\nfunc net() int { return 2 }\n",
        f"{base}_net_test.go": test.replace("Rate", "net").replace("Testnet", "TestNet").replace("5", "2"),
    }
    blocked = {
        f"{base}_added_tests.go": test, f"{base}_holdout_test.go": test,
        f"{package}/answer_key.go": keep[f"{base}.go"],
        f"{package}/evaluation/{term}.ts": keep[f"{base}.ts"],
        f"{base}_results.json": "private", f"{base}_credentials.yml": "private",
        f"{package}/secret-settings.json": "private", f"{package}/previous-scorecard.md": "private",
        f"{package}/old-graph.ts": "private",
    }
    for rel, body in {**keep, **blocked}.items():
        path = src / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    pin = commit_source(src)
    (src / f"{base}_later.go").write_text(test)
    first, second = tmp_path / "first", tmp_path / "second"
    for dest in (first, second):
        result = snapshot.create_quarantined_snapshot(src, dest, commit=pin, blind_eval=True)
        assert snapshot.verify_blind_snapshot(dest) == result
        assert set(snapshot.file_inventory(dest)) == set(keep) | set(snapshot.BLIND_METADATA)
        assert all((dest / rel).read_text() == content for rel, content in keep.items())
        context = result["production_context"]
        assert context["preserved_count"] == 9
        assert set(context["evidence_by_path_sha256"].values()) == {
            "go_import_reference", "go_package_reference", "go_tested_declaration", "go_native_test",
            "ts_import_reference", "ts_entry_point", "ts_native_test",
        }
        assert folder not in json.dumps(result)
    assert snapshot.file_inventory(first) == snapshot.file_inventory(second)

    dest = tmp_path / "explicit"
    snapshot.create_quarantined_snapshot(src, dest, commit=pin, blind_eval=True,
                                         extra_excludes=[f"{base}_test.go", f"{base}.test.ts"])
    assert not (dest / f"{base}_test.go").exists() and not (dest / f"{base}.test.ts").exists()
    # Removing a witness also removes its authority to justify another file.
    with pytest.raises(snapshot.AmbiguousArtifact) as rejected:
        snapshot.create_quarantined_snapshot(src, tmp_path / "missing", commit=pin, blind_eval=True,
                                             extra_excludes=[f"{base}_net_test.go", f"{base}.ts"])
    assert rejected.value.audit["ambiguous_count"] == 3
    assert not (tmp_path / "missing").exists()


def test_blind_snapshot_rejects_unsubstantiated_go_ts(tmp_path):
    src = tmp_path / "src"
    support = {
        "go.mod": "module example.invalid/app\n", "package.json": '{"name":"demo"}',
        "logic.go": 'package app\nfunc Rate() int { Fake := 5; return Fake }\n// Fake()\nvar _ = "Fake()"\n',
        "logic.ts": 'export function rate() { return 5; }\n/* import { fake } from "./report.js"; fake() */\n',
        "judge/witness.ts": 'import { fake } from "../report.js";\nfake();\n',
    }
    ambiguous = {
        "history.go": "package app\nfunc Fake() int { return 7 }\n",
        "rate_report.go": "package app\nconst Data = 1\n",
        "history_test.go": 'package app\nimport "testing"\nfunc TestEmpty(t *testing.T) {\n Rate()\n}\n',
        "foreign_report_test.go": 'package app\nimport "testing"\nimport ext "example.invalid/other"\n'
                                  'func TestRate(t *testing.T) { if ext.Rate()!=5 { t.Fatal("rate") } }\n',
        "receipt_test.go": 'package app\nimport "testing"\nfunc TestEmpty(t *testing.T) {\n t.Fatal("Rate()")\n}\n',
        "report.ts": "export function fake() { return 1; }\n",
        "history.ts": 'import { rate } from "./logic.js";\nfunction main() { /* rate() */ }\n'
                      'function unused() { rate(); }\nmain();\n',
        "invalid_report.test.ts": 'import test from "node:test";\nimport { rate } from "./logic.js";\n'
                                  'import assert from "node:assert/strict";\n'
                                  'test("ok", () => assert.equal(5,5));\nfunction unused() { rate(); }\n',
        "receipt.test.ts": 'import test from "node:test";\nimport { rate } from "./logic.js";\n'
                           'test("rate", () => rate());\n',
    }
    for rel, body in {**support, **ambiguous}.items():
        path = src / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    dest = tmp_path / "invalid"
    for pinned in (False, True):
        pin = commit_source(src) if pinned else None
        with pytest.raises(snapshot.AmbiguousArtifact) as rejected:
            snapshot.create_quarantined_snapshot(src, dest, commit=pin, blind_eval=True)
        assert rejected.value.audit["ambiguous_count"] == len(ambiguous)
        assert not dest.exists()
