"""Single-test native adapters for an evaluator-owned, offline Linux runner.

The caller supplies test_id='<relative test path>::<test name>', assertion_line
and, for expected red, failure={kind:'assertion', message:<exact message>}.
Python crash cases additionally require path, function, inputs, exception and
line. Go nil dereferences require path, function, line, exception=runtime.Error,
inputs as canonical Go expressions, call_line and the exact positive guard.
All commands, selectors and report paths are controlled here.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET


def digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def require(ok, code):
    if not ok:
        raise ValueError(code)


def relative(path):
    require(isinstance(path, str) and re.fullmatch(r"[\w./+@-]+", path)
            and not path.startswith(("/", "-")) and all(p not in ("", ".", "..")
                                                     for p in path.split("/")), "UNSAFE_PATH")
    return path


def isolated_command(tree: Path, out: Path, argv: list, timeout: float, *, cwd="/work",
                     bindings=(), env=None):
    """Read-only code and toolchain, private tmp/cache, no network or host home."""
    require(timeout > 0 and shutil.which("bwrap"), "ISOLATION_UNAVAILABLE")
    prefix = Path(sys.base_prefix)
    mount = {Path("/usr/bin"), Path("/usr/lib"), Path("/usr/lib64"),
             prefix / "bin", prefix / "lib", Path("/usr/local/go")}
    command = ["bwrap", "--unshare-all", "--die-with-parent", "--cap-drop", "ALL",
               "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
               "--ro-bind", str(tree), "/work", "--bind", str(out), "/out", "--chdir", cwd]
    for d in sorted(mount):
        if d.exists():
            command.extend(["--ro-bind", str(d), str(d)])
    for d in ("lib", "lib64", "bin"):
        command.extend(["--symlink", "usr/" + d, "/" + d])
    for src, dst in bindings:
        command.extend(["--ro-bind", str(src), dst])
    settings = {"PATH": "/usr/local/go/bin:/usr/bin:/bin", "HOME": "/tmp",
                "LANG": "C.UTF-8", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                "GOCACHE": "/tmp/build", "GOMODCACHE": "/tmp/modules", "GOENV": "off",
                "GOPROXY": "off", "GOTOOLCHAIN": "local", "GOMAXPROCS": "4", **(env or {})}
    for key, value in settings.items():
        command.extend(["--setenv", key, value])
    with subprocess.Popen(command + ["--"] + argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env={"PATH": os.defpath}, start_new_session=True) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise ValueError("TIMEOUT")
    return proc.returncode, stdout, stderr


def _pytest(tree, out, case, path, name, timeout, rep):
    failure = case.get("failure", {})
    crash = failure.get("kind") == "crash"
    target = {}
    if crash:
        target = {"path": "/work/" + relative(failure["path"]), "function": failure["function"]}
        require(isinstance(failure["inputs"], dict) and failure["inputs"]
                and failure["exception"] in {"OverflowError", "ZeroDivisionError", "ValueError", "TypeError",
                                            "IndexError", "KeyError", "AttributeError"}
                and isinstance(failure["line"], int) and failure["line"] > 0,
                "INVALID_CRASH_REGISTRATION")
    if "anchor_file" in case:
        target["anchor"] = "/work/" + relative(case["anchor_file"])
    probe = Path(__file__).with_name("l6_pytest_probe.py")
    cmd = [str(Path(sys.executable).resolve()), "-I", "-B", "/probe.py", json.dumps(target),
           "-q", "-p", "no:cacheprovider", "-o", "addopts=", "-o", "junit_family=xunit1",
           "--rootdir=/work", "--junitxml=/out/report.xml", case["test_id"]]
    rc, stdout, stderr = isolated_command(tree, out, cmd, timeout, bindings=[(probe, "/probe.py")])
    rep.update(exit_code=rc, output_sha256=digest(stdout + stderr))
    require((out / "report.xml").is_file(), "MISSING_JUNIT")
    raw = (out / "report.xml").read_bytes()
    rep["report_sha256"] = digest(raw)
    xml = ET.fromstring(raw)
    tests = xml.findall(".//testcase")
    rep["skipped"] = len(xml.findall(".//skipped"))
    require(not rep["skipped"], "SKIPPED")
    require(not xml.findall(".//error") and rc in (0, 1, 5), "COLLECTION_OR_ENVIRONMENT_ERROR")
    require(len(tests) == 1 and tests[0].get("file") == path and tests[0].get("name") == name,
            "EMPTY_OR_WRONG_TEST_ID")
    calls = (out / "calls.json").read_bytes()
    rep["call_report_sha256"] = digest(calls)
    events = json.loads(calls)
    require([e["phase"] for e in events] == ["setup", "call", "teardown"]
            and all(e["id"] == case["test_id"] and not e["xfail"] for e in events)
            and events[0]["outcome"] == events[2]["outcome"] == "passed", "INVALID_TEST_PHASE")
    rep["executed"] = 1
    call = events[1]
    red = tests[0].findall("failure")
    require((rc, len(red), call["outcome"]) in ((0, 0, "passed"), (1, 1, "failed")),
            "INCONSISTENT_NATIVE_REPORT")
    if "anchor" in target:
        require(case["anchor_line"] in call["covered"], "MUTATION_SITE_NOT_EXECUTED")
    lineno = case["assertion_line"]
    assertions = [n for n in ast.walk(ast.parse((tree / path).read_text()))
                  if isinstance(n, ast.Assert) and n.lineno == lineno and not isinstance(n.test, ast.Constant)]
    require(len(assertions) == 1, "INVALID_ASSERTION_LOCATION")
    if crash:
        inputs = json.dumps(failure["inputs"], sort_keys=True, allow_nan=False)
        require(inputs in call["calls"], "WRONG_CRASH_INPUT")
    if not red:
        require(lineno in call["lines"], "ASSERTION_NOT_EXECUTED")
        return "PASS"
    if not failure and call["exception"] == "AssertionError" and call["line"] == lineno and call["path"] == "/work/" + path:
        return "FAILED_ASSERTION"
    require(failure.get("message") and call.get("message") == failure["message"]
            and failure["message"] in red[0].get("message", ""), "WRONG_FAILURE_REASON")
    if crash:
        require(call["exception_module"] == "builtins" and call["inputs"] == inputs and call["path"] == target["path"]
                and call["function"] == target["function"] and call["line"] == failure["line"]
                and call["exception"] == failure["exception"], "WRONG_CRASH_LOCATION")
        return "MATCHED_CRASH"
    require(failure.get("kind") == "assertion" and call["exception"] == "AssertionError"
            and call["path"] == "/work/" + path and call["line"] == lineno
            and lineno in call["lines"], "WRONG_ASSERTION_LOCATION")
    return "MATCHED_ASSERTION"


def _go_crash_contract(tree, out, case, path, name, timeout):
    """Bind canonical argument expressions and an immediate positive guard before executing Go."""
    failure = case["failure"]
    target = relative(failure["path"])
    require(Path(target).parent == Path(path).parent and target.endswith(".go")
            and not target.endswith("_test.go") and (tree / target).is_file()
            and re.fullmatch(r"[A-Za-z_]\w*", failure["function"])
            and type(failure["line"]) is int and failure["line"] > 0
            and failure["exception"] == "runtime.Error"
            and failure["message"] == "runtime error: invalid memory address or nil pointer dereference",
            "INVALID_GO_CRASH_REGISTRATION")
    probe = Path(__file__).with_name("l6_go_crash.go")
    cmd = ["go", "run", "/inspect.go", name, failure["function"], "/work/" + path, "/work/" + target]
    rc, data, _ = isolated_command(tree, out, cmd, timeout, cwd="/tmp", bindings=[(probe, "/inspect.go")])
    require(rc == 0, "INVALID_GO_CALL_OR_ASSERTION")
    facts = json.loads(data)
    require("nil" in facts["inputs"] and facts["inputs"] == failure["inputs"], "WRONG_CRASH_INPUT")
    require(facts["call_line"] == failure["call_line"] and facts["guard"] == failure["guard"]
            and facts["assertion_line"] == case["assertion_line"], "WRONG_GO_CALL_OR_GUARD")
    return facts


def _go_crash_stack(observed, package, path, name, failure, facts):
    """A genuine runtime fault must originate in the direct nil argument dereference."""
    message = "panic: " + failure["message"]
    # The Go 1.22 synthetic runner emits two lines. The Go 1.25 stock
    # toolchain emits a single recovered/repanicked line for the same fault.
    panics = [s for s in observed if s.startswith("panic:")]
    require(panics in ([message + " [recovered]", message], [message + " [recovered, repanicked]"])
            and any(re.fullmatch(r"\[signal SIGSEGV: .* addr=0x0 pc=0x[0-9a-f]+\]", s)
                    for s in observed), "WRONG_GO_PANIC")
    frames = [(observed[i-1].split("(", 1)[0], line.split(" +0x", 1)[0])
              for i, line in enumerate(observed) if line.startswith("/work/")]
    require(failure["line"] in (facts["derefs"] or []) and frames == [
        (package + "." + failure["function"], f"/work/{failure['path']}:{failure['line']}"),
        (package + "." + name, f"/work/{path}:{failure['call_line']}")], "WRONG_CRASH_LOCATION")
    return "MATCHED_CRASH"


def offline_go(modules):
    """Expose only the selected toolchain and this run's private module tree."""
    binary = shutil.which("go")
    require(binary and modules.is_dir(), "MISSING_OFFLINE_GO_DEPS")
    go = Path(binary).resolve().parent.parent
    require((go / "VERSION").is_file() and (go / "src/runtime").is_dir(), "MISSING_GO_TOOLCHAIN")
    return ("/tools/go/bin/go", [(modules, "/offline"), (go, "/tools/go")],
            dict(GOMODCACHE="/offline", GOROOT="/tools/go", CGO_ENABLED="0"))


