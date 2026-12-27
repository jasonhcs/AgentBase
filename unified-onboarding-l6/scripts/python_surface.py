"""Static candidates only. Never import or execute the inspected application."""
from __future__ import annotations

import ast
import re
from collections import defaultdict
from pathlib import Path


def is_test(file):
    return bool(re.search(r"(^|/)(tests?|test_[^/]+|[^/]+_test)\.py$|(^|/)tests?/", file))


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return ".".join(filter(None, (dotted(node.value), node.attr)))
    if isinstance(node, ast.Call):
        return dotted(node.func)
    return ""


def literal(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def analyze_python(repo, files):
    names = ("definitions tests routes guards models writes signals plugins tasks enqueue "
             "config effects dependencies extension_classes unresolved")
    result = {name: [] for name in names.split()}
    modules, suffixes, trees = {}, defaultdict(set), {}
    for file in sorted(files):
        if not file.endswith(".py"):
            continue
        module = file[:-3].replace("/", ".").removesuffix(".__init__")
        modules[file] = module
        parts = module.split(".")
        for i in range(len(parts)):
            suffixes[".".join(parts[i:])].add(file)
        try:
            trees[file] = ast.parse((Path(repo) / file).read_bytes(), filename=file)
        except (SyntaxError, ValueError, UnicodeError) as exc:
            result["unresolved"].append({"file": file, "line": getattr(exc, "lineno", 0),
                                         "reason": "parse_error"})
    result["prod_files"] = sum(not is_test(f) for f in modules)
    registrations = defaultdict(list)
    child_modules = set()
    roots = set()
    defined = defaultdict(set)

    def issue(file, line, reason):
        result["unresolved"].append({"file": file, "line": line, "reason": reason})

    def resolve(module):
        matches = suffixes.get(module, set())
        if len(matches) == 1:
            return next(iter(matches))
        return None

    for file, tree in trees.items():
        module = modules[file]
        aliases = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for item in node.names:
                    key = item.asname or item.name.split(".")[0]
                    aliases[key] = item.name if item.asname else key
                    result["dependencies"].append({"file": file, "line": node.lineno,
                                                   "module": item.name, "target": resolve(item.name)})
            elif isinstance(node, ast.ImportFrom):
                prefix = node.module or ""
                if node.level:
                    parts = file[:-3].split("/")
                    prefix = ".".join(parts[:-node.level] + ([prefix] if prefix else []))
                for item in node.names:
                    full = ".".join(filter(None, (prefix, item.name)))
                    aliases[item.asname or item.name] = full
                    result["dependencies"].append({"file": file, "line": node.lineno, "module": full,
                                                   "target": resolve(full) or resolve(prefix)})
                    if item.name == "*":
                        issue(file, node.lineno, "wildcard_import")

        def expand(name):
            head, dot, tail = name.partition(".")
            return aliases.get(head, head) + dot + tail

        def add(kind, node, **data):
            result[kind].append({"file": file, "line": node.lineno, **data})

        def definition(node, owner=""):
            name = node.name
            qualified = ".".join(filter(None, [module, owner, name]))
            defined[file].add(name)
            class_def = isinstance(node, ast.ClassDef)
            calls, assertions = [], []
            if not class_def:
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Assert):
                        assertions.append(sub.lineno)
                    elif isinstance(sub, ast.Call):
                        callee = expand(dotted(sub.func))
                        if callee:
                            calls.append({"name": callee, "line": sub.lineno})
                        if re.search(r"(^|\.)(assert\w*|raises|fail)$", callee):
                            assertions.append(sub.lineno)
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            row = {"file": file, "line": start, "end_line": node.end_lineno,
                   "pkg": module, "receiver": owner, "name": name, "qualified": qualified,
                   "calls": calls, "assertions": sorted(set(assertions))}
            if name.startswith("test_") and not class_def:
                result["tests"].append(row)
            elif not is_test(file):
                result["definitions"].append(row)
            if not is_test(file):
                if class_def:
                    bases = [expand(dotted(b)) for b in node.bases]
                    methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                    if bases:
                        add("extension_classes", node, **{"class": name, "bases": bases, "methods": methods})
                    if any(b.endswith(".Model") or b == "Model" for b in bases):
                        add("models", node, name=qualified, bases=bases)
                    if any(re.search(r"Permission|Throttle|Auth|Validator|LoginRequired", b) for b in bases):
                        add("guards", node, guard=qualified, bases=bases)
                    if any(re.search("Plugin|AppConfig", b) for b in bases):
                        add("plugins", node, name=qualified, bases=bases)
                for dec in node.decorator_list:
                    target = expand(dotted(dec))
                    kind = target.split(".")[-1]
                    args = dec.args if isinstance(dec, ast.Call) else []
                    if re.search(r"permission|throttle|ratelimit|login_required|auth|staff", kind, re.I):
                        add("guards", dec, guard=target, handler=qualified)
                    if kind in ("task", "shared_task", "periodic_task"):
                        add("tasks", dec, name=qualified, decorator=target, asynchronous=isinstance(node, ast.AsyncFunctionDef))
                    if kind in ("receiver", "connect"):
                        signal = expand(dotted(args[0])) if args else target.removesuffix(".connect")
                        add("signals", dec, signal=signal, handler=qualified)
                        if not signal or (kind == "receiver" and not args):
                            issue(file, dec.lineno, "dynamic_signal")
                    if kind in ("plugin", "register", "hookimpl"):
                        add("plugins", dec, name=qualified, decorator=target)
                    if kind in ("get", "post", "put", "delete", "patch", "route"):
                        path = literal(args[0]) if args else None
                        if path is None:
                            issue(file, dec.lineno, "dynamic_route")
                        else:
                            add("routes", dec, path=path, method=kind.upper(), handler=qualified)
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    definition(child, ".".join(filter(None, [owner, name])))

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                definition(node)
        if is_test(file):
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    name = dotted(target)
                    if name == "ROOT_URLCONF":
                        urlconf = resolve(literal(node.value))
                        if urlconf:
                            roots.add(urlconf)
                        else:
                            issue(file, node.lineno, "unknown_root_urlconf")
                    if name == "urlpatterns":
                        registrations[file]
                        if not isinstance(node.value, (ast.List, ast.Tuple)) or any(
                                not isinstance(e, ast.Call) or expand(dotted(e.func)).split(".")[-1]
                                not in ("path", "re_path", "url") for e in node.value.elts):
                            issue(file, node.lineno, "dynamic_urlpatterns")
                    if name in ("permission_classes", "authentication_classes", "throttle_classes"):
                        add("guards", node, guard=name)
                    if name.isupper():
                        add("config", node, name=name)
            if isinstance(node, ast.Attribute) and dotted(node.value).endswith("settings"):
                add("config", node, name=node.attr)
            if not isinstance(node, ast.Call):
                continue
            callee = expand(dotted(node.func))
            kind = callee.split(".")[-1]
            args = node.args
            if kind in ("path", "url", "re_path") and (callee == kind or "django" in callee or kind == "re_path"):
                options = {kw.arg: kw.value for kw in node.keywords}
                path = literal(args[0] if args else options.get("route", options.get("regex")))
                target = args[1] if len(args) > 1 else options.get("view")
                if path is None or target is None:
                    issue(file, node.lineno, "dynamic_route")
                    continue
                handler = expand(dotted(target))
                if isinstance(target, ast.Call) and handler.split(".")[-1] == "include":
                    item = target.args[0] if target.args else None
                    if isinstance(item, ast.Tuple) and item.elts:
                        item = item.elts[0]
                    child = resolve(literal(item) or expand(dotted(item)))
                    if child is None:
                        issue(file, node.lineno, "unresolved_include")
                        continue
                    child_modules.add(child)
                    registrations[file].append((node.lineno, path, child, None))
                elif not handler or (isinstance(target, ast.Call) and not handler.endswith(".as_view")):
                    issue(file, node.lineno, "dynamic_handler")
                else:
                    if "." not in handler:
                        handler = module + "." + handler
                    registrations[file].append((node.lineno, path, None, handler.removesuffix(".as_view")))
            if kind in ("append", "extend") and callee.startswith("urlpatterns."):
                issue(file, node.lineno, "dynamic_urlpatterns")
            if kind in ("register", "autodiscover", "autodiscover_tasks", "register_plugin", "add_url_rule"):
                add("plugins", node, registration=callee)
                issue(file, node.lineno, "registration_requires_runtime")
            if kind == "connect":
                # Only disambiguate a known imported DB API. An unknown receiver
                # remains a signal candidate, including keyword-only registrations.
                head = dotted(node.func).split(".")[0]
                if callee in ("sqlite3.connect", "pymysql.connect", "psycopg.connect", "psycopg2.connect") and head in aliases:
                    add("effects", node, call=callee, classification="database_connection")
                    continue
                handler = args[0] if args else next((kw.value for kw in node.keywords if kw.arg == "receiver"), None)
                add("signals", node, signal=callee.removesuffix(".connect"), handler=expand(dotted(handler)))
                if not isinstance(handler, (ast.Name, ast.Attribute)):
                    issue(file, node.lineno, "dynamic_signal_handler")
            if kind in ("delay", "apply_async", "send_task", "retry", "add_periodic_task"):
                add("enqueue", node, call=callee)
                if kind == "send_task" and (not args or literal(args[0]) is None):
                    issue(file, node.lineno, "dynamic_task")
            if kind in ("save", "delete", "update", "create", "bulk_create", "bulk_update", "get_or_create",
                        "update_or_create", "asave", "adelete", "acreate", "aupdate", "execute", "executemany"):
                add("writes", node, call=callee)
            if kind in ("getenv", "config") or "environ." in callee:
                add("config", node, name=literal(args[0]) if args else None, call=callee)
            if re.search(r"(^|\.)(requests|httpx|urllib|aiohttp|send_mail|send_mass_mail|publish|webhook|storage|boto3)(\.|$)", callee):
                add("effects", node, call=callee)

    visited = set()

    def descend(file, prefix, chain):
        if file in chain or file not in registrations:
            issue(file, 0, "cyclic_or_missing_urlconf")
            return
        visited.add(file)
        for line, path, child, handler in registrations[file]:
            if child:
                descend(child, prefix + path, chain + [file])
            else:
                owner, _, name = handler.rpartition(".")
                source = resolve(owner)
                if name not in defined[source]:
                    issue(file, line, "unresolved_view:" + handler)
                result["routes"].append({"file": file, "line": line, "path": prefix + path,
                                         "handler": handler, "target": source, "include_chain": chain})

    for file in sorted(roots or (registrations.keys() - child_modules)):
        descend(file, "", [])
    for file in sorted(registrations.keys() - visited):
        if file not in visited:
            issue(file, 0, "unreachable_or_cyclic_urlconf")
            descend(file, "", [])
    return result
