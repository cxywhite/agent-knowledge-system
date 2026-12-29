"""Freeze the official project CLI and modules without changing its interface.

This explicit owner maintenance installation accepts authorized source/target paths.
It is separate from the fixed-store daily reader and owner. No store is accessed.
"""
from pathlib import Path
import re


def build(repository, target, manifest):
    from agent_knowledge.storage.safeio import canonical, check_local, digest, new_root, write_new

    repository = check_local(Path(repository))
    if not isinstance(manifest, dict) or not {"kb.py", "src/agent_knowledge/cli/main.py"} <= manifest.keys():
        raise ValueError("invalid_manifest")
    files = {}
    for name, expected in sorted(manifest.items()):
        if name != "kb.py" and not re.fullmatch(r"src/agent_knowledge/(?:[a-z_]+/)*[a-z_0-9]+\.py", name):
            raise ValueError("invalid_module")
        path = check_local(repository / name)
        if not path.is_file() or path.stat().st_size > 512 * 1024:
            raise ValueError("invalid_module")
        raw = path.read_bytes()
        if digest(raw) != expected:
            raise ValueError("manifest_mismatch")
        compile(raw, name, "exec")
        files[name] = raw
    target = new_root(target)
    for name, raw in files.items():
        # Python source names contain __init__, outside the store object grammar.
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(raw)
        if path.read_bytes() != raw:
            raise ValueError("readback_mismatch")
    fingerprint = digest(canonical(manifest))
    result = dict(format="maintenance-checkout/1", release="maintenance-" + fingerprint[:12],
                  manifest_sha256=fingerprint, application=manifest, entry="kb.py",
                  role="explicit-owner-maintenance", interface="unmodified-project-cli",
                  binding="explicit authorized root and paths; no stored production identity")
    write_new(target, "release.json", canonical(result))
    return result
