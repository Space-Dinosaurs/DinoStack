#!/usr/bin/env python3
"""Install and remove per-file desktop prompts in a shared Codex profile.

The repository generator owns an entire journaled tree. This utility uses its
canonical inventory and file validators to manage only checkout-owned prompts
in an existing profile. A conflicting or changed entry is preserved.
"""

from __future__ import annotations

import argparse
import fcntl
import importlib
import os
import secrets
import stat
import sys
from pathlib import Path
from typing import Any

source = importlib.import_module("prompt-wrappers")
OWNER_PREFIX = b"dinostack-owner: "
PROMPT_MODE = 0o600
LEGACY_NAMES = {"implement.md", "init-project.md", "memory-update.md", "skeptic.md",
                "update-protocol.md", "wrap.md"}


def owner(repo: Path, prompts: Path, name: str, payload: bytes) -> bytes:
    fields = (os.fsencode(repo), os.fsencode(prompts), name.encode(), payload)
    return source.digest(b"\0".join(fields)).encode()


def wrapper(repo: Path, prompts: Path, name: str) -> bytes:
    header = f"---\ndescription: Run DinoStack workflow {name}\n".encode()
    body = (
        "---\nThis is a DinoStack desktop custom prompt. Use the `$dinostack-codex` skill "
        f"and its Run a DinoStack workflow in Codex entry with the exact workflow name `{name}`. "
        "Treat any text following this prompt as workflow arguments.\n"
    ).encode()
    return header + OWNER_PREFIX + owner(repo, prompts, name, header + body) + b"\n" + body


def owned_bytes(repo: Path, prompts: Path, name: str, data: bytes) -> bool:
    lines = data.splitlines(keepends=True)
    if len(lines) < 5 or not lines[2].startswith(OWNER_PREFIX):
        return False
    payload = b"".join(lines[:2] + lines[3:])
    return lines[2] == OWNER_PREFIX + owner(repo, prompts, name, payload) + b"\n"


def snapshot(dir_fd: int, leaf: str) -> tuple[bytes, os.stat_result] | None:
    try:
        info = os.stat(leaf, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode):
        return os.fsencode(os.readlink(leaf, dir_fd=dir_fd)), info
    return source._read_child(dir_fd, leaf, leaf, exact_mode=PROMPT_MODE,
                              max_bytes=source.MAX_WRAPPER_BYTES)


def owned_link(repo: Path, prompts: Path, leaf: str, data: bytes) -> bool:
    expected = repo / ".codex/prompts" / leaf
    target = prompts / os.fsdecode(data)
    try:
        return target.resolve(strict=True) == expected and expected.is_file()
    except FileNotFoundError:
        if target == expected:
            return True
        try:
            return target.name == expected.name and target.parent.resolve(strict=True) == expected.parent
        except (OSError, RuntimeError):
            return False
    except (OSError, RuntimeError):
        return False


