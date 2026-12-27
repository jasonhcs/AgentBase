"""Shared Markdown source reference grammar and repository-root bounds checks."""
import re
from pathlib import Path

EXT = r"(?:go|tsx?|vue|jsx?|mjs|cjs|ya?ml|json|sql|sh|ps1|py|rs|java|kt|swift|proto|conf|mdc|md)"
FILE = rf"[\w./-]+\.{EXT}"
NUMBERED = re.compile(rf"(?<![\w./-])({FILE}):L?(\d+(?:-\d+)?(?:,\s*\d+(?:-\d+)?)*)")
BARE = re.compile(rf"`({FILE})`")
HEADER = re.compile(r"^>\s*`last_verified_commit`:\s*`([a-f0-9]{40})`", re.M)
CONFLICT = re.compile(r"硬性读取预算|严禁再开|必须立即停手|严禁重复读取|硬预算.{0,20}次|"
                      r"(?:第|最多|不得超过|≤)\s*\d.{0,8}次.{0,40}(?:read_file|停手|停止读取)")


def anchors(line):
    for match in NUMBERED.finditer(line):
        yield match.groups()
    for match in BARE.finditer(line):
        file = match[1]
        if not file.endswith(".md") and not (file.startswith("generated/") and file.endswith(".json")):
            yield file, None


def check_anchor(root, file, spec, cache):
    root = Path(root).resolve()
    path = root / file
    if (not path.resolve().is_relative_to(root) or any(seg in ("", ".", "..") for seg in file.split("/"))
            or not path.is_file()):
        return "MISSING_REPO_PATH"
    if spec is None:
        return None
    if "," in spec:
        return "V4_PACKED_MULTI_ANCHOR"
    if path not in cache:
        with path.open("rb") as stream:
            cache[path] = sum(1 for _ in stream)
    numbers = list(map(int, spec.split("-")))
    if not 1 <= numbers[0] <= numbers[-1] <= cache[path]:
        return "LINE_OUT_OF_BOUNDS"
    return None


def check_docs(docs, roots, *, strict=True):
    """Single repository or named roots in the cross-repository document."""
    errors, cache, paths = [], {}, set()
    nlines = 0
    for rel, body in docs.items():
        if len(roots) == 1:
            _, commit = next(iter(roots.values()))
            heads = HEADER.findall(body)
            if (heads != [commit] or not HEADER.search("\n".join(body.splitlines()[:6]))
                    or body.count("last_verified_commit") != 1):
                errors.append(f"STALE_MD_COMMIT in {rel}: expected {commit}")
        else:
            for name, (_, commit) in roots.items():
                if f"`{name}` @ `{commit}`" not in "\n".join(body.splitlines()[:6]):
                    errors.append(f"STALE_MD_COMMIT in {rel}: {name} expected {commit}")
        for n, line in enumerate(body.splitlines(), 1):
            if CONFLICT.search(line):
                errors.append(f"READ_LIMIT_CONFLICT in {rel}:{n}")
            for path, spec in anchors(line):
                if not spec and not strict:
                    continue
                if len(roots) > 1:
                    name, _, file = path.partition("/")
                    if name not in roots:
                        errors.append(f"MISSING_REPO_PREFIX in {rel}:{n}: {path}")
                        continue
                else:
                    name, file = next(iter(roots)), path
                reason = check_anchor(roots[name][0], file, spec, cache)
                paths.add(path)
                if spec:
                    nlines += len(spec.split("-"))
                if reason and (strict or reason != "V4_PACKED_MULTI_ANCHOR"):
                    errors.append(f"{reason} in {rel}:{n}: {path}" + (f":{spec}" if spec else ""))
    return errors, len(paths), nlines
