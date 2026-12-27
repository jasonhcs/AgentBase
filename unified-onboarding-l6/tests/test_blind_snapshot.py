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
