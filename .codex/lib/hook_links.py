"""Classify and repair the selected Codex hooks.json link without overwriting custom hooks."""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
from pathlib import Path

LEGACY_SHA256 = {
    "edd4288d39d067940aac7e2a0ecdac5bc865ecec8ce9e7018068706d65663df6",
    "e4ecd8e025b478582c663b06f7b2e106d0036250058a4cfa3f9243de17af9378",
    "725f3d7bd231d95c3cc86743c805c983b0851556ff10a11c2db66a719b404cca",
    "2039aa88d343a636c3473510131da994873d0b9aa5e36e51294a1db6e2cbdcec",
}
CONFIG = Path(".codex/config/hooks.json")


def snapshot_dir(repo: Path) -> Path:
    repo = repo.resolve()
    key = f"{repo.name}-{hashlib.sha256(str(repo).encode()).hexdigest()[:12]}"
    return Path.home() / ".agentic/hooks-snapshot" / key


def classify(path: Path, repo: Path) -> str:
    repo = repo.resolve()
    snapshot = snapshot_dir(repo)
    if path.is_symlink():
        target = path.resolve()
        if target not in {(snapshot / CONFIG).resolve(), repo / CONFIG, repo / ".codex/hooks.json"}:
            return "custom"
        return "linked" if path.is_file() else "broken"
    if not path.exists():
        return "absent"
    if path.is_file() and path.stat().st_size <= 65536:
        data = path.read_bytes()
        if data == (repo / CONFIG).read_bytes() or hashlib.sha256(data).hexdigest() in LEGACY_SHA256:
            return "flattened"
    return "custom"


def _identity(path: Path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size


def install(path: Path, repo: Path, source: Path) -> None:
    before = _identity(path)
    state = classify(path, repo)
    if state == "custom":
        print(f"  ! Preserving custom {path}. Move it aside and rerun .codex/install.sh to enable DinoStack hooks.")
        return
    if not source.is_file():
        raise SystemExit(f"Missing Codex hook source {source}. Check the checkout and rerun .codex/install.sh.")
    if state == "linked" and os.readlink(path) == str(source):
        print(f"  = {path} (already linked)")
        return
    if state == "flattened":
        # Keep copies out of the uninstall backup glob, which restores custom hooks.
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix="hooks.json.flattened-", delete=False) as backup:
            backup.write(path.read_bytes())
        print(f"  ! Repairing flattened {path}. Saved original to {backup.name}")
    elif state == "broken":
        print(f"  ! Repairing broken link {path}")
    with tempfile.TemporaryDirectory(dir=path.parent) as stage:
        link = Path(stage) / path.name
        link.symlink_to(source)
        if _identity(path) != before:
            raise SystemExit(f"Codex hooks changed during install. Check {path} and retry.")
        os.replace(link, path)
    print(f"  + {path} linked to {source}")


if __name__ == "__main__":
    if sys.argv[1] == "snapshot-dir":
        print(snapshot_dir(Path(sys.argv[2])))
    else:
        install(*(Path(arg) for arg in sys.argv[1:]))
