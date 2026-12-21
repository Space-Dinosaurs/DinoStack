"""Exercise Part G against disposable source, linked worktree and bare origin repositories."""

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from lib import git_fixture as fixture

HELPER = Path(__file__).resolve().parents[1] / "ds-wrap-knowledge"
MEMORY = "MEMORY.md"
ONLY_MEMORY = {name: "identical" for name in fixture.KNOWLEDGE_FILES if name != MEMORY}


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo.repo_dir, env=repo.env, text=True, timeout=15).strip()


def wrap(repo, *options, base=None, **environment):
    trace = repo.repo_dir.parent / "trace"
    run = subprocess.run(
        [HELPER, "--base", base or repo.branch_name, *options],
        cwd=repo.repo_dir,
        env={**repo.env, "GIT_TRACE": str(trace), **environment},
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    result = json.loads(run.stdout)
    events = (repo.repo_dir / ".agentic/events.jsonl").read_text().splitlines()
    assert len(events) == 1
    event = json.loads(events[0])
    assert event["event"] == "knowledge_commit"
    assert event["data"] == result
    assert result["site"] == "wrap-part-g"
    assert git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1
    return result, run.stderr, trace.read_text()


def test_local_withheld_keeps_index_head_remote_and_memory(tmp_path):
    repo = fixture.build_knowledge_consumer_shape(tmp_path, ONLY_MEMORY)
    source = repo.repo_dir
    (source / "other").write_text("staged")
    git(repo, "add", "other")
    (source / "other").write_text("unstaged")
    index = source / ".git/index"
    before = index.read_bytes()
    head = git(repo, "rev-parse", "HEAD")
    remote = git(repo, "ls-remote", "origin")
    result, warnings, trace = wrap(
        repo,
        GIT_INDEX_FILE=str(index),
        GIT_DIR=str(source / ".git"),
        GIT_WORK_TREE=str(source),
        AGENTIC_DIR=str(tmp_path),
    )
    assert (result["status"], result["publication"]) == ("local-only", "withheld")
    assert result["memory"] == "captured"
    assert result["files_committed_local"] == result["files_staged"] == [MEMORY]
    assert result["files_committed"] == []
    assert re.fullmatch(r"chore/knowledge-\d{8}-[a-f0-9]{6}", result["branch"])
    sha = result["local_commit"]
    assert sha == git(repo, "rev-parse", result["branch"])
    assert git(repo, "show", f"{sha}:{MEMORY}") == (source / MEMORY).read_text().strip()
    assert git(repo, "diff", "--name-only", head, sha) == MEMORY
    assert "Signed-off-by:" in git(repo, "log", "-1", "--format=%B", sha)
    assert index.read_bytes() == before
    assert (source / "other").read_text() == "unstaged"
    assert git(repo, "rev-parse", "HEAD") == head
    assert git(repo, "ls-remote", "origin") == remote
    assert not re.search(r"git (fetch|push|ls-remote)", trace)
    assert "gh pr create" not in warnings


@pytest.mark.parametrize(
    "build,status,publication",
    [
        (fixture.build_knowledge_consumer_shape, "committed", "pushed"),
        (fixture.build_knowledge_push_reject_shape, "push-failed", "failed"),
        (fixture.build_knowledge_no_remote_shape, "local-only", "unavailable"),
    ],
)
def test_publication(tmp_path, build, status, publication):
    repo = build(tmp_path, ONLY_MEMORY)
    if repo.origin_dir:
        git(repo, "remote", "set-url", "origin", os.path.relpath(repo.origin_dir, repo.repo_dir))
    result, warnings, trace = wrap(repo, "--publish")
    assert result["status"] == status
    assert result["publication"] == publication
    assert git(repo, "rev-parse", result["branch"]) == result["local_commit"]
    assert result["files_committed_local"] == [MEMORY]
    pushed = status == "committed"
    assert result["files_committed"] == ([MEMORY] if pushed else [])
    assert ("gh pr create" in warnings) == pushed
    if repo.origin_dir:
        assert git(repo, "ls-remote", "origin", result["branch"]).startswith(result["local_commit"]) == pushed
    else:
        assert "git push" not in trace


def test_publication_prohibited(tmp_path):
    repo = fixture.build_knowledge_consumer_shape(tmp_path)
    result, _, trace = wrap(repo, "--no-commit")
    assert result["status"] == "commit-skipped"
    assert result["local_commit"] is None
    assert not re.search(r"git (fetch|push|commit|worktree add)", trace)


def test_gates_dinostack(tmp_path):
    repo = fixture.build_knowledge_dinostack_shape(tmp_path)
    result, warnings, _ = wrap(repo)
    assert result["status"] == "no-changes"
    assert result["memory"] == "ignored"
    assert result["files_skipped_ignored"] == list(fixture.KNOWLEDGE_FILES)
    assert "gitignored (rule:" in warnings and "knowledge_commit_exclude" in warnings
    assert result["branch"] is None


@pytest.mark.parametrize("failure", ["identity", "hook", "rewrite", "symlink"])
def test_gates_failures(tmp_path, failure):
    repo = fixture.build_knowledge_consumer_shape(tmp_path, ONLY_MEMORY)
    source = repo.repo_dir
    if failure == "identity":
        git(repo, "config", "user.email", "")
    elif failure == "symlink":
        (source / MEMORY).unlink()
        (source / MEMORY).symlink_to("decisions.md")
    else:
        hook = source / ".git/hooks/pre-commit"
        hook.write_text(
            "#!/bin/sh\n" + ("exit 1\n" if failure == "hook" else "echo rewritten > MEMORY.md\ngit add MEMORY.md\n")
        )
        hook.chmod(0o755)
    result, _, trace = wrap(repo, "--publish")
    assert result["status"] == {"identity": "failed", "symlink": "setup-failed"}.get(failure, "commit-failed")
    assert result["files_committed_local"] == []
    assert result["local_commit"] is None
    assert result["memory"] == "uncaptured"
    assert "git push" not in trace


def test_gates_mixed_and_compiled(tmp_path):
    repo = fixture.build_knowledge_consumer_shape(
        tmp_path, {"decisions.md": "identical", ".agentic/learnings.md": "absent", MEMORY: "fewer_lines"}
    )
    source = repo.repo_dir
    state = source / ".agentic"
    (state / "config.json").write_text(json.dumps({"knowledge_commit_exclude": [".agentic/tracking.md"]}))
    with (source / ".gitignore").open("a") as rules:
        rules.write("\n.agentic/learnings.md\n!.agentic/memory-shards/\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-m", "configure shards")
    (state / "learnings.md").write_text("ignored")
    (source / "AGENTS.md").unlink()
    (source / "AGENTS.md").symlink_to("decisions.md")
    shards = state / "memory-shards"
    shards.mkdir()
    new = shards / "001.md"
    new.write_text("---\nindex: prior\n---\nnew shard\n")
    today = datetime.now(timezone.utc).date().isoformat()
    (state / "compression-state.json").write_text(
        json.dumps({"targets": {str(source.resolve() / MEMORY): {"last_compressed_at": today}}})
    )
    result, warnings, _ = wrap(repo)
    assert result["status"] == "local-only"
    assert result["files_committed_local"] == [MEMORY, ".agentic/memory-shards/001.md"]
    assert result["files_uncaptured"] == ["AGENTS.md"]
    assert result["files_skipped_ignored"] == [".agentic/learnings.md", ".agentic/tracking.md"]
    assert git(repo, "show", result["local_commit"] + ":.agentic/memory-shards/001.md") == new.read_text().strip()
    assert "Part E compressed this file this session" in warnings
    assert "DEFEATED NEGATION" in warnings


def test_gates_prior_capture_and_first_file(tmp_path):
    repo = fixture.build_knowledge_consumer_shape(tmp_path, {**ONLY_MEMORY, "decisions.md": "absent"})
    git(repo, "branch", "baseline")
    git(repo, "add", MEMORY)
    git(repo, "commit", "-m", "ticket capture")
    sha = git(repo, "rev-parse", "HEAD")
    (repo.repo_dir / ".agentic/knowledge-commit-state.json").write_text(
        json.dumps({"branch": repo.branch_name, "commit": sha})
    )
    result, warnings, _ = wrap(repo, base="baseline")
    assert result["memory"] == "already-captured"
    assert sha in warnings
    assert result["files_committed_local"] == ["decisions.md"]
    assert git(repo, "rev-parse", result["local_commit"] + "^") == git(repo, "rev-parse", "baseline")


@pytest.mark.parametrize(
    "config", ["{", "[]", '{"knowledge_commit_exclude":"MEMORY.md"}', '{"knowledge_commit_exclude":[null,"MEMORY.md"]}']
)
def test_gates_malformed_config_defaults_to_no_exclusions(tmp_path, config):
    repo = fixture.build_knowledge_consumer_shape(tmp_path, ONLY_MEMORY)
    (repo.repo_dir / ".agentic/config.json").write_text(config)
    result, _, _ = wrap(repo)
    assert result["status"] == "local-only"
    assert result["files_committed_local"] == [MEMORY]
    assert git(repo, "show", f"{result['local_commit']}:{MEMORY}") == (repo.repo_dir / MEMORY).read_text().strip()


@pytest.mark.parametrize("unsafe", ["config", "worktree"])
def test_gates_unsafe_setup(tmp_path, unsafe):
    repo = fixture.build_knowledge_consumer_shape(tmp_path, ONLY_MEMORY)
    state = repo.repo_dir / ".agentic"
    if unsafe == "config":
        (state / "config.json").symlink_to(tmp_path / "config.json")
    else:
        (state / "worktrees").symlink_to(tmp_path)
    result, _, trace = wrap(repo)
    assert result["status"] == "setup-failed"
    assert result["local_commit"] is None
    assert "git worktree add" not in trace


def test_publication_stale_remote_must_not_push(tmp_path):
    repo = fixture.build_knowledge_consumer_shape(tmp_path, ONLY_MEMORY)
    git(repo, "branch", "local-base")
    git(repo, "push", "origin", "local-base")
    git(repo, "remote", "set-url", "origin", "../missing")
    git(repo, "remote", "set-url", "--push", "origin", str(repo.origin_dir))
    result, _, trace = wrap(repo, "--publish", base="local-base")
    assert result["publication"] == "unavailable"
    assert git(repo, "rev-parse", result["local_commit"] + "^") == git(repo, "rev-parse", "HEAD")
    assert "git fetch" in trace and "git push" not in trace


def test_publication_fetch_pins_remote_base(tmp_path):
    repo = fixture.build_knowledge_consumer_shape(tmp_path, ONLY_MEMORY)
    head = git(repo, "rev-parse", "HEAD")
    tree = git(repo, "rev-parse", "HEAD^{tree}")
    origin = str(repo.origin_dir)
    advanced = git(repo, "-C", origin, "commit-tree", tree, "-p", head, "-m", "advance remote")
    git(repo, "-C", origin, "update-ref", f"refs/heads/{repo.branch_name}", advanced, head)
    assert git(repo, "rev-parse", f"origin/{repo.branch_name}") == head
    result, _, _ = wrap(repo, "--publish")
    assert result["publication"] == "pushed"
    assert git(repo, "rev-parse", result["local_commit"] + "^") == advanced
    assert git(repo, "rev-parse", "HEAD") == head


def test_local_missing_base_falls_back_to_head(tmp_path):
    repo = fixture.build_knowledge_no_remote_shape(tmp_path, {**ONLY_MEMORY, MEMORY: "fewer_lines"})
    result, warnings, _ = wrap(repo, base="missing-base")
    assert git(repo, "rev-parse", result["local_commit"] + "^") == git(repo, "rev-parse", "HEAD")
    assert "WARNING: MEMORY.md has" in warnings


def test_gates_unborn_head(tmp_path):
    repo = fixture.build_knowledge_no_remote_shape(tmp_path)
    git(repo, "symbolic-ref", "HEAD", "refs/heads/unborn")
    result, warnings, _ = wrap(repo, base="unborn")
    assert result["status"] == "setup-failed"
    assert "no local base commit" in warnings
    assert result["branch"] is None
