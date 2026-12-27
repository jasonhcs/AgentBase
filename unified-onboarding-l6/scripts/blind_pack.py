"""Bind fresh extraction to the audited input. Trust pins are held outside the pack."""
import hashlib
import json
from pathlib import Path

from snapshot_quarantine import BLIND_METADATA, file_inventory, verify_blind_snapshot

BINDING = "snapshot-binding.json"


def blind_metadata(repo):
    root = Path(repo)
    manifest, audit = (root / name for name in BLIND_METADATA)
    if not audit.exists() and not audit.is_symlink():
        if not manifest.exists() and not manifest.is_symlink():
            return None
        if not manifest.is_symlink() and not str(json.loads(manifest.read_bytes()).get("snapshot_version", "")).startswith("v4-blind"):
            return None
    return verify_blind_snapshot(root)


def _binding(pack, snapshot):
    entries = file_inventory(pack)
    entries.pop(BINDING, None)
    data = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    return {"snapshot_id": snapshot["snapshot_id"], "tree_sha256": snapshot["tree_sha256"],
            "files_sha256": hashlib.sha256(data).hexdigest()}


def seal_pack(repo, pack, snapshot):
    if blind_metadata(repo) != snapshot:
        raise ValueError("CHANGED_BLIND_SNAPSHOT")
    with (Path(pack) / BINDING).open("x") as f:
        json.dump(_binding(Path(pack), snapshot), f, sort_keys=True)


def check_pack(repo, pack):
    """Check before loading any index or returning snippets, even at the same Git SHA."""
    path = Path(pack) / BINDING
    meta = blind_metadata(repo)
    if meta is None and not path.exists() and not path.is_symlink():
        return None
    if not meta or path.is_symlink() or not path.is_file():
        raise ValueError("INCOMPATIBLE_BLIND_PACK")
    if json.loads(path.read_bytes()) != _binding(Path(pack), meta):
        raise ValueError("CHANGED_BLIND_PACK")
    return meta