def _go(tree, out, case, path, name, timeout, rep, *, modules=None):
    require(re.fullmatch(r"Test[A-Z0-9_]\w*", name), "INVALID_GO_TEST_ID")
    directory = (tree / path).parent
    module = directory
    while module != tree and not (module / "go.mod").is_file():
        module = module.parent
    match = re.search(r"^module\s+([^\s]+)", (module / "go.mod").read_text(), re.M)
    require(match, "MISSING_GO_MODULE")
    package = (Path(match[1]) / directory.relative_to(module)).as_posix()
    failure = case.get("failure", {})
    crash = failure.get("kind") == "crash"
    if crash:
        started = time.monotonic()
        facts = _go_crash_contract(tree, out, case, path, name, timeout)
        rep["go_contract_sha256"] = digest(json.dumps(facts, sort_keys=True).encode())
        timeout -= time.monotonic() - started
        require(timeout > 0, "TIMEOUT")
    cmd = ["go", "test", "-json", "-mod=readonly", "-count=1", "-run", "^" + name + "$"]
    if crash:
        cmd.append("-gcflags=-l")
    if crash or "anchor_file" in case:
        cmd.extend(["-covermode=count", "-coverprofile=/out/coverage"])
    cmd.append(".")
    bindings, env = [], {}
    if modules:
        cmd[0], bindings, env = offline_go(modules)
    rc, raw, stderr = isolated_command(
        tree, out, cmd, timeout, cwd=str(Path("/work") / directory.relative_to(tree)),
        bindings=bindings, env=env)
    rep.update(exit_code=rc, report_sha256=digest(raw), output_sha256=digest(raw + stderr))
    events = [json.loads(line) for line in raw.splitlines()]
    actions = [e["Action"] for e in events if e.get("Test")]
    rep.update(skipped=actions.count("skip"), executed=actions.count("run"))
    require(not rep["skipped"], "SKIPPED")
    require(events and not stderr and all(e.get("Package") == package for e in events),
            "BUILD_OR_ENVIRONMENT_ERROR")
    require({e["Test"] for e in events if e.get("Test")} == {name}
            and rep["executed"] == 1, "EMPTY_OR_WRONG_TEST_ID")
    terminal = "pass" if rc == 0 else "fail"
    require(rc in (0, 1) and [a for a in actions if a != "output"] == ["run", terminal]
            and events[-1]["Action"] == terminal and "Test" not in events[-1],
            "INCONSISTENT_NATIVE_REPORT")
    observed = [e["Output"].strip() for e in events if e.get("Test") == name and e["Action"] == "output"]
    if crash and terminal == "fail":
        if not any(s.startswith("panic:") for s in observed) and any(
                s.startswith(f"{Path(path).name}:{case['assertion_line']}: ") for s in observed):
            return "FAILED_ASSERTION"
        return _go_crash_stack(observed, package, path, name, failure, facts)
    if crash or "anchor_file" in case:
        covered = (out / "coverage").read_bytes()
        rep["coverage_sha256"] = digest(covered)
        anchor = failure["path"] if crash else case["anchor_file"]
        anchor_line = facts["entry"] if crash else case["anchor_line"]
        filename = (Path(match[1]) / (tree / anchor).relative_to(module)).as_posix()
        blocks = re.findall(r"^(.+):(\d+)\.\d+,(\d+)\.\d+ \d+ (\d+)$", covered.decode(), re.M)
        require(any(f == filename and int(a) <= anchor_line <= int(b) and int(count) > 0
                    for f, a, b, count in blocks), "MUTATION_SITE_NOT_EXECUTED")
    lines = (tree / path).read_text().splitlines()
    line = case["assertion_line"]
    owner = re.findall(r"^func\s+(\w+)\(", "\n".join(lines[:line]), re.M)
    require(owner and owner[-1] == name and 0 < line <= len(lines) and re.search(r"\bt\.(?:Fatal|Error)f?\(", lines[line - 1]),
            "INVALID_ASSERTION_LOCATION")
    if terminal == "pass":
        return "PASS"
    if not failure and any(s.startswith(f"{Path(path).name}:{line}: ") for s in observed):
        return "FAILED_ASSERTION"
    require(failure.get("kind") == "assertion" and failure.get("message")
            and [s for s in observed if re.search(r"\.go:\d+: ", s)] ==
            [f"{Path(path).name}:{line}: {failure['message']}"]
            and not any("panic:" in s or "fatal error:" in s for s in observed), "WRONG_FAILURE_REASON")
    return "MATCHED_ASSERTION"


