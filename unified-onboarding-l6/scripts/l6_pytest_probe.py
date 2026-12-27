"""Run inside the isolated pytest process. Emit call-phase facts, never a verdict."""
import inspect
import json
from pathlib import Path
import sys

import pytest


class Probe:
    def __init__(self, target):
        self.target = target
        self.events = []
        self.inputs = {}
        self.lines = set()
        self.covered = set()

    def trace(self, frame, event, arg):
        code = frame.f_code
        if event == "line" and code.co_filename == self.test:
            self.lines.add(frame.f_lineno)
        if event == "line" and code.co_filename == self.target.get("anchor"):
            self.covered.add(frame.f_lineno)
        if (event == "call" and code.co_filename == self.target.get("path")
                and code.co_name == self.target.get("function")):
            # Only simple, fully specified scalar/JSON arguments can be preregistered.
            args = inspect.getargvalues(frame)
            if not args.varargs and not args.keywords:
                values = {k: args.locals[k] for k in args.args}
                try:
                    self.inputs[id(frame)] = json.dumps(values, sort_keys=True, allow_nan=False)
                except (ValueError, TypeError):
                    pass
        return self.trace

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_call(self, item):
        self.test = str(item.path)
        old = sys.gettrace()
        sys.settrace(self.trace)
        try:
            yield
        finally:
            sys.settrace(old)

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_makereport(self, item, call):
        report = yield
        event = dict(id=item.nodeid, phase=call.when, outcome=report.outcome,
                     xfail=hasattr(report, "wasxfail"))
        if call.when == "call":
            event.update(lines=sorted(self.lines), covered=sorted(self.covered), calls=list(self.inputs.values()))
            if call.excinfo:
                info = call.excinfo
                tb = info.tb
                while tb.tb_next:
                    tb = tb.tb_next
                frame = tb.tb_frame
                event.update(exception=info.typename, exception_module=info.type.__module__, message=str(info.value),
                             path=frame.f_code.co_filename, line=tb.tb_lineno,
                             function=frame.f_code.co_name, inputs=self.inputs.get(id(frame)))
        self.events.append(event)
        return report


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    probe = Probe(json.loads(sys.argv[1]))
    rc = pytest.main(sys.argv[2:], plugins=[probe])
    Path("/out/calls.json").write_text(json.dumps(probe.events))
    sys.exit(rc)
