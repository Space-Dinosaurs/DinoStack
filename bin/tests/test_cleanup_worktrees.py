#!/usr/bin/env python3
"""
Purpose: pytest suite for bin/ds-cleanup-worktrees. Builds synthetic git
         repositories (with a real bare `origin` remote) in tmp_path and
         drives the CLI end-to-end via subprocess, covering the round-2
         rewrite: the removal predicate delegated to `worktree_model.
         disposition_for` (never a second copy of evidence semantics), the
         self-worktree and age-floor safety guards, the gitignored-content
         guard, `--count-only`, and the dry-run/degraded mode-string
         composition bug class documented in this repo's MEMORY.md
         ("Reporting fields are a separate axis from behavior" -
         bin/ds-branch-prune shipped a bug printing mode=live during a
         dry run).

         Every scenario passes `--min-age-hours 0` UNLESS it is
         specifically exercising the age floor - every worktree this suite
         creates is freshly minted (mtime = now), so the real default
         (24h) would otherwise mask every other gate under test.

Public API: none (test module; invoked via `python3 -m pytest`).

Upstream deps: bin/ds-cleanup-worktrees (module under test, invoked as a
               subprocess CLI); real `git` CLI (subprocess, incl.
               `git worktree add/lock/prune`). No REAL `gh` invocation in
               any scenario - every scenario either runs with `--no-gh`
               (no network/auth dependency at all) or, for the
               `--archive-unproven` scenarios that now require gh evidence
               to run (round 6), against a `_fake_gh_dir`-generated stub
               `gh` executable prepended onto PATH (a tiny bash script
               answering `gh auth status`/`gh pr view` locally) - never
               real `gh` binary, network, or auth state.

Downstream consumers: CI (`python3 -m pytest bin/tests/ -q`, auto-collected
                      per `.github/workflows/bin-tests.yml`).

Failure modes: each scenario builds its own isolated tmp_path repo/origin
               pair; no real DinoStack checkout, worktree, or branch state
               is ever touched by this file.

Performance: each scenario performs a handful of real `git` subprocess
             calls (init, bare-clone remote, worktree add/lock/prune) plus
             one `ds-cleanup-worktrees` subprocess invocation. Sub-second per
             test.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "ds-cleanup-worktrees"

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import importlib.machinery as _ilm  # noqa: E402
import importlib.util as _ilu  # noqa: E402

_loader = _ilm.SourceFileLoader("ds_cleanup_worktrees", str(SCRIPT))
_spec = _ilu.spec_from_loader("ds_cleanup_worktrees", _loader)
ds_cleanup_worktrees = _ilu.module_from_spec(_spec)  # type: ignore[arg-type]
_loader.exec_module(ds_cleanup_worktrees)

import worktree_model  # noqa: E402 - DS-196: needed directly for the
# in-process mutation scenarios below (monkeypatching _EVIDENCE_CHECKS_LENIENT
# entries and building WorktreeEntry literals), which the module-level
# `ds_cleanup_worktrees` re-export set above does not carry.


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path_factory, monkeypatch):
    """Archives and the manifest live under ~/.agentic/worktree-archive/;
    every test, in-process or subprocess, gets a scratch HOME."""
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))


def archive_dir_for(repo: Path) -> Path:
    return Path(os.environ["HOME"]) / ".agentic" / "worktree-archive" / Path(repo).name


# --------------------------------------------------------------------------
# git helpers
# --------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"git {args} failed: {proc.stderr}\n{proc.stdout}"
    return proc


def init_repo_with_origin(tmp_path: Path, name: str = "repo") -> tuple:
    """Returns (repo_path, origin_path). `repo` has a real bare `origin`
    remote and one commit on `main`, pushed."""
    origin = tmp_path / f"{name}-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)

    repo = tmp_path / name
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "spec@example.com")
    _git(repo, "config", "user.name", "spec")
    (repo / "README.md").write_text("init\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    _git(repo, "remote", "add", "origin", str(origin))
    _git(repo, "push", "-q", "-u", "origin", "main")
    return repo, origin


def commit_gitignore_on_main(repo: Path, pattern: str) -> None:
    """Commits a `.gitignore` containing `pattern` directly onto `repo`'s
    checked-out `main` branch and pushes it, BEFORE any worktree branch is
    created from it - so a worktree branched afterward inherits the
    ignore rule with ZERO unique commits of its own (preserving the
    ancestor-of-base / zero-unique-commits precondition other scenarios in
    this file rely on)."""
    (repo / ".gitignore").write_text(pattern)
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-q", "-m", "add gitignore")
    _git(repo, "push", "-q", "origin", "main")


def add_worktree(repo: Path, rel_path: str, branch: str, *, push: bool = False) -> Path:
    """Creates a new branch + worktree at <repo>/<rel_path>. When `push` is
    True, pushes the branch to origin (so ls-remote resolves "pushed")."""
    wt_path = repo / rel_path
    wt_path.parent.mkdir(parents=True, exist_ok=True)
    _git(repo, "worktree", "add", str(wt_path), "-b", branch)
    if push:
        _git(repo, "push", "-q", "-u", "origin", branch)
    return wt_path


def run_reap(
    repo: Path,
    *,
    dry_run: bool = True,
    no_gh: bool = True,
    base: str = "main",
    min_age_hours: str = "0",
    activity_window_hours: str = "0",
    extra=None,
    cwd: Path = None,
    gh_dir: Path = None,
    git_dir: Path = None,
):
    """`gh_dir`, when given, is prepended onto PATH (round-6: `gh_dir` is
    normally the output of `_fake_gh_dir` below) so `_gh_available()`
    resolves a real, present, authenticated `gh` without any actual
    network/API dependency - required for any `--archive-unproven`
    scenario now that it refuses to run in degraded gh mode (Skeptic
    Major 2). `git_dir`, when given (normally the output of
    `_fake_git_dir_remove_fails` below), is prepended ahead of `gh_dir` so a
    stub `git` that intercepts only `git worktree remove` (passing every
    other invocation through to the real binary) can force a removal
    failure deterministically.

    `activity_window_hours` (DS-196) defaults to `"0"`, mirroring
    `min_age_hours`'s own default: every worktree this suite creates is
    freshly minted (files touched seconds ago), so the real 3.0h default
    would otherwise mask every other gate under test, exactly like the
    age floor's own rationale above. Pass `None` to omit the flag entirely
    (falls back to the CLI's own 3.0 default) for scenarios that
    specifically exercise the activity gate itself."""
    cmd = [sys.executable, str(SCRIPT), "--repo", str(repo), "--base", base, "--explain"]
    if dry_run:
        cmd.append("--dry-run")
    if no_gh:
        cmd.append("--no-gh")
    if min_age_hours is not None:
        cmd += ["--min-age-hours", min_age_hours]
    if activity_window_hours is not None:
        cmd += ["--activity-window-hours", activity_window_hours]
    if extra:
        cmd += extra
    env = None
    prepend_dirs = [d for d in (git_dir, gh_dir) if d is not None]
    if prepend_dirs:
        env = dict(os.environ)
        prefix = os.pathsep.join(str(d) for d in prepend_dirs)
        env["PATH"] = f"{prefix}{os.pathsep}{env.get('PATH', '')}"
    return subprocess.run(cmd, capture_output=True, text=True, cwd=str(cwd) if cwd else None, env=env)


def _fake_gh_dir(tmp_path: Path, *, pr_state: str = "", pr_list_fails: bool = False) -> Path:
    """Round-6 (extended by round-N): a directory containing a stub `gh`
    executable answering `gh auth status` with success and `gh pr list
    --head <branch> --state all --json number,state` (NO `--limit` - the
    round-N Major fix removed it from the real script; see `_pr_state`'s
    docstring for why) per `pr_list_fails`/`pr_state`:

      - `pr_list_fails=True`: the `pr list` invocation exits nonzero (a
        stderr message, no stdout) - simulates a transient query failure
        (rate limit, auth hiccup, network blip) that is DISTINCT from "no
        PR exists" - see `_pr_state`'s own docstring for why this must
        never be collapsed into a `pr_state="NONE"` reading. `gh auth
        status` still succeeds, matching the real-world shape of the bug:
        the PROCESS-level gh-availability gate cannot see this, only a
        PER-ENTRY query can fail this way.
      - `pr_state` non-empty: returns a single-row JSON array
        `[{"number": 1, "state": "<pr_state>"}]`, matching a real `gh pr
        list` for a branch with exactly one PR in that state.
      - `pr_state` empty (default) and `pr_list_fails=False`: returns `[]`,
        matching a real `gh pr list` for a branch with no PR at all.

    Zero real network/API dependency in any case - used only by scenarios
    that need `--archive-unproven` to actually run, since it refuses in
    degraded gh mode (see `--archive-unproven requires PR evidence`).

    For a MULTI-row response (more than one PR on the same head branch),
    use `_fake_gh_dir_multi_pr` below instead."""
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    if pr_list_fails:
        pr_list_body = 'echo "gh: API rate limit exceeded" >&2; exit 1'
    elif pr_state:
        pr_list_body = f"echo '[{{\"number\": 1, \"state\": \"{pr_state}\"}}]'; exit 0"
    else:
        pr_list_body = "echo '[]'; exit 0"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = "auth" ] && [ "$2" = "status" ]; then exit 0; fi\n'
        f'if [ "$1" = "pr" ] && [ "$2" = "list" ]; then {pr_list_body}; fi\n'
        "exit 1\n"
    )
    gh.chmod(0o755)
    return bin_dir


def _fake_gh_dir_multi_pr(tmp_path: Path, rows) -> Path:
    """Round-N Major regression coverage: a stub `gh` returning MULTIPLE
    rows for a single `gh pr list --head <branch> --state all --json
    number,state` call, in the EXACT order given by `rows` (a list of
    `(number, state)` tuples) - mirroring a real `gh pr list`'s own
    CREATED_AT DESC ordering, where the caller controls which row is
    "newest" by list position. This is the fixture that pins the fix: the
    tool under test must select `OPEN` from anywhere in this list, never
    merely `rows[0]`.

    Also asserts the REAL script's argv contains no `--limit` - a stub
    honoring a `--limit N` the real command still (incorrectly) passed
    would silently truncate `rows` before this fixture's multi-row
    property could ever matter, masking a regression of the `--limit 1`
    removal itself. The stub does this by ignoring any `--limit` flag
    entirely (always returns the full `rows` list) - a real `gh` would
    NOT ignore `--limit`, so this fixture's own end-to-end test would
    still catch a caller that reintroduces `--limit 1` (a truncated
    single-row array would no longer contain a later-listed OPEN row that
    an untruncated call requires for the assertion to hold, in the
    `[{CLOSED},{OPEN}]`/`[{MERGED},{OPEN}]` orderings this fixture is used
    to build)."""
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    payload = "[" + ", ".join(f'{{"number": {n}, "state": "{s}"}}' for n, s in rows) + "]"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = "auth" ] && [ "$2" = "status" ]; then exit 0; fi\n'
        f"if [ \"$1\" = \"pr\" ] && [ \"$2\" = \"list\" ]; then echo '{payload}'; exit 0; fi\n"
        "exit 1\n"
    )
    gh.chmod(0o755)
    return bin_dir


def _fake_git_dir_remove_fails(tmp_path: Path) -> Path:
    """Round-N Minor (a) regression coverage: a directory containing a stub
    `git` that intercepts ONLY a `worktree remove` invocation (anywhere in
    its argv, so it matches regardless of a preceding `-C <repo>`) and
    fails it deterministically, passing every other invocation through to
    the REAL `git` binary (resolved once, at generation time, via
    `shutil.which` - so the stub's own `exec` call can never recurse into
    itself even though its directory is prepended onto PATH ahead of the
    real `git`). It also refuses `worktree move`, so removal takes the
    synchronous `git worktree remove` fallback instead of `_trash_remove`."""
    real_git = shutil.which("git")
    assert real_git, "real `git` must be on PATH to build this stub"
    bin_dir = tmp_path / "fakegitbin"
    bin_dir.mkdir(exist_ok=True)
    git_stub = bin_dir / "git"
    git_stub.write_text(
        "#!/usr/bin/env bash\n"
        'args=("$@")\n'
        'for i in "${!args[@]}"; do\n'
        '  if [ "${args[$i]}" = "worktree" ] && [ "${args[$((i+1))]}" = "remove" ]; then\n'
        '    echo "fatal: simulated worktree remove failure" >&2\n'
        "    exit 1\n"
        "  fi\n"
        '  if [ "${args[$i]}" = "worktree" ] && [ "${args[$((i+1))]}" = "move" ]; then\n'
        '    echo "fatal: simulated worktree move refusal" >&2\n'
        "    exit 128\n"
        "  fi\n"
        "done\n"
        f'exec "{real_git}" "$@"\n'
    )
    git_stub.chmod(0o755)
    return bin_dir


def outcomes(stdout: str) -> dict:
    """Maps worktree path -> outcome string from the --explain block."""
    result = {}
    in_explain = False
    for line in stdout.splitlines():
        if line.strip() == "-- per-entry --":
            in_explain = True
            continue
        if in_explain and "] branch=" in line:
            path = line.split(" [", 1)[0]
            result[path] = line.split(": ", 1)[1].strip()
    return result


def summary_line(stdout: str) -> str:
    for line in stdout.splitlines():
        if line.startswith("ds-cleanup-worktrees:"):
            return line
    return ""


def bucket_counts(line: str) -> dict:
    """Parses `key=value` pairs out of a summary line into a dict of ints,
    skipping the non-numeric `base=`/`mode=` fields (mode can itself
    contain `=`-free commas/parens, so only fields matching `key=<digits>`
    are kept)."""
    counts = {}
    for tok in line.split():
        if "=" not in tok:
            continue
        key, _, val = tok.partition("=")
        if val.isdigit():
            counts[key] = int(val)
    return counts


def worktree_paths(repo: Path) -> set:
    proc = _git(repo, "worktree", "list", "--porcelain")
    paths = set()
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            paths.add(line[len("worktree ") :])
    return paths


# --------------------------------------------------------------------------
# 1. Branch never pushed to origin WITH unique commits -> SKIP_UNPROVEN,
#    never REMOVE (round-2 Major 1: v1's bespoke "branch-gone-from-origin"
#    leg alone is no longer sufficient - the shared normative
#    disposition_for maps ls_remote_status="not_pushed" to a terminal SKIP,
#    never ELIGIBLE, and this tool no longer shadows that with a second,
#    more permissive copy of the semantics).
# --------------------------------------------------------------------------


def test_unpushed_branch_with_unique_commits_is_unproven(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-1", "worktree-agent-1", push=False)
    (wt / "extra.txt").write_text("diverging local work - never pushed anywhere\n")
    _git(wt, "add", "extra.txt")
    _git(wt, "commit", "-q", "-m", "unpushed extra commit")

    # no_gh=False so `git ls-remote` genuinely runs and resolves
    # "not_pushed" -> SKIP_NOT_PUSHED specifically (a --no-gh run
    # correctly degrades this same leg to "not_checked" -> the more
    # generic SKIP_AMBIGUOUS_NO_PR fallback instead - both are SKIP_UNPROVEN
    # on display, but this scenario is testing the ls-remote leg itself).
    # gh_dir pins the PR-state leg to a deterministic, genuine "no PR"
    # answer (round-N fix): without it, this scenario's outcome depends on
    # whether the machine running the suite happens to have a real,
    # authenticated `gh` on PATH - and, if so, on that `gh pr list` call
    # failing (this is not a real GitHub repo) now correctly resolving to
    # `SKIP_PR_QUERY_ERROR` rather than being silently swallowed as before.
    proc = run_reap(repo, dry_run=False, no_gh=False, gh_dir=_fake_gh_dir(tmp_path))
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_NOT_PUSHED)"
    # Never removed - the branch's sole copy of this work is this worktree.
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 1b. Same unpushed-with-unique-commits scenario, but genuinely offline
#     (--no-gh) - the ls-remote leg degrades to "not_checked" rather than
#     being queried, so the fallback is the more generic
#     SKIP_AMBIGUOUS_NO_PR - still SKIP_UNPROVEN on display, never REMOVE.
#     Pins round-2 Major 4's "--no-gh must suppress ls-remote too".
# --------------------------------------------------------------------------


def test_unpushed_branch_with_unique_commits_is_unproven_offline(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-1c", "worktree-agent-1c", push=False)
    (wt / "extra.txt").write_text("diverging local work - never pushed anywhere\n")
    _git(wt, "add", "extra.txt")
    _git(wt, "commit", "-q", "-m", "unpushed extra commit")

    proc = run_reap(repo, dry_run=False, no_gh=True)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_AMBIGUOUS_NO_PR)"
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 2. Branch never pushed but ZERO unique commits (identical to base) ->
#    REMOVE via ancestor-of-base. This is the trivially-safe case: the
#    branch carries no content base doesn't already have, so removing the
#    WORKTREE (never the branch itself) cannot lose anything.
# --------------------------------------------------------------------------


def test_unpushed_branch_zero_unique_commits_removed_via_ancestor(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-1b", "worktree-agent-1b", push=False)
    # No commits added - the branch tip is exactly `main`'s tip.

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)"
    assert str(wt) not in worktree_paths(repo)


# --------------------------------------------------------------------------
# 3. Branch pushed AND ancestor of base -> REMOVE via ancestor-of-base.
# --------------------------------------------------------------------------


def test_pushed_ancestor_branch_removed_via_ancestor_of_base(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-2", "feature/already-merged", push=True)
    # No new commits on the branch - it is exactly `main`'s tip, i.e. an
    # ancestor of base by construction.

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)"
    assert str(wt) not in worktree_paths(repo)


# --------------------------------------------------------------------------
# 4. Dirty worktree -> SKIP_DIRTY, regardless of otherwise-resolvable
#    branch state. Never removed under any circumstance.
# --------------------------------------------------------------------------


def test_dirty_worktree_never_removed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-3", "worktree-agent-3", push=False)
    (wt / "uncommitted.txt").write_text("dirty\n")

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_DIRTY"
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 5. Locked worktree whose directory still exists -> SKIP_LOCKED, never
#    unlocked or force-removed (the harness-lock guardrail).
# --------------------------------------------------------------------------


def test_locked_worktree_with_directory_never_removed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-4", "worktree-agent-4", push=False)
    _git(repo, "worktree", "lock", str(wt))

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_LOCKED"
    assert str(wt) in worktree_paths(repo)

    # Confirm it is still genuinely locked afterward - this tool must never
    # call `git worktree unlock` on a directory that still exists.
    list_proc = _git(repo, "worktree", "list", "--porcelain")
    assert "locked" in list_proc.stdout


# --------------------------------------------------------------------------
# 6. Locked worktree whose directory is already gone -> SKIP_MISSING_LOCKED
#    on a dry run, and reclaimed (unlocked + pruned) on a real run - the
#    ONLY case the guardrail permits an unlock.
# --------------------------------------------------------------------------


def test_locked_but_directory_missing_is_reclaimed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-5", "worktree-agent-5", push=False)
    _git(repo, "worktree", "lock", str(wt))
    shutil.rmtree(wt)

    dry_proc = run_reap(repo, dry_run=True)
    assert dry_proc.returncode == 0, dry_proc.stderr
    dry_result = outcomes(dry_proc.stdout)
    assert dry_result[str(wt)] == "SKIP_MISSING_LOCKED"
    # A dry run must not have unlocked or pruned anything.
    assert str(wt) in worktree_paths(repo)
    # pruned-admin is 0 under --dry-run (round-2 Minor c: it reports an
    # ACTION TAKEN, never a candidate count) even though a missing-locked
    # entry is present.
    assert "pruned-admin=0" in summary_line(dry_proc.stdout)

    real_proc = run_reap(repo, dry_run=False)
    assert real_proc.returncode == 0, real_proc.stderr
    assert str(wt) not in worktree_paths(repo)
    assert "pruned-admin=1" in summary_line(real_proc.stdout)


# --------------------------------------------------------------------------
# 7. evals/.worktrees/* is always UNMANAGED and never removed, even with
#    an otherwise fully-resolvable branch (repo decision #203 pin).
# --------------------------------------------------------------------------


def test_evals_worktrees_never_removed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, "evals/.worktrees/wt-1", "wt-1", push=False)

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNMANAGED"
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 8. --dry-run removes nothing, even for an eligible worktree.
# --------------------------------------------------------------------------


def test_dry_run_removes_nothing(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-7", "worktree-agent-7", push=False)

    proc = run_reap(repo, dry_run=True)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)"
    # Still present - the outcome table shows what WOULD happen, not what did.
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 9. Mode-string composition: dry-run AND degraded are independent axes
#    that must both be visible when both hold - the exact bug class
#    ds-branch-prune shipped once (printing bare "mode=live" during a dry
#    run). --no-gh is default in this suite's run_reap helper, so any
#    dry-run invocation must show BOTH "degraded" and "dry-run".
# --------------------------------------------------------------------------


def test_mode_string_composes_both_axes(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    add_worktree(repo, ".claude/worktrees/agent-8", "worktree-agent-8", push=False)

    proc = run_reap(repo, dry_run=True, no_gh=True)
    assert proc.returncode == 0, proc.stderr
    line = summary_line(proc.stdout)
    assert "mode=degraded (gh unavailable), dry-run" in line, line


# --------------------------------------------------------------------------
# 10. CONDUCTOR_CREATED classification (.agentic/worktrees/) resolves via
#     the same predicate as ISOLATION.
# --------------------------------------------------------------------------


def test_conductor_created_worktree_removed_same_predicate(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".agentic/worktrees/some-feature", "feature/some-feature", push=False)

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)"
    assert str(wt) not in worktree_paths(repo)


# --------------------------------------------------------------------------
# 11. --repo pointing to a non-git directory is a usage error (exit 1),
#     never a silent no-op.
# --------------------------------------------------------------------------


def test_non_git_repo_is_usage_error(tmp_path):
    not_a_repo = tmp_path / "plain-dir"
    not_a_repo.mkdir()
    proc = run_reap(not_a_repo, dry_run=True)
    assert proc.returncode == 1
    assert "not a git repository" in proc.stderr


# --------------------------------------------------------------------------
# 12. (round-2 Major 2a) Self-worktree guard: invoking the tool with cwd
#     INSIDE a worktree that is otherwise trivially REMOVE-eligible must
#     never remove it. This is the exact incident a v1 dry run reproduced -
#     the tool flagged its own live worktree as REMOVE.
# --------------------------------------------------------------------------


def test_self_worktree_never_removed_even_when_otherwise_eligible(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-self", "worktree-agent-self", push=False)
    # Zero unique commits - otherwise ancestor-of-base REMOVE-eligible, per
    # scenario 2 above. Invoked with cwd INSIDE the worktree itself.

    proc = run_reap(repo, dry_run=False, cwd=wt)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_SELF"
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 13. (round-2 Major 2b; UPDATED by DS-245) Age floor: a worktree younger
#     than --min-age-hours is never removed regardless of how
#     otherwise-eligible it is. Default run_reap() passes --min-age-hours 0
#     (bypassing the floor for every OTHER scenario in this file); this
#     scenario asserts the floor itself using a non-zero threshold against a
#     freshly-created (mtime = now) worktree.
#
#     DS-245 re-pins this test onto EXPLICIT-SUPPLY semantics rather than
#     onto a 24h argparse default. The gate did not move relative to the
#     gates after it - it is still gate 5, still ahead of activity/dirty/
#     evidence - what changed is that it applies ONLY when a caller supplies
#     it. The third leg below (flag OMITTED) is the new contract: creation
#     age gates nothing at all on an operator-invoked run. Named reddening
#     mutation, EXECUTED: restore `default=24.0` on the `--min-age-hours`
#     argparse entry - the omitted-flag leg then resolves SKIP_TOO_YOUNG.
# --------------------------------------------------------------------------


def test_age_floor_blocks_a_young_otherwise_eligible_worktree(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-young", "worktree-agent-young", push=False)
    # Zero unique commits - otherwise ancestor-of-base REMOVE-eligible.

    proc = run_reap(repo, dry_run=False, min_age_hours="24")
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_TOO_YOUNG"
    assert str(wt) in worktree_paths(repo)

    # DS-245: the SAME freshly-created worktree, with the flag OMITTED
    # entirely (run_reap's `min_age_hours=None` drops the argument rather
    # than passing 0), resolves REMOVE. Dry-run so the two existing legs
    # below are left operating on exactly the fixture they always did.
    # `--archive-unproven` is NOT passed, so nothing implies the fallback.
    proc_omitted = run_reap(repo, dry_run=True, min_age_hours=None)
    assert proc_omitted.returncode == 0, proc_omitted.stderr
    result_omitted = outcomes(proc_omitted.stdout)
    assert result_omitted[str(wt)] == "REMOVE (ancestor-of-base)", result_omitted
    assert "skipped-too-young=0" in summary_line(proc_omitted.stdout)
    assert str(wt) in worktree_paths(repo)

    # An explicit --min-age-hours 0 on the SAME (now slightly older, but
    # still well under 24h) worktree clears the floor and resolves REMOVE -
    # proving this is genuinely the age gate and not a permanent block.
    proc2 = run_reap(repo, dry_run=False, min_age_hours="0")
    assert proc2.returncode == 0, proc2.stderr
    result2 = outcomes(proc2.stdout)
    assert result2[str(wt)] == "REMOVE (ancestor-of-base)"


# --------------------------------------------------------------------------
# 14. (round-3 operator decision) DEFAULT mode is now a PROTECTED DENYLIST:
#     `.agentic/**` blocks removal (SKIP_PROTECTED_CONTENT), even though
#     `git status --porcelain` (no --ignored flag) reports the worktree as
#     CLEAN. Reproduces the exact empirical finding: a worktree holding
#     only a gitignored `.agentic/plan.md` would otherwise be silently
#     destroyed by a non-force `git worktree remove` - the highest-value
#     entry in the protected set, per the operator decision.
# --------------------------------------------------------------------------


def test_agentic_directory_content_blocks_removal_by_default(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-ignored", "worktree-agent-ignored", push=False)
    # Zero unique commits beyond the .gitignore already on `main` -
    # otherwise ancestor-of-base REMOVE-eligible, isolating this scenario
    # to the protected-content gate alone.
    (wt / ".agentic").mkdir()
    (wt / ".agentic" / "plan.md").write_text("irreplaceable session plan\n")

    # Precondition proving the hazard: plain `git status --porcelain`
    # reports this worktree as CLEAN despite the irreplaceable content.
    plain_status = subprocess.run(
        ["git", "-C", str(wt), "status", "--porcelain"], capture_output=True, text=True
    )
    assert plain_status.stdout.strip() == "", "precondition: plain porcelain must show clean despite ignored content"

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_PROTECTED_CONTENT")
    assert ".agentic/" in result[str(wt)]
    assert str(wt) in worktree_paths(repo)
    assert (wt / ".agentic" / "plan.md").exists(), "the irreplaceable file must survive"


# --------------------------------------------------------------------------
# 14b. Same fixture, nested individually-ignored file (not a wholesale
#      directory ignore) - proves the `.agentic` prefix match catches a
#      nested path too, not only the collapsed directory-form entry.
# --------------------------------------------------------------------------


def test_agentic_nested_file_blocks_removal_by_default(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    # Only files INSIDE .agentic/ are ignored (not the directory itself),
    # so `git status --ignored=matching` reports the individual nested
    # path rather than a collapsed `.agentic/` entry.
    commit_gitignore_on_main(repo, ".agentic/*\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-nested", "worktree-agent-nested", push=False)
    (wt / ".agentic").mkdir()
    (wt / ".agentic" / "plan.md").write_text("irreplaceable session plan\n")

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_PROTECTED_CONTENT")
    assert ".agentic/plan.md" in result[str(wt)]
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 14c. `docs/planning/**` and `.env*`/`*.local` are also protected.
# --------------------------------------------------------------------------


def test_docs_planning_content_blocks_removal_by_default(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "docs/planning/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-planning", "worktree-agent-planning", push=False)
    (wt / "docs" / "planning").mkdir(parents=True)
    (wt / "docs" / "planning" / "roadmap.md").write_text("plan\n")

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_PROTECTED_CONTENT")
    assert str(wt) in worktree_paths(repo)


@pytest.mark.parametrize("extra", [[], ["--strict-ignored"]])
def test_empty_docs_planning_dir_does_not_block_removal(tmp_path, extra):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "docs/planning/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-planning", "worktree-agent-planning", push=False)
    (wt / "docs" / "planning" / "sub").mkdir(parents=True)

    proc = run_reap(repo, dry_run=False, extra=extra)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)"
    assert str(wt) not in worktree_paths(repo)


def test_env_and_local_files_block_removal_by_default(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".env*\n*.local\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-secrets", "worktree-agent-secrets", push=False)
    (wt / ".env.local").write_text("SECRET=1\n")

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_PROTECTED_CONTENT")
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 14d. (round-4 operator correction) The rule INSIDE `.agentic/` is
#      INVERTED relative to everywhere else: protected by default, EXCEPT
#      a named disposable set (routine telemetry, generated adapter
#      sub-dirs, cache dirs). `events.jsonl`-only content is the exact
#      case that drove round 3's `removed=0` measurement (this repo
#      dogfoods its own methodology, so every worktree accumulates it) -
#      it must now be disposable, not blocking.
# --------------------------------------------------------------------------


def test_agentic_events_jsonl_only_is_disposable_by_default(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-telemetry", "worktree-agent-telemetry", push=False)
    (wt / ".agentic").mkdir()
    (wt / ".agentic" / "events.jsonl").write_text('{"event": "test"}\n')

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)"
    assert str(wt) not in worktree_paths(repo)


@pytest.mark.parametrize(
    "rel_path,content",
    [
        (".agentic/wrap/lock", "lock\n"),
        (".agentic/codex-prompt-generation/scratch.txt", "scratch\n"),
        (".agentic/hud/worker-1.json", "{}\n"),
        (".agentic/tracker-states.json", "{}\n"),
        (".agentic/.skill-candidate-tally.json", "{}\n"),
        (".agentic/worktree-cleanup-skips.jsonl", '{"skip": true}\n'),
        (".agentic/some-other-log.jsonl", '{"line": 1}\n'),
        # DS-259: machine-written hook/agent state, one case per new entry.
        (".agentic/context.d/x.md", "shard\n"),
        (".agentic/session-log/dev.jsonl", '{"line": 1}\n'),
        (".agentic/.ticket-scan-x.json", "{}\n"),
        (".agentic/.nested-worktree-spawn-x.json", "{}\n"),
        (".agentic/.telemetry-health.json", "{}\n"),
        (".agentic/.turn-shape-guard-fire-count", "1\n"),
        (".agentic/.abdication-guard-fire-count-x", "1\n"),
        (".agentic/.capture-gap-last-sweep", "2026-09-24T00:00:00Z\n"),
        (".agentic/.capture-gap-surfaced", "x\n"),
        (".agentic/.last-architect-spawn", "x\n"),
        (".agentic/.skill-candidate-cursor", "0\n"),
        (".agentic/.skill-candidates-in-session", "x\n"),
        (".agentic/.ticket-batch-x.json", "{}\n"),
        (".agentic/.ticket-batch-grant-x.json", "{}\n"),
        (".agentic/.conductor-overreach-fired-x", "1\n"),
        (".agentic/.manifest-not-found-warned", "1\n"),
        (".agentic/.manifest-not-found-warned-x", "1\n"),
        (".agentic/.meta-divergence-last-sweep", "2026-09-24T00:00:00Z\n"),
        (".agentic/.skill-candidates-last-sweep", "2026-09-24T00:00:00Z\n"),
        (".agentic/context.md", "# Session Context\n\n---\n\n## Session Activity\n<!-- agentic:derived-activity-region v1 -->\n"),
        (".agentic/skeptic-round-x.json", "{}\n"),
        (".agentic/skeptic-tuid-index.json", "{}\n"),
        (".agentic/skeptic-tuid-index.json.lock", ""),
        (".agentic/deferred-work.jsonl.lock", ""),
    ],
)
def test_agentic_disposable_set_does_not_block_removal(tmp_path, rel_path, content):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-disposable", "worktree-agent-disposable", push=False)
    dest = wt / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content)

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)", f"{rel_path} should be disposable: {result[str(wt)]}"
    assert str(wt) not in worktree_paths(repo)


@pytest.mark.parametrize(
    "rel_path,content",
    [
        (".agentic/plan.md", "plan\n"),
        (".agentic/plans/roadmap.md", "plan\n"),
        (".agentic/learnings.md", "learnings\n"),
        (".agentic/decisions.md", "decisions\n"),
        (".agentic/qa.md", "qa\n"),
        (".agentic/findings-2026.md", "findings\n"),
        (".agentic/memory.md", "memory\n"),
        (".agentic/_wrap.md", "wrap\n"),
        (".agentic/tracker.yml", "tracker: {}\n"),
        (".agentic/branch-archive/notes.txt", "archive\n"),
        # Fail-safe default: an UNANTICIPATED new file under .agentic/ that
        # matches neither the disposable nor an explicitly-named protected
        # pattern must still block - this is the whole point of the
        # inverted-inside-.agentic polarity (a new file blocks, never
        # silently vanishes).
        (".agentic/some-brand-new-thing.txt", "unanticipated\n"),
        # DS-259: authored scratch agents invent, and a stray nested tree.
        (".agentic/pr-body-ds207.md", "body\n"),
        (".agentic/wait-ci-828.sh", "#!/bin/sh\n"),
        (".agentic/qa253/s4_repo1/f", "qa\n"),
        (".agentic/.agentic/events.jsonl", '{"line": 1}\n'),
        # An unmarked context.md is /wrap notes or a failed migration's
        # only surviving copy, not the derived rollup.
        pytest.param(".agentic/context.md", "# Session Context\n\n## Last session\nnotes\n", id="unmarked-context-md"),
        # DS-259: a top-level file pattern never matches a collapsed
        # directory of the same name (git reports `!! .agentic/<name>/`).
        (".agentic/context.md/x", "x\n"),
        (".agentic/.ticket-scan-x.json/x", "x\n"),
        (".agentic/skeptic-tuid-index.json.lock/x", "x\n"),
        (".agentic/wrap.lock/x", "x\n"),
    ],
)
def test_agentic_protected_set_still_blocks_removal(tmp_path, rel_path, content):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-protected", "worktree-agent-protected", push=False)
    dest = wt / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content)

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_PROTECTED_CONTENT"), f"{rel_path} should still block: {result[str(wt)]}"
    assert str(wt) in worktree_paths(repo)


def test_agentic_toplevel_patterns_are_anchored_to_toplevel_files():
    """DS-259: top-level patterns match only a file directly under
    `.agentic/`; the same name as a collapsed directory, or nested deeper,
    stays protected."""
    protected = ds_cleanup_worktrees._is_protected_ignored_path
    assert protected(".agentic/.telemetry-health.json") is False
    assert protected(".agentic/context.md") is True
    assert protected(".agentic/context.md/") is True
    assert protected(".agentic/unknown.lock") is True
    assert protected(".agentic/ds-226/context.md") is True
    assert protected(".agentic/plans/.telemetry-health.json") is True
    assert protected(".agentic/x/skeptic-tuid-index.json.lock") is True
    assert protected(".agentic/wrap.lock/") is True


def test_committed_session_log_carve_out_is_dirty_not_removed(tmp_path):
    """DS-259: in a repo that commits `session-log/` via the
    `!/.agentic/session-log/` carve-out, the log is untracked (`??`), so the
    worktree is SKIP_DIRTY and the disposable predicate never sees it."""
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "/.agentic/*\n!/.agentic/session-log/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-sessionlog", "worktree-agent-sessionlog", push=False)
    (wt / ".agentic" / "session-log").mkdir(parents=True)
    (wt / ".agentic" / "session-log" / "dev.jsonl").write_text('{"line": 1}\n')

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_DIRTY"
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 14e. (round-4) Telemetry salvage: `.agentic/events.jsonl` is copied into
#      the PRIMARY repo's `.agentic/reaped-telemetry/<branch>-<ts>.jsonl`
#      BEFORE the worktree is removed, and the copy is verified non-empty.
# --------------------------------------------------------------------------


def test_salvage_success_copies_telemetry_before_removal(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    branch = "worktree-agent-salvage-ok"
    wt = add_worktree(repo, ".claude/worktrees/agent-salvage-ok", branch, push=False)
    (wt / ".agentic").mkdir()
    payload = '{"event": "session-end", "tokens": 1234}\n'
    (wt / ".agentic" / "events.jsonl").write_text(payload)

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)"
    assert str(wt) not in worktree_paths(repo)

    salvage_dir = repo / ".agentic" / "reaped-telemetry"
    salvaged_files = sorted(salvage_dir.glob(f"{branch}-*.jsonl"))
    assert len(salvaged_files) == 1, f"expected exactly one salvaged file, found {salvaged_files}"
    assert salvaged_files[0].stat().st_size > 0
    assert salvaged_files[0].read_text() == payload
    assert "salvaged=1" in summary_line(proc.stdout)


def test_salvage_skipped_cleanly_under_dry_run_but_reported(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    branch = "worktree-agent-salvage-dry"
    wt = add_worktree(repo, ".claude/worktrees/agent-salvage-dry", branch, push=False)
    (wt / ".agentic").mkdir()
    (wt / ".agentic" / "events.jsonl").write_text('{"event": "x"}\n')

    proc = run_reap(repo, dry_run=True)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)"
    # Dry run: nothing actually salvaged or removed.
    assert str(wt) in worktree_paths(repo)
    assert not (repo / ".agentic" / "reaped-telemetry").exists()
    assert "salvaged=0" in summary_line(proc.stdout)
    assert "1 .agentic/events.jsonl file(s) would be salvaged" in proc.stdout


def test_reaped_telemetry_dir_is_covered_by_existing_gitignore(tmp_path):
    """Round-4 requirement: `.agentic/reaped-telemetry/` needs no new
    `.gitignore` carve-out - the existing `.agentic/*`-style umbrella
    already covers any new top-level entry under `.agentic/`."""
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    salvage_dir = repo / ".agentic" / "reaped-telemetry"
    salvage_dir.mkdir(parents=True)
    (salvage_dir / "some-branch-20260101T000000Z.jsonl").write_text('{"x": 1}\n')

    check = subprocess.run(
        ["git", "-C", str(repo), "check-ignore", "-q", str(salvage_dir / "some-branch-20260101T000000Z.jsonl")],
        capture_output=True,
        text=True,
    )
    assert check.returncode == 0, "reaped-telemetry content must already be covered by the existing .agentic ignore rule"


# --------------------------------------------------------------------------
# 14f. (round-4) Salvage FAILURE must block removal entirely - never a
#      silent deletion of the telemetry the salvage step was trying to
#      preserve. Forces a real failure (an unwritable destination
#      directory in the PRIMARY repo), not a mock.
# --------------------------------------------------------------------------


def test_salvage_failure_blocks_removal_and_reports(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    branch = "worktree-agent-salvage-fail"
    wt = add_worktree(repo, ".claude/worktrees/agent-salvage-fail", branch, push=False)
    (wt / ".agentic").mkdir()
    (wt / ".agentic" / "events.jsonl").write_text('{"event": "will-not-survive-a-bug"}\n')

    # Force the salvage destination to be uncreatable: make the PRIMARY
    # repo's own .agentic/ directory read-only so
    # mkdir(".agentic/reaped-telemetry") raises OSError.
    primary_agentic = repo / ".agentic"
    primary_agentic.mkdir(exist_ok=True)
    os.chmod(primary_agentic, 0o555)
    try:
        proc = run_reap(repo, dry_run=False)
        assert proc.returncode == 0, proc.stderr
        result = outcomes(proc.stdout)
        assert result[str(wt)].startswith("SKIP_PROTECTED_CONTENT"), result[str(wt)]
        assert "salvage-failed" in result[str(wt)]
        assert str(wt) in worktree_paths(repo), "a failed salvage must NEVER become a silent deletion"
        assert "WARNING: telemetry salvage failed" in proc.stderr
        assert "worktree NOT removed" in proc.stderr
    finally:
        os.chmod(primary_agentic, 0o755)


# --------------------------------------------------------------------------
# 15. (round-3 operator decision) DEFAULT mode treats generated adapter
#     output and the round-2 ephemeral set as DISPOSABLE - it does NOT
#     block removal, even though it would have under round-2's fail-safe
#     allowlist (`.kimi/skills/*/` is not a "build artifact" by name and
#     was exactly what drove round-2's `removed=0` measurement).
# --------------------------------------------------------------------------


def test_generated_adapter_output_does_not_block_removal_by_default(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".kimi/skills/*/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-adapter", "worktree-agent-adapter", push=False)
    (wt / ".kimi" / "skills" / "ds-brief").mkdir(parents=True)
    (wt / ".kimi" / "skills" / "ds-brief" / "SKILL.md").write_text("generated\n")

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)"
    assert str(wt) not in worktree_paths(repo)


def test_ephemeral_content_does_not_block_removal_by_default(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "node_modules/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-allowlisted", "worktree-agent-allowlisted", push=False)
    (wt / "node_modules").mkdir()
    (wt / "node_modules" / "some-package.js").write_text("// regenerable\n")

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (ancestor-of-base)"
    assert str(wt) not in worktree_paths(repo)


# --------------------------------------------------------------------------
# 15b. `--strict-ignored` restores the round-2 fail-safe-allowlist
#      behavior: the SAME generated-adapter-output fixture that is
#      disposable by default now blocks, because `.kimi/skills/*/` is not
#      on the ephemeral allowlist. Proves the escape hatch genuinely
#      preserves the old, more conservative polarity end-to-end.
# --------------------------------------------------------------------------


def test_strict_ignored_restores_round2_allowlist_behavior(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".kimi/skills/*/\nnode_modules/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-strict", "worktree-agent-strict", push=False)
    (wt / ".kimi" / "skills" / "ds-brief").mkdir(parents=True)
    (wt / ".kimi" / "skills" / "ds-brief" / "SKILL.md").write_text("generated\n")

    # Default mode: disposable, REMOVE-eligible.
    default_proc = run_reap(repo, dry_run=True)
    assert default_proc.returncode == 0, default_proc.stderr
    default_result = outcomes(default_proc.stdout)
    assert default_result[str(wt)] == "REMOVE (ancestor-of-base)"

    # --strict-ignored: NOT on the ephemeral allowlist -> blocks.
    strict_proc = run_reap(repo, dry_run=True, extra=["--strict-ignored"])
    assert strict_proc.returncode == 0, strict_proc.stderr
    strict_result = outcomes(strict_proc.stdout)
    assert strict_result[str(wt)].startswith("SKIP_PROTECTED_CONTENT")
    assert ".kimi/skills/ds-brief/" in strict_result[str(wt)]

    # --strict-ignored on an ephemeral-allowlisted path (node_modules/)
    # still resolves REMOVE - the escape hatch is the round-2 ALLOWLIST,
    # not a blanket block-everything-ignored mode.
    wt2 = add_worktree(repo, ".claude/worktrees/agent-strict-nm", "worktree-agent-strict-nm", push=False)
    (wt2 / "node_modules").mkdir()
    (wt2 / "node_modules" / "pkg.js").write_text("// regenerable\n")
    strict_nm_proc = run_reap(repo, dry_run=True, extra=["--strict-ignored"])
    assert strict_nm_proc.returncode == 0, strict_nm_proc.stderr
    strict_nm_result = outcomes(strict_nm_proc.stdout)
    assert strict_nm_result[str(wt2)] == "REMOVE (ancestor-of-base)"


# --------------------------------------------------------------------------
# 15c. (round-4 requirement: --strict-ignored semantics UNCHANGED) The
#      round-4 `.agentic/` disposable set is a DEFAULT-mode-only bypass -
#      under --strict-ignored, `.agentic/events.jsonl` still blocks
#      exactly like round 2 (it is not on the ephemeral allowlist).
# --------------------------------------------------------------------------


def test_strict_ignored_leaves_agentic_events_jsonl_blocking_unchanged(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-strict-agentic", "worktree-agent-strict-agentic", push=False)
    (wt / ".agentic").mkdir()
    (wt / ".agentic" / "events.jsonl").write_text('{"event": "x"}\n')

    # Default mode (round 4): events.jsonl-only content is disposable now.
    default_proc = run_reap(repo, dry_run=True)
    assert default_proc.returncode == 0, default_proc.stderr
    default_result = outcomes(default_proc.stdout)
    assert default_result[str(wt)] == "REMOVE (ancestor-of-base)"

    # --strict-ignored: unchanged from round 2 - blocks, since
    # .agentic/events.jsonl is not on the ephemeral allowlist.
    strict_proc = run_reap(repo, dry_run=True, extra=["--strict-ignored"])
    assert strict_proc.returncode == 0, strict_proc.stderr
    strict_result = outcomes(strict_proc.stdout)
    assert strict_result[str(wt)].startswith("SKIP_PROTECTED_CONTENT")
    assert ".agentic/events.jsonl" in strict_result[str(wt)]


# --------------------------------------------------------------------------
# 15d. `worktree_cleanup_strict_allowlist` in the PRIMARY checkout's
#      `.agentic/config.json` extends the `--strict-ignored` allowlist; the
#      protected denylist stays a floor beneath it, and a malformed key
#      fails closed to the built-in list.
# --------------------------------------------------------------------------


def _write_strict_allowlist(checkout: Path, value) -> None:
    (checkout / ".agentic").mkdir(exist_ok=True)
    text = value if isinstance(value, str) else json.dumps({"worktree_cleanup_strict_allowlist": value})
    (checkout / ".agentic" / "config.json").write_text(text)


def test_strict_allowlist_config_extends(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(
        repo, ".agentic/\n.turbo/\npkg/src/generated/*\npkg/out/exact.txt\nnext-env.d.ts\n"
    )
    wt = add_worktree(repo, ".claude/worktrees/agent-codegen", "worktree-agent-codegen", push=False)
    (wt / ".turbo").mkdir()
    (wt / ".turbo" / "cache.bin").write_text("c\n")
    (wt / "pkg" / "src" / "generated").mkdir(parents=True)
    (wt / "pkg" / "src" / "generated" / "a.ts").write_text("export {}\n")
    (wt / "pkg" / "out").mkdir(parents=True)
    (wt / "pkg" / "out" / "exact.txt").write_text("x\n")
    (wt / "apps" / "web").mkdir(parents=True)
    (wt / "apps" / "web" / "next-env.d.ts").write_text("/// ref\n")

    before = outcomes(run_reap(repo, dry_run=True, extra=["--strict-ignored"]).stdout)[str(wt)]
    assert before.startswith("SKIP_PROTECTED_CONTENT"), before

    _write_strict_allowlist(repo, [".turbo", "*/src/generated", "pkg/out/exact.txt", "next-env.d.ts"])
    proc = run_reap(repo, dry_run=True, extra=["--strict-ignored"])
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)] == "REMOVE (ancestor-of-base)"

    _write_strict_allowlist(repo, [".turbo", "*/src/generated", "next-env.d.ts"])
    partial = outcomes(run_reap(repo, dry_run=True, extra=["--strict-ignored"]).stdout)[str(wt)]
    assert partial.startswith("SKIP_PROTECTED_CONTENT") and "pkg/out/exact.txt" in partial, partial


def test_strict_allowlist_slash_pattern_covers_descendants(tmp_path):
    allowed = ds_cleanup_worktrees._is_allowlisted_ignored_path
    patterns = ("a/src/generated",)
    (tmp_path / "a" / "src" / "generated").mkdir(parents=True)
    (tmp_path / "a" / "src" / "generated" / "x.ts").write_text("x\n")
    assert allowed("a/src/generated/", patterns, str(tmp_path))
    assert allowed("a/src/generated/x.ts", patterns)
    assert allowed("a/src/generated/deep/y.ts", patterns)
    assert not allowed("a/src/generated2/x.ts", patterns)
    assert not allowed("b/a/src/generated/x.ts", patterns)
    assert allowed("x/.turbo/y", (".turbo",))


def test_strict_allowlist_config_cannot_unprotect(tmp_path):
    allowed = ds_cleanup_worktrees._is_allowlisted_ignored_path
    patterns = ("*", "*.local", ".env*", "docs/planning", ".agentic")
    for rel in (".env.local", "pkg/.env", "docs/planning/plan.md", "docs/planning/", ".agentic/plan.md"):
        assert not allowed(rel, patterns), rel
    assert allowed("pkg/out.bin", patterns)

    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/\n.env.local\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-env", "worktree-agent-env", push=False)
    (wt / ".env.local").write_text("SECRET=1\n")
    _write_strict_allowlist(repo, ["*"])
    result = outcomes(run_reap(repo, dry_run=True, extra=["--strict-ignored"]).stdout)[str(wt)]
    assert result.startswith("SKIP_PROTECTED_CONTENT") and ".env.local" in result, result


@pytest.mark.parametrize(
    "value",
    [
        "{not json",
        json.dumps({"worktree_cleanup_strict_allowlist": ".turbo"}),
        [".turbo", 1],
        [".turbo", ""],
        [".turbo", "/"],
        [".turbo", "/abs/path"],
        [".turbo", "../outside"],
        [".turbo", "a/../b"],
        [".turbo", "./pkg/gen"],
        [".turbo", "pkg//gen"],
        [".turbo", "."],
        pytest.param("[" * 200000 + "]" * 200000, id="deep-nesting"),
    ],
)
def test_strict_allowlist_config_malformed_fails_closed(tmp_path, capsys, value):
    repo, _origin = init_repo_with_origin(tmp_path)
    _write_strict_allowlist(repo, value)
    assert ds_cleanup_worktrees._repo_strict_allowlist(str(repo)) == ()
    assert "WARNING" in capsys.readouterr().err


def test_strict_allowlist_config_ignored_in_carrier(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-own-config", "worktree-agent-own-config", push=False)
    _write_strict_allowlist(wt, [".turbo"])
    assert ds_cleanup_worktrees._repo_strict_allowlist(str(wt)) == ()
    assert ds_cleanup_worktrees._repo_strict_allowlist(str(repo)) == ()
    _write_strict_allowlist(repo, ["*/src/generated"])
    assert ds_cleanup_worktrees._repo_strict_allowlist(str(wt)) == ("*/src/generated",)


def test_strict_allowlist_config_bare_repo_reads_nothing(tmp_path):
    _repo, origin = init_repo_with_origin(tmp_path)
    wt = tmp_path / "bare-wt"
    _git(origin, "worktree", "add", "-q", "--detach", str(wt), "main")
    _write_strict_allowlist(origin.parent, ["*"])
    _write_strict_allowlist(origin, ["*"])
    assert ds_cleanup_worktrees._repo_strict_allowlist(str(wt)) == ()


def test_strict_allowlist_config_collapsed_dir_keeps_protected(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/\nsecrets/\ndocs/\npkg/out/\ncache-x/\ngen/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-collapsed", "worktree-agent-collapsed", push=False)
    for rel in ("secrets/.env.local", "docs/planning/plan.md", "pkg/out/.env", "cache-x/deep/x.local", "gen/a.ts"):
        (wt / rel).parent.mkdir(parents=True, exist_ok=True)
        (wt / rel).write_text("x\n")
    protected = {"secrets/", "docs/", "pkg/out/", "cache-x/"}

    _status, offenders = ds_cleanup_worktrees._git_status_and_ignored(str(wt), True)
    assert set(offenders) == protected | {"gen/"}
    for patterns in (("*",), ("secrets", "docs", "pkg", "cache-x", "gen"), ("pkg/out", "*/out", "gen")):
        _status, offenders = ds_cleanup_worktrees._git_status_and_ignored(str(wt), True, patterns)
        assert set(offenders) == protected, patterns
    assert not ds_cleanup_worktrees._is_allowlisted_ignored_path("secrets/", ("*",))

    _write_strict_allowlist(repo, ["*"])
    result = outcomes(run_reap(repo, dry_run=True, extra=["--strict-ignored"]).stdout)[str(wt)]
    assert result.startswith("SKIP_PROTECTED_CONTENT") and "secrets/" in result, result


# --------------------------------------------------------------------------
# 16. (round-2 Major 4) --count-only prints only entries=N, works even
#     against a repo with NO origin remote at all - proving zero network
#     dependency (a non-count-only run against this same fixture would
#     attempt `git ls-remote` against a nonexistent origin and degrade,
#     never crash, but --count-only must not even try).
# --------------------------------------------------------------------------


def test_count_only_zero_network_dependency(tmp_path):
    repo = tmp_path / "repo-no-origin"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "spec@example.com")
    _git(repo, "config", "user.name", "spec")
    (repo / "README.md").write_text("init\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    add_worktree(repo, ".claude/worktrees/agent-count", "worktree-agent-count", push=False)

    cmd = [sys.executable, str(SCRIPT), "--repo", str(repo), "--count-only"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "ds-cleanup-worktrees: mode=count-only entries=2"
    # --explain must be irrelevant/absent in this mode - no per-entry work done.
    assert "-- per-entry --" not in proc.stdout


# --------------------------------------------------------------------------
# 17. (round-2 Minor a) Bucket-sum-equals-entries invariant: every entry in
#     a mixed-outcome repo must land in exactly one reported bucket, and
#     the buckets must sum to `entries`.
# --------------------------------------------------------------------------


def test_bucket_sum_equals_entries(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    add_worktree(repo, ".claude/worktrees/agent-a", "worktree-agent-a", push=False)  # REMOVE-eligible
    dirty_wt = add_worktree(repo, ".claude/worktrees/agent-b", "worktree-agent-b", push=False)
    (dirty_wt / "uncommitted.txt").write_text("dirty\n")  # SKIP_DIRTY
    locked_wt = add_worktree(repo, ".claude/worktrees/agent-c", "worktree-agent-c", push=False)
    _git(repo, "worktree", "lock", str(locked_wt))  # SKIP_LOCKED
    add_worktree(repo, "evals/.worktrees/wt-x", "wt-x", push=False)  # SKIP_UNMANAGED

    proc = run_reap(repo, dry_run=True)
    assert proc.returncode == 0, proc.stderr
    line = summary_line(proc.stdout)
    counts = bucket_counts(line)
    entries = counts.pop("entries")
    removed = counts.pop("removed")
    counts.pop("pruned-admin", None)  # action report, not a partition member
    skip_sum = sum(v for k, v in counts.items() if k.startswith("skipped-"))
    assert removed + skip_sum == entries, f"bucket sum {removed + skip_sum} != entries {entries} (line: {line})"


# --------------------------------------------------------------------------
# 18. `_run`'s subprocess timeout wrapper (round-2 Major 4) actually bounds
#     a slow command rather than blocking indefinitely - a direct unit
#     check of the wrapper function itself.
# --------------------------------------------------------------------------


def test_run_timeout_wrapper_bounds_a_slow_command():
    import importlib.machinery as _ilm
    import importlib.util as _ilu

    loader = _ilm.SourceFileLoader("ds_cleanup_worktrees", str(SCRIPT))
    spec = _ilu.spec_from_loader("ds_cleanup_worktrees", loader)
    mod = _ilu.module_from_spec(spec)
    loader.exec_module(mod)

    start = time.monotonic()
    proc = mod._run(["sleep", "5"], timeout=1)
    elapsed = time.monotonic() - start
    assert proc.returncode != 0
    assert elapsed < 4.0, f"timeout wrapper did not bound the slow command (elapsed={elapsed:.2f}s)"


def _load_module_directly():
    """Imports bin/ds-cleanup-worktrees as a Python module (not a subprocess)
    for tests that need to monkeypatch its internals - notably forcing a
    `git bundle verify` failure specifically, which cannot be triggered
    reliably by any real filesystem manipulation (a bundle `git bundle
    create` just wrote in the SAME repo will always verify successfully;
    its prerequisites are trivially satisfied)."""
    import importlib.machinery as _ilm
    import importlib.util as _ilu

    loader = _ilm.SourceFileLoader("ds_cleanup_worktrees_direct", str(SCRIPT))
    spec = _ilu.spec_from_loader("ds_cleanup_worktrees_direct", loader)
    mod = _ilu.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _make_unproven_branch_worktree(repo: Path, rel_path: str, branch: str) -> Path:
    """A worktree on a NEVER-PUSHED branch carrying a genuine unique
    commit - resolves SKIP_UNPROVEN under the default (offline-leaning)
    predicate, the exact class --archive-unproven targets."""
    wt = add_worktree(repo, rel_path, branch, push=False)
    (wt / "unique-work.txt").write_text(f"real work on {branch}\n")
    _git(wt, "add", "unique-work.txt")
    _git(wt, "commit", "-q", "-m", f"unique commit on {branch}")
    return wt


def _destroy_base_branch_and_gc_everywhere(repo: Path, origin: Path, base_branch: str) -> None:
    """Deletes `base_branch` on both `repo`'s local checkout and the bare
    `origin` remote, then fully expires reflogs and gc's both repos - the
    exact permanent-loss trigger the DS-191 compaction tests rely on to
    prove a bundle's prerequisite really becomes unreachable, not merely
    absent from one ref.

    `git gc --prune=now` does NOT expire reflog entries on its own
    (measured: a plain `checkout -> branch -D -> gc --prune=now` sequence
    leaves the deleted commit reachable, since HEAD's own reflog still
    pins it) - an explicit `reflog expire` is required on BOTH repos
    before gc, or the prune has nothing to orphan."""
    _git(repo, "push", "-q", "origin", "--delete", base_branch)
    _git(repo, "branch", "-D", base_branch)
    subprocess.run(["git", "-C", str(origin), "branch", "-D", base_branch], capture_output=True, text=True)
    _git(repo, "remote", "prune", "origin")
    _git(repo, "reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all")
    subprocess.run(["git", "-C", str(repo), "gc", "--prune=now", "--aggressive"], capture_output=True, text=True)
    subprocess.run(
        ["git", "-C", str(origin), "reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all"],
        capture_output=True,
        text=True,
    )
    subprocess.run(["git", "-C", str(origin), "gc", "--prune=now", "--aggressive"], capture_output=True, text=True)


def _bundle_header_lines(bundle_path) -> list:
    """Returns a bundle's header lines, split on the blank-line separator
    from the payload - the read-partition-split idiom shared across the
    compaction tests that assert on whether a bundle records a
    `-`-prefixed prerequisite commit line."""
    header, _, _ = Path(bundle_path).read_bytes().partition(b"\n\n")
    return header.split(b"\n")


# --------------------------------------------------------------------------
# 19. (round-5) --archive-unproven is OPT-IN: without the flag, an unproven
#     branch is reported and untouched, exactly as before round 5.
# --------------------------------------------------------------------------


def test_archive_unproven_is_opt_in_default_behavior_unchanged(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-no-flag"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-no-flag", branch)

    proc = run_reap(repo, dry_run=False)  # no --archive-unproven
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_AMBIGUOUS_NO_PR)"
    assert str(wt) in worktree_paths(repo)
    assert not (archive_dir_for(repo)).exists()


# --------------------------------------------------------------------------
# 20. (round-5) --archive-unproven success path: the branch is archived
#     into a verified bundle, the worktree is removed, the entry lands in
#     the archived-and-removed bucket, and the exact restore command is
#     printed.
# --------------------------------------------------------------------------


def test_archive_unproven_success_archives_and_removes(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-archive-ok"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-archive-ok", branch)

    proc = run_reap(
        repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("ARCHIVED_AND_REMOVED")
    assert str(wt) not in worktree_paths(repo)

    archive_dir = archive_dir_for(repo)
    bundles = sorted(archive_dir.glob("*.bundle"))
    assert len(bundles) == 1, f"expected exactly one bundle, found {bundles}"
    verify = subprocess.run(
        ["git", "-C", str(repo), "bundle", "verify", str(bundles[0])], capture_output=True, text=True
    )
    assert verify.returncode == 0, verify.stderr

    assert "archived-and-removed=1" in summary_line(proc.stdout)
    assert "ARCHIVED+REMOVED" in proc.stdout
    assert "restore with:" in proc.stdout
    assert f'"refs/heads/{branch}:refs/heads/{branch}"' in proc.stdout, "restore refspec must be braced (zsh gotcha)"


# --------------------------------------------------------------------------
# 20b. (round-6, Skeptic Major 1) The --archive-unproven path runs the SAME
#      telemetry-salvage-then-remove sequence the plain REMOVE loop runs -
#      round 5 shipped the archive loop calling `git worktree remove`
#      directly, bypassing `_salvage_telemetry` entirely, so an unproven
#      worktree's own .agentic/events.jsonl was silently destroyed
#      (measured `archived-and-removed=1 salvaged=0`, no reaped-telemetry/
#      file written). This is the direct regression test for that defect,
#      confirmed to fail against the pre-fix code (see the fix summary for
#      the exact mutation-test observation).
# --------------------------------------------------------------------------


def test_archive_unproven_salvages_telemetry_before_removal(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    branch = "worktree-agent-archive-salvage"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-archive-salvage", branch)
    (wt / ".agentic").mkdir()
    payload = '{"event": "session-end", "tokens": 42}\n'
    (wt / ".agentic" / "events.jsonl").write_text(payload)

    proc = run_reap(
        repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("ARCHIVED_AND_REMOVED")
    assert str(wt) not in worktree_paths(repo)

    salvage_dir = repo / ".agentic" / "reaped-telemetry"
    salvaged_files = sorted(salvage_dir.glob(f"{branch}-*.jsonl"))
    assert len(salvaged_files) == 1, (
        f"expected exactly one salvaged telemetry file from the archive path, found {salvaged_files} - "
        "the archive loop must run the same salvage-then-remove sequence the plain REMOVE loop runs"
    )
    assert salvaged_files[0].stat().st_size > 0
    assert salvaged_files[0].read_text() == payload
    assert "salvaged=1" in summary_line(proc.stdout)

    archive_dir = archive_dir_for(repo)
    bundles = sorted(archive_dir.glob("*.bundle"))
    assert len(bundles) == 1, f"expected exactly one bundle, found {bundles}"


def test_archive_unproven_salvage_failure_blocks_removal(tmp_path):
    """(round-6, Skeptic Major 1) The archive path's salvage failure must
    block removal exactly like the plain REMOVE loop's own salvage-failure
    guard - the entry stays SKIP_UNPROVEN, the already-verified bundle from
    the successful archive step is left in place (not undone), and the
    worktree is never removed."""
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    branch = "worktree-agent-archive-salvage-fail"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-archive-salvage-fail", branch)
    (wt / ".agentic").mkdir()
    (wt / ".agentic" / "events.jsonl").write_text('{"event": "will-not-survive-a-bug"}\n')

    # Lock down the primary repo's own .agentic/ so the reaped-telemetry/
    # mkdir fails - the archive lives under HOME, so the failure is
    # isolated to salvage specifically, after a successful archive.
    primary_agentic = repo / ".agentic"
    primary_agentic.mkdir(exist_ok=True)
    os.chmod(primary_agentic, 0o555)
    try:
        proc = run_reap(
            repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
        )
        assert proc.returncode == 0, proc.stderr
        result = outcomes(proc.stdout)
        assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_NOT_PUSHED)", result[str(wt)]
        assert str(wt) in worktree_paths(repo), "a failed archive-path salvage must NEVER become a silent deletion"
        assert "WARNING: telemetry salvage failed" in proc.stderr
        assert "worktree NOT removed" in proc.stderr
    finally:
        os.chmod(primary_agentic, 0o755)


# --------------------------------------------------------------------------
# 20c. (round-6, Skeptic Major 2) --archive-unproven must NEVER archive an
#      entry behind an OPEN PR, even with the flag set - round 5 filtered
#      on the whole SKIP_UNPROVEN outcome bucket, which silently swept in
#      SKIP_PR_OPEN (a hard safety override, not "unresolved branch
#      content"). This is the direct regression test, confirmed to fail
#      against a mutated whitelist that includes SKIP_PR_OPEN (see the fix
#      summary for the exact mutation-test observation).
# --------------------------------------------------------------------------


def test_archive_unproven_never_archives_open_pr_entry(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-open-pr"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-open-pr", branch)

    proc = run_reap(
        repo,
        dry_run=False,
        no_gh=False,
        extra=["--archive-unproven"],
        gh_dir=_fake_gh_dir(tmp_path, pr_state="OPEN"),
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_PR_OPEN)", result[str(wt)]
    assert str(wt) in worktree_paths(repo), (
        "an entry behind an OPEN PR must NEVER be archived, even with --archive-unproven set"
    )
    assert not (archive_dir_for(repo)).exists()
    assert "archived-and-removed=0" in summary_line(proc.stdout)


# --------------------------------------------------------------------------
# 20d. (round-6, Skeptic Major 2) --archive-unproven refuses to run at all
#      in degraded gh mode (--no-gh, or gh genuinely unavailable) - without
#      PR evidence it cannot distinguish a genuinely-unprovable branch from
#      one behind an open PR, so `--archive-unproven --no-gh` must not
#      silently downgrade to a MORE permissive archive pass than a full
#      run. Exercised in both live and --dry-run mode; the refusal is
#      unconditional on dry-run.
# --------------------------------------------------------------------------


def test_archive_unproven_refuses_in_degraded_gh_mode(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-degraded", "worktree-agent-degraded")

    proc = run_reap(repo, dry_run=False, no_gh=True, extra=["--archive-unproven"])
    assert proc.returncode == 1
    assert "--archive-unproven requires PR evidence" in proc.stderr
    assert not (archive_dir_for(repo)).exists()


def test_archive_unproven_refuses_in_degraded_gh_mode_even_under_dry_run(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-degraded-dry", "worktree-agent-degraded-dry")

    proc = run_reap(repo, dry_run=True, no_gh=True, extra=["--archive-unproven"])
    assert proc.returncode == 1
    assert "--archive-unproven requires PR evidence" in proc.stderr


# --------------------------------------------------------------------------
# 21. (round-5) --dry-run creates NO bundle and removes nothing, but
#     reports the would-be count.
# --------------------------------------------------------------------------


def test_archive_unproven_dry_run_creates_no_bundle(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-archive-dry"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-archive-dry", branch)

    proc = run_reap(
        repo, dry_run=True, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    # With real (faked) gh AND network both enabled (no --no-gh), ls-remote
    # against the local origin resolves this never-pushed branch as
    # SKIP_NOT_PUSHED rather than the --no-gh-degraded SKIP_AMBIGUOUS_NO_PR
    # this same scenario reports elsewhere in this file - both are on the
    # --archive-unproven whitelist, so this is a reason-string difference
    # only, not a behavior change.
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_NOT_PUSHED)"
    assert str(wt) in worktree_paths(repo)
    assert not (archive_dir_for(repo)).exists()
    assert "archived-and-removed=0" in summary_line(proc.stdout)
    assert "1 unproven worktree(s) would be archived" in proc.stdout


# --------------------------------------------------------------------------
# 22. (round-5) Bucket-sum-equals-entries invariant holds when an entry is
#     reclassified to ARCHIVED_AND_REMOVED.
# --------------------------------------------------------------------------


def test_archive_unproven_bucket_sum_still_reconciles(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-sum-a", "worktree-agent-sum-a")
    add_worktree(repo, ".claude/worktrees/agent-sum-b", "worktree-agent-sum-b", push=False)  # REMOVE-eligible
    dirty_wt = add_worktree(repo, ".claude/worktrees/agent-sum-c", "worktree-agent-sum-c", push=False)
    (dirty_wt / "uncommitted.txt").write_text("dirty\n")

    proc = run_reap(
        repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert proc.returncode == 0, proc.stderr
    line = summary_line(proc.stdout)
    counts = bucket_counts(line)
    entries = counts.pop("entries")
    removed = counts.pop("removed")
    counts.pop("pruned-admin", None)
    counts.pop("salvaged", None)
    archived_and_removed = counts.pop("archived-and-removed", 0)
    skip_sum = sum(v for k, v in counts.items() if k.startswith("skipped-"))
    total = removed + archived_and_removed + skip_sum
    assert total == entries, f"bucket sum {total} != entries {entries} (line: {line})"
    assert archived_and_removed == 1


# --------------------------------------------------------------------------
# 23. (round-5) A bundle-verify failure blocks removal entirely - direct
#     unit test of `_archive_branch_bundle`, monkeypatching `_run` to force
#     JUST the `git bundle verify` step to fail after a REAL `git bundle
#     create` succeeds (the only reliable way to trigger this specific
#     failure mode - a bundle just created in the same repo always
#     verifies successfully against real content, so no filesystem trick
#     alone can force this branch). This is the assertion round 5 asks to
#     be mutation-tested specifically.
# --------------------------------------------------------------------------


def test_archive_bundle_verify_failure_blocks_archival():
    mod = _load_module_directly()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        repo, _origin = init_repo_with_origin(tmp_path)
        branch = "worktree-agent-verify-fail"
        _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-verify-fail", branch)

        real_run = mod._run

        def fake_run(args, cwd=None, timeout=None):
            if "bundle" in args and "verify" in args:
                return subprocess.CompletedProcess(args, returncode=1, stdout="", stderr="simulated corrupt bundle")
            return real_run(args, cwd=cwd, timeout=timeout)

        mod._run = fake_run
        try:
            ok, detail, bundle_path, compact = mod._archive_branch_bundle(str(repo), branch, None)
        finally:
            mod._run = real_run

        assert ok is False, f"expected verify failure to block archival, got ok={ok} detail={detail!r}"
        assert "verify" in detail.lower()
        assert bundle_path is None
        assert compact is False


# --------------------------------------------------------------------------
# 24. (round-5) Same failure class end-to-end through the real CLI: an
#     uncreatable archive directory (a real filesystem failure, like
#     round 4's salvage-failure test) blocks removal entirely - the entry
#     stays SKIP_UNPROVEN, never a silent deletion of the only copy of
#     unproven work.
# --------------------------------------------------------------------------


def test_archive_directory_uncreatable_blocks_removal_end_to_end(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-archive-fail"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-archive-fail", branch)

    primary_agentic = Path(os.environ["HOME"]) / ".agentic"
    primary_agentic.mkdir(exist_ok=True)
    os.chmod(primary_agentic, 0o555)
    try:
        proc = run_reap(
            repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
        )
        assert proc.returncode == 0, proc.stderr
        result = outcomes(proc.stdout)
        # Real (faked) gh + real network enabled here (see the dry-run bundle
        # test's comment above for why this differs from the --no-gh reason).
        assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_NOT_PUSHED)"
        assert str(wt) in worktree_paths(repo), "a failed archive must NEVER become a silent deletion"
        assert "WARNING: archive failed" in proc.stderr
        assert "worktree NOT removed" in proc.stderr
    finally:
        os.chmod(primary_agentic, 0o755)


# --------------------------------------------------------------------------
# 25. (round-5) The restore path actually works end-to-end: create a
#     branch with a unique commit, archive it, remove the worktree, THEN
#     restore from the bundle into a fresh clone and assert the restored
#     SHA matches the original exactly - not merely "the bundle file
#     exists".
# --------------------------------------------------------------------------


def test_archive_restore_path_recovers_the_exact_original_sha(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-restore-e2e"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-restore-e2e", branch)
    original_sha = _git(wt, "rev-parse", "HEAD").stdout.strip()

    proc = run_reap(
        repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("ARCHIVED_AND_REMOVED")
    assert str(wt) not in worktree_paths(repo)
    # The branch ref itself still exists locally (this tool never deletes
    # branches) - remove it too, to prove the restore below is genuinely
    # recovering from the BUNDLE, not just reading the still-present ref.
    _git(repo, "branch", "-D", branch)
    branch_gone = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", f"refs/heads/{branch}"], capture_output=True, text=True
    )
    assert branch_gone.returncode != 0, "precondition: branch must be genuinely gone before restoring"

    archive_dir = archive_dir_for(repo)
    bundles = sorted(archive_dir.glob("*.bundle"))
    assert len(bundles) == 1
    bundle_path = str(bundles[0])

    # The exact restore command this tool prints, executed for real.
    restore_cmd = ["git", "-C", str(repo), "fetch", bundle_path, f"refs/heads/{branch}:refs/heads/{branch}"]
    restore_proc = subprocess.run(restore_cmd, capture_output=True, text=True)
    assert restore_proc.returncode == 0, restore_proc.stderr

    restored_sha = _git(repo, "rev-parse", f"refs/heads/{branch}").stdout.strip()
    assert restored_sha == original_sha, (
        f"restored SHA {restored_sha} does not match the original {original_sha} - "
        "a bundle file merely existing is not proof of a working restore path"
    )


def test_ignored_file_archive_failure_blocks_removal(tmp_path):
    """Every removal first saves the worktree's eligible Git-ignored files;
    when that archive cannot be written the worktree stays. The gitignored
    `evals/` file here is not protected content, so nothing else stops the
    removal. The second run shows the archive holds it and skips
    node_modules."""
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "evals/\nnode_modules/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-ignored", "worktree-agent-ignored")
    (wt / "evals").mkdir()
    (wt / "evals" / "harness.py").write_text("sole copy\n")
    (wt / "node_modules" / "pkg").mkdir(parents=True)
    (wt / "node_modules" / "pkg" / "index.js").write_text("regenerable\n")

    home_agentic = Path(os.environ["HOME"]) / ".agentic"
    home_agentic.mkdir()
    os.chmod(home_agentic, 0o555)
    try:
        proc = run_reap(repo, dry_run=False)
    finally:
        os.chmod(home_agentic, 0o755)
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)].startswith("SKIP_PROTECTED_CONTENT"), proc.stdout
    assert (wt / "evals" / "harness.py").is_file()
    assert "ignored-file archive failed" in proc.stderr

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)].startswith("REMOVE"), proc.stdout
    assert not wt.exists()
    (tgz,) = archive_dir_for(repo).glob("*.ignored.tgz")
    with tarfile.open(tgz) as tar:
        assert tar.getnames() == ["evals/harness.py"]
        assert tar.extractfile("evals/harness.py").read() == b"sole copy\n"


def test_cleanup_archives_only_ignored_files_outside_project_exclusions_or_protected(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(
        repo, "/backend/src/generated/\n/admin/src/generated/client.js\n"
        "/backend/src/generated-extra/\n/nested/\n/notes/\n/omit.txt\n",
    )
    config = repo / ".agentic" / "config.json"
    config.parent.mkdir()
    config.write_text(json.dumps({
        "worktree_archive_exclude_paths": ["backend/src/generated/", "admin/src/generated", "omit.txt"],
    }))
    wt = add_worktree(repo, ".claude/worktrees/agent-filter", "worktree-agent-filter")
    omitted = ("backend/src/generated/client.js", "admin/src/generated/client.js", "omit.txt")
    retained = (
        "backend/src/generated/.env",
        "backend/src/generated/.env.private/data.txt",
        "backend/src/generated/nested/settings.local",
        "backend/src/generated-extra/neighbor.txt",
        "nested/backend/src/generated/client.js",
        "notes/retained.txt",
    )
    for name in (*omitted, *retained):
        path = wt / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)].startswith("REMOVE"), proc.stdout
    assert not wt.exists()
    (tgz,) = archive_dir_for(repo).glob("*.ignored.tgz")
    with tarfile.open(tgz) as tar:
        assert set(tar.getnames()) == set(retained)
        for name in retained:
            assert tar.extractfile(name).read() == name.encode()


@pytest.mark.parametrize("config_source", [
    "absent", "linked-checkout", "invalid-json", "mixed-entries", "symlink-dir", "symlink-file",
])
def test_cleanup_preserves_archive_when_exclusion_config_cannot_be_used(tmp_path, config_source):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "/generated/\n/.agentic/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-archive-baseline", "worktree-agent-archive-baseline")
    (wt / "generated").mkdir()
    (wt / "generated" / "client.js").write_text("retained\n")
    config = repo / ".agentic" / "config.json"
    if config_source in {"linked-checkout", "symlink-dir", "symlink-file"}:
        linked = add_worktree(repo, ".claude/worktrees/agent-config", "worktree-agent-config")
        _git(repo, "worktree", "lock", str(linked))
        linked_config = linked / ".agentic" / "config.json"
        linked_config.parent.mkdir()
        linked_config.write_text(json.dumps({"worktree_archive_exclude_paths": ["generated/"]}))
        if config_source == "symlink-dir":
            config.parent.symlink_to(linked_config.parent, target_is_directory=True)
        if config_source == "symlink-file":
            config.parent.mkdir()
            config.symlink_to(linked_config)
    if config_source in {"invalid-json", "mixed-entries"}:
        config.parent.mkdir()
        config.write_text("{" if config_source == "invalid-json" else json.dumps({
            "worktree_archive_exclude_paths": ["generated/", "other/*"],
        }))

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)].startswith("REMOVE"), proc.stdout
    warned = "WARNING: worktree_archive_exclude_paths" in proc.stderr
    assert warned == (config_source not in {"absent", "linked-checkout"}), proc.stderr
    (tgz,) = archive_dir_for(repo).glob("*.ignored.tgz")
    with tarfile.open(tgz) as tar:
        assert tar.getnames() == ["generated/client.js"]
        assert tar.extractfile("generated/client.js").read() == b"retained\n"


def test_archive_unproven_bundle_holds_only_commits_off_origin_base_branches(tmp_path):
    """A branch forked from origin/develop, with `--base main`: the bundle
    must exclude develop's commits too, so its only prerequisite is
    develop's tip, it verifies, and it records the branch tip."""
    repo, _origin = init_repo_with_origin(tmp_path)
    _git(repo, "checkout", "-q", "-b", "develop")
    (repo / "develop.txt").write_text("develop work\n")
    _git(repo, "add", "develop.txt")
    _git(repo, "commit", "-q", "-m", "develop work")
    _git(repo, "push", "-q", "-u", "origin", "develop")
    develop_tip = _git(repo, "rev-parse", "HEAD").stdout.strip()
    branch = "worktree-agent-off-develop"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-off-develop", branch)
    tip = _git(wt, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "checkout", "-q", "main")

    proc = run_reap(
        repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)].startswith("ARCHIVED_AND_REMOVED"), proc.stdout

    (bundle,) = archive_dir_for(repo).glob("*.bundle")
    assert _git(repo, "bundle", "verify", str(bundle)).returncode == 0
    prerequisites = [line[1:41].decode() for line in _bundle_header_lines(bundle) if line.startswith(b"-")]
    assert prerequisites == [develop_tip], prerequisites
    heads = _git(repo, "bundle", "list-heads", str(bundle)).stdout.splitlines()
    assert heads == [f"{tip} refs/heads/{branch}"], heads