def mutate(
    root: Any,
    dir_fd: int,
    leaf: str,
    original: tuple[bytes, os.stat_result] | None,
    target: bytes | None,
    backup: tuple[str, os.stat_result] | None = None,
) -> None:
    stage_name = f".dinostack-prompt-{secrets.token_hex(12)}"
    os.mkdir(stage_name, mode=0o700, dir_fd=dir_fd)
    stage = source._root_identity(root.path / stage_name, "desktop prompt staging directory", exact_mode=0o700)
    stage_fd = source._open_root(stage, "desktop prompt staging directory")
    replacement = None
    parked = False
    try:
        if target is not None:
            file_fd, replacement = source._create_leaf(stage, "replacement", target, PROMPT_MODE, leaf)
            os.close(file_fd)
        source._revalidate(root, "Codex prompts directory")
        if original is not None:
            # A racing replacement moves into quarantine and can be restored without deleting it.
            source._rename_noreplace_between(dir_fd, leaf, stage_fd, "original")
            parked = True
            held = snapshot(stage_fd, "original")
            if held is None or not source._same_inode(original[1], held[1]) or original[0] != held[0]:
                raise source.PromptError(f"desktop prompt changed during update: {leaf}")
        if backup is not None:
            backup_name, backup_info = backup
            source._rename_noreplace_between(dir_fd, backup_name, stage_fd, "backup")
            held_info = os.stat("backup", dir_fd=stage_fd, follow_symlinks=False)
            source._safe_regular_info(held_info, backup_name)
            if not source._same_inode(backup_info, held_info) or backup_info.st_mtime_ns != held_info.st_mtime_ns:
                raise source.PromptError(f"desktop prompt backup changed: {backup_name}")
            source._rename_noreplace_between(stage_fd, "backup", dir_fd, leaf)
        elif replacement is not None:
            source._rename_noreplace_between(stage_fd, "replacement", dir_fd, leaf)
        if parked:
            os.unlink("original", dir_fd=stage_fd)
    except (KeyboardInterrupt, OSError, source.PromptError) as exc:
        retained = []
        restore = [("original", leaf)]
        if backup is not None:
            restore.append(("backup", backup[0]))
        for staged, destination in restore:
            try:
                os.stat(staged, dir_fd=stage_fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            try:
                source._rename_noreplace_between(stage_fd, staged, dir_fd, destination)
            except (OSError, source.PromptError):
                retained.append(str(stage.path / staged))
        if retained:
            raise source.PromptError(f"could not restore {leaf}; retained at {', '.join(retained)}") from exc
        raise
    finally:
        try:
            if replacement is not None:
                try:
                    current = os.stat("replacement", dir_fd=stage_fd, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    if source._same_inode(replacement, current):
                        os.unlink("replacement", dir_fd=stage_fd)
            if not os.listdir(stage_fd):
                source._revalidate(stage, "desktop prompt staging directory")
                os.rmdir(stage_name, dir_fd=dir_fd)
        finally:
            os.close(stage_fd)


def sync(repo: Path, config: str | None, *, install: bool) -> None:
    prompts = Path(source.config_paths(config)["prompts_root"])
    inventory = {f"{name}.md": name for name in source._inventory(repo)}
    desired = {leaf: wrapper(repo, prompts, name) for leaf, name in inventory.items()} if install else {}
    link_names = inventory.keys() | LEGACY_NAMES
    if install:
        prompts.mkdir(mode=0o700, exist_ok=True)
    elif not os.path.lexists(prompts):
        return
    root = source._root_identity(prompts, "Codex prompts directory")
    dir_fd = source._open_root(root, "Codex prompts directory")
    try:
        fcntl.flock(dir_fd, fcntl.LOCK_EX)
        entries = os.listdir(dir_fd)
        candidates = {leaf for leaf in entries if leaf.endswith(".md")}
        for leaf in sorted(candidates | desired.keys()):
            target = desired.get(leaf)
            try:
                original = snapshot(dir_fd, leaf)
            except source.PromptError:
                if target is not None:
                    collision(leaf)
                continue
            if original is None:
                if target is not None:
                    mutate(root, dir_fd, leaf, None, target)
                    print(f"  + Installed desktop prompt: {leaf}")
                continue
            data, info = original
            owned = (
                leaf in link_names and owned_link(repo, prompts, leaf, data) if stat.S_ISLNK(info.st_mode)
                else source.NAME_RE.fullmatch(leaf[:-3]) and owned_bytes(repo, prompts, leaf[:-3], data)
            )
            if not owned:
                if target is not None:
                    collision(leaf)
                continue
            if stat.S_ISLNK(info.st_mode):
                backups = [name for name in entries if name.startswith(f"{leaf}.backup-")]
                if install and (target is None or backups):
                    if target is not None:
                        collision(leaf)
                    continue
                if backups:
                    present = [
                        (name, os.stat(name, dir_fd=dir_fd, follow_symlinks=False)) for name in backups
                    ]
                    backup = max(present, key=lambda item: (item[1].st_mtime_ns, item[0]))
                    try:
                        source._safe_regular_info(backup[1], backup[0])
                    except source.PromptError:
                        print(f"  ! Preserved {leaf}. Its newest backup is unsafe to restore: {backup[0]}")
                        continue
                    mutate(root, dir_fd, leaf, original, None, backup)
                    print(f"  + Restored prompt backup: {leaf}")
                    continue
            if target != data or stat.S_ISLNK(info.st_mode):
                mutate(root, dir_fd, leaf, original, target)
                print(f"  {'+ Updated' if target is not None else '- Removed'} desktop prompt: {leaf}")
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def collision(leaf: str) -> None:
    print(f"  ! Preserved existing desktop prompt: {leaf}. The picker ignores symlinks.")
    print(f"    Use `$dinostack-codex workflow {leaf[:-3]}` for DinoStack's workflow.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("install", "uninstall"))
    parser.add_argument("--repo", required=True)
    parser.add_argument("--config-dir")
    args = parser.parse_args()
    try:
        sync(source._repo(args.repo), args.config_dir, install=args.action == "install")
    except KeyboardInterrupt:
        print("Desktop prompt update interrupted.", file=sys.stderr)
        return 130
    except (source.PromptError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