def run_case(tree: Path, case: dict, timeout: float, *, offline_go_modules=None) -> dict:
    started = time.monotonic()
    rep = dict(test_id=case.get("test_id"), executed=0, skipped=0, status="INVALID", passed=False)
    try:
        path, name = case["test_id"].split("::")
        relative(path)
        require(name and "\n" not in name and (tree / path).is_file(), "INVALID_TEST_ID")
        require(type(case["assertion_line"]) is int and case["assertion_line"] > 0, "INVALID_ASSERTION_LOCATION")
        require(path.endswith((".py", "_test.go")), "UNSUPPORTED_RUNNER")
        rep["test_sha256"] = digest((tree / path).read_bytes())
        rep["runner"] = "go-json" if path.endswith(".go") else "pytest-junit"
        adapter = _go if path.endswith(".go") else _pytest
        with tempfile.TemporaryDirectory() as tmp:
            opts = {"modules": offline_go_modules} if adapter == _go else {}
            status = adapter(tree, Path(tmp), case, path, name, timeout, rep, **opts)
        rep.update(status=status, passed=status == "PASS")
    except (ValueError, OSError, KeyError, TypeError, ET.ParseError, AttributeError, IndexError) as exc:
        rep["reason"] = str(exc) if re.fullmatch("[A-Z_]+", str(exc)) else "INVALID_NATIVE_REPORT"
    rep["duration_sec"] = round(time.monotonic() - started, 3)
    return rep