def test_archive_unproven_archives_detached_head(tmp_path):
    """A detached worktree whose HEAD is on no ref (SKIP_UNREFERENCED_COMMIT)
    is bundled as HEAD, removed, and restorable with the printed command."""
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "/generated/\n/notes/\n")
    config = repo / ".agentic" / "config.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"worktree_archive_exclude_paths": ["generated"]}))
    wt = repo / ".claude" / "worktrees" / "agent-detached"
    wt.parent.mkdir(parents=True)
    _git(repo, "worktree", "add", "-q", "--detach", str(wt))
    (wt / "generated").mkdir()
    (wt / "generated" / "client.js").write_text("regenerable\n")
    (wt / "notes").mkdir()
    (wt / "notes" / "local.txt").write_text("sole copy\n")
    (wt / "work.txt").write_text("unpushed detached work\n")
    _git(wt, "add", "work.txt")
    _git(wt, "commit", "-q", "-m", "detached work")
    sha = _git(wt, "rev-parse", "HEAD").stdout.strip()

    proc = run_reap(
        repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)].startswith("ARCHIVED_AND_REMOVED"), proc.stdout
    assert not wt.exists()
    assert '"HEAD:refs/heads/restored-agent-detached"' in proc.stdout

    (bundle,) = archive_dir_for(repo).glob(f"agent-detached__DETACHED__{sha[:12]}.bundle")
    _git(repo, "fetch", "-q", str(bundle), "HEAD:refs/heads/restored-agent-detached")
    assert _git(repo, "rev-parse", "refs/heads/restored-agent-detached").stdout.strip() == sha
    (tgz,) = archive_dir_for(repo).glob("*.ignored.tgz")
    with tarfile.open(tgz) as tar:
        assert tar.getnames() == ["notes/local.txt"]
        assert tar.extractfile("notes/local.txt").read() == b"sole copy\n"
    manifest = (archive_dir_for(repo) / "MANIFEST.tsv").read_text().splitlines()
    assert [row.split("\t")[2:4] for row in manifest] == [["DETACHED", sha]]


def test_archive_unproven_skips_detached_head_moved_after_bundling(tmp_path, monkeypatch, capsys):
    """A detached HEAD that moves after it was bundled (here: inside the
    telemetry salvage step, the last step before `git worktree remove`) must
    not be removed - the bundle no longer holds its tip."""
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = repo / ".claude" / "worktrees" / "agent-moved"
    wt.parent.mkdir(parents=True)
    _git(repo, "worktree", "add", "-q", "--detach", str(wt))
    (wt / "work.txt").write_text("first\n")
    _git(wt, "add", "work.txt")
    _git(wt, "commit", "-q", "-m", "first")

    mod = _load_module_directly()
    real_salvage = mod._salvage_telemetry

    def salvage_then_commit(repo_arg, path, branch):
        (wt / "work.txt").write_text("second\n")
        _git(wt, "commit", "-q", "-am", "second")
        return real_salvage(repo_arg, path, branch)

    monkeypatch.setattr(mod, "_salvage_telemetry", salvage_then_commit)
    monkeypatch.setenv("PATH", f"{_fake_gh_dir(tmp_path)}{os.pathsep}{os.environ['PATH']}")
    rc = mod.main([
        "--repo", str(repo), "--base", "main", "--explain", "--min-age-hours", "0",
        "--activity-window-hours", "0", "--archive-unproven",
    ])
    out = capsys.readouterr()
    assert rc == 0, out.err
    assert wt.is_dir() and str(wt) in worktree_paths(repo), out.out
    assert "HEAD moved after it was bundled" in out.err, out.err
    assert "archived-and-removed=0" in summary_line(out.out), out.out


def test_ignored_file_archive_is_reused_for_same_worktree_and_head(tmp_path):
    """A second removal attempt for the same worktree and HEAD reuses the
    earlier archive when it still matches; a changed file gets a new one."""
    mod = _load_module_directly()
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "evals/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-reuse", "worktree-agent-reuse")
    (wt / "evals").mkdir()
    (wt / "evals" / "data.txt").write_text("v1\n")
    sha = _git(wt, "rev-parse", "HEAD").stdout.strip()

    first = mod._archive_ignored_files(str(repo), str(wt), "worktree-agent-reuse", sha)
    second = mod._archive_ignored_files(str(repo), str(wt), "worktree-agent-reuse", sha)
    assert first[0] and second[0], (first, second)
    assert second[2] == first[2], (first, second)
    assert len(list(archive_dir_for(repo).glob("*.ignored.tgz"))) == 1

    (wt / "evals" / "data.txt").write_text("v2 longer\n")
    third = mod._archive_ignored_files(str(repo), str(wt), "worktree-agent-reuse", sha)
    assert third[0] and third[2] != first[2], third
    assert len(list(archive_dir_for(repo).glob("*.ignored.tgz"))) == 2


# --------------------------------------------------------------------------
# DS-191. A compact bundle excludes objects already reachable from the
#     resolved base branch, so the bundle is materially smaller than a
#     full-history bundle of the same branch - the actual acceptance
#     criterion this ticket asks for, not merely a header-line proxy.
# --------------------------------------------------------------------------


def test_archive_bundle_excludes_already_on_base_objects(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    # Inflate the base branch with a large blob so a compact bundle (which
    # excludes objects already reachable from resolved_base) is measurably
    # smaller than a full-history bundle of the same branch - mirrors the
    # plan's measured git 2.55.0 figures (202,476 B full vs 368 B compact
    # for a 200 KB base blob + one-commit branch).
    (repo / "big-base-blob.bin").write_bytes(os.urandom(200_000))
    _git(repo, "add", "big-base-blob.bin")
    _git(repo, "commit", "-q", "-m", "large base blob")
    _git(repo, "push", "-q", "origin", "main")

    branch = "worktree-agent-compact"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-compact", branch)

    proc = run_reap(
        repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("ARCHIVED_AND_REMOVED")

    # (round-N Minor 6) The printed restore parenthetical is the operator-
    # facing recovery precondition and previously had ZERO coverage - the
    # bundle bytes were asserted above but never the printed restore line
    # itself. Also (round-N Minor 3) the parenthetical must name the
    # commit git ACTUALLY recorded as the bundle's prerequisite (the
    # boundary/fork-point with the base), never the base ref's own tip -
    # those are measurably different commits in general (a prior wording,
    # "the commit that was at <base> when this bundle was created", was
    # false as written). Mutation that reddens this block: replacing the
    # restore_parenthetical f-string in bin/ds-cleanup-worktrees with ""
    # leaves the rest of this test (and the whole suite) green.
    restore_lines = [line for line in proc.stdout.splitlines() if line.startswith("ARCHIVED+REMOVED")]
    assert len(restore_lines) == 1, proc.stdout
    restore_line = restore_lines[0]
    assert "prerequisite" in restore_line, restore_line
    assert "NOT necessarily that ref's own tip" in restore_line, restore_line
    assert "commit that was at" not in restore_line, (
        f"restore line still claims the prerequisite IS the base tip, which is false: {restore_line!r}"
    )
    assert "git bundle verify" in restore_line, restore_line

    archive_dir = archive_dir_for(repo)
    bundles = sorted(archive_dir.glob("*.bundle"))
    assert len(bundles) == 1
    compact_bundle = bundles[0]
    header_lines = _bundle_header_lines(compact_bundle)
    assert any(line.startswith(b"-") for line in header_lines), (
        f"expected a prerequisite (-prefixed) header line in a compact bundle, got: {header_lines!r}"
    )

    full_bundle_path = tmp_path / "full-comparison.bundle"
    full_proc = subprocess.run(
        ["git", "-C", str(repo), "bundle", "create", str(full_bundle_path), branch],
        capture_output=True,
        text=True,
    )
    assert full_proc.returncode == 0, full_proc.stderr

    compact_size = compact_bundle.stat().st_size
    full_size = full_bundle_path.stat().st_size
    assert compact_size < full_size / 10, (
        f"expected compact bundle ({compact_size} B) to be materially smaller than "
        f"full-history bundle ({full_size} B)"
    )


# --------------------------------------------------------------------------
# DS-191. The `unique_count == 0` fallback (a branch fully contained in
#     `exclude_ref`) is defensive-only - unreachable via the real CLI,
#     since merge-evidence ancestor testing already routes such a branch
#     to ELIGIBLE->REMOVE before the archive loop runs. Exercised here via
#     a direct unit-level call that bypasses disposition routing entirely.
# --------------------------------------------------------------------------


def test_archive_bundle_defensive_guard_skips_empty_exclusion(tmp_path):
    mod = _load_module_directly()
    repo, _origin = init_repo_with_origin(tmp_path)
    # `exclude_ref` points at `branch`'s own current tip (main), so
    # `unique_count` relative to it is 0 - the defensive fallback.
    branch = "main"
    exclude_ref = "main"

    captured_argv = []
    real_run = mod._run

    def fake_run(args, cwd=None, timeout=None):
        if "bundle" in args and "create" in args:
            captured_argv.append(list(args))
        return real_run(args, cwd=cwd, timeout=timeout)

    mod._run = fake_run
    try:
        ok, detail, bundle_path, compact = mod._archive_branch_bundle(str(repo), branch, exclude_ref)
    finally:
        mod._run = real_run

    assert ok is True, detail
    assert compact is False
    assert bundle_path is not None and Path(bundle_path).stat().st_size > 0
    assert len(captured_argv) == 1, captured_argv
    assert "--not" not in captured_argv[0], (
        f"expected no --not exclusion when unique_count == 0, got argv: {captured_argv[0]!r}"
    )


# --------------------------------------------------------------------------
# DS-191. With no origin base branch present locally (and a bogus explicit
#     --base), the bundle is full-history and a NOTE says so, verified via
#     the real CLI end-to-end - not a direct unit-level call.
# --------------------------------------------------------------------------


def test_archive_unproven_prints_full_history_note_for_unverifiable_base(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-bogus-base"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-bogus-base", branch)
    _git(repo, "update-ref", "-d", "refs/remotes/origin/main")

    proc = run_reap(
        repo,
        dry_run=False,
        no_gh=False,
        base="nonexistent-ref",
        extra=["--archive-unproven"],
        gh_dir=_fake_gh_dir(tmp_path),
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("ARCHIVED_AND_REMOVED")
    assert "NOTE:" in proc.stderr
    assert "full-history" in proc.stderr

    archive_dir = archive_dir_for(repo)
    bundles = sorted(archive_dir.glob("*.bundle"))
    assert len(bundles) == 1
    header_lines = _bundle_header_lines(bundles[0])
    assert not any(line.startswith(b"-") for line in header_lines), (
        f"expected no prerequisite header line for a full-history bundle, got: {header_lines!r}"
    )


# --------------------------------------------------------------------------
# 26. (round-N MAJOR fix) A transient `gh pr list` QUERY FAILURE is a
#     distinct fact from "no PR exists" and must NEVER be archived, even
#     with --archive-unproven set. Pre-fix, `_pr_state` collapsed a query
#     failure into `pr_state="NONE"`, which - combined with a genuinely
#     pushed branch (so `ls_remote_status="pushed"` is also inconclusive) -
#     fell through to the generic `SKIP_AMBIGUOUS_NO_PR` disposition, which
#     IS on `_ARCHIVABLE_UNPROVEN_DISPOSITIONS`. A worktree behind a REAL
#     OPEN PR whose query merely hit a transient failure on this one run
#     would therefore be silently bundled and removed. `gh auth status`
#     succeeds in this scenario (process-level gh availability is fine) -
#     only the per-branch `gh pr list` call fails, which is exactly the
#     shape the process-level `--no-gh`/degraded-mode refusal cannot see.
# --------------------------------------------------------------------------


def test_archive_unproven_never_archives_pr_query_error_entry(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-prqerr", "worktree-agent-prqerr", push=True)
    (wt / "extra.txt").write_text("unique work behind what would be a live OPEN PR\n")
    _git(wt, "add", "extra.txt")
    _git(wt, "commit", "-q", "-m", "unique commit")
    _git(wt, "push", "-q", "origin", "worktree-agent-prqerr")

    proc = run_reap(
        repo,
        dry_run=False,
        no_gh=False,
        extra=["--archive-unproven"],
        gh_dir=_fake_gh_dir(tmp_path, pr_list_fails=True),
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_PR_QUERY_ERROR"), result[str(wt)]
    # Never archived, never removed.
    assert str(wt) in worktree_paths(repo)
    assert not (archive_dir_for(repo)).exists()
    counts = bucket_counts(summary_line(proc.stdout))
    assert counts.get("archived-and-removed", 0) == 0
    assert counts.get("removed", 0) == 0


def test_pr_query_error_visible_without_archive_flag_too(tmp_path):
    """The reclassification is not gated on --archive-unproven - a plain
    run must also report the query failure visibly (never a silent
    mode=live / SKIP_UNPROVEN read that hides the ambiguity from the
    operator)."""
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-prqerr2", "worktree-agent-prqerr2", push=True)
    (wt / "extra.txt").write_text("unique work - not merely an ancestor-of-base branch\n")
    _git(wt, "add", "extra.txt")
    _git(wt, "commit", "-q", "-m", "unique commit")
    _git(wt, "push", "-q", "origin", "worktree-agent-prqerr2")

    proc = run_reap(repo, dry_run=False, no_gh=False, gh_dir=_fake_gh_dir(tmp_path, pr_list_fails=True))
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_PR_QUERY_ERROR"), result[str(wt)]
    assert str(wt) in worktree_paths(repo)
    assert "skipped-pr-query-error=1" in summary_line(proc.stdout)


# --------------------------------------------------------------------------
# 27. (round-N Minor b) `SKIP_LS_REMOTE_ERROR`'s exclusion from the archive
#     whitelist was previously pinned only by the doc's own claim, never by
#     a test forcing the ACTUAL disposition. Corrupts the `origin` remote
#     URL so `git ls-remote` genuinely errors (not merely "not_pushed").
# --------------------------------------------------------------------------


def test_archive_unproven_never_archives_ls_remote_error_entry(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-lsrerr", "worktree-agent-lsrerr", push=False)
    (wt / "extra.txt").write_text("unique unpushed work\n")
    _git(wt, "add", "extra.txt")
    _git(wt, "commit", "-q", "-m", "unique commit")
    _git(repo, "remote", "set-url", "origin", str(tmp_path / "does-not-exist.git"))

    proc = run_reap(repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path))
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_LS_REMOTE_ERROR)", result[str(wt)]
    assert str(wt) in worktree_paths(repo)
    assert not (archive_dir_for(repo)).exists()
    counts = bucket_counts(summary_line(proc.stdout))
    assert counts.get("archived-and-removed", 0) == 0


# --------------------------------------------------------------------------
# 28. (round-N Minor c) `salvage_would`, under `--dry-run --archive-unproven`,
#     must count telemetry sitting in BOTH the plain REMOVE bucket AND the
#     archive-eligible SKIP_UNPROVEN bucket - the docstring claims the two
#     removal paths are unified, so a dry-run preview must not systematically
#     undercount by ignoring telemetry that would be salvaged via the archive
#     path.
# --------------------------------------------------------------------------


def test_dry_run_salvage_would_counts_archive_candidates_too(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".agentic/*\n")
    branch = "worktree-agent-dry-salvage-parity"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-dry-salvage-parity", branch)
    (wt / ".agentic").mkdir()
    (wt / ".agentic" / "events.jsonl").write_text('{"event": "would-be-salvaged"}\n')

    proc = run_reap(
        repo, dry_run=True, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert proc.returncode == 0, proc.stderr
    assert "1 .agentic/events.jsonl file(s) would be salvaged" in proc.stdout, proc.stdout
    # Real run confirms the same file is genuinely salvageable via the
    # archive path (parity, not merely a matching count by coincidence).
    real_proc = run_reap(
        repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert real_proc.returncode == 0, real_proc.stderr
    assert "salvaged=1" in summary_line(real_proc.stdout)


# --------------------------------------------------------------------------
# 29. (round-N Minor a) `SKIP_REMOVE_FAILED` had zero coverage - deleting
#     BOTH `r["outcome"] = "SKIP_REMOVE_FAILED"` assignments left the whole
#     suite green. This forces a REAL `git worktree remove` failure via a
#     `git` stub that intercepts only that one subcommand.
# --------------------------------------------------------------------------


def test_remove_failure_reclassifies_to_skip_remove_failed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-rmfail", "worktree-agent-rmfail", push=False)
    # No unique commits - ancestor-of-base -> ELIGIBLE/REMOVE under normal
    # evidence resolution, so the ONLY thing standing between this entry
    # and a successful removal is the stubbed `git worktree remove` failure.

    proc = run_reap(repo, dry_run=False, git_dir=_fake_git_dir_remove_fails(tmp_path))
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_REMOVE_FAILED"), result[str(wt)]
    assert str(wt) in worktree_paths(repo)
    counts = bucket_counts(summary_line(proc.stdout))
    assert counts.get("skipped-remove-failed", 0) == 1
    assert counts.get("removed", 0) == 0
    assert "WARNING: failed to remove" in proc.stderr


# --------------------------------------------------------------------------
# 30. (round-8 MAJOR fix) A newer non-OPEN PR must never mask a live OPEN
#     PR on the same head branch. `[{2, CLOSED}, {1, OPEN}]` (CLOSED listed
#     first, i.e. "newer") under --archive-unproven must resolve
#     SKIP_PR_OPEN and be preserved - never archived. Pre-fix, `rows[0]`
#     selection (and the `--limit 1` truncation that made it the ONLY row
#     the tool ever saw) picked CLOSED, which is inconclusive, fell through
#     to the generic SKIP_AMBIGUOUS_NO_PR (archive-whitelisted), and
#     archived-and-removed a worktree behind a live PR.
# --------------------------------------------------------------------------


def test_multi_pr_open_masked_by_closed_under_archive_unproven(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-multi-pr-closed", "worktree-agent-multi-pr-closed", push=True)
    (wt / "extra.txt").write_text("unique work behind a live OPEN PR, masked by a newer CLOSED one\n")
    _git(wt, "add", "extra.txt")
    _git(wt, "commit", "-q", "-m", "unique commit")
    _git(wt, "push", "-q", "origin", "worktree-agent-multi-pr-closed")

    proc = run_reap(
        repo,
        dry_run=False,
        no_gh=False,
        extra=["--archive-unproven"],
        gh_dir=_fake_gh_dir_multi_pr(tmp_path, [(2, "CLOSED"), (1, "OPEN")]),
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_PR_OPEN)", result[str(wt)]
    assert str(wt) in worktree_paths(repo)
    assert not (archive_dir_for(repo)).exists()
    counts = bucket_counts(summary_line(proc.stdout))
    assert counts.get("archived-and-removed", 0) == 0


# --------------------------------------------------------------------------
# 31. (round-8 MAJOR fix, the more serious half) `[{2, MERGED}, {1, OPEN}]`
#     on a PLAIN DEFAULT RUN (no --archive-unproven, no --dry-run) must
#     resolve SKIP_PR_OPEN and be preserved. Pre-fix, `rows[0]` selection
#     picked MERGED, which the LENIENT worktree-removal pr_state check
#     (`_check_pr_state_lenient`) treats as sufficient for `ELIGIBLE` on
#     its own - so this destroyed a worktree behind a live OPEN PR with NO
#     flags at all, the most dangerous possible manifestation of this bug.
# --------------------------------------------------------------------------


def test_multi_pr_open_masked_by_merged_on_default_run(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-multi-pr-merged", "worktree-agent-multi-pr-merged", push=True)
    (wt / "extra.txt").write_text("unique work behind a live OPEN PR, masked by a newer MERGED one\n")
    _git(wt, "add", "extra.txt")
    _git(wt, "commit", "-q", "-m", "unique commit")
    _git(wt, "push", "-q", "origin", "worktree-agent-multi-pr-merged")

    proc = run_reap(
        repo,
        dry_run=False,
        no_gh=False,
        gh_dir=_fake_gh_dir_multi_pr(tmp_path, [(2, "MERGED"), (1, "OPEN")]),
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_PR_OPEN)", result[str(wt)]
    assert str(wt) in worktree_paths(repo), "an entry behind a live OPEN PR must never be REMOVEd, even on a plain default run"
    counts = bucket_counts(summary_line(proc.stdout))
    assert counts.get("removed", 0) == 0


# --------------------------------------------------------------------------
# 32. (round-8 Minor a) A nonzero SKIP_PR_QUERY_ERROR count must be visible
#     via a dedicated NOTE line, matching the existing degraded-mode NOTE
#     shape - not merely the bucket field and --explain.
# --------------------------------------------------------------------------


def test_pr_query_error_note_line_printed_when_nonzero(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-prqerr-note", "worktree-agent-prqerr-note", push=True)
    (wt / "extra.txt").write_text("unique work\n")
    _git(wt, "add", "extra.txt")
    _git(wt, "commit", "-q", "-m", "unique commit")
    _git(wt, "push", "-q", "origin", "worktree-agent-prqerr-note")

    proc = run_reap(repo, dry_run=False, no_gh=False, gh_dir=_fake_gh_dir(tmp_path, pr_list_fails=True))
    assert proc.returncode == 0, proc.stderr
    assert "skipped-pr-query-error=1" in summary_line(proc.stdout)
    assert "NOTE:" in proc.stdout and "gh pr list` query failure" in proc.stdout, proc.stdout
    assert "SKIP_PR_QUERY_ERROR" in proc.stdout


# --------------------------------------------------------------------------
# 33. (round-2 rework, Skeptic Major 1) A nonzero SKIP_TOO_YOUNG count must
#     be visible via a dedicated NOTE line, matching the existing
#     SKIP_PR_QUERY_ERROR NOTE shape - a `removed=0` run right after a merge
#     must not leave the age floor buried in the bucket field alone.
#     Confirmed failing pre-fix: before this NOTE was added, this assertion
#     failed with `assert 'NOTE:' in proc.stdout` (stdout carried only the
#     summary line's `skipped-too-young=1` field and no NOTE at all).
# --------------------------------------------------------------------------


def test_too_young_note_line_printed_when_nonzero(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-young-note", "worktree-agent-young-note", push=False)

    proc = run_reap(repo, dry_run=False, min_age_hours="24")
    assert proc.returncode == 0, proc.stderr
    assert "skipped-too-young=1" in summary_line(proc.stdout)
    assert "NOTE:" in proc.stdout and "age floor" in proc.stdout, proc.stdout
    # round-3 Skeptic Minor 4: the prior version of this assertion anchored
    # only on the NOTE's fixed text and the --min-age-hours token, never on
    # the count itself - a NOTE printing a wrong count still passed. Pin
    # the count so a mismatch between too_young_count and the printed
    # number is caught. Confirmed failing pre-fix: mutating the source to
    # print `too_young_count + 1` (a deliberately wrong count) still passed
    # every assertion in the pre-fix version of this test.
    assert "NOTE: 1 worktree(s) skipped because they are younger than" in proc.stdout, proc.stdout
    # DS-196 round-4 Minor 3: the prior version of this NOTE claimed
    # "Pass --min-age-hours 0 to lift this specific floor for them" -
    # false, since `age_hours is None or age_hours < min_age_hours` still
    # fails CLOSED on a None reading at min_age_hours=0.
    # DS-196 round-5 Major 1: round-4's replacement ("See --help for
    # --min-age-hours' exact semantics") was itself false - `--help` on
    # this parser carries no `help=` text for any flag, verified by
    # executing `python3 bin/ds-cleanup-worktrees --help` and finding no
    # `add_argument` call with a `help=` string. Deleted the pointer
    # outright rather than supply a third unverified replacement; this
    # assertion is narrowed to what the NOTE can actually support -
    # naming the gate as one of several, not a guarantee of removal.
    assert "--min-age-hours" in proc.stdout
    assert "only one of several gates" in proc.stdout
    assert "See --help" not in proc.stdout
    assert str(wt) in worktree_paths(repo)


# DS-196 round-5 Minor 4: the SKIP_TOO_YOUNG NOTE has a positive presence
# assertion above (test_too_young_note_line_printed_when_nonzero); its
# sibling SKIP_RECENT_ACTIVITY NOTE had none until now - round-4 converted
# the activity NOTE's only assertion from a presence check into an absence
# check (`'to narrow this floor to' not in stdout`), so blanking the NOTE's
# `print(...)` entirely still passed every assertion touching it. Confirmed
# failing pre-fix: blanking the NOTE's `print(...)` call to `print("")` in
# a scratch copy left every existing test at 184 passed, this one included
# only after being added and asserted to redden against that same mutation.
def test_recent_activity_note_line_printed_when_nonzero(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-activity-note", "worktree-agent-activity-note", push=False)

    proc = run_reap(repo, dry_run=True, activity_window_hours="1000000")
    assert proc.returncode == 0, proc.stderr
    assert "skipped-recent-activity=1" in summary_line(proc.stdout)
    assert "NOTE:" in proc.stdout and "activity window" in proc.stdout, proc.stdout
    assert "NOTE: 1 worktree(s) skipped because a file inside them was touched" in proc.stdout, proc.stdout
    assert "--activity-window-hours" in proc.stdout
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 34. Base-branch resolution (round-4 rework, DS-cleanup-worktrees). Moves
#     content/commands/ds-cleanup-worktrees.md's former hand-rolled
#     grep/awk/sed pipeline into `resolve_base_branch` /
#     `_parse_base_branch_declaration` - table-driven, direct unit coverage
#     of every input variant that broke a prior review round, plus a few
#     end-to-end CLI checks confirming the wiring.
# --------------------------------------------------------------------------


def set_origin_head(repo: Path, branch: str) -> None:
    """Sets `refs/remotes/origin/HEAD` locally (no real network query - a
    direct `symbolic-ref` write against the already-pushed local
    remote-tracking ref) so tier (c) is reachable in a test without relying
    on `git remote set-head -a`'s remote-advertisement behavior."""
    _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{branch}")


def write_agents_md(repo: Path, text: str) -> None:
    (repo / "AGENTS.md").write_text(text)


def push_new_branch(repo: Path, branch: str) -> None:
    """Creates and pushes a new branch from current HEAD without checking
    it out (so the repo's own working branch is left untouched) and without
    creating a worktree for it."""
    _git(repo, "branch", branch)
    _git(repo, "push", "-q", "origin", f"{branch}:{branch}")


@pytest.mark.parametrize(
    "agents_md_text,expected",
    [
        pytest.param("BASE_BRANCH: main\n", "main", id="bare_declaration"),
        pytest.param("BASE_BRANCH: develop   \n", "develop", id="trailing_whitespace"),
        pytest.param("   BASE_BRANCH: develop\n", "develop", id="leading_whitespace"),
        pytest.param('BASE_BRANCH: "develop"\n', "develop", id="double_quoted"),
        pytest.param("BASE_BRANCH: 'develop'\n", "develop", id="single_quoted"),
        pytest.param("BASE_BRANCH: `develop`\n", "develop", id="backtick_quoted"),
        pytest.param("BASE_BRANCH: origin/develop\n", "develop", id="origin_prefix"),
        pytest.param("BASE_BRANCH: refs/heads/develop\n", "develop", id="refs_heads_prefix"),
        pytest.param("BASE_BRANCH: staging  # our integration branch\n", "staging", id="trailing_comment"),
        pytest.param(
            "**Base branch:** Declaration: `BASE_BRANCH: main`.\n",
            "main",
            id="whole_phrase_backtick_wrapped_with_period",
        ),
        pytest.param(
            "```\nBASE_BRANCH: wrong-fenced-example\n```\nBASE_BRANCH: staging\n",
            "staging",
            id="fenced_example_then_real_declaration",
        ),
        pytest.param(
            "~~~\nBASE_BRANCH: wrong-tilde-fenced-example\n~~~\nBASE_BRANCH: staging\n",
            "staging",
            id="tilde_fenced_example_then_real_declaration",
        ),
        pytest.param(
            "    BASE_BRANCH: wrong-indented-example\nBASE_BRANCH: staging\n",
            "staging",
            id="indented_fence_then_real_declaration",
        ),
        pytest.param("Some notes.\nBASE_BRANCH: resolution rules.\n", None, id="prose_mention_not_a_declaration"),
        pytest.param("Nothing here about a base branch.\n", None, id="no_base_branch_line_at_all"),
        pytest.param("", None, id="empty_file"),
    ],
)
def test_parse_base_branch_declaration_table(agents_md_text, expected):
    assert ds_cleanup_worktrees._parse_base_branch_declaration(agents_md_text) == expected


def test_resolve_base_branch_explicit_argument_wins_verbatim_no_validation(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    write_agents_md(repo, "BASE_BRANCH: develop\n")
    # A nonexistent explicit ref is used VERBATIM, no fallthrough - this
    # preserves the tool's pre-existing precedence for an operator
    # override, per the ticket brief.
    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), "origin/does-not-exist")
    assert (ref, source) == ("origin/does-not-exist", "explicit")
    assert diagnostics == []


def test_resolve_base_branch_agents_md_declaration_wins_over_lower_tiers(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    push_new_branch(repo, "staging")
    write_agents_md(repo, "BASE_BRANCH: staging\n")
    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), None)
    assert (ref, source) == ("origin/staging", "agents-md")
    assert diagnostics == []


def test_resolve_base_branch_declared_but_unresolvable_fails_never_falls_through(tmp_path):
    # AGENTS.md's BASE_BRANCH declaration is authoritative (conventions.md:
    # "wins. Highest priority."). A declared-but-unresolvable value must
    # fail resolution outright, never silently substitute a different
    # (possibly perfectly valid) base such as main-fallback - a wrong-but-
    # resolvable substitution is a more dangerous failure than a skipped
    # run, since the substituted base could be a valid ref the operator
    # never declared.
    repo, _origin = init_repo_with_origin(tmp_path)
    write_agents_md(repo, "BASE_BRANCH: totally-made-up-branch\n")
    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), None)
    assert ref is None
    assert source == "unresolved"
    assert len(diagnostics) == 1
    assert "totally-made-up-branch" in diagnostics[0]
    assert "agents-md" in diagnostics[0]


def test_resolve_base_branch_declared_but_unresolvable_ignores_valid_lower_tiers(tmp_path):
    # Reinforces the test above: even when a LOWER tier (local develop
    # branch) would resolve cleanly, a declared-but-unresolvable AGENTS.md
    # base still fails resolution rather than falling through to it.
    repo, _origin = init_repo_with_origin(tmp_path)
    push_new_branch(repo, "develop")
    write_agents_md(repo, "BASE_BRANCH: totally-made-up-branch\n")
    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), None)
    assert ref is None
    assert source == "unresolved"


def test_resolve_base_branch_origin_head_symbolic_ref(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    push_new_branch(repo, "release")
    set_origin_head(repo, "release")
    # No AGENTS.md at all - origin/HEAD is the next tier.
    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), None)
    assert (ref, source) == ("origin/release", "origin-head")
    assert diagnostics == []


def test_resolve_base_branch_agents_md_beats_origin_head(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    push_new_branch(repo, "release")
    set_origin_head(repo, "release")
    push_new_branch(repo, "staging")
    write_agents_md(repo, "BASE_BRANCH: staging\n")
    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), None)
    assert (ref, source) == ("origin/staging", "agents-md")


def test_resolve_base_branch_local_develop(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    push_new_branch(repo, "develop")
    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), None)
    assert (ref, source) == ("origin/develop", "local-develop")


def test_resolve_base_branch_local_development(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    push_new_branch(repo, "development")
    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), None)
    assert (ref, source) == ("origin/development", "local-development")


def test_resolve_base_branch_main_fallback_no_agents_md(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), None)
    assert (ref, source) == ("origin/main", "main-fallback")
    assert diagnostics == []


def test_resolve_base_branch_agents_md_with_no_base_branch_line(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    write_agents_md(repo, "# Some Project\n\nJust ordinary prose, no declaration.\n")
    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), None)
    assert (ref, source) == ("origin/main", "main-fallback")
    assert diagnostics == []


def test_resolve_base_branch_every_candidate_fails_names_all_tried(tmp_path):
    # A repo whose origin has neither main nor master - both fallback
    # candidates fail validation, and (no AGENTS.md, no origin/HEAD symref,
    # no local develop/development) every other tier is simply absent, so
    # this reaches the terminal "every candidate failed" case.
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "trunk", str(origin)], check=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "trunk")
    _git(repo, "config", "user.email", "spec@example.com")
    _git(repo, "config", "user.name", "spec")
    (repo / "README.md").write_text("init\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    _git(repo, "remote", "add", "origin", str(origin))
    _git(repo, "push", "-q", "-u", "origin", "trunk")

    ref, source, diagnostics = ds_cleanup_worktrees.resolve_base_branch(str(repo), None)
    assert ref is None
    assert source == "unresolved"
    assert len(diagnostics) == 3, diagnostics  # main-fallback, master-fallback, final summary
    assert "origin/main" in diagnostics[-1]
    assert "origin/master" in diagnostics[-1]
    assert "main-fallback" in diagnostics[-1]
    assert "master-fallback" in diagnostics[-1]


def test_cli_auto_resolves_base_when_flag_omitted(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    push_new_branch(repo, "staging")
    write_agents_md(repo, "BASE_BRANCH: staging\n")
    cmd = [sys.executable, str(SCRIPT), "--repo", str(repo), "--dry-run", "--no-gh", "--min-age-hours", "0"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert "base auto-resolved to 'origin/staging' via agents-md" in proc.stdout
    assert "base=origin/staging" in proc.stdout


def test_cli_explicit_base_flag_suppresses_auto_resolve_message(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    cmd = [
        sys.executable, str(SCRIPT), "--repo", str(repo), "--base", "origin/main",
        "--dry-run", "--no-gh", "--min-age-hours", "0",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert "auto-resolved" not in proc.stdout
    assert "base=origin/main" in proc.stdout


def test_cli_fails_safe_exit_0_when_every_base_candidate_fails(tmp_path):
    """Preserves the shell pipeline this replaces' deliberate asymmetry: a
    resolved-but-invalid/unresolvable base is a WARNING and a skipped reap
    for the session, never a hard nonzero exit - so a caller (Step 2's
    wrapper) that treats a nonzero `ds-cleanup-worktrees` exit as fatal and
    aborts its remaining steps does NOT abort just because no base could
    be resolved this run. Exit 1 stays reserved for a genuine
    internal/usage error (bad --repo, an unhandled exception)."""
    origin = tmp_path / "origin2.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "trunk", str(origin)], check=True)
    repo = tmp_path / "repo2"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "trunk")
    _git(repo, "config", "user.email", "spec@example.com")
    _git(repo, "config", "user.name", "spec")
    (repo / "README.md").write_text("init\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    _git(repo, "remote", "add", "origin", str(origin))
    _git(repo, "push", "-q", "-u", "origin", "trunk")

    cmd = [sys.executable, str(SCRIPT), "--repo", str(repo), "--dry-run", "--no-gh", "--min-age-hours", "0"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert "could not resolve a base branch" in proc.stderr
    assert "base could not be resolved - reap skipped this run" in proc.stderr
    assert "entries=" not in proc.stdout


def test_count_only_still_makes_zero_base_resolution_git_calls(tmp_path):
    """Regression guard (ticket brief regression #1): --count-only must
    still make ZERO network calls and ZERO per-entry git calls beyond one
    `git worktree list --porcelain` - base resolution must never run on
    this path. A `git` stub that fails any invocation OTHER than `worktree
    list` proves this directly rather than merely timing the call."""
    repo, _origin = init_repo_with_origin(tmp_path)
    real_git = shutil.which("git")
    bin_dir = tmp_path / "onlylistbin"
    bin_dir.mkdir()
    git_stub = bin_dir / "git"
    git_stub.write_text(
        "#!/usr/bin/env bash\n"
        # Allowed: `-C <repo> rev-parse --show-toplevel` (repo resolution,
        # runs unconditionally, before the --count-only check) and
        # `-C <repo> worktree list --porcelain` (entry enumeration). Any
        # OTHER invocation - in particular anything base-resolution-shaped
        # (symbolic-ref, show-ref, rev-parse --verify against a base ref) -
        # fails deterministically, proving base resolution never runs on
        # this path.
        'if [ "$3" = "worktree" ] && [ "$4" = "list" ]; then\n'
        f'  exec "{real_git}" "$@"\n'
        "fi\n"
        'if [ "$3" = "rev-parse" ] && [ "$4" = "--show-toplevel" ]; then\n'
        f'  exec "{real_git}" "$@"\n'
        "fi\n"
        'echo "unexpected git invocation: $@" >&2\n'
        "exit 99\n"
    )
    git_stub.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    cmd = [sys.executable, str(SCRIPT), "--repo", str(repo), "--count-only"]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert "entries=" in proc.stdout


_GIT_CALL_COUNT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


def _parse_manifest_git_call_count() -> int:
    """Parses the `--count-only` git-call-count claim out of the module
    docstring's `Performance:` section (e.g. "`--count-only` - two git
    calls total: ...") rather than hand-typing a second copy of the
    figure. This is the fix for Round-4 Major 3: the prior version of this
    test defined `EXPECTED_GIT_CALLS = 2` as a bare literal with a
    "keep in lockstep with the module docstring" comment - a comment is
    not an assertion, and changing the manifest text alone (e.g. to
    "three git calls total") left the suite GREEN, which is precisely the
    class of drift this test claims to guard against (the historical
    defect was manifest-side: the docstring said "one call" while the code
    made two)."""
    source = SCRIPT.read_text()
    match = re.search(r"--count-only`\s*-\s*(\w+)\s+git calls total", source)
    assert match, "could not find the Performance: section's git-call-count claim in the module docstring"
    word = match.group(1).lower()
    assert word in _GIT_CALL_COUNT_WORDS, f"unrecognized count word in manifest: {word!r}"
    return _GIT_CALL_COUNT_WORDS[word]


def test_count_only_git_call_count_matches_manifest(tmp_path):
    """Round-N Major 3 regression guard, corrected in Round 4: mechanically
    derives the actual subprocess-call count for single-repo `--count-only`
    by EXECUTION, rather than trusting a hand count - the module
    docstring's own `Performance:` section claimed "one call, nothing
    else" for over a round while the code genuinely made two
    (`rev-parse --show-toplevel` during repo resolution, then
    `worktree list --porcelain`). A `git` stub logs every invocation's
    argv to a file (delegating to the real `git` so the run still
    succeeds) and this test asserts the derived count against a figure
    PARSED out of the manifest's own stated text (`_parse_manifest_git_call_count`),
    not a second hand-typed count - so the two can never silently diverge
    again in either direction: mutating the manifest text alone, or making
    the code perform an extra/fewer call, both fail this test."""
    repo, _origin = init_repo_with_origin(tmp_path)
    real_git = shutil.which("git")
    assert real_git, "real `git` must be on PATH to build this stub"
    bin_dir = tmp_path / "countingbin"
    bin_dir.mkdir()
    log_path = tmp_path / "git-calls.log"
    git_stub = bin_dir / "git"
    git_stub.write_text(
        "#!/usr/bin/env bash\n"
        f'echo "$@" >> "{log_path}"\n'
        f'exec "{real_git}" "$@"\n'
    )
    git_stub.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"

    cmd = [sys.executable, str(SCRIPT), "--repo", str(repo), "--count-only"]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)

    calls = log_path.read_text().splitlines() if log_path.exists() else []
    expected = _parse_manifest_git_call_count()
    assert len(calls) == expected, (calls, expected)
    assert any("rev-parse" in c and "--show-toplevel" in c for c in calls), calls
    assert any("worktree" in c and "list" in c for c in calls), calls


def test_manifest_test_name_cross_references_exist():
    """Round-4-review regression guard: the module docstring names specific
    `test_*` functions by name (e.g. the Performance: section's git-call-
    count pointer) as evidence for a claim it makes. Four consecutive rounds
    each let a DIFFERENT field of this manifest go stale (Failure modes,
    Upstream deps, Downstream consumers, and a Performance test-name
    pointer that this round renamed the target of without updating the
    pointer) - this test closes the test-name-pointer class mechanically:
    it extracts every backtick-quoted `test_*` identifier from the module
    docstring and asserts each one is actually collected as a `def test_...`
    function in one of the two test files the docstring's own Downstream
    consumers section names as this tool's CI coverage
    (test_cleanup_worktrees.py, test_cleanup_worktrees_multi_repo.py) -
    so a rename on either side (the pointer or the test) fails this test
    instead of shipping silently, the same discipline
    `test_count_only_git_call_count_matches_manifest` already applies to
    the git-call-count figure it derives from the same section."""
    doc = ds_cleanup_worktrees.__doc__ or ""
    referenced = sorted(set(re.findall(r"`(test_[A-Za-z0-9_]+)`", doc)))
    assert referenced, "expected at least one backtick-quoted test_* reference in the module docstring"

    tests_dir = SCRIPT.resolve().parent / "tests"
    collected: set = set()
    for test_file in ("test_cleanup_worktrees.py", "test_cleanup_worktrees_multi_repo.py"):
        text = (tests_dir / test_file).read_text()
        collected.update(re.findall(r"^def (test_[A-Za-z0-9_]+)\(", text, re.MULTILINE))

    missing = [name for name in referenced if name not in collected]
    assert not missing, (
        f"module docstring references test(s) not collected as def test_...(...) in "
        f"test_cleanup_worktrees.py or test_cleanup_worktrees_multi_repo.py: {missing}"
    )


# --------------------------------------------------------------------------
# DS-189 Unit A: `SKIP_LS_REMOTE_ERROR` aggregate NOTE. `SKIP_LS_REMOTE_ERROR`
# is a Disposition VALUE, not an outcome bucket - `evaluate_entry` folds it
# into {"outcome": "SKIP_UNPROVEN", "reason": "SKIP_LS_REMOTE_ERROR"}, so
# the NOTE predicate must scan `results` for that reason, never read an
# `outcome_counts["SKIP_LS_REMOTE_ERROR"]` bucket (which can never exist -
# see the regression test below). Corrupting the `origin` remote URL forces
# a genuine ls-remote error (not merely "not_pushed"), mirroring
# `test_archive_unproven_never_archives_ls_remote_error_entry` above.
# --------------------------------------------------------------------------


def test_ls_remote_error_note_fires_at_exactly_fifty_percent(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-lsr", "worktree-agent-lsr", push=False)
    (wt / "extra.txt").write_text("unique unpushed work\n")
    _git(wt, "add", "extra.txt")
    _git(wt, "commit", "-q", "-m", "unique commit")
    _git(repo, "remote", "set-url", "origin", str(tmp_path / "does-not-exist.git"))

    # Two total entries (SKIP_MAIN + this one SKIP_UNPROVEN/SKIP_LS_REMOTE_ERROR
    # entry) -> 1/2 == 50%, at the ">= 0.5" threshold exactly.
    proc = run_reap(repo, dry_run=True, no_gh=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_LS_REMOTE_ERROR)", result[str(wt)]
    assert "NOTE: 1 of 2 worktree(s) are SKIP_UNPROVEN (SKIP_LS_REMOTE_ERROR)" in proc.stdout, proc.stdout


def test_ls_remote_error_note_absent_below_fifty_percent(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    # One entry that will hit ls-remote error (unpushed, unique commits).
    wt_err = add_worktree(repo, ".claude/worktrees/agent-lsr2", "worktree-agent-lsr2", push=False)
    (wt_err / "extra.txt").write_text("unique unpushed work\n")
    _git(wt_err, "add", "extra.txt")
    _git(wt_err, "commit", "-q", "-m", "unique commit")
    # Three zero-unique-commit (ancestor-of-base) entries: `merge_evidence`
    # resolves "merged" and short-circuits BEFORE the ls-remote leg is
    # consulted at all (see `_check_merge_evidence`), so these are ELIGIBLE
    # regardless of the corrupted origin below.
    for i in range(3):
        add_worktree(repo, f".claude/worktrees/agent-clean{i}", f"worktree-agent-clean{i}", push=False)
    _git(repo, "remote", "set-url", "origin", str(tmp_path / "does-not-exist.git"))

    # 1 error / 4 total non-main-inclusive... total entries = SKIP_MAIN + 4 = 5;
    # 1/5 == 20%, well below the 50% threshold.
    proc = run_reap(repo, dry_run=True, no_gh=False)
    assert proc.returncode == 0, proc.stderr
    assert not any("SKIP_LS_REMOTE_ERROR" in line for line in proc.stdout.splitlines() if line.startswith("NOTE:"))


def test_ls_remote_error_note_absent_when_zero_errors_no_div_by_zero(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    # No other worktrees at all - only the main entry (SKIP_MAIN). Zero
    # SKIP_LS_REMOTE_ERROR entries; the `ls_remote_error_count and ...`
    # short-circuit must never attempt a division here.
    proc = run_reap(repo, dry_run=True, no_gh=True)
    assert proc.returncode == 0, proc.stderr
    assert not any("SKIP_LS_REMOTE_ERROR" in line for line in proc.stdout.splitlines() if line.startswith("NOTE:"))


def test_ls_remote_error_note_old_bucket_predicate_is_structurally_zero(tmp_path):
    """Regression test proving the OLD predicate shape
    (`outcome_counts.get("SKIP_LS_REMOTE_ERROR", 0)`) is structurally
    ALWAYS 0 against the exact same fixture that makes the real NOTE fire
    above - `SKIP_LS_REMOTE_ERROR` is never a member of `_ALL_OUTCOMES`
    (it is a `Disposition` value folded into the `SKIP_UNPROVEN` outcome
    bucket's `reason` field), so `Counter(r["outcome"] for r in results)`
    can never produce that key at all. Confirmed failing pre-fix: before
    this unit, no NOTE printed at all for this fixture (the aggregate
    signal did not exist), so an `outcome_counts`-style bucket read would
    have silently reported 0 forever with no visible indication anything
    was wrong - this test pins that the reason-scan predicate is the only
    shape that can ever see the real count."""
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-lsr3", "worktree-agent-lsr3", push=False)
    (wt / "extra.txt").write_text("unique unpushed work\n")
    _git(wt, "add", "extra.txt")
    _git(wt, "commit", "-q", "-m", "unique commit")
    _git(repo, "remote", "set-url", "origin", str(tmp_path / "does-not-exist.git"))

    proc = run_reap(repo, dry_run=True, no_gh=False)
    assert proc.returncode == 0, proc.stderr

    # The real, ACTUAL outcome bucketing this tool computes internally
    # (mirroring `Counter(r["outcome"] for r in results)` exactly, built
    # from the same --explain per-entry output the tool prints) - proves
    # the old bucket-read shape reads 0 even though a real
    # SKIP_LS_REMOTE_ERROR entry genuinely exists in this exact run.
    entry_outcomes = list(outcomes(proc.stdout).values())
    outcome_counts = {}
    for full in entry_outcomes:
        bucket = full.split(" ", 1)[0]  # "SKIP_UNPROVEN (SKIP_LS_REMOTE_ERROR)" -> "SKIP_UNPROVEN"
        outcome_counts[bucket] = outcome_counts.get(bucket, 0) + 1
    assert outcome_counts.get("SKIP_LS_REMOTE_ERROR", 0) == 0  # old predicate: always 0, never sees it
    assert outcome_counts.get("SKIP_UNPROVEN", 0) == 1  # the real entry, correctly bucketed
    # And the NOTE fired anyway, via the reason-scan predicate that DOES see it.
    assert "NOTE: 1 of 2 worktree(s) are SKIP_UNPROVEN (SKIP_LS_REMOTE_ERROR)" in proc.stdout, proc.stdout


# --------------------------------------------------------------------------
# DS-189 Unit A: `--init-config` scaffolds `~/.agentic/cleanup-worktrees.json`
# for a first-time `--multi-repo` setup.
# --------------------------------------------------------------------------


def test_init_config_writes_skeleton_on_absent_file(tmp_path, monkeypatch):
    fake_home = tmp_path / "fake-home"
    fake_home.mkdir()
    monkeypatch.setattr(ds_cleanup_worktrees, "_MULTI_REPO_CONFIG_PATH", fake_home / ".agentic" / "cleanup-worktrees.json")
    rc = ds_cleanup_worktrees._init_config()
    assert rc == 0
    config_path = fake_home / ".agentic" / "cleanup-worktrees.json"
    assert config_path.is_file()
    import json as _json

    assert _json.loads(config_path.read_text()) == {"roots": [], "repos": []}


def test_init_config_creates_agentic_dir_when_missing(tmp_path, monkeypatch):
    fake_home = tmp_path / "fake-home-2"
    fake_home.mkdir()
    assert not (fake_home / ".agentic").exists()
    monkeypatch.setattr(ds_cleanup_worktrees, "_MULTI_REPO_CONFIG_PATH", fake_home / ".agentic" / "cleanup-worktrees.json")
    rc = ds_cleanup_worktrees._init_config()
    assert rc == 0
    assert (fake_home / ".agentic").is_dir()


def test_init_config_never_overwrites_existing_file(tmp_path, monkeypatch):
    fake_home = tmp_path / "fake-home-3"
    (fake_home / ".agentic").mkdir(parents=True)
    config_path = fake_home / ".agentic" / "cleanup-worktrees.json"
    original_content = '{"roots": ["/some/custom/root"], "repos": []}'
    config_path.write_text(original_content)
    monkeypatch.setattr(ds_cleanup_worktrees, "_MULTI_REPO_CONFIG_PATH", config_path)

    rc = ds_cleanup_worktrees._init_config()
    assert rc == 0
    assert config_path.read_text() == original_content  # byte-identical after a second run


def test_init_config_via_cli_rejects_extra_args(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--init-config", "--dry-run"],
        capture_output=True,
        text=True,
        env=dict(os.environ, HOME=str(tmp_path)),
    )
    assert proc.returncode == 2
    assert "--init-config cannot be combined with any other flag" in proc.stderr


def test_init_config_via_cli_end_to_end(tmp_path):
    fake_home = tmp_path / "cli-home"
    fake_home.mkdir()
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--init-config"],
        capture_output=True,
        text=True,
        env=dict(os.environ, HOME=str(fake_home)),
    )
    assert proc.returncode == 0, proc.stderr
    config_path = fake_home / ".agentic" / "cleanup-worktrees.json"
    assert config_path.is_file()
    import json as _json

    assert _json.loads(config_path.read_text()) == {"roots": [], "repos": []}

    # Second run: never overwrites, exits 0, reports current contents.
    proc2 = subprocess.run(
        [sys.executable, str(SCRIPT), "--init-config"],
        capture_output=True,
        text=True,
        env=dict(os.environ, HOME=str(fake_home)),
    )
    assert proc2.returncode == 0, proc2.stderr
    assert "already exists - not overwriting" in proc2.stdout


# --------------------------------------------------------------------------
# DS-191 round-N (Skeptic Minor 5). The TOCTOU retry path had zero coverage:
#     mutating its guard condition to `if False:` left the whole suite at
#     115 passed. Direct unit test of _archive_branch_bundle, monkeypatching
#     _run to force the FIRST `git bundle create ... --not <ref>` call to
#     fail with the EXACT documented race signature (rc=128, "Refusing to
#     create empty bundle") despite a passing pre-check - a concurrent
#     fetch advancing exclude_ref past the branch tip between the rev-list
#     --count measurement and the actual create call.
# --------------------------------------------------------------------------


def test_archive_bundle_toctou_retry_recovers_from_concurrent_fetch_race(tmp_path):
    """Mutation that reddens this test: changing the retry guard
    (`if used_exclusion and proc.returncode == 128 and "Refusing to create
    empty bundle" in proc.stderr:`) to `if False:` in
    `_archive_branch_bundle` makes this test fail with `ok=False` - the
    exact regression this guards against (confirmed by running this
    assertion shape against that mutant before landing the test: with the
    mutant in place, `ok` came back `False` and `detail` contained
    "git bundle create failed" instead of a successful retry)."""
    mod = _load_module_directly()
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-toctou"
    _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-toctou", branch)

    real_run = mod._run
    calls = {"bundle_create_attempts": 0}

    def fake_run(args, cwd=None, timeout=None):
        if "bundle" in args and "create" in args:
            calls["bundle_create_attempts"] += 1
            if "--not" in args:
                # Simulate the documented TOCTOU race: exclude_ref
                # advanced past the branch tip between the rev-list
                # pre-check and this call, reproducing the exact failure
                # signature the retry guard keys off.
                return subprocess.CompletedProcess(
                    args, returncode=128, stdout="", stderr="fatal: Refusing to create empty bundle."
                )
        return real_run(args, cwd=cwd, timeout=timeout)

    mod._run = fake_run
    try:
        ok, detail, bundle_path, compact = mod._archive_branch_bundle(str(repo), branch, "main")
    finally:
        mod._run = real_run

    assert ok is True, detail
    assert compact is False, "the retry-without-exclusion path must report compact=False"
    assert bundle_path is not None and Path(bundle_path).stat().st_size > 0
    assert calls["bundle_create_attempts"] == 2, (
        f"expected exactly one failed compact attempt plus one successful retry, got "
        f"{calls['bundle_create_attempts']} bundle create attempts"
    )


# --------------------------------------------------------------------------
# DS-191 round-N (Skeptic Major 2). `resolve_base_branch` returns an
#     explicit --base COMPLETELY UNVALIDATED - nothing constrains it to a
#     durable ref. Compacting against it unconditionally created a NEW
#     permanent-loss path: `--base origin/feat-x` (a real, verifiable ref
#     sharing history with the branch) produced compact=True, and deleting
#     + gc'ing feat-x afterward made the restore fail irrecoverably
#     ("Repository lacks these prerequisite commits"). Fix: compaction is
#     only allowed for an explicit --base when it resolves to the SAME
#     commit this tool's own auto-resolution would have picked.
# --------------------------------------------------------------------------


def test_archive_compaction_base_skips_when_explicit_base_mismatches_auto_resolution(tmp_path):
    mod = _load_module_directly()
    repo, _origin = init_repo_with_origin(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feat-x")
    (repo / "feat-x-file.txt").write_text("feature work\n")
    _git(repo, "add", "feat-x-file.txt")
    _git(repo, "commit", "-q", "-m", "feat-x work")
    _git(repo, "push", "-q", "origin", "feat-x")
    _git(repo, "checkout", "-q", "main")

    result = mod._archive_compaction_base(str(repo), "origin/feat-x", "explicit")
    assert result is None, (
        f"expected compaction to be REFUSED for an explicit base that does not match "
        f"auto-resolution, got exclude_ref={result!r}"
    )

    # Sanity: the SAME ref, when base_source is NOT "explicit" (i.e. it
    # came from auto-resolution itself), passes through unchanged - the
    # gate is keyed on base_source, not on the ref's identity.
    result_auto = mod._archive_compaction_base(str(repo), "origin/feat-x", "main-fallback")
    assert result_auto == "origin/feat-x"

    # An explicit base that DOES resolve to the same commit auto-resolution
    # would pick (here "main" and "origin/main" are identical) is allowed
    # through, returned as the durable auto-resolved ref itself.
    result_match = mod._archive_compaction_base(str(repo), "main", "explicit")
    assert result_match == "origin/main"


def test_archive_unproven_explicit_base_mismatch_survives_base_deletion_end_to_end(tmp_path):
    """End-to-end reproduction of the exact scenario the Skeptic
    demonstrated pre-fix: an explicit --base that verifies and shares
    history with the branch, but doesn't match auto-resolution, must
    never become the bundle's prerequisite (compaction is only against
    origin base branches) - proven here by deleting and gc'ing the
    explicit base branch AFTER archiving and showing the restore still
    succeeds, which a compact bundle against that base would NOT survive.

    The unproven branch is forked from feat-x's own tip (not from main),
    so feat-x's tip commit is genuinely the bundle's would-be prerequisite
    under compaction. The archived branch ref itself is also deleted
    below, before gc - otherwise it would keep pinning feat-x's tip as an
    ancestor of its own history, making the branch-and-gc sequence unable
    to orphan anything regardless of which base the bundle was built
    against."""
    repo, origin = init_repo_with_origin(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feat-x")
    (repo / "feat-x-file.txt").write_text("feature work\n")
    _git(repo, "add", "feat-x-file.txt")
    _git(repo, "commit", "-q", "-m", "feat-x work")
    _git(repo, "push", "-q", "origin", "feat-x")

    branch = "worktree-agent-explicit-base-mismatch"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-explicit-base-mismatch", branch)
    _git(repo, "checkout", "-q", "main")

    proc = run_reap(
        repo,
        dry_run=False,
        no_gh=False,
        base="origin/feat-x",
        extra=["--archive-unproven"],
        gh_dir=_fake_gh_dir(tmp_path),
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("ARCHIVED_AND_REMOVED")

    archive_dir = archive_dir_for(repo)
    bundles = sorted(archive_dir.glob("*.bundle"))
    assert len(bundles) == 1

    # The archived branch ref ITSELF must also be deleted here (this tool
    # never deletes it as part of --archive-unproven, by design) - before
    # destroying feat-x below - otherwise it keeps feat-x's tip reachable
    # as its own ancestor and gc can never orphan it, regardless of which
    # base the bundle was built against.
    _git(repo, "branch", "-D", branch)
    # Delete + gc the explicit base branch everywhere - the exact
    # permanent-loss trigger. A compact bundle against feat-x would now be
    # unrestorable ("Repository lacks these prerequisite commits"); one
    # compacted against origin/main has no such dependency.
    _destroy_base_branch_and_gc_everywhere(repo, origin, "feat-x")

    restore_proc = subprocess.run(
        ["git", "-C", str(repo), "fetch", str(bundles[0]), f"refs/heads/{branch}:refs/heads/{branch}"],
        capture_output=True,
        text=True,
    )
    assert restore_proc.returncode == 0, (
        f"restore must succeed even after the explicit base branch is deleted and gc'd, "
        f"since feat-x was never compacted against: {restore_proc.stderr}"
    )


# --------------------------------------------------------------------------
# DS-191 follow-up (closes a regression-test gap in PR #797, `64e4e330`).
#
# The test above proves the guard (`_archive_compaction_base`'s
# explicit-base-mismatch refusal) produces a bundle that SURVIVES the mismatched base being destroyed and gc'd. That refusal
# path is already covered by two existing tests (measured: mutating
# `_archive_compaction_base` to a no-op that always returns
# `resolved_base` unconditionally reddens both
# `test_archive_compaction_base_skips_when_explicit_base_mismatches_auto_resolution`
# and
# `test_archive_unproven_explicit_base_mismatch_survives_base_deletion_end_to_end`).
#
# What was missing is the INVERSE premise: that a compact bundle built
# against that same unsafe base really does become unrestorable once the
# base is destroyed and gc'd. Nothing in this suite proved that a compact
# bundle's `--not <exclude_ref>` prerequisite is genuinely load-bearing
# for restorability - the two guard tests above never construct a compact
# bundle at all, so they cannot speak to what compaction would have cost
# had the guard not refused it.
#
# This test supplies that inverse directly: it calls `_archive_branch_bundle`
# with `exclude_ref` set to the SAME unsafe base (`origin/feat-x`) that
# `_archive_compaction_base` would refuse to use - i.e. it constructs
# exactly the bundle a defect in that guard would produce - then destroys
# and gc's that base (same sequence as the sibling test, both repos) and
# asserts the restore FAILS with git's own prerequisite error. This is an
# observable-restorability assertion, not a return-value or header-line
# proxy (both of those are asserted first, as preconditions, but the
# defect this test guards against is a data-loss defect, so the payoff
# assertion is the actual failed `git fetch` from the bundle).
# --------------------------------------------------------------------------


def test_archive_bundle_compaction_against_unsafe_base_becomes_unrestorable_after_base_destroyed_end_to_end(tmp_path):
    """Fork point: the unproven branch is forked from `feat-x`'s own tip
    (not from `main`), same as the sibling test above and for the same
    reason - `feat-x`'s tip must genuinely be the bundle's prerequisite
    under compaction, or destroying `feat-x` proves nothing."""
    mod = _load_module_directly()
    repo, origin = init_repo_with_origin(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feat-x")
    (repo / "feat-x-file.txt").write_text("feature work\n")
    _git(repo, "add", "feat-x-file.txt")
    _git(repo, "commit", "-q", "-m", "feat-x work")
    _git(repo, "push", "-q", "origin", "feat-x")

    branch = "worktree-agent-unsafe-compact"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-unsafe-compact", branch)
    _git(repo, "checkout", "-q", "main")

    # Bypass `_archive_compaction_base` entirely and pass the unsafe base
    # straight through, exactly as a defect in that guard would - this
    # function has no opinion of its own on whether `exclude_ref` is a
    # durable ref.
    ok, detail, bundle_path, compact = mod._archive_branch_bundle(str(repo), branch, "origin/feat-x")
    assert ok, detail
    assert compact is True, "expected genuine compaction against feat-x's tip"

    header_lines = _bundle_header_lines(bundle_path)
    assert any(line.startswith(b"-") for line in header_lines), (
        f"expected a prerequisite (-prefixed) header line for a genuinely compact "
        f"bundle, got: {header_lines!r}"
    )

    # Remove the worktree and branch ref (this function never does either
    # itself), then destroy + gc `feat-x` on both the working repo and the
    # bare origin - the exact permanent-loss trigger. Sequence matches the
    # sibling test's own reflog-expiry discipline via the shared helper.
    _git(repo, "worktree", "remove", "--force", str(wt))
    _git(repo, "branch", "-D", branch)
    _destroy_base_branch_and_gc_everywhere(repo, origin, "feat-x")

    restore_proc = subprocess.run(
        ["git", "-C", str(repo), "fetch", bundle_path, f"refs/heads/{branch}:refs/heads/{branch}"],
        capture_output=True,
        text=True,
    )
    assert restore_proc.returncode != 0, (
        "expected restore to FAIL once the excluded base (feat-x) is destroyed and "
        "gc'd - this is the exact data-loss failure mode _archive_compaction_base's "
        "explicit-base-mismatch refusal exists to prevent; a restore that succeeds "
        "here would mean the guard defends against nothing"
    )
    assert "prerequisite" in restore_proc.stderr.lower(), restore_proc.stderr


# --------------------------------------------------------------------------
# DS-191 follow-up. `_archive_branch_bundle`'s compaction gate is
# `0 < unique_count < total_count` (bin/ds-cleanup-worktrees:1697). The
# lower bound (`unique_count == 0`, branch fully contained in the exclude
# ref) already has coverage via
# `test_archive_bundle_defensive_guard_skips_empty_exclusion` (a mutation
# widening the gate to admit 0 there is caught because the resulting
# `--not` argv would create an empty bundle, triggering this function's own
# TOCTOU retry path and changing the number of `git bundle create`
# invocations that test asserts on).
#
# The UPPER bound (`unique_count == total_count` - the branch shares NO
# commits with the exclude ref at all, e.g. a genuinely orphaned/disjoint
# history) had no coverage at all: measured directly against this
# checkout, widening the gate to `0 < unique_count <= total_count` left
# all 118 pre-existing tests in this file green. This test closes that
# gap. (It does not assert on restorability, unlike the test above -
# measured separately, a bundle built with `--not <exclude_ref>` against a
# disjoint history records NO prerequisite header line at all regardless
# of whether `--not` was applied, since the traversal never reaches a
# commit reachable from `exclude_ref`; the header assertion below cannot
# discriminate this case and is kept only as a same-shape precondition
# check alongside the sibling tests - the sole discriminating observable
# here is `compact is False`.)
# --------------------------------------------------------------------------


def test_archive_bundle_skips_exclusion_when_branch_shares_no_history_with_base(tmp_path):
    mod = _load_module_directly()
    repo, _origin = init_repo_with_origin(tmp_path)

    # An orphan branch has no common ancestor with `main` at all, so
    # `unique_count == total_count` relative to `main` - the exact upper
    # boundary this gate must refuse to compact against.
    _git(repo, "checkout", "-q", "--orphan", "disjoint-branch")
    _git(repo, "rm", "-rf", "-q", ".")
    (repo / "disjoint.txt").write_text("no shared history with main\n")
    _git(repo, "add", "disjoint.txt")
    _git(repo, "commit", "-q", "-m", "disjoint work")
    branch = "disjoint-branch"

    unique = _git(repo, "rev-list", "--count", branch, "--not", "main").stdout.strip()
    total = _git(repo, "rev-list", "--count", branch).stdout.strip()
    assert unique == total and int(total) > 0, (
        f"precondition: branch must share zero history with the exclude ref "
        f"(unique={unique}, total={total})"
    )

    ok, detail, bundle_path, compact = mod._archive_branch_bundle(str(repo), branch, "main")
    assert ok, detail
    assert compact is False, (
        "expected compaction to be refused when the branch shares no history with "
        "the exclude ref (unique_count == total_count)"
    )

    header_lines = _bundle_header_lines(bundle_path)
    assert not any(line.startswith(b"-") for line in header_lines), (
        f"expected NO prerequisite header line when the branch shares no history "
        f"with the exclude ref, got: {header_lines!r}"
    )


# --------------------------------------------------------------------------
# DS-196: origin-reachability evidence + recent-activity gate. Fork-point-
# explicit fixture scenarios (a)-(e) per the architect plan's step 7.
# --------------------------------------------------------------------------


def _worktree_entry(wt_path: Path, branch: str) -> "worktree_model.WorktreeEntry":
    """Builds a `WorktreeEntry` literal directly (rather than round-tripping
    through `parse_porcelain`) for the in-process `evaluate_entry` calls
    below - simpler, and this suite already exercises `parse_porcelain`
    itself elsewhere."""
    head_sha = _git(wt_path, "rev-parse", "HEAD").stdout.strip()
    return worktree_model.WorktreeEntry(
        path=str(wt_path), head=head_sha, branch=branch, is_detached=False
    )


def _backdate_worktree_files(wt_path: Path, hours_ago: float) -> None:
    """Sets every FILE's mtime under `wt_path` to `hours_ago` in the past,
    skipping `.git` - mirrors `_worktree_activity_hours`'s own prune-dir
    set closely enough for this fixture's purpose (this suite never
    exercises the OTHER pruned dirs, e.g. node_modules, since none of its
    fixtures create them)."""
    target = time.time() - hours_ago * 3600.0
    for dirpath, dirnames, filenames in os.walk(wt_path):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for filename in filenames:
            os.utime(os.path.join(dirpath, filename), (target, target))


# --------------------------------------------------------------------------
# 35. DS-196 scenario (a): reachable-not-ancestor -> REMOVE via
#     origin-reachable. Named mutation: force `_check_origin_reachable` to
#     return `None` unconditionally (NEVER delete it - deleting it raises
#     NameError/KeyError, not a clean fallback) - confirms the identical
#     facts redden to SKIP_UNPROVEN.
# --------------------------------------------------------------------------


def test_ds196_scenario_a_reachable_not_ancestor_removed_via_origin_reachable(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-196a", "worktree-agent-196a", push=False)
    (wt / "unique.txt").write_text("unique work, pushed but not merged into main\n")
    _git(wt, "add", "unique.txt")
    _git(wt, "commit", "-q", "-m", "unique work")
    _git(wt, "push", "-q", "-u", "origin", "worktree-agent-196a")

    fake_gh_dir = _fake_gh_dir(tmp_path)
    monkeypatch.setenv("PATH", f"{fake_gh_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    mod = _load_module_directly()
    entry = _worktree_entry(wt, "worktree-agent-196a")
    kwargs = dict(
        gh_ok=True,
        allow_network=True,
        min_age_hours=0.0,
        strict_ignored=False,
        activity_window_hours=0.0,
        no_origin_reachable_evidence=False,
    )
    result = mod.evaluate_entry(str(repo), entry, mod.WorktreeClass.ISOLATION, "main", **kwargs)
    assert result["outcome"] == "REMOVE", result
    assert result["reason"] == "origin-reachable"

    monkeypatch.setitem(worktree_model._EVIDENCE_CHECKS_LENIENT, "origin_reachable", lambda facts: None)
    mutated = mod.evaluate_entry(str(repo), entry, mod.WorktreeClass.ISOLATION, "main", **kwargs)
    assert mutated["outcome"] == "SKIP_UNPROVEN", mutated


# --------------------------------------------------------------------------
# 36. DS-196 scenario (b): unreachable, unpushed tip -> stays SKIP_UNPROVEN.
#     Keeps run_reap's default (no_gh=True, per the plan's Minor 1 note).
# --------------------------------------------------------------------------


def test_ds196_scenario_b_unreachable_unpushed_stays_unproven(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-196b", "worktree-agent-196b", push=False)
    (wt / "unique.txt").write_text("never pushed anywhere - no origin/* ref can ever contain it\n")
    _git(wt, "add", "unique.txt")
    _git(wt, "commit", "-q", "-m", "unpushed unique work")

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_AMBIGUOUS_NO_PR)"
    assert str(wt) in worktree_paths(repo)


# --------------------------------------------------------------------------
# 37. DS-196 scenario (c): round-N-in-review - clean, idle-past-window,
#     origin-reachable, pr_state == "OPEN" -> stays SKIP_PR_OPEN
#     (Critical-fix regression, QA scenario 7). Named mutation: reordering
#     origin_reachable BEFORE pr_state reddens the identical facts to
#     REMOVE.
# --------------------------------------------------------------------------


def test_ds196_scenario_c_open_pr_wins_over_origin_reachable(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-196c", "worktree-agent-196c", push=False)
    (wt / "unique.txt").write_text("work behind an open PR, already pushed\n")
    _git(wt, "add", "unique.txt")
    _git(wt, "commit", "-q", "-m", "unique work")
    _git(wt, "push", "-q", "-u", "origin", "worktree-agent-196c")

    proc = run_reap(repo, dry_run=False, no_gh=False, gh_dir=_fake_gh_dir(tmp_path, pr_state="OPEN"))
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_UNPROVEN (SKIP_PR_OPEN)"
    assert str(wt) in worktree_paths(repo)


def test_ds196_scenario_c_reorder_mutation_reddens_to_remove(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-196c2", "worktree-agent-196c2", push=False)
    (wt / "unique.txt").write_text("work behind an open PR, already pushed\n")
    _git(wt, "add", "unique.txt")
    _git(wt, "commit", "-q", "-m", "unique work")
    _git(wt, "push", "-q", "-u", "origin", "worktree-agent-196c2")

    fake_gh_dir = _fake_gh_dir(tmp_path, pr_state="OPEN")
    monkeypatch.setenv("PATH", f"{fake_gh_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    mod = _load_module_directly()
    entry = _worktree_entry(wt, "worktree-agent-196c2")
    kwargs = dict(
        gh_ok=True,
        allow_network=True,
        min_age_hours=0.0,
        strict_ignored=False,
        activity_window_hours=0.0,
        no_origin_reachable_evidence=False,
    )
    baseline = mod.evaluate_entry(str(repo), entry, mod.WorktreeClass.ISOLATION, "main", **kwargs)
    assert baseline["outcome"] == "SKIP_UNPROVEN"
    assert baseline["reason"] == "SKIP_PR_OPEN"

    mutated_order = (
        "merge_evidence",
        "content_subsumption",
        "origin_reachable",
        "pr_state",
        "ls_remote_status",
    )

    def _mutated_disposition_for(entry_, wt_class_, facts_, **kw):
        kw.setdefault("merge_evidence_order", mutated_order)
        return worktree_model.disposition_for(entry_, wt_class_, facts_, **kw)

    monkeypatch.setattr(mod, "disposition_for", _mutated_disposition_for)
    mutated = mod.evaluate_entry(str(repo), entry, mod.WorktreeClass.ISOLATION, "main", **kwargs)
    assert mutated["outcome"] == "REMOVE", mutated


# --------------------------------------------------------------------------
# 38. DS-196 scenario (d): stale-remote-tracking-ref caveat - after the
#     origin branch is deleted upstream (but the LOCAL origin/<branch>
#     remote-tracking ref is never pruned) plus reflog-expire-before-gc on
#     BOTH the working repo and the bare origin, origin_reachable still
#     reports "reachable" via the surviving local ref (QA scenario 9).
# --------------------------------------------------------------------------


def test_ds196_scenario_d_stale_remote_tracking_ref_still_reachable(tmp_path):
    repo, origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-196d"
    wt = add_worktree(repo, ".claude/worktrees/agent-196d", branch, push=False)
    (wt / "unique.txt").write_text("squash-merged upstream; origin branch later deleted\n")
    _git(wt, "add", "unique.txt")
    _git(wt, "commit", "-q", "-m", "unique work")
    _git(wt, "push", "-q", "-u", "origin", branch)

    # Delete the branch DIRECTLY on the bare origin repo (simulating a
    # squash-merge-and-delete upstream flow performed by someone else, or
    # via the GitHub UI/API) rather than `git push origin --delete` FROM
    # `repo` - measured: `push --delete` from the owning repo also deletes
    # that repo's OWN local `origin/<branch>` remote-tracking ref as a
    # side effect of the push round-trip, defeating the very staleness
    # this scenario needs. Deleting on the bare repo directly leaves
    # `repo`'s local `origin/<branch>` ref untouched (no `git remote
    # prune origin` ever runs here) - which is exactly what
    # `_compute_origin_reachable`'s `git branch -r --contains` reads (a
    # purely local git call, no network round-trip).
    subprocess.run(["git", "-C", str(origin), "branch", "-D", branch], capture_output=True, text=True, check=True)

    # Reflog-expire BEFORE gc on BOTH repos (`git gc --prune=now` alone
    # does NOT expire reflog entries - see this file's DS-191 comment
    # above) - proves the surviving reachability comes from the real
    # origin/<branch> ref, not from reflog-only reachability that a gc
    # would otherwise have left dangling.
    subprocess.run(
        ["git", "-C", str(origin), "reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all"],
        capture_output=True,
        text=True,
    )
    subprocess.run(["git", "-C", str(origin), "gc", "--prune=now", "--aggressive"], capture_output=True, text=True)
    _git(repo, "reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all")
    subprocess.run(["git", "-C", str(repo), "gc", "--prune=now", "--aggressive"], capture_output=True, text=True)

    proc = run_reap(repo, dry_run=False, no_gh=False, gh_dir=_fake_gh_dir(tmp_path))
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "REMOVE (origin-reachable)", result
    assert str(wt) not in worktree_paths(repo)


# --------------------------------------------------------------------------
# 39. DS-196 scenario (e): recent-activity gate - a worktree with a file
#     touched inside `--activity-window-hours` is SKIP_RECENT_ACTIVITY
#     regardless of otherwise-trivial REMOVE-eligible evidence; once idle
#     past the window (backdated mtimes) it proceeds to REMOVE. Named
#     mutation: defeating `_worktree_activity_hours` (simulating the gate
#     being removed) reddens the pre-window assertion.
#
#     DS-245 renumbering: this is now gate 6, checked after the lock, self
#     and age gates - not "immediately after the age floor" at 4.5. The
#     added `min_age_hours=None` leg is the R7 protection: gate 6 stayed
#     UNCONDITIONAL when gate 5 became conditional, so an omitted
#     `--min-age-hours` must not take the liveness gate down with it. Named
#     reddening mutation for that leg: wrap the activity check in
#     `if min_age_hours is not None:` the way gate 5 is wrapped (or the
#     existing `:3140` mutation, `_worktree_activity_hours` -> `1e9`).
# --------------------------------------------------------------------------


def test_ds196_scenario_e_recent_activity_gated_then_removed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    # Zero unique commits - trivially REMOVE-eligible via ancestor-of-base
    # once the activity gate clears, isolating this test to the activity
    # gate alone.
    wt = add_worktree(repo, ".claude/worktrees/agent-196e", "worktree-agent-196e", push=False)

    proc_inside_window = run_reap(repo, dry_run=True, activity_window_hours="1000000")
    assert proc_inside_window.returncode == 0, proc_inside_window.stderr
    result_inside = outcomes(proc_inside_window.stdout)
    assert result_inside[str(wt)] == "SKIP_RECENT_ACTIVITY"
    assert str(wt) in worktree_paths(repo)

    # DS-245 (R7): with the age gate OFF entirely, gate 6 still fires.
    proc_no_floor = run_reap(
        repo, dry_run=True, min_age_hours=None, activity_window_hours="1000000"
    )
    assert proc_no_floor.returncode == 0, proc_no_floor.stderr
    result_no_floor = outcomes(proc_no_floor.stdout)
    assert result_no_floor[str(wt)] == "SKIP_RECENT_ACTIVITY", result_no_floor
    assert "skipped-too-young=0" in summary_line(proc_no_floor.stdout)
    assert str(wt) in worktree_paths(repo)

    _backdate_worktree_files(wt, hours_ago=20.0)
    proc_after = run_reap(repo, dry_run=False, activity_window_hours="1")
    assert proc_after.returncode == 0, proc_after.stderr
    result_after = outcomes(proc_after.stdout)
    assert result_after[str(wt)] == "REMOVE (ancestor-of-base)"
    assert str(wt) not in worktree_paths(repo)


def test_ds196_scenario_e_mutation_defeating_activity_gate_reddens(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-196e2", "worktree-agent-196e2", push=False)

    mod = _load_module_directly()
    entry = _worktree_entry(wt, "worktree-agent-196e2")
    kwargs = dict(
        gh_ok=False,
        allow_network=False,
        min_age_hours=0.0,
        strict_ignored=False,
        activity_window_hours=1000000.0,
        no_origin_reachable_evidence=False,
    )
    baseline = mod.evaluate_entry(str(repo), entry, mod.WorktreeClass.ISOLATION, "main", **kwargs)
    assert baseline["outcome"] == "SKIP_RECENT_ACTIVITY"

    # Named mutation: simulates the gate being removed/defeated by forcing
    # the underlying activity reading to always report an ancient elapsed
    # time, regardless of real file mtimes.
    monkeypatch.setattr(mod, "_worktree_activity_hours", lambda path: 1e9)
    mutated = mod.evaluate_entry(str(repo), entry, mod.WorktreeClass.ISOLATION, "main", **kwargs)
    assert mutated["outcome"] == "REMOVE", mutated


# --------------------------------------------------------------------------
# 40. DS-196: bucket-sum-equals-entries invariant extended to
#     SKIP_RECENT_ACTIVITY (QA scenario 4). Mutation: renaming the bucket
#     off the SKIP_ prefix reddens this test's own `startswith("skipped-")`
#     filter, proving the naming convention this filter (and the real
#     tool's `_field_name` helper) depends on is load-bearing.
# --------------------------------------------------------------------------


def test_ds196_bucket_sum_includes_recent_activity(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt_remove = add_worktree(repo, ".claude/worktrees/agent-196f-remove", "worktree-agent-196f-remove", push=False)
    _backdate_worktree_files(wt_remove, hours_ago=2000.0)
    add_worktree(repo, ".claude/worktrees/agent-196f-active", "worktree-agent-196f-active", push=False)

    proc = run_reap(repo, dry_run=True, activity_window_hours="1000")
    assert proc.returncode == 0, proc.stderr
    line = summary_line(proc.stdout)
    counts = bucket_counts(line)
    entries = counts.pop("entries")
    removed = counts.pop("removed")
    counts.pop("pruned-admin", None)
    assert counts.get("skipped-recent-activity", 0) >= 1
    skip_sum = sum(v for k, v in counts.items() if k.startswith("skipped-"))
    assert removed + skip_sum == entries, f"bucket sum {removed + skip_sum} != entries {entries} (line: {line})"


def test_ds196_bucket_sum_mutation_renaming_off_skip_prefix_reddens(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt_remove = add_worktree(repo, ".claude/worktrees/agent-196g-remove", "worktree-agent-196g-remove", push=False)
    _backdate_worktree_files(wt_remove, hours_ago=2000.0)
    add_worktree(repo, ".claude/worktrees/agent-196g-active", "worktree-agent-196g-active", push=False)

    proc = run_reap(repo, dry_run=True, activity_window_hours="1000")
    assert proc.returncode == 0, proc.stderr
    line = summary_line(proc.stdout)
    counts = bucket_counts(line)
    entries = counts.pop("entries")
    removed = counts.pop("removed")
    counts.pop("pruned-admin", None)

    if "skipped-recent-activity" in counts:
        counts["recent-activity"] = counts.pop("skipped-recent-activity")
    skip_sum = sum(v for k, v in counts.items() if k.startswith("skipped-"))
    assert removed + skip_sum != entries, (
        "expected the bucket-sum invariant to break once the bucket is renamed off the "
        "SKIP_ prefix - if this holds, the invariant silently tolerates a non-conforming "
        "outcome name"
    )


# --------------------------------------------------------------------------
# DS-216: --measure-size byte reporting. Every assertion below names the
# mutation that would redden it, per the ticket's mutation-testing
# requirement.
# --------------------------------------------------------------------------

REPO_ROOT = SCRIPT.resolve().parent.parent


def _write_padding(path: Path, name: str, kb: int) -> None:
    """Writes an uncommitted file of approximately `kb` KiB - used to give
    a worktree a size large enough to distinguish it from a near-empty one
    in `du -sk` output."""
    (path / name).write_bytes(b"x" * (kb * 1024))


def _fake_du_dir(tmp_path: Path, *, exit_code: int = 1) -> Path:
    """A directory containing a stub `du` that always exits nonzero (no
    stdout) - simulates `_measure_size_kb`'s failure path (the same
    `proc.returncode != 0` branch a real timeout hits) without waiting on
    the real 300s bound."""
    bin_dir = tmp_path / "fake-du-bin"
    bin_dir.mkdir(exist_ok=True)
    du = bin_dir / "du"
    du.write_text(f"#!/usr/bin/env bash\nexit {exit_code}\n")
    du.chmod(0o755)
    return bin_dir


def run_reap_measure(repo: Path, *, dry_run: bool, du_dir: Path = None, extra=None) -> subprocess.CompletedProcess:
    """Like `run_reap`, but exposes `--measure-size` and an optional PATH
    override so a stub `du` can be substituted ahead of the real one."""
    all_extra = ["--measure-size"] + (extra or [])
    cmd = [
        sys.executable,
        str(SCRIPT),
        "--repo",
        str(repo),
        "--base",
        "main",
        "--explain",
        "--no-gh",
        "--min-age-hours",
        "0",
        "--activity-window-hours",
        "0",
    ] + all_extra
    if dry_run:
        cmd.append("--dry-run")
    env = dict(os.environ)
    if du_dir is not None:
        env["PATH"] = f"{du_dir}{os.pathsep}{env.get('PATH', '')}"
    return subprocess.run(cmd, capture_output=True, text=True, env=env)


def test_measure_size_before_removal_reports_nonzero_reclaimed(tmp_path):
    """Mutation: move the `du` call in `_run_repo`'s live removal loop to
    AFTER `_salvage_and_remove` runs -> the path no longer exists, `du -sk`
    fails, and `reclaimed_kb` collapses to 0 with `size_unknown_count`
    nonzero even though the worktree had real, measurable content."""
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-size-a", "worktree-agent-size-a", push=False)
    # No uncommitted content added - the checked-out README.md alone gives
    # a small nonzero measurable size, and any uncommitted addition here
    # would flip the entry to SKIP_DIRTY instead of REMOVE.

    proc = run_reap_measure(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    line = summary_line(proc.stdout)
    counts = bucket_counts(line)
    assert counts.get("size_unknown_count", -1) == 0, line
    assert counts.get("reclaimed_kb", 0) > 0, line
    assert str(wt) not in worktree_paths(repo)


def test_dry_run_and_live_run_use_different_size_labels(tmp_path):
    """Mutation: give the live run the same field name the dry-run branch
    uses (e.g. hardcode `would_reclaim_kb` unconditionally) -> the
    field-name assertions below redden because the "wrong" label appears
    in the run where it must be absent."""
    repo, _origin = init_repo_with_origin(tmp_path)
    add_worktree(repo, ".claude/worktrees/agent-size-b", "worktree-agent-size-b", push=False)

    dry_proc = run_reap_measure(repo, dry_run=True)
    assert dry_proc.returncode == 0, dry_proc.stderr
    dry_line = summary_line(dry_proc.stdout)
    assert "would_reclaim_kb=" in dry_line, dry_line
    assert "reclaimed_kb=" not in dry_line, dry_line

    live_proc = run_reap_measure(repo, dry_run=False)
    assert live_proc.returncode == 0, live_proc.stderr
    live_line = summary_line(live_proc.stdout)
    assert "reclaimed_kb=" in live_line, live_line
    assert "would_reclaim_kb=" not in live_line, live_line


def test_measure_size_helper_timeout_returns_none_never_zero():
    """Direct unit test of `_measure_size_kb`'s own timeout path (a
    hanging `du`), distinct from the failure-path end-to-end test below.
    Mutation: change the `except subprocess.TimeoutExpired` handling (in
    the shared `_run` wrapper this helper delegates to) so a timed-out
    call is treated as returncode 0 with empty/zero stdout -> this
    assertion reddens because it would then see `0`, not `None`."""
    mod = _load_module_directly()
    bin_dir = Path(tempfile.mkdtemp())
    du = bin_dir / "du"
    du.write_text("#!/usr/bin/env bash\nsleep 5\n")
    du.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = env["PATH"]
    try:
        result = mod._measure_size_kb("/tmp", timeout=0.3)
    finally:
        os.environ["PATH"] = old_path
    assert result is None, f"expected None on timeout, got {result!r}"


def test_measure_size_failure_excluded_from_total_and_counted(tmp_path):
    """End-to-end: a `du` that fails (same `returncode != 0` branch a real
    timeout hits) must yield `size_unknown: true` for that entry, excluded
    from `reclaimed_kb`, with `size_unknown_count` incremented. Mutation:
    `return 0` instead of `None` on failure -> `size_unknown_count` would
    stay 0 and the (fabricated) 0 would silently vanish into the total
    without ever being visible as unknown - this assertion reddens on that
    mutation because it requires the count to be exactly 1."""
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-size-c", "worktree-agent-size-c", push=False)

    du_dir = _fake_du_dir(tmp_path)
    proc = run_reap_measure(repo, dry_run=False, du_dir=du_dir)
    assert proc.returncode == 0, proc.stderr
    line = summary_line(proc.stdout)
    counts = bucket_counts(line)
    assert counts.get("size_unknown_count", 0) == 1, line
    assert counts.get("reclaimed_kb", -1) == 0, line
    result = outcomes(proc.stdout)
    assert "size_unknown=true" in result[str(wt)], result[str(wt)]


def test_measure_size_unknown_not_counted_when_removal_fails(tmp_path):
    """Round-3 Skeptic Minor 2 regression: `size_unknown_count` means
    "bytes missing from a total" - an entry whose `du` measurement fails
    AND whose subsequent `git worktree remove` also fails contributes to
    NO total either way (it is excluded via `SKIP_REMOVE_FAILED`, not
    `REMOVE`), so counting it as unknown falsely fires the FLOOR note for
    a run where every total this tool actually reports IS exact. Mutation:
    revert the live REMOVE loop's `size_unknown_count` bump to fire
    immediately after `_measure_into` (its pre-fix location, ahead of
    `_salvage_and_remove`) instead of only inside the `outcome["removed"]`
    branch -> `size_unknown_count` becomes 1 even though `reclaimed_kb`
    correctly stays 0 and the FLOOR note fires spuriously, reddening the
    assertions below."""
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-size-rmfail", "worktree-agent-size-rmfail", push=False)

    du_dir = _fake_du_dir(tmp_path)
    git_dir = _fake_git_dir_remove_fails(tmp_path)
    env = dict(os.environ)
    env["PATH"] = f"{git_dir}{os.pathsep}{du_dir}{os.pathsep}{env.get('PATH', '')}"
    cmd = [
        sys.executable,
        str(SCRIPT),
        "--repo",
        str(repo),
        "--base",
        "main",
        "--explain",
        "--no-gh",
        "--min-age-hours",
        "0",
        "--activity-window-hours",
        "0",
        "--measure-size",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_REMOVE_FAILED"), result[str(wt)]
    line = summary_line(proc.stdout)
    counts = bucket_counts(line)
    assert counts.get("reclaimed_kb", -1) == 0, line
    assert counts.get("size_unknown_count", -1) == 0, line
    assert "could not be measured" not in proc.stdout, proc.stdout


def test_reclaimable_by_gc_kb_exists_nowhere():
    """Mutation: add a `reclaimable_by_gc_kb` key to any row dict (summary
    fields, `--explain` output, or `--report --json` rows) -> the
    JSON-schema check below reddens. Scoped to the actual output surfaces
    (summary line, --explain, --report --json rows) rather than a raw
    whole-source grep - this tool's own --measure-size doc deliberately
    NAMES `reclaimable_by_gc_kb` in prose to document why it was rejected,
    which a naive source-string check would false-positive on."""
    repo, _origin = init_repo_with_origin(tmp_path=Path(tempfile.mkdtemp()))
    add_worktree(repo, ".claude/worktrees/agent-size-gc", "worktree-agent-size-gc", push=False)

    single_repo_proc = run_reap_measure(repo, dry_run=False)
    assert single_repo_proc.returncode == 0, single_repo_proc.stderr
    assert "reclaimable_by_gc_kb" not in single_repo_proc.stdout

    cmd = [
        sys.executable,
        str(SCRIPT),
        "--multi-repo",
        "--repo",
        str(repo),
        "--report",
        "--json",
        "--measure-size",
        "--no-gh",
        "--min-age-hours",
        "0",
        "--activity-window-hours",
        "0",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    for row in payload["rows"]:
        assert "reclaimable_by_gc_kb" not in row, row


def test_dirty_unreclaimable_never_summed_into_reclaimed(tmp_path):
    """A dirty worktree with a LARGE uncommitted file must never inflate
    `reclaimed_kb` - only the small REMOVE-eligible worktree's own size may
    appear there. Mutation: fold `dirty_unreclaimable_kb` into the reclaim
    total (e.g. `reclaimed_kb = reclaim_total_kb + dirty_unreclaimable_kb`)
    -> `reclaimed_kb` would balloon past the dirty entry's ~4096 KB
    padding, reddening the upper-bound assertion below."""
    repo, _origin = init_repo_with_origin(tmp_path)
    # No uncommitted content on the REMOVE-eligible entry - any addition
    # here would flip it to SKIP_DIRTY, defeating the scenario. Its size
    # is whatever the checked-out README.md alone occupies (a few KB).
    add_worktree(repo, ".claude/worktrees/agent-size-small", "worktree-agent-size-small", push=False)
    dirty_wt = add_worktree(repo, ".claude/worktrees/agent-size-dirty", "worktree-agent-size-dirty", push=False)
    _write_padding(dirty_wt, "huge.bin", 4096)  # SKIP_DIRTY, ~4 MB

    proc = run_reap_measure(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    line = summary_line(proc.stdout)
    counts = bucket_counts(line)
    assert counts.get("dirty_unreclaimable_kb", 0) >= 4000, line
    assert counts.get("reclaimed_kb", 0) < 1000, (
        f"reclaimed_kb ({counts.get('reclaimed_kb')}) appears to include the dirty entry's "
        f"padding - it must reflect only the small REMOVE-eligible entry (line: {line})"
    )
    assert str(dirty_wt) in worktree_paths(repo)  # dirty entry is never removed


def test_report_json_rows_carry_size_fields_and_are_summable(tmp_path):
    """`--report --json` rows (multi-repo, deep tier) must carry the three
    size fields so a caller can sum across rows without a KeyError.
    Mutation: drop `would_reclaim_kb` (or either sibling field) from the
    row dict built in `_deep_report_row` -> the direct key access below
    raises KeyError, reddening this test."""
    repo_a, _origin_a = init_repo_with_origin(tmp_path, name="repo-a")
    add_worktree(repo_a, ".claude/worktrees/agent-size-ra", "worktree-agent-size-ra", push=False)
    repo_b, _origin_b = init_repo_with_origin(tmp_path, name="repo-b")
    add_worktree(repo_b, ".claude/worktrees/agent-size-rb", "worktree-agent-size-rb", push=False)

    cmd = [
        sys.executable,
        str(SCRIPT),
        "--multi-repo",
        "--repo",
        str(repo_a),
        "--repo",
        str(repo_b),
        "--report",
        "--json",
        "--measure-size",
        "--no-gh",
        "--min-age-hours",
        "0",
        "--activity-window-hours",
        "0",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["tier"] == "deep"
    total_would_reclaim = sum(row["would_reclaim_kb"] for row in payload["rows"])
    total_dirty = sum(row["dirty_unreclaimable_kb"] for row in payload["rows"])
    total_unknown = sum(row["size_unknown_count"] for row in payload["rows"])
    assert total_would_reclaim > 0
    assert total_dirty == 0
    assert total_unknown == 0


def test_archive_unproven_measure_size_reports_nonzero_reclaimed(tmp_path):
    """Round-2 Skeptic Major 1 regression: the --archive-unproven removal
    path never called `_measure_into` (or its pre-extraction equivalent) at
    all before this fix - the missing 6th measure-and-stamp call site the
    Major-4 duplication cleanup exposed. A real 5 MB ARCHIVED_AND_REMOVED
    worktree used to report `reclaimed_kb=0 size_unknown_count=0` with no
    floor NOTE and no per-entry `--explain` marker, despite having real,
    measurable content. Mutation: delete the `_measure_into(r)` call this
    fix added right before `_salvage_and_remove` in the archive loop, OR
    drop `"ARCHIVED_AND_REMOVED"` from `reclaim_total_kb`'s outcome filter
    -> either change collapses `reclaimed_kb` back to 0 for this
    checked-out-content-only worktree, reddening the assertions below.
    Confirmed failing against the pre-fix code (see the fix summary for the
    exact mutation-test observation)."""
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-archive-size"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-archive-size", branch)

    proc = run_reap(
        repo,
        dry_run=False,
        no_gh=False,
        extra=["--archive-unproven", "--measure-size"],
        gh_dir=_fake_gh_dir(tmp_path),
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("ARCHIVED_AND_REMOVED")
    assert str(wt) not in worktree_paths(repo)

    line = summary_line(proc.stdout)
    counts = bucket_counts(line)
    assert counts.get("size_unknown_count", -1) == 0, line
    assert counts.get("reclaimed_kb", 0) > 0, line
    assert "size_kb=" in proc.stdout, proc.stdout


def test_archive_unproven_dry_run_measure_size_reports_nonzero_would_reclaim(tmp_path):
    """Round-3 Skeptic Major A regression: the DRY-RUN leg of
    `--archive-unproven --measure-size` never measured archive-eligible
    entries at all - `would_reclaim_kb` silently omitted their bytes while
    `size_unknown_count` stayed 0, a false certificate of exactness on the
    exact figure an operator reads to decide whether to authorize a real
    `--archive-unproven` sweep. Reproduced by the reviewer: `dry=0` versus
    `live=3920` on an identical tree. Mutation: delete the
    `_measure_into(r)` loop this fix added in the archive dry-run `else`
    leg, OR drop `archive_would_reclaim_kb` from `reclaim_total_kb`'s sum
    -> `would_reclaim_kb` collapses back to 0 for this checked-out-
    content-only worktree, reddening the assertion below. Confirmed
    failing against the pre-fix code (see the fix summary for the exact
    mutation-test observation)."""
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-archive-dry-size"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-archive-dry-size", branch)

    proc = run_reap(
        repo,
        dry_run=True,
        no_gh=False,
        extra=["--archive-unproven", "--measure-size"],
        gh_dir=_fake_gh_dir(tmp_path),
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_UNPROVEN")
    assert str(wt) in worktree_paths(repo)
    line = summary_line(proc.stdout)
    counts = bucket_counts(line)
    assert counts.get("would_reclaim_kb", 0) > 0, line
    assert counts.get("size_unknown_count", -1) == 0, line
    assert "size_kb=" in proc.stdout, proc.stdout


def test_report_measure_size_without_json_prints_totals(tmp_path):
    """Round-2 Skeptic Major 2 regression: `--report --measure-size`
    WITHOUT `--json` used to run the full `du -sk` walk (`_deep_report_row`
    already measures every REMOVE/SKIP_DIRTY entry regardless of `--json`)
    and print nothing extra at all - output was byte-identical to the same
    run without `--measure-size`, for minutes of wasted I/O on a large
    sweep. Mutation: remove the `report_size_totals` table-column/NOTE
    block from `_run_report`'s non-JSON branch -> both the size columns and
    the grand-total NOTE disappear, reddening the assertions below."""
    repo, _origin = init_repo_with_origin(tmp_path, name="repo-report-size")
    add_worktree(repo, ".claude/worktrees/agent-report-size", "worktree-agent-report-size", push=False)

    common = [
        sys.executable,
        str(SCRIPT),
        "--multi-repo",
        "--repo",
        str(repo),
        "--report",
        "--no-gh",
        "--min-age-hours",
        "0",
        "--activity-window-hours",
        "0",
    ]
    baseline = subprocess.run(common, capture_output=True, text=True)
    assert baseline.returncode == 0, baseline.stderr

    measured = subprocess.run(common + ["--measure-size"], capture_output=True, text=True)
    assert measured.returncode == 0, measured.stderr
    assert measured.stdout != baseline.stdout, (
        "--report --measure-size produced output identical to the same run without "
        "--measure-size - the du walk ran but nothing was printed for it"
    )
    assert "would_reclaim_kb" in measured.stdout, measured.stdout
    assert "NOTE: totals across" in measured.stdout, measured.stdout


def test_report_json_measure_size_includes_totals_and_caveat(tmp_path):
    """Round-2 Skeptic Minor regression: `--report --json --measure-size`
    used to emit raw per-row byte figures with no caveat attached anywhere
    on that surface - a JSON consumer had no way to learn the figures were
    working-tree-only, or that any were unmeasured. Mutation: drop the
    `payload["totals"]`/`payload["measure_size_caveat"]` block from
    `_run_report`'s JSON branch -> the key lookups below raise KeyError,
    reddening this test."""
    repo, _origin = init_repo_with_origin(tmp_path, name="repo-report-json-size")
    add_worktree(
        repo, ".claude/worktrees/agent-report-json-size", "worktree-agent-report-json-size", push=False
    )

    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--multi-repo",
            "--repo",
            str(repo),
            "--report",
            "--json",
            "--measure-size",
            "--no-gh",
            "--min-age-hours",
            "0",
            "--activity-window-hours",
            "0",
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["totals"]["would_reclaim_kb"] > 0, payload
    assert "measure_size_caveat" in payload
    assert "object store" in payload["measure_size_caveat"]


def _invocation_lines(text: str, pattern: str) -> str:
    """Return the actual invocation line(s) matching `pattern` from a
    caller script/doc, joined into one string for a substring check -
    NEVER the whole file (round-3 Skeptic Minor 3 fix: a whole-file
    `"--measure-size" not in text` check would go false-red the moment
    `--measure-size` was merely documented/discussed anywhere in these
    files, e.g. in a comment explaining why it is NOT passed, without
    anything ever actually invoking it that way). A matched line that ends
    in a shell line-continuation backslash pulls in its continuation
    line(s) too, so a wrapped invocation is read whole."""
    lines = text.splitlines()
    matched = []
    i = 0
    while i < len(lines):
        if re.search(pattern, lines[i]):
            block = [lines[i]]
            while block[-1].rstrip().endswith("\\") and i + 1 < len(lines):
                i += 1
                block.append(lines[i])
            matched.append("\n".join(block))
        i += 1
    assert matched, f"no invocation line matched {pattern!r} - fixture/pattern drift, not a passing assertion"
    return "\n".join(matched)


def test_measure_size_never_passed_by_automatic_callers():
    """Mutation: add `--measure-size` to any automatic caller's own
    invocation of this tool (`bin/ds-base-sync`, or either call in
    `hooks/session-start-wrap.sh` - the count and the SessionStart sweep)
    -> the corresponding assertion below fails, reddening this test.

    Round-3 Skeptic Minor 3 fix: scoped to each file's actual
    `ds-cleanup-worktrees` INVOCATION line(s) via `_invocation_lines`,
    never the whole file - the whole-file form would falsely redden the
    moment any of these files so much as documents `--measure-size` in
    prose (e.g. this very round's docstring widening), which is not an
    invocation and must remain legal.
    """
    session_start = (REPO_ROOT / "hooks" / "session-start-wrap.sh").read_text()
    base_sync = (REPO_ROOT / "bin" / "ds-base-sync").read_text()

    session_start_invocations = _invocation_lines(session_start, r'\$DS_CLEANUP_BIN"\s+--')
    base_sync_invocation = _invocation_lines(base_sync, r'\$_ds_cleanup_worktrees"\s+--')

    assert "--min-age-hours 24" in session_start_invocations, "precondition: the sweep launch line is scanned"
    assert "--measure-size" not in session_start_invocations
    assert "--measure-size" not in base_sync_invocation


# --------------------------------------------------------------------------
# DS-219: `git status --porcelain` C-quotes a path containing a space, a
# double quote, a backslash, or a non-ASCII byte - independent of
# `core.quotepath` (which controls only octal-escaping of non-ASCII bytes
# INSIDE the quotes, not whether quoting happens at all). Before the fix,
# `_git_status_and_ignored` extracted the raw `!! `-prefixed text without
# unquoting it, so a quoted protected path (e.g. a `*.local` file with a
# space in its name) silently failed every downstream basename/pattern
# match and the guard failed OPEN - the worktree became eligible for
# removal despite holding irreplaceable protected content.
#
# Every scenario below drives REAL `git status --porcelain` output against
# a REAL file with an awkward name - never a hand-constructed porcelain
# string, since the quoting behavior under test is git's own and a
# hand-built fixture would validate the fixture, not the fix.
# --------------------------------------------------------------------------


def test_protected_content_with_space_in_name_blocks_removal(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "*.local\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-space", "worktree-agent-space", push=False)
    target = wt / "config with space.local"
    target.write_text("SECRET=1\n")

    # Precondition proving the hazard is real: plain git porcelain output
    # for this exact file is quoted.
    ignored_status = subprocess.run(
        ["git", "-C", str(wt), "status", "--porcelain", "--ignored=matching"],
        capture_output=True,
        text=True,
    )
    assert '"config with space.local"' in ignored_status.stdout, ignored_status.stdout

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_PROTECTED_CONTENT"), result[str(wt)]
    assert str(wt) in worktree_paths(repo)
    assert target.exists(), "the space-named protected file must survive"


def test_protected_content_with_embedded_quote_blocks_removal(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, ".env*\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-quote", "worktree-agent-quote", push=False)
    target_name = '.env"weird'
    target = wt / target_name
    os.close(os.open(str(target).encode("utf-8"), os.O_CREAT | os.O_WRONLY, 0o644))
    target.write_text("SECRET=1\n")

    ignored_status = subprocess.run(
        ["git", "-C", str(wt), "status", "--porcelain", "--ignored=matching"],
        capture_output=True,
        text=True,
    )
    assert "weird" in ignored_status.stdout and "\\\"" in ignored_status.stdout, ignored_status.stdout

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_PROTECTED_CONTENT"), result[str(wt)]
    assert str(wt) in worktree_paths(repo)
    assert target.exists(), "the embedded-quote protected file must survive"


def test_protected_content_with_non_ascii_blocks_removal(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "*.local\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-nonascii", "worktree-agent-nonascii", push=False)
    # U+2713 (CHECK MARK) has no NFC/NFD decomposition ambiguity, avoiding
    # any macOS filesystem Unicode-normalization confound.
    raw_name = "config✓.local"
    target_path = wt / raw_name
    os.close(os.open(str(target_path).encode("utf-8"), os.O_CREAT | os.O_WRONLY, 0o644))
    with open(target_path, "wb") as f:
        f.write(b"SECRET=1\n")

    # Derive the actual on-disk filename from a real directory listing -
    # never hand-assert the string, since the filesystem may normalize it.
    on_disk_names = [p.name for p in wt.iterdir() if p.name.startswith("config")]
    assert len(on_disk_names) == 1, on_disk_names
    actual_target = wt / on_disk_names[0]

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("SKIP_PROTECTED_CONTENT"), result[str(wt)]
    assert str(wt) in worktree_paths(repo)
    assert actual_target.exists(), "the non-ASCII-named protected file must survive"


def test_git_status_and_ignored_unquotes_offenders(tmp_path):
    """Unit-level: `_git_status_and_ignored` must return the UNQUOTED,
    human-readable path in its `offenders` list, not the raw quoted form
    git emits - covering the same consumer `SKIP_PROTECTED_CONTENT`
    reporting reads from (`:2569`)."""
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "*.local\n")
    (repo / "config with space.local").write_text("SECRET=1\n")

    _dirty_status, offenders = ds_cleanup_worktrees._git_status_and_ignored(str(repo), False)
    assert "config with space.local" in offenders, offenders
    assert not any(o.startswith('"') for o in offenders), offenders


# --------------------------------------------------------------------------
# OUT_OF_TREE (worktree cleanup blind spots): a git-registered worktree
# physically outside the repo's directory tree is evidence-gated, not a
# blind SKIP_UNMANAGED. See bin/tests/worktree_model.py's classify_entry
# bifurcation on host==repo_root.
# --------------------------------------------------------------------------


def test_evaluate_entry_out_of_tree_reaches_evidence_gates(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "fix/external"
    # `add_worktree` joins `repo / rel_path`; Path discards the left operand
    # when the right is absolute (`Path('/repo') / '/abs/path' ==
    # Path('/abs/path')`, verified by execution), so passing an absolute
    # `rel_path` builds a genuinely out-of-tree worktree with the existing
    # helper - no new helper needed.
    external_path = add_worktree(repo, str(tmp_path / "external-wt"), branch, push=False)

    mod = _load_module_directly()
    entry = _worktree_entry(external_path, branch)
    result = mod.evaluate_entry(
        str(repo),
        entry,
        mod.WorktreeClass.OUT_OF_TREE,
        "main",
        gh_ok=False,
        allow_network=False,
        min_age_hours=0.0,
        strict_ignored=False,
        activity_window_hours=0.0,
    )
    assert result["outcome"] == "REMOVE", result

    # Reddening mutation: change evaluate_entry's
    # `if wt_class is WorktreeClass.UNMANAGED:` guard to
    # `if wt_class in (WorktreeClass.UNMANAGED, WorktreeClass.OUT_OF_TREE):`
    # -> reddens to SKIP_UNMANAGED.


def test_evaluate_entry_out_of_tree_removed_via_origin_reachable(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "fix/external-origin-reachable"
    # Ordering matters (round-3 minor 1): push AFTER the unique commit
    # exists, not at creation (push=False here), mirroring the existing
    # DS-196 scenario-(a) fixture at :2941-2947 - a push at creation time
    # (before any unique commit exists) would push a ref that does not
    # contain it, and origin_reachable could never resolve "reachable" for
    # it.
    external_path = add_worktree(repo, str(tmp_path / "external-wt-origin-reachable"), branch, push=False)
    (external_path / "unique.txt").write_text("unique work, pushed but not merged into main\n")
    _git(external_path, "add", "unique.txt")
    _git(external_path, "commit", "-q", "-m", "unique work")
    _git(external_path, "push", "-q", "-u", "origin", branch)

    fake_gh_dir = _fake_gh_dir(tmp_path, pr_state="NONE")
    monkeypatch.setenv("PATH", f"{fake_gh_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    mod = _load_module_directly()
    entry = _worktree_entry(external_path, branch)
    kwargs = dict(
        gh_ok=True,
        allow_network=True,
        min_age_hours=0.0,
        strict_ignored=False,
        activity_window_hours=0.0,
    )
    result = mod.evaluate_entry(str(repo), entry, mod.WorktreeClass.OUT_OF_TREE, "main", **kwargs)
    assert result["outcome"] == "REMOVE", result
    assert result["reason"] == "origin-reachable"

    monkeypatch.setitem(worktree_model._EVIDENCE_CHECKS_LENIENT, "origin_reachable", lambda facts: None)
    mutated = mod.evaluate_entry(str(repo), entry, mod.WorktreeClass.OUT_OF_TREE, "main", **kwargs)
    assert mutated["outcome"] == "SKIP_UNPROVEN", mutated


def add_detached_worktree_with_unique_commit(repo: Path, external_path: Path, content: str) -> Path:
    """Creates a DETACHED worktree at an absolute path outside `repo`,
    then commits UNIQUE work inside it (never pushed, never referenced
    by any branch/tag) - the commit is genuinely unreferenced, unlike
    checking out the repo's current HEAD with no changes, which a live
    ref already contains."""
    _git(repo, "worktree", "add", "--detach", str(external_path))
    (external_path / "unique.txt").write_text(content)
    _git(external_path, "add", "unique.txt")
    _git(external_path, "commit", "-q", "-m", "unique unreferenced work")
    return external_path


def _detached_worktree_entry(wt_path: Path) -> "worktree_model.WorktreeEntry":
    head_sha = _git(wt_path, "rev-parse", "HEAD").stdout.strip()
    return worktree_model.WorktreeEntry(path=str(wt_path), head=head_sha, branch=None, is_detached=True)


def test_evaluate_entry_out_of_tree_detached_stays_unreferenced(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    external_path = tmp_path / "external-detached"
    add_detached_worktree_with_unique_commit(repo, external_path, "genuinely unreferenced\n")

    mod = _load_module_directly()
    entry = _detached_worktree_entry(external_path)
    result = mod.evaluate_entry(
        str(repo),
        entry,
        mod.WorktreeClass.OUT_OF_TREE,
        "main",
        gh_ok=False,
        allow_network=False,
        min_age_hours=0.0,
        strict_ignored=False,
        activity_window_hours=0.0,
    )
    assert result["outcome"].startswith("SKIP_UNPROVEN"), result
    assert result["outcome"] != "REMOVE", result

    # Reddening mutation: hardcode head_reachable="reachable" in
    # _build_facts -> reddens to REMOVE (demonstrates the test would catch
    # an unreviewed side effect of wiring head_reachable incorrectly).


def _fake_git_dir_worktree_remove_always_reports_success(tmp_path: Path) -> Path:
    """Unconditionally reports success (exit 0) for ANY `git worktree
    remove` invocation, regardless of target, WITHOUT ever invoking the
    real git binary for that subcommand - passes every other
    invocation through to the real binary. Used ONLY to test the
    defensive floor: real git would never return rc==0 for a target
    resolving to the repo root, so testing the floor's own redundant
    protection requires bypassing git's validation, not reproducing
    it."""
    real_git = shutil.which("git")
    assert real_git, "real `git` must be on PATH to build this stub"
    bin_dir = tmp_path / "fakegitbin-always-succeeds"
    bin_dir.mkdir(exist_ok=True)
    git_stub = bin_dir / "git"
    git_stub.write_text(
        "#!/usr/bin/env bash\n"
        'args=("$@")\n'
        'n=${#args[@]}\n'
        'for ((i=0; i<n; i++)); do\n'
        '  if [ "${args[$i]}" = "worktree" ] && [ "${args[$((i+1))]}" = "remove" ]; then\n'
        '    exit 0\n'
        '  fi\n'
        'done\n'
        f'exec "{real_git}" "$@"\n'
    )
    git_stub.chmod(0o755)
    return bin_dir


def test_salvage_and_remove_refuses_to_rmtree_repo_root(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    stub_dir = _fake_git_dir_worktree_remove_always_reports_success(tmp_path)
    monkeypatch.setenv("PATH", f"{stub_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    mod = _load_module_directly()
    monkeypatch.setattr(mod, "_trash_remove", lambda *_a: None)
    outcome = mod._salvage_and_remove(str(repo), str(repo), None)
    assert outcome["removed"] is False, outcome
    assert outcome["already_unregistered"] is True, outcome
    assert "resolves to or contains repo root" in outcome["detail"], outcome
    assert repo.exists()  # never touched - the floor tripped before shutil.rmtree


def _fake_git_dir_remove_succeeds_but_leaves_directory(tmp_path: Path) -> Path:
    """Intercepts ONLY `git worktree remove`; on success, recreates
    `<path>` with a placeholder file - reproducing the exact Class-2
    shape `_salvage_and_remove`'s rmtree retry is responsible for
    repairing. Used by the repair-SUCCESS test below."""
    real_git = shutil.which("git")
    assert real_git, "real `git` must be on PATH to build this stub"
    bin_dir = tmp_path / "fakegitbin-partial-removal"
    bin_dir.mkdir(exist_ok=True)
    git_stub = bin_dir / "git"
    git_stub.write_text(
        "#!/usr/bin/env bash\n"
        'args=("$@")\n'
        'n=${#args[@]}\n'
        'for ((i=0; i<n; i++)); do\n'
        '  if [ "${args[$i]}" = "worktree" ] && [ "${args[$((i+1))]}" = "remove" ]; then\n'
        '    target="${args[$((i+2))]}"\n'
        f'    "{real_git}" "$@"\n'
        '    rc=$?\n'
        '    if [ $rc -eq 0 ]; then\n'
        '      mkdir -p "$target"\n'
        '      echo leftover > "$target/leftover-file.txt"\n'
        '    fi\n'
        '    exit $rc\n'
        '  fi\n'
        'done\n'
        f'exec "{real_git}" "$@"\n'
    )
    git_stub.chmod(0o755)
    return bin_dir


def _fake_git_dir_remove_succeeds_but_leaves_undeletable_directory(tmp_path: Path) -> Path:
    """Variant for the repair-FAILURE path: identical to the sibling above,
    but also `chmod 500`s the recreated leftover directory, so
    `shutil.rmtree` fails to unlink the child file inside it and raises a
    real `OSError` INSIDE the CLI subprocess - a failure a test-process
    `monkeypatch` on `shutil.rmtree` could never reach. The calling test
    MUST `chmod 700` the leftover back before teardown, or pytest's
    `tmp_path` fixture cleanup will fail to remove it. It also refuses
    `worktree move`, so the CLI takes the synchronous fallback."""
    real_git = shutil.which("git")
    assert real_git, "real `git` must be on PATH to build this stub"
    bin_dir = tmp_path / "fakegitbin-undeletable"
    bin_dir.mkdir(exist_ok=True)
    git_stub = bin_dir / "git"
    git_stub.write_text(
        "#!/usr/bin/env bash\n"
        'args=("$@")\n'
        'n=${#args[@]}\n'
        'for ((i=0; i<n; i++)); do\n'
        '  if [ "${args[$i]}" = "worktree" ] && [ "${args[$((i+1))]}" = "remove" ]; then\n'
        '    target="${args[$((i+2))]}"\n'
        f'    "{real_git}" "$@"\n'
        '    rc=$?\n'
        '    if [ $rc -eq 0 ]; then\n'
        '      mkdir -p "$target"\n'
        '      echo leftover > "$target/leftover-file.txt"\n'
        '      chmod 500 "$target"\n'
        '    fi\n'
        '    exit $rc\n'
        '  fi\n'
        '  if [ "${args[$i]}" = "worktree" ] && [ "${args[$((i+1))]}" = "move" ]; then\n'
        '    exit 128\n'
        '  fi\n'
        'done\n'
        f'exec "{real_git}" "$@"\n'
    )
    git_stub.chmod(0o755)
    return bin_dir


def test_partial_removal_is_repaired_by_rmtree_retry(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-partial", "worktree-agent-partial", push=False)
    stub_dir = _fake_git_dir_remove_succeeds_but_leaves_directory(tmp_path)
    monkeypatch.setenv("PATH", f"{stub_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    mod = _load_module_directly()
    monkeypatch.setattr(mod, "_trash_remove", lambda *_a: None)
    outcome = mod._salvage_and_remove(str(repo), str(wt), "worktree-agent-partial")
    assert outcome["removed"] is True, outcome
    assert not wt.exists()
    # Reddening mutation: delete the shutil.rmtree retry (keep only the
    # Path(...).exists() detection) -> reddens to removed=False with the
    # directory still present.


def test_partial_removal_repair_failure_reports_unregistered_accurately(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-partial-fail", "worktree-agent-partial-fail", push=False)
    stub_dir = _fake_git_dir_remove_succeeds_but_leaves_directory(tmp_path)
    monkeypatch.setenv("PATH", f"{stub_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    mod = _load_module_directly()
    monkeypatch.setattr(mod, "_trash_remove", lambda *_a: None)
    monkeypatch.setattr(mod.shutil, "rmtree", lambda *_a, **_k: (_ for _ in ()).throw(OSError("simulated")))
    outcome = mod._salvage_and_remove(str(repo), str(wt), "worktree-agent-partial-fail")
    assert outcome["removed"] is False, outcome
    assert outcome["already_unregistered"] is True, outcome
    assert "UNREGISTERED" in outcome["detail"], outcome
    assert "git worktree remove failed" not in outcome["detail"], outcome


def test_partial_removal_repair_failure_cli_warning_is_accurate(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-undeletable", "worktree-agent-undeletable", push=False)
    stub_dir = _fake_git_dir_remove_succeeds_but_leaves_undeletable_directory(tmp_path)
    try:
        proc = run_reap(repo, dry_run=False, git_dir=stub_dir)
        assert proc.returncode == 0, proc.stderr
        assert "UNREGISTERED" in proc.stderr, proc.stderr
        assert "git worktree remove failed" not in proc.stderr, proc.stderr
    finally:
        # chmod 500 on the leftover blocks tmp_path's own teardown - restore
        # write permission regardless of assertion outcome.
        leftover = Path(str(wt))
        if leftover.exists():
            leftover.chmod(0o700)


# --------------------------------------------------------------------------
# OUT_OF_TREE guard: a LINKED worktree used as the sweep target must never
# make its parent repo's sibling worktrees resolve OUT_OF_TREE. Skeptic
# Major 1 - `_resolve_repo`/`RepoTarget` both resolve `git rev-parse
# --show-toplevel` from inside the target, which returns the LINKED
# worktree's own directory when run from inside one, not the parent
# repo's root - so `host == repo_root == <that worktree's path>` and
# every sibling worktree of the parent repo would otherwise evidence-gate
# for removal, a blast-radius expansion onto a repo never named by the
# operator.
# --------------------------------------------------------------------------


def test_classify_entry_withholds_out_of_tree_for_linked_worktree_host():
    """Unit-level: `host_is_linked_worktree=True` keeps the not-under-host
    branch at UNMANAGED even when host==repo_root - the exact guard Major 1
    requires. Reddening mutation: delete the `and not host_is_linked_worktree`
    clause from `classify_entry`'s not-under-host branch (`worktree_model.py`)
    -> this assertion flips to OUT_OF_TREE."""
    host = "/some/linked/worktree/path"
    entry = worktree_model.WorktreeEntry(
        path="/some/completely/external/path",
        head="cafebabe",
        branch="fix/something",
        is_detached=False,
    )
    wc = worktree_model.classify_entry(
        entry, host=host, repo_root=host, is_main=False, host_is_linked_worktree=True
    )
    assert wc is worktree_model.WorktreeClass.UNMANAGED

    # Sanity: the same fixture WITHOUT the linked-worktree flag (the
    # existing, unguarded shape) still resolves OUT_OF_TREE - proves the
    # flag, not some other change, is what withholds it.
    wc_unguarded = worktree_model.classify_entry(
        entry, host=host, repo_root=host, is_main=False, host_is_linked_worktree=False
    )
    assert wc_unguarded is worktree_model.WorktreeClass.OUT_OF_TREE


def test_host_is_linked_worktree_distinguishes_main_from_linked(tmp_path):
    """Unit-level: `_host_is_linked_worktree` (bin/ds-cleanup-worktrees)
    returns False for a repo's own main worktree and True for one of its
    linked worktrees, via `git rev-parse --git-dir` vs `--git-common-dir`.
    Reddening mutation: change the function's final `return git_dir !=
    common_dir` to `return False` unconditionally -> the second assertion
    below fails."""
    repo, _origin = init_repo_with_origin(tmp_path)
    linked = add_worktree(repo, str(tmp_path / "linked-wt"), "fix/linked", push=False)

    mod = _load_module_directly()
    assert mod._host_is_linked_worktree(str(repo)) is False
    assert mod._host_is_linked_worktree(str(linked)) is True


def test_evaluate_entries_sibling_stays_unmanaged_when_target_is_linked_worktree(tmp_path):
    """CLI-level, the exact scenario Skeptic Major 1 measured: `--repo
    <linked-worktree>` must not make a SIBLING `.agentic/worktrees/*` entry
    of the PARENT repo resolve OUT_OF_TREE - it must stay UNMANAGED,
    exactly as it did before OUT_OF_TREE existed. Reddening mutation: in
    `_evaluate_entries`, hardcode `host_is_linked_worktree = False` instead
    of calling `_host_is_linked_worktree(repo)` -> `z`'s outcome flips from
    SKIP_UNMANAGED to an evidence-gated REMOVE/SKIP_* outcome and its class
    from UNMANAGED to OUT_OF_TREE."""
    repo, _origin = init_repo_with_origin(tmp_path)
    conductor_created = add_worktree(repo, ".agentic/worktrees/z", "feature/zzz", push=False)
    linked = add_worktree(repo, str(tmp_path / "linked-wt"), "fix/external", push=False)

    # --repo points at the LINKED worktree, not the main repo.
    proc = run_reap(linked, dry_run=True)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(conductor_created)] == "SKIP_UNMANAGED", result

    explain_block = proc.stdout
    assert f"{conductor_created} [UNMANAGED]" in explain_block, explain_block
    assert f"{conductor_created} [CONDUCTOR_CREATED]" not in explain_block, explain_block
    assert f"{conductor_created} [OUT_OF_TREE]" not in explain_block, explain_block


# --------------------------------------------------------------------------
# OUT_OF_TREE + --archive-unproven: a THIRD removal path, needing no merge
# evidence at all. Skeptic Major 2 - `_ARCHIVABLE_UNPROVEN_DISPOSITIONS`
# ({SKIP_NOT_PUSHED, SKIP_AMBIGUOUS_NO_PR}) was pre-existing, class-blind
# behavior in `--archive-unproven`, but was never disclosed as applying to
# the newly-evidence-gated OUT_OF_TREE class, nor tested for it.
# --------------------------------------------------------------------------


def test_archive_unproven_removes_out_of_tree_worktree(tmp_path):
    """An out-of-tree worktree on a never-pushed branch (SKIP_NOT_PUSHED,
    needs no merge evidence at all) is archived and removed under
    `--archive-unproven`, exactly like an in-tree ISOLATION/
    CONDUCTOR_CREATED entry would be - the third removal path this class
    is now newly subject to, disclosed in
    content/references/worktree-lifecycle.md."""
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "fix-external-archive-ok"
    wt = add_worktree(repo, str(tmp_path / "external-archive-ok"), branch, push=False)
    (wt / "unique-work.txt").write_text(f"real work on {branch}\n")
    _git(wt, "add", "unique-work.txt")
    _git(wt, "commit", "-q", "-m", f"unique commit on {branch}")

    proc = run_reap(
        repo, dry_run=False, no_gh=False, extra=["--archive-unproven"], gh_dir=_fake_gh_dir(tmp_path)
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)].startswith("ARCHIVED_AND_REMOVED"), result
    assert not wt.exists()

    archive_dir = archive_dir_for(repo)
    bundles = sorted(archive_dir.glob("*.bundle"))
    assert len(bundles) == 1, f"expected exactly one bundle, found {bundles}"


# --------------------------------------------------------------------------
# Archive-loop already_unregistered print branch: the SECOND consumer of
# `_salvage_and_remove`'s `already_unregistered` key (the plain REMOVE loop
# is the first, already covered). Skeptic Major 6, mutation-verified by the
# reviewer: `elif outcome["already_unregistered"]:` -> `elif False:` leaves
# 219 passed / 0 failed with no coverage of this call site at all.
# --------------------------------------------------------------------------


def test_archive_unproven_repair_failure_reports_unregistered_accurately(tmp_path):
    """When `git worktree remove` (during `--archive-unproven`) reports
    success but leaves the directory present, and the same-invocation
    `rmtree` repair ALSO fails, the archive loop's print site must report
    the accurate `already_unregistered` WARNING - never the generic
    "failed to remove ... after successful archive" wording, which the
    `else` branch would print if this `elif` were ever defeated."""
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-archive-repair-fail"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-archive-repair-fail", branch)
    stub_dir = _fake_git_dir_remove_succeeds_but_leaves_undeletable_directory(tmp_path)
    try:
        proc = run_reap(
            repo,
            dry_run=False,
            no_gh=False,
            extra=["--archive-unproven"],
            gh_dir=_fake_gh_dir(tmp_path),
            git_dir=stub_dir,
        )
        assert proc.returncode == 0, proc.stderr
        assert "UNREGISTERED" in proc.stderr, proc.stderr
        assert "after successful archive" in proc.stderr, proc.stderr
        assert "failed to remove" not in proc.stderr, proc.stderr
        result = outcomes(proc.stdout)
        assert result[str(wt)].startswith("SKIP_REMOVE_FAILED"), result

        archive_dir = archive_dir_for(repo)
        bundles = sorted(archive_dir.glob("*.bundle"))
        assert len(bundles) == 1, f"expected exactly one bundle, found {bundles}"
    finally:
        # chmod 500 on the leftover blocks tmp_path's own teardown - restore
        # write permission regardless of assertion outcome.
        leftover = Path(str(wt))
        if leftover.exists():
            leftover.chmod(0o700)
# --------------------------------------------------------------------------
# DS-245. Four new scenarios pinning the demoted age fallback and the lock
# gate's new position at 3, ahead of SELF and ahead of every age or activity
# reading. Each carries a named reddening mutation, all four EXECUTED.
# --------------------------------------------------------------------------


def test_locked_worktree_reported_before_self_and_age(tmp_path):
    """Rubric R6/R2. A LOCKED worktree that is ALSO the self worktree AND
    younger than an explicitly-supplied 24h floor reports the LOCK, not
    either of the other two - `skipped-locked=0` is no longer compatible
    with a locked worktree being present.

    Named reddening mutation (EXECUTED): move the gate-3 `entry.locked`
    block below the `_is_self_worktree` check. The outcome becomes
    SKIP_SELF and `skipped-locked=0`.
    """
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-locked-first", "worktree-agent-locked-first", push=False)
    _git(repo, "worktree", "lock", str(wt))

    # NON-dry-run, cwd inside the worktree (so SELF would also fire), and an
    # explicit 24h floor on a freshly-created worktree (so AGE would also
    # fire). Only the lock may be reported.
    proc = run_reap(repo, dry_run=False, min_age_hours="24", cwd=wt)
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_LOCKED", result
    summary = summary_line(proc.stdout)
    assert "skipped-locked=1" in summary, summary
    assert "skipped-too-young=0" in summary, summary
    assert "skipped-self=0" in summary, summary

    # Still present, and still locked - the guardrail never unlocks.
    assert str(wt) in worktree_paths(repo)
    porcelain = _git(repo, "worktree", "list", "--porcelain").stdout
    block = [b for b in porcelain.split("\n\n") if str(wt) in b]
    assert block and "locked" in block[0], porcelain


def test_lock_gate_fires_before_any_git_status_call(tmp_path, monkeypatch):
    """Rubric R6, cost half. Gate 3 must return BEFORE `_git_status_and_
    ignored` (and therefore before `_build_facts`/`disposition_for`) ever
    runs. Patching that function to raise proves the ordering directly,
    which is what discriminates gate 3 from the retained - and now
    unreachable - `disposition_for(...) is SKIP_LOCKED` branch further
    down: if the retained branch were doing the work, the raiser would
    fire.

    Named reddening mutation (EXECUTED): delete the gate-3 block. The
    patched `_git_status_and_ignored` then raises.
    """
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-lock-cost", "worktree-agent-lock-cost", push=False)

    mod = _load_module_directly()
    entry = _worktree_entry(wt, "worktree-agent-lock-cost")
    entry = dataclasses.replace(entry, locked=True)

    def _raiser(*_args, **_kwargs):
        raise AssertionError("_git_status_and_ignored must not run for a locked entry")

    monkeypatch.setattr(mod, "_git_status_and_ignored", _raiser)

    out = mod.evaluate_entry(
        str(repo),
        entry,
        mod.WorktreeClass.ISOLATION,
        "main",
        gh_ok=False,
        allow_network=False,
        min_age_hours=None,
        strict_ignored=False,
        activity_window_hours=0.0,
        no_origin_reachable_evidence=False,
    )
    assert out["outcome"] == "SKIP_LOCKED", out


def test_archive_unproven_implies_age_floor(tmp_path):
    """Rubric R3. `--archive-unproven` removes an entry NO gate cleared, so
    it is unattended by its nature and `_resolve_min_age_hours` implies the
    24h fallback for it even when `--min-age-hours` is omitted. Both legs
    pass `--activity-window-hours 0` (run_reap's own default) - gate 6 is
    unconditional at the 3.0h CLI default and a freshly-created worktree
    would otherwise return SKIP_RECENT_ACTIVITY before gate 9 is reached.

    Named reddening mutation (EXECUTED): delete the `--archive-unproven`
    disjunct from `_resolve_min_age_hours` (return `None` unconditionally
    when the flag value is `None`). The first leg then archives and
    removes.
    """
    repo, _origin = init_repo_with_origin(tmp_path)
    branch = "worktree-agent-archive-implied-floor"
    wt = _make_unproven_branch_worktree(repo, ".claude/worktrees/agent-archive-implied-floor", branch)
    archive_dir = archive_dir_for(repo)

    # Leg 1: flag omitted -> the implied 24h fallback refuses the fresh
    # worktree at gate 5, before any archiving decision is made.
    proc = run_reap(
        repo,
        dry_run=False,
        no_gh=False,
        min_age_hours=None,
        extra=["--archive-unproven"],
        gh_dir=_fake_gh_dir(tmp_path),
    )
    assert proc.returncode == 0, proc.stderr
    result = outcomes(proc.stdout)
    assert result[str(wt)] == "SKIP_TOO_YOUNG", result
    assert "archived-and-removed=0" in summary_line(proc.stdout)
    assert not sorted(archive_dir.glob("*.bundle")), "no bundle may be written"
    assert str(wt) in worktree_paths(repo)

    # Leg 2: an explicit 0 overrides the implied fallback and the entry is
    # archived and removed - proving leg 1 was the age gate, not a
    # permanent refusal.
    proc2 = run_reap(
        repo,
        dry_run=False,
        no_gh=False,
        min_age_hours="0",
        extra=["--archive-unproven"],
        gh_dir=_fake_gh_dir(tmp_path),
    )
    assert proc2.returncode == 0, proc2.stderr
    result2 = outcomes(proc2.stdout)
    assert result2[str(wt)].startswith("ARCHIVED_AND_REMOVED"), result2
    assert len(sorted(archive_dir.glob("*.bundle"))) == 1
    assert str(wt) not in worktree_paths(repo)


def test_init_config_rejects_explicit_min_age_hours(tmp_path):
    """DS-245's deliberate `--init-config` flip. `main()` diffs `args`
    against `parse_args([])` field-by-field, so once `--min-age-hours`
    parses with `default=None` an explicit `24` DIFFERS and the standalone-
    action check rejects it. This previously exited 0 and wrote the config -
    a documented accepted defect, not a feature; this test pins the new
    behavior so it is not "fixed" back by accident.

    Named reddening mutation (EXECUTED): restore `default=24.0`. The
    value-equality diff then sees no difference and it exits 0, writing the
    config file this test asserts is absent.
    """
    fake_home = tmp_path / "init-config-home"
    fake_home.mkdir()
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--init-config", "--min-age-hours", "24"],
        capture_output=True,
        text=True,
        env=dict(os.environ, HOME=str(fake_home)),
    )
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "--init-config cannot be combined with any other flag" in proc.stderr
    assert not (fake_home / ".agentic" / "cleanup-worktrees.json").exists()


# --------------------------------------------------------------------------
# Squash-aware content subsumption, detached head reachability, live cwd.
# Each never-REMOVE case pairs with a squash-merged fixture that IS removed
# when nothing else blocks it.
# --------------------------------------------------------------------------


def _squash_merged_worktree(repo: Path, name: str) -> Path:
    """A never-pushed branch with two commits whose combined content landed
    on main as one squash commit, so no branch commit is an ancestor of
    main and `git cherry` marks both `+`."""
    wt = add_worktree(repo, f".claude/worktrees/{name}", name)
    for fname in ("one.txt", "two.txt"):
        (wt / fname).write_text(f"{fname}\n")
        _git(wt, "add", fname)
        _git(wt, "commit", "-q", "-m", fname)
    _git(repo, "merge", "-q", "--squash", name)
    _git(repo, "commit", "-q", "-m", f"squash {name}")
    return wt


def test_squash_merged_branch_without_pr_is_removed_as_content_subsumed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = _squash_merged_worktree(repo, "squashed")
    proc = run_reap(repo, no_gh=False, gh_dir=_fake_gh_dir(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)] == "REMOVE (content-subsumed)", proc.stdout


def test_patch_equivalent_plus_unique_commit_is_never_removed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/half", "half")
    (wt / "landed.txt").write_text("landed\n")
    _git(wt, "add", "landed.txt")
    _git(wt, "commit", "-q", "-m", "landed")
    landed = _git(wt, "rev-parse", "HEAD").stdout.strip()
    (wt / "unique.txt").write_text("only on this branch\n")
    _git(wt, "add", "unique.txt")
    _git(wt, "commit", "-q", "-m", "unique")
    (repo / "main-only.txt").write_text("diverge so the pick is a new commit\n")
    _git(repo, "add", "main-only.txt")
    _git(repo, "commit", "-q", "-m", "main moves")
    _git(repo, "cherry-pick", landed)
    cherry = _git(repo, "cherry", "main", "half").stdout.split()
    assert cherry[0::2] == ["-", "+"], cherry
    proc = run_reap(repo, no_gh=False, gh_dir=_fake_gh_dir(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)].startswith("SKIP_UNPROVEN"), proc.stdout


def test_subsumed_branch_with_open_pr_is_never_removed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = _squash_merged_worktree(repo, "open-pr")
    proc = run_reap(repo, no_gh=False, gh_dir=_fake_gh_dir(tmp_path, pr_state="OPEN"))
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)] == "SKIP_UNPROVEN (SKIP_PR_OPEN)", proc.stdout


def test_subsumed_branch_with_failed_pr_query_is_never_removed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = _squash_merged_worktree(repo, "gh-down")
    proc = run_reap(repo, no_gh=False, gh_dir=_fake_gh_dir(tmp_path, pr_list_fails=True))
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)].startswith("SKIP_PR_QUERY_ERROR"), proc.stdout


def test_live_process_cwd_inside_worktree_is_never_removed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = _squash_merged_worktree(repo, "busy")
    holder = subprocess.Popen(["sleep", "120"], cwd=str(wt / ".."))
    nested = subprocess.Popen(["sleep", "120"], cwd=str(wt))
    try:
        proc = run_reap(repo, no_gh=False, gh_dir=_fake_gh_dir(tmp_path))
    finally:
        for p in (holder, nested):
            p.kill()
            p.wait()
    assert proc.returncode == 0, proc.stderr
    line = outcomes(proc.stdout)[str(wt)]
    assert line.startswith("SKIP_LIVE_CWD"), proc.stdout
    assert f"pid {nested.pid} sleep" in line and f"pid {holder.pid}" not in line, line
    assert "skipped-live-cwd=1" in summary_line(proc.stdout)


def test_failed_process_scan_skips_every_entry(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/scanless", "scanless")
    mod = _load_module_directly()
    monkeypatch.setattr(mod, "_scan_process_cwds", lambda: None)
    entry = _worktree_entry(wt, "scanless")
    result = mod.evaluate_entry(
        str(repo), entry, mod.WorktreeClass.ISOLATION, "main",
        gh_ok=False, allow_network=False, min_age_hours=None, strict_ignored=False,
        activity_window_hours=0.0,
    )
    assert result["outcome"] == "SKIP_LIVE_CWD", result


def _reflog_only_worktree(repo: Path) -> tuple:
    wt = repo / ".claude" / "worktrees" / "reflog-only"
    wt.parent.mkdir(parents=True, exist_ok=True)
    _git(repo, "worktree", "add", "-q", "--detach", str(wt), "main")
    (wt / "only-here.txt").write_text("sole copy\n")
    _git(wt, "add", "only-here.txt")
    _git(wt, "commit", "-q", "-m", "sole copy")
    sha = _git(wt, "rev-parse", "HEAD").stdout.strip()
    _git(wt, "checkout", "-q", "--detach", "origin/main")
    return wt, sha


def _carrier_pin_refs(repo: Path) -> list:
    return _git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads/carrier-pin").stdout.split("\n")[:-1]


@pytest.mark.parametrize("no_gh", [True, False])
def test_detached_commit_named_only_by_private_reflog_is_pinned_before_removal(tmp_path, no_gh):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt, sha = _reflog_only_worktree(repo)
    gh_dir = None if no_gh else _fake_gh_dir(tmp_path)

    proc = run_reap(repo, no_gh=no_gh, gh_dir=gh_dir)
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)].startswith("REMOVE"), proc.stdout
    report = subprocess.run(
        [sys.executable, str(SCRIPT), "--multi-repo", "--repo", str(repo), "--report", "--json", "--no-gh",
         "--min-age-hours", "0", "--activity-window-hours", "0"],
        capture_output=True, text=True,
    )
    assert report.returncode == 0, report.stderr
    assert _carrier_pin_refs(repo) == [], "dry-run and --report must write no ref"

    proc = run_reap(repo, dry_run=False, no_gh=no_gh, gh_dir=gh_dir)
    assert proc.returncode == 0, proc.stderr
    ref = f"refs/heads/carrier-pin/reflog-only-{sha[:8]}"
    assert f"REMOVED {wt} " in proc.stdout and f"pinned={ref}" in proc.stdout, proc.stdout
    assert not wt.exists() and str(wt) not in worktree_paths(repo)
    assert _carrier_pin_refs(repo) == [f"{ref} {sha}"]
    assert _git(repo, "show", f"{sha}:only-here.txt").stdout == "sole copy\n"


def test_reflog_only_commit_holds_when_pin_cannot_be_written(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt, sha = _reflog_only_worktree(repo)
    _git(repo, "update-ref", "refs/heads/carrier-pin", "main")
    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    assert wt.is_dir() and str(wt) in worktree_paths(repo), proc.stdout
    assert outcomes(proc.stdout)[str(wt)].startswith("SKIP_UNPROVEN (private pin:"), proc.stdout
    assert _git(repo, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0


def test_unparseable_private_reflog_still_holds_and_writes_no_ref(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt, _sha = _reflog_only_worktree(repo)
    gitdir = Path(_git(wt, "rev-parse", "--absolute-git-dir").stdout.strip())
    with open(gitdir / "logs" / "HEAD", "a", encoding="utf-8") as handle:
        handle.write("not a reflog line\n")
    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    line = outcomes(proc.stdout)[str(wt)]
    assert line.startswith("SKIP_UNPROVEN (private pin:") and "cannot parse" in line, proc.stdout
    assert wt.is_dir()
    assert _carrier_pin_refs(repo) == []


@pytest.mark.parametrize("no_gh", [True, False])
def test_archive_candidate_with_reflog_only_commits_keeps_its_hold_wording(tmp_path, no_gh):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/arch", "arch", push=False)
    (wt / "kept.txt").write_text("unpushed branch work\n")
    _git(wt, "add", "kept.txt")
    _git(wt, "commit", "-q", "-m", "unpushed")
    _git(wt, "checkout", "-q", "--detach")
    lost = []
    for name in ("one", "two"):
        (wt / f"{name}.txt").write_text(f"{name}\n")
        _git(wt, "add", f"{name}.txt")
        _git(wt, "commit", "-q", "-m", name)
        lost.append(_git(wt, "rev-parse", "HEAD").stdout.strip())
    _git(wt, "checkout", "-q", "arch")

    proc = run_reap(repo, dry_run=False, no_gh=no_gh, gh_dir=None if no_gh else _fake_gh_dir(tmp_path))
    assert proc.returncode == 0, proc.stderr
    line = outcomes(proc.stdout)[str(wt)]
    assert line.startswith("SKIP_UNPROVEN (private pin: 2 unpinned commit(s) ("), proc.stdout
    assert all(sha[:8] in line for sha in lost), line
    if no_gh:
        assert line.endswith("; offline, origin not consulted)"), line
    else:
        assert line.endswith(")") and "offline" not in line, line
        assert f"WARNING: worktree {wt} privately pins 2 commit(s) with no surviving ref" in proc.stderr, proc.stderr
    assert wt.is_dir()
    assert _carrier_pin_refs(repo) == []


def test_detached_whitespace_variant_of_a_base_commit_is_never_removed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = repo / ".claude" / "worktrees" / "ws"
    wt.parent.mkdir(parents=True, exist_ok=True)
    _git(repo, "worktree", "add", "-q", "--detach", str(wt), "main")
    (repo / "w.txt").write_text("a b\n")
    _git(repo, "add", "w.txt")
    _git(repo, "commit", "-q", "-m", "w on main")
    (wt / "w.txt").write_text("a  b\n")
    _git(wt, "add", "w.txt")
    _git(wt, "commit", "-q", "-m", "w with different spacing")
    assert _git(repo, "cherry", "main", _git(wt, "rev-parse", "HEAD").stdout.strip()).stdout.startswith("- ")

    mod = _load_module_directly()
    entry = _detached_worktree_entry(wt)
    facts, _errored = mod._build_facts(str(repo), entry, "clean", "main", False, False)
    assert facts.head_reachable == "unreachable", facts
    result = mod.evaluate_entry(
        str(repo), entry, mod.WorktreeClass.ISOLATION, "main",
        gh_ok=False, allow_network=False, min_age_hours=None, strict_ignored=False,
        activity_window_hours=0.0,
    )
    assert result["outcome"] != "REMOVE", result


def test_live_cwd_matches_a_case_variant_registration(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    on_disk = repo / ".claude" / "worktrees" / "CaseWT"
    on_disk.mkdir(parents=True)
    registered = on_disk.parent / "casewt"
    if not registered.exists():
        pytest.skip("case-sensitive filesystem: no case-variant path to register")
    _git(repo, "worktree", "add", "-q", str(registered), "-b", "casewt")
    holder = subprocess.Popen(["sleep", "120"], cwd=str(on_disk))
    try:
        proc = run_reap(repo)
    finally:
        holder.kill()
        holder.wait()
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(registered)].startswith("SKIP_LIVE_CWD"), proc.stdout


def test_merge_commit_with_own_content_is_not_content_subsumed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/mergey", "mergey")
    (wt / "a.txt").write_text("a\n")
    _git(wt, "add", "a.txt")
    _git(wt, "commit", "-q", "-m", "a")
    a_sha = _git(wt, "rev-parse", "HEAD").stdout.strip()
    _git(wt, "checkout", "-q", "-b", "side-b", "main")
    (wt / "b.txt").write_text("b\n")
    _git(wt, "add", "b.txt")
    _git(wt, "commit", "-q", "-m", "b")
    b_sha = _git(wt, "rev-parse", "HEAD").stdout.strip()
    _git(wt, "checkout", "-q", "mergey")
    _git(wt, "merge", "-q", "--no-ff", "--no-commit", "side-b")
    (wt / "e.txt").write_text("only in the merge commit\n")
    _git(wt, "add", "e.txt")
    _git(wt, "commit", "-q", "-m", "merge side-b")
    (repo / "m.txt").write_text("main moves\n")
    _git(repo, "add", "m.txt")
    _git(repo, "commit", "-q", "-m", "main moves")
    _git(repo, "cherry-pick", a_sha)
    _git(repo, "cherry-pick", b_sha)
    cherry = _git(repo, "cherry", "main", "mergey").stdout.split()
    assert cherry[0::2] == ["-", "-"], cherry

    proc = run_reap(repo, no_gh=False, gh_dir=_fake_gh_dir(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert outcomes(proc.stdout)[str(wt)].startswith("SKIP_UNPROVEN"), proc.stdout


# --------------------------------------------------------------------------
# Trash removal (`_trash_remove`): `git worktree move` into
# <common>/ds-worktree-trash/, rename to *.doomed, unregister, detached delete.
# --------------------------------------------------------------------------


def _git_rc(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def _common_dir(repo: Path) -> Path:
    out = _git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    return Path(os.path.realpath(out))


def _registered(repo: Path) -> set:
    out = _git(repo, "worktree", "list", "--porcelain").stdout
    return {os.path.realpath(line[len("worktree "):]) for line in out.splitlines() if line.startswith("worktree ")}


def _make_nested_gitlink(wt: Path) -> None:
    nested = wt / "inner"
    nested.mkdir()
    _git(nested, "init", "-q", "-b", "main")
    _git(nested, "config", "user.email", "spec@example.com")
    _git(nested, "config", "user.name", "spec")
    (nested / "f.txt").write_text("x\n")
    _git(nested, "add", "f.txt")
    _git(nested, "commit", "-q", "-m", "inner")
    _git(wt, "add", "inner")
    _git(wt, "commit", "-q", "-m", "gitlink")


def test_git_worktree_move_refusals(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    dest = tmp_path / "moved"

    locked = add_worktree(repo, ".claude/worktrees/locked", "pin-locked")
    _git(repo, "worktree", "lock", str(locked))
    assert _git_rc(repo, "worktree", "move", str(locked), str(dest)).returncode != 0
    assert locked.is_dir()

    gitlink = add_worktree(repo, ".claude/worktrees/gitlink", "pin-gitlink")
    _make_nested_gitlink(gitlink)
    assert _git_rc(repo, "worktree", "move", str(gitlink), str(dest)).returncode != 0
    assert gitlink.is_dir()

    modules = add_worktree(repo, ".claude/worktrees/modules", "pin-modules")
    private = Path(_git(modules, "rev-parse", "--absolute-git-dir").stdout.strip())
    (private / "modules").mkdir()
    assert _git_rc(repo, "worktree", "move", str(modules), str(dest)).returncode != 0
    assert modules.is_dir()

    foreign = add_worktree(repo, ".claude/worktrees/foreign", "pin-foreign")
    shutil.rmtree(foreign)
    foreign.mkdir()
    (foreign / "keep.txt").write_text("not a worktree\n")
    assert _git_rc(repo, "worktree", "move", str(foreign), str(dest)).returncode != 0
    assert (foreign / "keep.txt").is_file()

    assert _git_rc(repo, "worktree", "move", str(repo), str(dest)).returncode != 0
    assert not dest.exists()

    gone = add_worktree(repo, ".claude/worktrees/gone", "pin-gone")
    shutil.rmtree(gone)
    assert _git_rc(repo, "worktree", "remove", str(gone)).returncode == 0
    assert os.path.realpath(gone) not in _registered(repo)


def _trash(repo: Path) -> Path:
    return _common_dir(repo) / "ds-worktree-trash"


def _trash_names(repo: Path) -> list:
    trash = _trash(repo)
    return sorted(p.name for p in trash.iterdir() if p.is_dir()) if trash.is_dir() else []


def _record_reaper(monkeypatch, mod) -> list:
    calls = []
    monkeypatch.setattr(mod, "_launch_trash_reaper", lambda common: calls.append(common) or True)
    return calls


def _wait_until(predicate, seconds: float = 10.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return predicate()


def test_trash_remove_unregisters_before_delete(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "node_modules/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-trash", "worktree-agent-trash")
    (wt / "node_modules" / "pkg").mkdir(parents=True)
    (wt / "node_modules" / "pkg" / "index.js").write_text("x\n")
    mod = _load_module_directly()
    calls = _record_reaper(monkeypatch, mod)

    assert mod._trash_remove(str(repo), str(wt)) is True
    assert not wt.exists()
    assert os.path.realpath(wt) not in _registered(repo)
    assert _git_rc(repo, "rev-parse", "--verify", "refs/heads/worktree-agent-trash").returncode == 0
    names = _trash_names(repo)
    assert len(names) == 1 and names[0].endswith(".doomed"), names
    assert (_trash(repo) / names[0] / "node_modules" / "pkg" / "index.js").is_file()
    assert not any(p.startswith(str(_trash(repo))) for p in _registered(repo))
    assert calls == [str(_common_dir(repo))]


def test_trash_remove_refuses_nested_repo(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-nested", "worktree-agent-nested")
    _make_nested_gitlink(wt)
    mod = _load_module_directly()
    calls = _record_reaper(monkeypatch, mod)

    assert mod._trash_remove(str(repo), str(wt)) is None
    assert (wt / "inner" / "f.txt").is_file()
    assert os.path.realpath(wt) in _registered(repo)
    assert _trash_names(repo) == [] and calls == []


def test_trash_remove_rechecks_clean(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    untracked = add_worktree(repo, ".claude/worktrees/agent-untracked", "worktree-agent-untracked")
    (untracked / "new.txt").write_text("new\n")
    modified = add_worktree(repo, ".claude/worktrees/agent-modified", "worktree-agent-modified")
    (modified / "README.md").write_text("changed\n")
    mod = _load_module_directly()
    _record_reaper(monkeypatch, mod)

    for wt in (untracked, modified):
        assert mod._trash_remove(str(repo), str(wt)) is None
        assert os.path.realpath(wt) in _registered(repo)
    assert (untracked / "new.txt").is_file()
    assert (modified / "README.md").read_text() == "changed\n"
    assert _trash_names(repo) == []


def test_trash_remove_repo_root_floor(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    mod = _load_module_directly()
    _record_reaper(monkeypatch, mod)
    monkeypatch.setattr(mod, "_is_clean_for_trash", lambda _p: True)
    seen = []
    real_run = mod._run

    def recording_run(args, *a, **k):
        seen.append(list(args))
        return real_run(args, *a, **k)

    monkeypatch.setattr(mod, "_run", recording_run)
    for path in (repo, tmp_path):
        assert mod._trash_remove(str(repo), str(path)) is None
    assert not [a for a in seen if "move" in a], seen
    assert repo.is_dir() and _trash_names(repo) == []


def test_trash_remove_exdev_falls_back(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-exdev", "worktree-agent-exdev")
    mod = _load_module_directly()
    _record_reaper(monkeypatch, mod)
    real_stat = os.stat

    def fake_stat(path, *a, **k):
        st = real_stat(path, *a, **k)
        if os.path.realpath(path) == os.path.realpath(wt):
            fields = list(st)
            fields[2] = st.st_dev + 1  # stat_result order: mode, ino, dev, ...
            return os.stat_result(fields)
        return st

    monkeypatch.setattr(mod.os, "stat", fake_stat)
    assert mod._trash_remove(str(repo), str(wt)) is None
    monkeypatch.undo()
    assert wt.is_dir() and os.path.realpath(wt) in _registered(repo)
    assert _trash_names(repo) == []


def test_concurrent_prune_counts_as_success(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-race", "worktree-agent-race")
    mod = _load_module_directly()
    _record_reaper(monkeypatch, mod)
    real_run = mod._run

    def racing_run(args, *a, **k):
        if "worktree" in args and args[args.index("worktree") + 1] == "remove":
            _git(repo, "worktree", "prune")
        return real_run(args, *a, **k)

    monkeypatch.setattr(mod, "_run", racing_run)
    assert mod._trash_remove(str(repo), str(wt)) is True
    assert not wt.exists()
    assert not any(p.startswith(str(_trash(repo))) for p in _registered(repo))


def test_trash_remove_doomed_rename_taken_by_other_session(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-taken", "worktree-agent-taken")
    mod = _load_module_directly()
    _record_reaper(monkeypatch, mod)
    real_run = mod._run
    state = {"done": False}

    def run_then_other_session_finishes(args, *a, **k):
        proc = real_run(args, *a, **k)
        if not state["done"] and "worktree" in args and args[args.index("worktree") + 1] == "move":
            state["done"] = True
            assert mod._finish_staged_trash(str(repo)) == 1
        return proc

    monkeypatch.setattr(mod, "_run", run_then_other_session_finishes)
    outcome = mod._salvage_then_git_remove(str(repo), str(wt), "worktree-agent-taken")
    assert outcome["removed"] is True and outcome["already_unregistered"] is False, outcome
    assert outcome["detail"] == "", outcome
    names = _trash_names(repo)
    assert len(names) == 1 and names[0].endswith(".doomed"), names
    assert not any(p.startswith(str(_trash(repo))) for p in _registered(repo))


def test_trash_remove_doomed_rename_failure_maps_to_removed(tmp_path, monkeypatch, capsys):
    repo, _origin = init_repo_with_origin(tmp_path)
    wt = add_worktree(repo, ".claude/worktrees/agent-norename", "worktree-agent-norename")
    mod = _load_module_directly()
    _record_reaper(monkeypatch, mod)
    real_rename = os.rename

    def failing_rename(src, dst, *a, **k):
        if str(dst).endswith(".doomed"):
            raise PermissionError(13, "simulated")
        return real_rename(src, dst, *a, **k)

    monkeypatch.setattr(mod.os, "rename", failing_rename)
    outcome = mod._salvage_then_git_remove(str(repo), str(wt), "worktree-agent-norename")
    monkeypatch.undo()
    assert outcome["removed"] is True and outcome["already_unregistered"] is False, outcome
    assert "ds-worktree-trash" in outcome["detail"], outcome
    assert "could not mark it .doomed" in capsys.readouterr().err
    assert not wt.exists()
    names = _trash_names(repo)
    assert len(names) == 1 and not names[0].endswith(".doomed"), names
    staged = _trash(repo) / names[0]
    assert str(staged) in _registered(repo)
    assert mod._finish_staged_trash(str(repo)) == 1
    assert _trash_names(repo) == [names[0] + ".doomed"]
    assert str(staged) not in _registered(repo)


def test_reaper_only_deletes_doomed(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    mod = _load_module_directly()
    trash = _trash(repo)
    trash.mkdir()
    doomed = trash / "old.doomed"
    (doomed / "deep").mkdir(parents=True)
    (doomed / "deep" / "f.txt").write_text("x\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-staged", "worktree-agent-staged")
    staged = trash / "staged-1"
    _git(repo, "worktree", "move", str(wt), str(staged))
    (trash / "keep.doomed.txt").write_text("not a doomed directory\n")

    assert mod._launch_trash_reaper(str(_common_dir(repo))) is True
    assert _wait_until(lambda: not doomed.exists()), "reaper did not delete the .doomed entry"
    assert (staged / "README.md").is_file()
    assert str(staged) in _registered(repo)
    assert (trash / "keep.doomed.txt").is_file()


def test_reaper_refuses_symlinked_trash(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    mod = _load_module_directly()
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "victim.doomed").mkdir(parents=True)
    (elsewhere / "victim.doomed" / "f.txt").write_text("x\n")
    _trash(repo).symlink_to(elsewhere)

    assert mod._launch_trash_reaper(str(_common_dir(repo))) is False
    wt = add_worktree(repo, ".claude/worktrees/agent-symlink", "worktree-agent-symlink")
    _record_reaper(monkeypatch, mod)
    assert mod._trash_remove(str(repo), str(wt)) is None
    time.sleep(0.5)
    assert (elsewhere / "victim.doomed" / "f.txt").is_file()
    assert wt.is_dir() and sorted(p.name for p in elsewhere.iterdir()) == ["victim.doomed"]


def test_reaper_survives_caller_group_kill(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    commit_gitignore_on_main(repo, "node_modules/\n")
    wt = add_worktree(repo, ".claude/worktrees/agent-groupkill", "worktree-agent-groupkill")
    for d in range(40):
        pkg = wt / "node_modules" / f"p{d}"
        pkg.mkdir(parents=True)
        for f in range(100):
            (pkg / f"f{f}.js").write_text("x\n")
    retire = Path(__file__).resolve().parent.parent / "ds-retire-carrier"
    proc = subprocess.Popen(
        [sys.executable, str(retire), "--repo", str(repo), str(wt)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )
    out, err = proc.communicate(timeout=50)
    try:
        os.killpg(proc.pid, 9)
    except ProcessLookupError:
        pass
    assert proc.returncode == 0, out + err
    assert not wt.exists()
    assert _wait_until(lambda: not any(n.endswith(".doomed") for n in _trash_names(repo))), _trash_names(repo)


def _mid_move_entry(repo: Path, wt: Path, name: str) -> Path:
    """A kill inside git's own move: the directory is renamed into trash
    but the admin gitdir still points at the old path."""
    _trash(repo).mkdir(exist_ok=True)
    dest = _trash(repo) / name
    os.rename(wt, dest)
    return dest


def test_sweep_finishes_staged_trash(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    trash = _trash(repo)
    trash.mkdir()
    staged_wt = add_worktree(repo, ".claude/worktrees/agent-s1", "worktree-agent-s1")
    staged = trash / "s1-1-1"
    _git(repo, "worktree", "move", str(staged_wt), str(staged))
    mid = _mid_move_entry(repo, add_worktree(repo, ".claude/worktrees/agent-s2", "worktree-agent-s2"), "s2-1-1")
    dirty_wt = add_worktree(repo, ".claude/worktrees/agent-s3", "worktree-agent-s3")
    dirty = trash / "s3-1-1"
    _git(repo, "worktree", "move", str(dirty_wt), str(dirty))
    (dirty / "work.txt").write_text("uncommitted\n")
    unreg_wt = add_worktree(repo, ".claude/worktrees/agent-s4", "worktree-agent-s4")
    renamed = trash / "s4-1-1"
    _git(repo, "worktree", "move", str(unreg_wt), str(renamed))
    os.rename(renamed, str(renamed) + ".doomed")

    proc = run_reap(repo, dry_run=False)
    assert proc.returncode == 0, proc.stderr
    assert "NOTE: 3 trash entr(ies) awaiting deletion, 1 staged, in " in proc.stdout, proc.stdout
    assert " unregistered (" not in proc.stdout, proc.stdout
    registered = _registered(repo)
    assert not {str(staged), str(mid), str(renamed)} & registered
    assert not staged.exists() and not mid.exists()
    assert str(dirty) in registered and (dirty / "work.txt").is_file()
    for branch in ("worktree-agent-s1", "worktree-agent-s2", "worktree-agent-s3", "worktree-agent-s4"):
        assert _git_rc(repo, "rev-parse", "--verify", f"refs/heads/{branch}").returncode == 0
    assert _wait_until(lambda: _trash_names(repo) == ["s3-1-1"]), _trash_names(repo)


def test_finish_staged_trash_never_takes_over_reused_admin_id(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    old = add_worktree(repo, ".claude/worktrees/feat", "feat-old")
    mid = _mid_move_entry(repo, old, "feat-1-1")
    _git(repo, "worktree", "prune")
    live = add_worktree(repo, ".agentic/worktrees/feat", "feat-new")
    (live / "untracked.txt").write_text("live work\n")
    admin = _common_dir(repo) / "worktrees" / "feat"
    assert os.path.realpath((admin / "gitdir").read_text().strip()) == os.path.realpath(live / ".git")
    index_before = (admin / "index").read_bytes()
    mod = _load_module_directly()
    _record_reaper(monkeypatch, mod)
    seen = []
    real_run = mod._run

    def recording_run(args, *a, **k):
        seen.append(list(args))
        return real_run(args, *a, **k)

    monkeypatch.setattr(mod, "_run", recording_run)
    assert mod._finish_staged_trash(str(repo)) == 1
    assert not [a for a in seen if str(mid) in a], seen
    assert (admin / "index").read_bytes() == index_before
    assert os.path.realpath((admin / "gitdir").read_text().strip()) == os.path.realpath(live / ".git")
    assert os.path.realpath(live) in _registered(repo)
    assert _git_rc(live, "status", "--porcelain").stdout == "?? untracked.txt\n"
    assert _trash_names(repo) == ["feat-1-1.doomed"]


def test_finish_staged_trash_reaps_entry_unregistered_by_plain_prune(tmp_path, monkeypatch):
    repo, _origin = init_repo_with_origin(tmp_path)
    trash = _trash(repo)
    trash.mkdir()
    staged = trash / "staged-1-1"
    _git(repo, "worktree", "move", str(add_worktree(repo, ".claude/worktrees/st", "st")), str(staged))
    mid = _mid_move_entry(repo, add_worktree(repo, ".claude/worktrees/mm", "mm"), "mm-1-1")
    busy = _mid_move_entry(repo, add_worktree(repo, ".claude/worktrees/busy", "busy"), "busy-1-1")
    _git(repo, "worktree", "prune")
    assert str(staged) in _registered(repo)
    assert not {str(mid), str(busy)} & _registered(repo)
    holder = subprocess.Popen(["sleep", "30"], cwd=str(busy))
    try:
        mod = _load_module_directly()
        _record_reaper(monkeypatch, mod)
        assert mod._finish_staged_trash(str(repo)) == 2
        assert _trash_names(repo) == ["busy-1-1", "mm-1-1.doomed", "staged-1-1.doomed"]
        assert not {str(staged), str(mid), str(busy)} & _registered(repo)
    finally:
        holder.kill()
        holder.wait(timeout=10)
    for branch in ("st", "mm", "busy"):
        assert _git_rc(repo, "rev-parse", "--verify", f"refs/heads/{branch}").returncode == 0


def test_sweep_reports_pending_trash(tmp_path):
    repo, _origin = init_repo_with_origin(tmp_path)
    trash = _trash(repo)
    (trash / "a.doomed" / "x").mkdir(parents=True)
    (trash / "orphan" / "y").mkdir(parents=True)

    proc = run_reap(repo, dry_run=True)
    assert proc.returncode == 0, proc.stderr
    assert (
        f"NOTE: 1 trash entr(ies) awaiting deletion, 0 staged, 1 unregistered "
        f"(deleted by the next live sweep unless in use), in {trash}"
    ) in proc.stdout, proc.stdout
    assert (trash / "a.doomed" / "x").is_dir() and (trash / "orphan" / "y").is_dir()

    empty = run_reap(init_repo_with_origin(tmp_path, "clean")[0], dry_run=True)
    assert "trash entr(ies)" not in empty.stdout, empty.stdout
