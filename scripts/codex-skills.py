#!/usr/bin/env python3
"""
Purpose: Deterministically generate and validate DinoStack's four native Codex skills.

Public API: ``build --repo ROOT [--output DIR]``, ``check --repo ROOT``,
            ``inventory --repo ROOT`` for explicitly refreshing the reviewed
            compatibility occurrence inventory, and ``runtime-guidance
            --repo ROOT`` for translating stdin through the workflow contract.

Upstream deps: canonical content/SKILL.md, content/sections, three canonical
               command bodies, content/rules/conventions.md and
               content/rules/code-standards.md (hard-read by
               reachability_corpus() - 4 PARAGRAPH_RULES anchors target
               content/rules/conventions.md exclusively), .codex/skill-frontmatter,
               and the reviewed .codex/skill-compatibility.yml inventory.
               Standard library only.

Downstream consumers: .codex/build.sh, scripts/check-codex-skill-sync.sh, CI,
                      scripts/test/test_codex_skills.py, and the repo-owned
                      .agentic/codex-skill-root-ownership.json registry used
                      by arbitrary-output builds.

Failure modes: refuses symlinked/special generated roots, unmatched source
               occurrences, invalid frontmatter, escaping resources, or drift.
               Check is read-only. A canonical-output build replaces only its
               owned generated tree; an arbitrary-output build also creates or atomically replaces
               .agentic/codex-skill-root-ownership.json. Two independent
               reachability assertions both run from current_inventory() -
               the common choke point build, check, AND inventory all share -
               and either one aborts all three subcommands with a SkillError
               naming what went unmatched: a PARAGRAPH_RULES anchor that
               matches zero times anywhere in reachability_corpus()
               (assert_paragraph_rules_reachable()), and a LITERAL_RULES
               pattern that matches zero times in the same corpus
               (assert_literal_rules_reachable()).

Performance: linear in canonical source and generated-tree size.
             assembled_methodology() and current_inventory() are memoized
             per process (see their PROCESS-SCOPED MEMO invariant comments).
             Their inputs are content/**, .codex/build.sh and
             scripts/build-methodology.sh only - never the generated tree,
             which build() DOES mutate via sync_tree() before _check()
             reuses the memo. bin/tests/test_codex_memo_invariant.py
             statically enforces that no in-process caller reaches either.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

MAGIC = "DINOSTACK_CODEX_SKILL"
SCHEMA = 1
ROOT_MAGIC = "DINOSTACK_CODEX_SKILL_ROOT"
ROOT_MARKER = ".dinostack-generated-root.json"
ROOT_REGISTRY_MAGIC = "DINOSTACK_CODEX_SKILL_ROOT_OWNERSHIP"
ROOT_REGISTRY = Path(".agentic/codex-skill-root-ownership.json")
CODEX_CONTEXT_PATH = "~/.codex/projects/[hash]/context.md"
CONTEXT_WRITER_MIGRATION = "context-writer-migration"
LEGACY_SKILLS = ("dinostack", "brief", "wrap", "implement-ticket")
SKILLS = ("dinostack-codex", "dinostack-codex-brief", "dinostack-codex-wrap", "dinostack-codex-implement-ticket")
WORKFLOWS = {
    "dinostack-codex-brief": "content/commands/ds-brief.md",
    "dinostack-codex-wrap": "content/commands/ds-wrap.md",
    "dinostack-codex-implement-ticket": "content/commands/ds-implement-ticket.md",
}
NATIVE_COMMAND_SKILLS = {Path(source).stem: skill for skill, source in WORKFLOWS.items()}
COMMAND_NAMES: tuple[str, ...] = ()
TOOL_MAP = {
    "Agent": "spawn_agent",
    "Task": "spawn_agent",
    "Read": "filesystem read",
    "Glob": "rg --files",
    "Grep": "rg",
    "Bash": "shell",
    "Edit": "apply_patch",
    "Write": "apply_patch",
    "AskUserQuestion": "one bounded direct question after default derivation",
}
CODEX_SPAWN_CONTRACT = """**Codex spawn contract.** Delegate with `spawn_agent` only. Before any spawn that needs an
isolated checkout, run the following from the invoked project root (`$AE_PROJECT_DIR`).
Use the explicit role for read-only agents and project capture (`learnings-agent`,
`learning-extractor`, `wrap-ticket`). Those roles retain their own output restrictions
in the invoking project and do not reserve an implementation checkout. Start every reviewer without
this chat's history: when `spawn_agent` takes `fork_turns`, set it to `none`. Omitting it copies the
whole chat. Put everything the reviewer needs in the brief.

Document work (`$AE_REPO_DIR/content/rules/conventions.md`, Git Workflow) skips steps 1 to 8, Git setup
included. Follow "Document work" in `$AE_REPO_DIR/docs/codex-worker.md` instead.

1. Read `$AE_REPO_DIR/docs/codex-worker.md`. Classify the task, complete applicable planning and
   Skeptic review, then run `git fetch origin`. Stop on any failure. If `git remote` prints nothing,
   skip the fetch and use the local branch wherever these steps name `origin`. Never use the
   shared checkout as a fallback. A commented marker is inert. Check `$AE_REPO_DIR/bin/ds-status --codex`.
2. Resolve `BASE_BRANCH` with
   `$AE_REPO_DIR/bin/ds-codex-dispatch base-branch "$AE_PROJECT_DIR"`. This applies the
   canonical precedence: the first `BASE_BRANCH: <branch>` in project `AGENTS.md` that ends its line
   (backticks, a final period and a `#` comment are allowed; code blocks are ignored), then origin's default branch, then local `develop`, then local `development`, then `main`, then
   `master`. After the declaration, a branch missing on origin is skipped.
   On a refusal, follow its message.
3. Choose a unique branch and absolute worktree path beneath `$AE_PROJECT_DIR/.agentic/worktrees/`.
4. For a new branch run `git worktree add "$AE_PROJECT_DIR/.agentic/worktrees/<branch>" -b "<branch>" "origin/$BASE_BRANCH"`.
   For a pre-seeded or rework ticket, use the designated branch at its fetched origin tip
   and pass `--ticket-branch <branch>` to prepare-worker. Bind any review to that tip.
5. Load the named role instructions with
   `$AE_REPO_DIR/bin/ds-codex-dispatch agent <role>`.
6. Reserve the checkout with `$AE_REPO_DIR/bin/ds-codex-dispatch prepare-worker --checkout <absolute-path> --role <role> --task <id> --risk <risk>`.
   For full Elevated work include `--plan <path> --review <path>`. The review's `scope` records
   `source_ref`, `outcome`, `acceptance`, `architecture` and `correction_check` per the worker
   guide. Changes to the agreed architecture need an explicit operator `approval_ref`.
   Read back applicable durable corrections in memory or the capture inbox before dependent
   briefs. Report failed capture and keep applying the correction. Never copy raw messages.
   Use `--single-review` only
   for an eligible Elevated task. Do not spawn on refusal. Call `spawn_agent` with supported inputs
   (`agent_type`, `task_name`, `message`, and `fork_turns`). Set `agent_type` to the reserved role.
   On multi-agent v2 (`spawn_agent` takes `task_name`), set `task_name` to the returned `task_name` verbatim
   and put the checkout path, loaded instructions and execution contract in `message`.
   Otherwise start `message` with the complete returned `message_prefix` (beginning `Work only in the pre-created worktree`),
   then a newline, the loaded instructions and execution contract. The conductor handles the
   reservation and review records automatically. The trusted hooks check the launch and bind
   the child to its checkout. Use `apply_patch` for source edits with absolute paths inside that
   checkout, including both ends of a move. Set the worktree explicitly for builds, tests and
   inspection. Never edit the conductor checkout or start another worker from a worker.
7. After the worker finishes or a launch fails without starting a worker, run
   `$AE_REPO_DIR/bin/ds-codex-dispatch release-worker <dispatch_id>`. Keep active reservations
   until the worker has stopped.
8. For work the operator approved in another repository, follow "Worker in another repository" in
   `$AE_REPO_DIR/content/references/subagent-protocol.md` instead: reserve with
   `$AE_REPO_DIR/bin/ds-worker prepare`, set `agent_type` to `cross-repo-engineer`, and release with
   `$AE_REPO_DIR/bin/ds-worker release <dispatch_id>`. Every other writing role is refused outside
   the repository it is launched from.

Codex spawns are asynchronous. The conductor remains responsive, uses the collaboration status and
wait operations to collect completion, and applies the existing review gates to the returned diff.
Compare results with the original request for omissions and unrequested changes. Report evidence
or a specific blocker per outcome. A completed side task does not end the agreed goal.
When tracking is enabled, use `$AE_REPO_DIR/bin/ds-continuation status` and update runnable
and blocked counts per `$AE_REPO_DIR/docs/codex-continuation.md`. If unavailable, keep the
remaining work in context. Respect pauses and approval limits. A promise grants no authority.

**Deliver without a remote.** When `git remote` prints nothing and the branch has passed every check
its risk tier requires, run exactly this in the primary checkout, with the base branch checked out:

`git merge --ff-only --no-autostash --no-overwrite-ignore <branch>`

Keep both `--no-` flags: without them Git can replace an ignored local file or stash local edits.
The merge is the delivery; there is no PR, and only committed files are delivered. If Git refuses,
it has changed nothing. Never stash, commit, move or discard a local file to make it pass. If the
base moved, send a fix pass in a new worktree from the new base that cherry-picks the branch's
commits. If a local file is in the way, or another branch is checked out, leave the branch and
report its name, the reason and the merge command.

**Retire or hold each checkout at completion.** A carrier's work is complete when the review gates
on its output have returned, or the work is abandoned, and its agent will be sent no further work.
Then run `$AE_REPO_DIR/bin/ds-retire-carrier <absolute-path>`; it removes only the checkout, never
the branch, or records a hold whose revisit event you act on. Never wait for ticket completion or PR
merge.

Claude hook payload fields and Claude Task behavior do not apply on Codex.
"""
WORKTREE_PARAGRAPHS = (
    r"\*\*Worktree isolation is MANDATORY\.\*\*.*?(?=\n\n)",
    r"\*\*Isolation is mandatory for every shippable-edit spawn\.\*\*.*?(?=\n\n)",
    r"\*\*Isolation worktrees\*\* \(`\.claude/worktrees/\*`\).*?(?=\n\n)",
    r"- \*\*Spawn shape\.\*\*[^\n]*",
    r"One `engineer` per unit, in order, `isolation: \"worktree\"`[^\n]*",
    r"1\. (?:Follow `qa-gate\.md` §QA attempts on dispatch and return\. )?"
    r"Spawn `qa-engineer` \(`isolation: \"worktree\"`\)[^\n]*",
)
SIMPLIFY_CONTRACT = (
    "the executable cleanup pass in `$AE_CORE_SKILL_ROOT/references/skeptic-protocol.md Section 12` "
    "(load that section, dispatch the named cleanup role with "
    "`$AE_REPO_DIR/bin/ds-codex-dispatch agent <role>`, call `spawn_agent`, then run the "
    "required narrow Skeptic review)"
)
CODEX_BACKGROUND_COMMAND_CONTRACT = (
    "Start the helper with Codex `exec_command`; if `exec_command` yields a session ID, keep the "
    "conductor responsive and poll that session with `write_stdin` until completion; if it returns "
    "a terminal result, branch on that result immediately"
)
PATH_BINARIES = {
    "awk", "bash", "break", "case", "cat", "cd", "command", "cp", "curl",
    "done", "echo", "elif", "else", "env", "except", "export", "fi", "find",
    "continue", "cut", "do", "false", "for", "gh", "git", "grep", "if",
    "import", "jq", "local", "mkdir", "mv", "node", "npm", "nvm", "perl",
    "pip", "pip3", "print", "printf", "python", "python3", "read", "return",
    "rm", "rmdir", "sed", "sh", "shellcheck", "sleep", "sort", "stat", "tail",
    "then", "touch", "tr", "trap", "true", "try", "until", "wc", "while", ".",
}


class SkillError(RuntimeError):
    """A deterministic build or validation failure."""


@dataclass(frozen=True)
class Document:
    source: str
    text: str


@dataclass(frozen=True)
class Occurrence:
    source: str
    start: int
    end: int
    occurrence_class: str
    source_token: str
    generated_token: str
    kind: str
    resolution_mode: str
    expected_target: str
    scope: str
    occurrence_hash: str

    def record(self) -> dict[str, str]:
        return {
            "expected_target": self.expected_target,
            "generated_token": self.generated_token,
            "kind": self.kind,
            "occurrence_hash": self.occurrence_hash,
            "resolution_mode": self.resolution_mode,
            "scope": self.scope,
            "source": self.source,
            "source_token": self.source_token,
        }


def canonical_json(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def inventory_json(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise SkillError(f"cannot read {path}: {exc}") from exc


def command_names(repo: Path) -> tuple[str, ...]:
    return tuple(sorted(path.stem for path in (repo / "content/commands").glob("*.md")))


def workflow_resolution(name: str) -> tuple[str, str, str]:
    native_skill = NATIVE_COMMAND_SKILLS.get(name)
    if native_skill:
        return f"${native_skill}", "native-skill", native_skill
    if name == "dinostack":
        return "$dinostack-codex", "native-skill", "dinostack-codex"
    if name == "simplify":
        return (
            SIMPLIFY_CONTRACT,
            "cleanup-resource-contract",
            "references/skeptic-protocol.md#section-12",
        )
    return (
        f"manual workflow '{name}' via "
        f"`$AE_REPO_DIR/bin/ds-codex-dispatch command {name}`",
        "manual-command-resource",
        f"content/commands/{name}.md",
    )


def add_workflow_occurrences(
    doc: Document,
    repo: Path,
    found: list[Occurrence],
    occupied: list[tuple[int, int]],
) -> None:
    names = command_names(repo)
    mapped_slashes = tuple(sorted((*names, "simplify"), key=len, reverse=True))
    slash_pattern = r"(?<![\w./-])/((?:" + "|".join(map(re.escape, mapped_slashes)) + r"))\b"
    for match in re.finditer(slash_pattern, doc.text):
        name = match.group(1)
        generated, mode, target = workflow_resolution(name)
        source_start = match.start()
        source_end = match.end()
        source_token = match.group(0)
        if (
            mode == "manual-command-resource"
            and source_start > 0
            and source_end < len(doc.text)
            and doc.text[source_start - 1] == "`"
            and doc.text[source_end] == "`"
        ):
            source_start -= 1
            source_end += 1
            source_token = doc.text[source_start:source_end]
        if any(source_start < right and source_end > left for left, right in occupied):
            found.append(
                Occurrence(
                    doc.source,
                    source_start,
                    source_end,
                    "inventory-only-slash-workflow",
                    source_token,
                    generated,
                    "operational",
                    mode,
                    target,
                    "dinostack-repository",
                    line_fingerprint(
                        doc.text,
                        source_start,
                        source_token,
                        "inventory-only-slash-workflow",
                        doc.source,
                    ),
                )
            )
            continue
        add_occurrence(
            found,
            occupied,
            doc,
            source_start,
            source_end,
            "slash-workflow",
            source_token,
            generated,
            "operational",
            mode,
            target,
            "dinostack-repository",
        )


def rewrite_workflow_references(text: str, repo: Path) -> str:
    names = command_names(repo)
    mapped = tuple(sorted((*names, "simplify"), key=len, reverse=True))
    pattern = r"(?<![\w./-])/((?:" + "|".join(map(re.escape, mapped)) + r"))\b"

    def replacement(match: re.Match[str]) -> str:
        generated, _, _ = workflow_resolution(match.group(1))
        return generated

    for name in mapped:
        generated, mode, _ = workflow_resolution(name)
        if mode == "manual-command-resource":
            text = text.replace(f"`/{name}`", generated)
    return re.sub(pattern, replacement, text)


# Module-level so the pattern list has a single canonical identity shared by
# both the matcher (add_codex_stop_hook_occurrences, below) and the
# unmatched-rule assertion (assert_paragraph_rules_reachable). Each entry is
# (anchor_regex, generated_override_text); the anchor regex targets a
# specific paragraph opener in the canonical (Claude) prose that describes
# Stop-hook/writer behavior the current Codex Stop hook does not (yet)
# implement. If a canonical prose edit changes an anchored opener's exact
# text, the corresponding pattern here silently stops matching and the
# Codex-specific override vanishes - re.finditer has no built-in "this
# pattern matched nothing" signal. assert_paragraph_rules_reachable() closes
# that gap: every rule here must match at least once somewhere across
# reachability_corpus() - NOT "every document any rule could conceivably
# target": that corpus is specifically assembled_methodology() +
# WORKFLOWS.values() + content/rules/conventions.md +
# content/rules/code-standards.md, and deliberately excludes content/SKILL.md
# even though content/SKILL.md IS part of the real generation corpus
# (current_inventory()'s documents() scans it). No PARAGRAPH_RULES anchor
# currently targets content/SKILL.md-only text, so this is not live drift,
# but it is a documented limitation: a future rule anchored solely in
# content/SKILL.md would fail this assertion spuriously (fails safe, not
# silent - a false alarm forces investigation rather than a missed one) until
# reachability_corpus() is extended to include it. See reachability_corpus()'s
# own docstring for why neither real generation-facing scan
# (current_inventory()'s documents(), render_runtime_guidance()'s
# $AGENTS_RAW) is itself a valid scope for this assertion.
PARAGRAPH_RULES: tuple[tuple[str, str], ...] = (
        (
            r"\*\*Writer scope: `\.agentic/events\.jsonl` has five writers\*\*"
            r".*?(?=\n\n)",
            (
                "**Writer scope (Codex runtime boundary).** "
                "`$AE_PROJECT_DIR/.agentic/events.jsonl` has five writers on Claude Code (the "
                "conductor, two spawn-telemetry hooks, the advisory "
                "conductor-overreach Stop hook, and the operator-invoked `bin/ds-agentic-repair "
                "--fix` repair tool), but the current Codex "
                f"Stop hook writes session continuity only to `{CODEX_CONTEXT_PATH}`. It does not "
                "run the spawn-telemetry hooks or mirror "
                "project-local orchestration state. The conductor-overreach detector is not "
                "ported here either, but NOT because the Codex Stop payload lacks a transcript - "
                "it genuinely carries a `transcript_path` pointing at a real structured rollout "
                "file (confirmed against the installed Codex CLI binary's own JSON schema "
                "strings); the gap is that the rollout format is Codex's own schema "
                "(`tool_invocation`/`tool_result` as a `RawPayloadKind`), not Claude Code's "
                "`tool_use`/`tool_result` content-block shape the detector parses, so a port "
                "needs a Codex-rollout-specific block parser that does not exist yet. The "
                "project-local writer migration is deferred to "
                f"`{CONTEXT_WRITER_MIGRATION}`. Subagents do not write the events log."
            ),
        ),
        # NOTE (Skeptic round 7 discovery, verified against the true reachability
        # corpus - not just current_inventory()'s narrower scan): the
        # "**Session context** is auto-written by the Stop hook" rule previously
        # here was DELETED, not fixed - genuinely obsolete, not reworded. It
        # described a pre-redesign context.md write model (Stop hook writing
        # context.md directly); that model is superseded by the "context.md is
        # now a DERIVED ROLLUP" paragraph (rule below, still matches). Confirmed
        # absent from assembled methodology, all 3 WORKFLOWS.values() command
        # files, and both content/rules/*.md files.
        (
            r"\*\*Session context\.\*\* \*\*The read contract is unchanged:.*?(?=\n\n)",
            (
                "**Session context - Codex runtime boundary.** The current Codex Stop hook writes "
                f"lightweight session continuity only to `{CODEX_CONTEXT_PATH}` after each Stop "
                "event. It does not write project-local "
                "`$AE_PROJECT_DIR/.agentic/context.d/<session_id>.md`, does not write "
                "`$AE_PROJECT_DIR/.agentic/context.md`, and does not recompose a project-local "
                f"rollup; that writer migration is deferred to `{CONTEXT_WRITER_MIGRATION}`. "
                "`$dinostack-codex-wrap` may still write its richer project-local `_wrap.md` handoff, but the "
                "current Codex Stop hook does not consume it."
            ),
        ),
        (
            r"\*\*Per-developer session log:\*\*.*?(?=\n\n)",
            (
                "**Per-developer session log.** Canonical methodology describes a harness Stop "
                "hook that writes `$AE_PROJECT_DIR/.agentic/session-log/<developer_id>.jsonl`. "
                "The current Codex Stop hook does not write that project-local telemetry; it "
                f"writes only `{CODEX_CONTEXT_PATH}`. Codex project-local telemetry migration "
                f"is deferred to `{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
        (
            r"\*\*Telemetry is BUFFERED, not lost\.\*\*.*?(?=\n\n)",
            (
                "**Telemetry runtime boundary.** The current Codex Stop hook does not write "
                "`~/.agentic/session-log/.pending/<uuid>.json` or project-local session logs; "
                f"it writes only `{CODEX_CONTEXT_PATH}`. Codex telemetry writer migration is "
                f"deferred to `{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
        # NOTE (Skeptic round 7 discovery): the "The Stop hook auto-writes
        # `<cwd>/.agentic/context.md`" rule previously here was DELETED for the
        # same reason as the block noted above - genuinely obsolete pre-redesign
        # text, confirmed absent from the true reachability corpus.
        (
            r"Use when you want a richer context file than the auto-hook provides "
            r"— e\.g\. before handing off complex in-progress work to a future session\.",
            (
                "Use when you want a richer project-local handoff than the current Codex Stop "
                "continuity file provides - for example, before handing off complex in-progress "
                "work to a future session."
            ),
        ),
        (
            r"The Stop hook writes this session's `<cwd>/\.agentic/context\.d/"
            r"<session_id>\.md`.*?(?=\n\n)",
            (
                f"The current Codex Stop hook writes raw continuity only to "
                f"`{CODEX_CONTEXT_PATH}` after a Stop event. It does not write project-local "
                "`$AE_PROJECT_DIR/.agentic/context.d/<session_id>.md`, does not write "
                "`$AE_PROJECT_DIR/.agentic/context.md`, and does not recompose a project-local "
                f"rollup; migration is deferred to `{CONTEXT_WRITER_MIGRATION}`. `$dinostack-codex-wrap` "
                "continues to write the richer project-local "
                "`$AE_PROJECT_DIR/.agentic/_wrap.md` handoff and populate AGENTS.md with durable "
                "decisions, conventions, stack details, and gotchas."
            ),
        ),
        (
            r"- Do NOT write `_wrap\.md` \(the Stop hook already writes a raw activity shard "
            r"after every turn, and the rollup already carries it - running /ds-wrap on a "
            r"zero-substance session duplicates that work with a hand-curated version of "
            r"nothing\)",
            (
                f"- Do NOT write `_wrap.md`. The current Codex Stop hook already wrote the "
                f"session's raw continuity to `{CODEX_CONTEXT_PATH}`. A zero-substance `$dinostack-codex-wrap` "
                "would only create an empty project-local handoff; automatic project-local "
                f"rollup integration remains deferred to `{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
        (
            r"\*\*Pre-flight lock acquisition\.\*\* /ds-wrap writes to several shared "
            r"project-local files.*?Acquire a project-local lock before proceeding:",
            (
                "**Pre-flight lock acquisition.** `$dinostack-codex-wrap` writes several shared project-local "
                "files (`_wrap.md`, memory.md, AGENTS.md, compression-state.json, rolling "
                "snapshots). It does not write `$AE_PROJECT_DIR/.agentic/context.md`. The current "
                f"Codex Stop hook writes only `{CODEX_CONTEXT_PATH}`; automatic project-local "
                f"rollup integration is deferred to `{CONTEXT_WRITER_MIGRATION}`. Concurrent "
                "`$dinostack-codex-wrap` runs in the same project would clobber the files `$dinostack-codex-wrap` does own. "
                "Acquire a project-local lock before proceeding:"
            ),
        ),
        (
            r"This section is the single source of truth for the on-disk artifacts that drive "
            r"the synchronous `/ds-wrap`.*?(?=\n\n)",
            (
                "This section is the source of truth for the Claude-only deferred-wrap marker "
                "schemas. The Claude Stop hook `$AE_REPO_DIR/hooks/stop-context.js`, the "
                "OpenCode plugin, and the deferred-wrap daemon consume those schemas. The "
                f"current Codex Stop hook writes only `{CODEX_CONTEXT_PATH}` and does not stage "
                f"these project-local markers; migration is deferred to "
                f"`{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
        (
            r"\*\*2\. `\.agentic/wrap/last-wrap` \(the wrap-recency sentinel\)\.\*\*.*?(?=\n\n)",
            (
                "**2. `$AE_PROJECT_DIR/.agentic/wrap/last-wrap` (the wrap-recency sentinel).** "
                "This project-local sentinel is written only after a successful `$dinostack-codex-wrap` Part A "
                "write. Claude and OpenCode marker consumers use it for staging suppression. "
                f"The current Codex Stop hook writes only `{CODEX_CONTEXT_PATH}` and does not "
                f"consume this sentinel; migration is deferred to `{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
        # NOTE (Skeptic round 7 discovery): the "**Output path (context.md):**"
        # rule previously here was DELETED for the same reason as the blocks
        # noted above - genuinely obsolete pre-redesign text, confirmed absent
        # from the true reachability corpus.
        (
            r"`<cwd>/\.agentic/context\.md` is now a DERIVED ROLLUP:.*?(?=\n\n)",
            (
                "The project-local derived-rollup contract belongs to harnesses that implement "
                "the project-local context writer. The current Codex Stop hook instead writes "
                f"only `{CODEX_CONTEXT_PATH}` and does not recompose "
                "`$AE_PROJECT_DIR/.agentic/context.md`. `$dinostack-codex-wrap` writes "
                "`$AE_PROJECT_DIR/.agentic/_wrap.md`; integrating that handoff into an automatic "
                f"Codex project-local rollup is deferred to `{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
        (
            r"Why: `context\.md` had 13 writer sites.*?(?=\n\n)",
            (
                f"Why: the current Codex Stop hook writes continuity only to "
                f"`{CODEX_CONTEXT_PATH}` and does not read or recompose project-local "
                "`$AE_PROJECT_DIR/.agentic/context.md`. `$dinostack-codex-wrap` owns its richer project-local "
                "`$AE_PROJECT_DIR/.agentic/_wrap.md` handoff under the wrap lock. Connecting "
                "that handoff to an automatic Codex project-local context writer remains "
                f"deferred to `{CONTEXT_WRITER_MIGRATION}`. Create "
                "`$AE_PROJECT_DIR/.agentic/` if it does not exist."
            ),
        ),
        (
            r"\*\*A conductor-direct session-context write under this exemption targets "
            r"`\.agentic/_wrap\.md`.*?quietly lose the conductor's edit\.",
            (
                "**A conductor-direct session-context write under this exemption targets "
                "`$AE_PROJECT_DIR/.agentic/_wrap.md`, NEVER "
                "`$AE_PROJECT_DIR/.agentic/context.md`.** The current Codex Stop hook writes "
                f"only `{CODEX_CONTEXT_PATH}` and does not consume or recompose either "
                f"project-local file; project-local integration is deferred to "
                f"`{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
        (
            r"\*\*Final reminder:\*\* After `/ds-wrap` completes, close the session cleanly.*?(?=\n\n|\Z)",
            (
                "**Final reminder:** After `$dinostack-codex-wrap` completes, close the session cleanly so the "
                f"current Codex Stop hook can finish writing `{CODEX_CONTEXT_PATH}`. The "
                f"project-local migration remains deferred to `{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
        (
            r"\*\*Contract D - Stop hook / SessionEnd hook mirror\.\*\*\n\nThe Claude Code Stop "
            r"hook .*?(?=\n\n)",
            (
                "**Contract D - Codex runtime boundary.**\n\n"
                f"The current Codex Stop hook writes only `{CODEX_CONTEXT_PATH}`. It does not "
                "mark `loop-state.json` interrupted or mirror `batch-state.json` (the Claude Code "
                "Stop hook's per-turn liveness refresh and the separate SessionEnd hook's terminal "
                "interrupted-mark are both Claude-only); stale active state is recovered by the "
                "existing age-based resume path. Project-local state writer migration is deferred "
                f"to `{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
        (
            r"\*\*Telemetry commit:\*\*.*?(?=\n\n)",
            (
                "**Telemetry commit - Codex runtime boundary.** Commit only existing "
                "`$AE_PROJECT_DIR/.agentic/session-log/<developer_id>.jsonl` entries produced "
                "by a supported writer. The current Codex Stop hook does not create those "
                f"entries; it writes only `{CODEX_CONTEXT_PATH}`. Project-local telemetry "
                f"migration is deferred to `{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
)


# Module-level (hoisted out of inventory_document, DS-183 round 2 fix for
# M2) so the pattern list has a single canonical identity shared by both the
# matcher (inventory_document's literal_rules loop) and the unmatched-rule
# assertion (assert_literal_rules_reachable). Each entry is (pattern, cls,
# generated, mode, target_kind, target, scope) - same shape as before the
# hoist, just no longer redefined on every inventory_document() call. See
# assert_literal_rules_reachable's own docstring for what "reachable" means
# here and why it needs a corpus wider than reachability_corpus() alone.
LITERAL_RULES: tuple[tuple[str, str, str, str, str, str, str], ...] = (
    (
        r"ds-identity resolve-hook --cwd <cwd>",
        "codex-profile-identity-command",
        'AGENTIC_CONFIG_DIR="$AE_CODEX_CONFIG_DIR" ds-identity '
        'resolve-hook --cwd "$AE_PROJECT_DIR"',
        "validated-config-path",
        "profile-identity-command",
        "AE_CODEX_CONFIG_DIR",
        "codex-config-directory",
    ),
    (
        r"The active config dir is the first non-empty qualifying "
        r"environment value in\nthis order:\n\n1\. `AGENTIC_CONFIG_DIR`\n2"
        r"\. `CLAUDE_CONFIG_DIR`\n3\. `CODEX_HOME`\n4\. `PI_CODING_AGENT_DIR`",
        "codex-config-binding",
        "For Codex, use only the already-validated `$AE_CODEX_CONFIG_DIR` "
        "runtime binding as the active profile config dir; do not re-resolve "
        "it from `AGENTIC_CONFIG_DIR`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, or "
        "`PI_CODING_AGENT_DIR`.",
        "validated-config-path",
        "runtime-binding",
        "AE_CODEX_CONFIG_DIR",
        "codex-config-directory",
    ),
    # Two entries previously here (the "it selects the first qualifying
    # profile binding..." override and the "pass `--profile-dir <dir>` when
    # the active config dir cannot be derived..." override) were removed
    # during the DS-183 round 2 literal-rules reachability audit (the audit
    # that added assert_literal_rules_reachable() below): their exact match
    # text does not exist ANYWHERE in the current repository (confirmed via
    # `git grep`, not just this file's own narrower corpus) - genuinely
    # obsolete canonical prose, not merely reworded, same class as the
    # PARAGRAPH_RULES deletions noted in that tuple's own comments above.
    # content/commands/ds-identity.md's "Profile config-dir resolution"
    # section (matched by the entry immediately above) and its "Profile
    # scope uses the active config-dir env automatically" sentence (matched
    # by the entry below) now cover the same ground the two deleted entries
    # once targeted.
    (
        r"<active-config-dir>/identity\.yml",
        "codex-config-path",
        "$AE_CODEX_CONFIG_DIR/identity.yml",
        "validated-config-path",
        "identity-file",
        "identity.yml",
        "codex-config-directory",
    ),
    (
        r"  Confirm: ds-identity confirm --scope <scope>\n"
        r"  Correct: ds-identity init <handle> --force --scope <scope>",
        "codex-profile-identity-command",
        "  Confirm (global/project): ds-identity confirm --scope "
        "<global|project>\n"
        "  Correct (global/project): ds-identity init <handle> --force "
        "--scope <global|project>\n"
        "  Show (profile): ds-identity show --scope profile --profile-dir "
        "\"$AE_CODEX_CONFIG_DIR\"\n"
        "  Confirm (profile): ds-identity confirm --scope profile "
        "--profile-dir \"$AE_CODEX_CONFIG_DIR\"\n"
        "  Correct (profile): ds-identity init <handle> --force --scope "
        "profile --profile-dir \"$AE_CODEX_CONFIG_DIR\"",
        "validated-config-path",
        "profile-identity-command",
        "AE_CODEX_CONFIG_DIR",
        "codex-config-directory",
    ),
    # Reworded, not removed (DS-183 round 2, same audit as above): the "For
    # profile scope, the command uses the active config-dir environment
    # automatically; append `--profile-dir <dir>` only when no profile env
    # is available." pattern's old wording does not exist anywhere in the
    # repository - content/commands/ds-identity.md:275 now reads "Profile
    # scope uses the active config-dir env automatically; append
    # `--profile-dir <dir>` only when needed." (the still-live paragraph
    # below matches that current wording).
    (
        r"Profile scope uses the active\s+config-dir env automatically; "
        r"append `--profile-dir <dir>` only when\s+needed\.",
        "codex-profile-identity-command",
        "For profile scope, always pass `--profile-dir "
        "\"$AE_CODEX_CONFIG_DIR\"` to `show`, `confirm`, `init`, and `auto`.",
        "validated-config-path",
        "profile-identity-command",
        "AE_CODEX_CONFIG_DIR",
        "codex-config-directory",
    ),
    (r"~/DinoStack/\.claude/skills/dinostack", "dinostack-home", "$AE_CORE_SKILL_ROOT", "mapped-resource", "skill-root", "dinostack-codex", "dinostack-repository"),
    (r"~/DinoStack", "dinostack-home", "$AE_REPO_DIR", "validated-repository", "repository-root", "content/SKILL.md", "dinostack-repository"),
    (r"~?/??\.claude/skills/dinostack", "claude-path", "$AE_CORE_SKILL_ROOT", "mapped-resource", "skill-root", "dinostack-codex", "dinostack-repository"),
    (r"~/\.claude", "claude-path", "$AE_SHARED_CONFIG_DIR", "shared-config-path", "global-config-root", "$HOME/.claude", "shared-user-config"),
    (r"\.claude/agents", "claude-path", "$AE_REPO_DIR/content/agents", "mapped-resource", "repository-path", "content/agents", "dinostack-repository"),
    (r"\.claude/commands", "claude-path", "$AE_REPO_DIR/content/commands", "mapped-resource", "repository-path", "content/commands", "dinostack-repository"),
    (r"\$CLAUDE_CODE_SESSION_ID", "session-variable", "$AE_SESSION_ID", "runtime-helper", "session-id", "bin/ds-codex-session-id", "codex-harness"),
    # Same invocation form as CODEX_SPAWN_CONTRACT: the bare name needs the
    # adapter installer to have put the tool on PATH.
    (r"ds-retire-carrier <path>", "repository-tool", "$AE_REPO_DIR/bin/ds-retire-carrier <path>", "repository-owned", "repository-path", "bin/ds-retire-carrier", "dinostack-repository"),
    (r"ds-retire-carrier --list-holds", "repository-tool", "$AE_REPO_DIR/bin/ds-retire-carrier --list-holds", "repository-owned", "repository-path", "bin/ds-retire-carrier", "dinostack-repository"),
    # A git pathspec, resolved by `git -C "$WORKTREE_PATH"` against that
    # worktree, so it must stay relative.
    (r"':\(exclude\)\.agentic/session-log'", "project-path", "':(exclude).agentic/session-log'", "invoked-project-path", "pathspec", ".agentic/session-log", "invoked-project"),
)


def reachability_corpus(repo: Path) -> str:
    """Concatenation of assembled_methodology() + WORKFLOWS.values() +
    content/rules/conventions.md + content/rules/code-standards.md, for
    assert_paragraph_rules_reachable() ONLY. NOT used for actual generation,
    and NOT every document a PARAGRAPH_RULES anchor could ever target -
    notably content/SKILL.md is excluded here even though it IS part of the
    real generation corpus (current_inventory()'s documents() scans it); no
    current rule targets content/SKILL.md-only text, but one that did would
    fail this assertion spuriously until this function is extended (fails
    safe, not silent). The two real generation-facing scans each cover a
    different, narrower slice: current_inventory()'s documents() excludes
    content/rules/conventions.md (several rules' sole target;
    content/rules/code-standards.md is also excluded but is the sole target
    of zero current rules) while render_runtime_guidance()'s
    $AGENTS_RAW (built by .codex/build.sh from the assembled methodology plus
    both rules files) excludes the WORKFLOWS.values() command files (several
    OTHER rules' sole target, e.g. content/commands/ds-wrap.md). Neither
    scan's corpus is a superset of the other, so neither is a valid single
    scope for "every rule matches somewhere" - and widening either one would
    change real generated/inventoried output as an unreviewed side effect of
    a reachability check. This function exists to answer only "does this
    anchor match ANYTHING, anywhere" in isolation from both real scans."""
    parts = [assembled_methodology(repo)]
    parts.extend(read_text(repo / path) for path in WORKFLOWS.values())
    parts.append(read_text(repo / "content/rules/conventions.md"))
    parts.append(read_text(repo / "content/rules/code-standards.md"))
    return "\n\n".join(parts)


def assert_paragraph_rules_reachable(repo: Path) -> None:
    """Fail loudly if any PARAGRAPH_RULES anchor matches zero times anywhere
    in reachability_corpus(repo). A zero-hit rule means its Codex-specific
    override has silently stopped applying wherever its target document is
    actually scanned - almost always because the canonical (Claude) prose it
    anchors to was reworded and the regex opener here was not updated to
    match (the CRITICAL this closes: content/sections/09-events-log.md's
    "Writer scope" paragraph was reworded and .codex/AGENTS.md /
    .codex/skills/dinostack-codex/METHODOLOGY.md silently reverted to telling
    Codex agents about hook telemetry Codex does not have)."""
    corpus = reachability_corpus(repo)
    unmatched = [pattern for pattern, _ in PARAGRAPH_RULES if not re.search(pattern, corpus, re.S)]
    if unmatched:
        previews = "\n".join(f"  - {pattern[:100]!r}" for pattern in unmatched)
        raise SkillError(
            f"{len(unmatched)} of {len(PARAGRAPH_RULES)} PARAGRAPH_RULES anchor(s) in "
            "scripts/codex-skills.py matched ZERO times anywhere in the reachability corpus - "
            "the canonical prose these anchors target was likely reworded without updating "
            "the matching regex here, silently reverting the Codex-specific override to "
            "canonical (Claude-only) text. Update the anchor pattern(s) to the current "
            "canonical wording:\n" + previews
        )


def literal_rules_reachability_corpus(repo: Path) -> str:
    """DS-183 round 5 (M3 fix). Deliberately NOT built from
    reachability_corpus(repo): that function unconditionally appends the
    full, unmodified text of content/rules/conventions.md and
    content/rules/code-standards.md (lines used by
    assert_paragraph_rules_reachable() above, which legitimately targets
    them). Neither file is part of any real LITERAL_RULES-matching scan -
    build-methodology.sh does not embed them into assembled METHODOLOGY.md,
    and documents()/current_inventory() never reads them directly - so
    including them here made every LITERAL_RULES pattern whose canonical
    wording happens to also appear in one of those two files trivially
    "reachable" forever, regardless of whether its real generation-facing
    target still carries that text. Proven by execution: with this function
    built on reachability_corpus(), deleting the identity confirm/correct
    block from .codex/build.sh's AGENTS_RAW heredoc still left
    assert_literal_rules_reachable() green, because the identical block also
    lives verbatim in content/rules/conventions.md - present in the corpus
    independent of anything real generation actually does with it.

    Built instead from exactly the documents real generation-facing code
    can put a LITERAL_RULES match through:

    - content/SKILL.md, assembled_methodology(repo), and WORKFLOWS.values()
      (the same three-plus-one set documents()/current_inventory() scans).
    - The raw text of .codex/build.sh. render_runtime_guidance() transforms
      .codex/AGENTS.md from AGENTS_RAW, a heredoc assembled inline inside
      .codex/build.sh itself (not a content/** source file) - a
      LITERAL_RULES pattern whose only remaining match target is text
      embedded directly in that heredoc (e.g. the identity confirm/correct
      block restored there by DS-183 round 2) would otherwise be invisible.
    - Every content/commands/*.md file, not just the 3 WORKFLOWS.values()
      files documents() scans. Several LITERAL_RULES patterns (the profile
      config-dir resolution order, the <active-config-dir>/identity.yml
      path, and the `.claude/agents` / `.claude/commands` path-mapping
      rules) target text that lives only in dispatcher-loaded
      "manual-command-resource" command docs outside the 3 native-skill
      WORKFLOWS files (content/commands/ds-identity.md, content/commands/
      ds-skeptic.md, content/commands/ds-update-agentic-engineering.md) -
      real, shipped content an agent can read via bin/ds-codex-dispatch,
      just never passed through inventory_document()'s transform for those
      files specifically. This widening is read-only (it only feeds this
      assertion, never documents()/current_inventory()'s actual generation
      scan), so it cannot change any generated artifact's content - it only
      makes the "does this pattern match ANYTHING real, anywhere" check
      accurate instead of narrower than the real corpus of text these
      patterns were written to target.

    Reading .codex/build.sh and content/commands/*.md as plain text is
    sufficient here - this function only needs to prove a pattern matches
    SOMEWHERE, not execute or transform either source."""
    parts = [
        read_text(repo / "content/SKILL.md"),
        assembled_methodology(repo),
    ]
    parts.extend(read_text(repo / path) for path in WORKFLOWS.values())
    parts.append(read_text(repo / ".codex/build.sh"))
    parts.extend(
        read_text(path) for path in sorted((repo / "content/commands").glob("*.md"))
    )
    return "\n\n".join(parts)


def assert_literal_rules_reachable(repo: Path) -> None:
    """Fail loudly if any LITERAL_RULES pattern matches zero times anywhere
    in literal_rules_reachability_corpus(repo). Same rationale as
    assert_paragraph_rules_reachable() above, extended to LITERAL_RULES: a
    zero-hit pattern means its Codex-specific override has silently stopped
    applying anywhere real generation actually scans. The DS-183 round 1
    regression this closes was the identity confirm/correct block LITERAL_
    RULES entry losing its only match target when .codex/AGENTS.md stopped
    embedding content/rules/conventions.md verbatim - round 2 restored a
    hardcoded copy of that same text directly into .codex/build.sh's
    AGENTS_RAW heredoc, which is this function's real generation-facing
    match target for that entry now (never conventions.md itself - see
    literal_rules_reachability_corpus()'s docstring, M3 fix)."""
    corpus = literal_rules_reachability_corpus(repo)
    unmatched = [pattern for pattern, *_ in LITERAL_RULES if not re.search(pattern, corpus)]
    if unmatched:
        previews = "\n".join(f"  - {pattern[:100]!r}" for pattern in unmatched)
        raise SkillError(
            f"{len(unmatched)} of {len(LITERAL_RULES)} LITERAL_RULES pattern(s) in "
            "scripts/codex-skills.py matched ZERO times anywhere in the literal-rules "
            "reachability corpus - the canonical text this pattern targets was likely "
            "reworded or removed without updating the matching regex here (or without "
            "restoring the matched text to a still-generated artifact), silently dropping "
            "a Codex-specific override. Update the pattern or restore its match text:\n"
            + previews
        )


def add_codex_stop_hook_occurrences(
    doc: Document,
    found: list[Occurrence],
    occupied: list[tuple[int, int]],
) -> None:
    for pattern, generated in PARAGRAPH_RULES:
        for match in re.finditer(pattern, doc.text, re.S):
            add_occurrence(
                found,
                occupied,
                doc,
                match.start(),
                match.end(),
                "codex-stop-hook-contract",
                match.group(0),
                generated,
                "operational",
                "codex-stop-hook-runtime",
                CODEX_CONTEXT_PATH,
                "codex-harness",
            )

    token_rules = (
        (
            "- Do NOT write context.md (the Stop hook already writes a raw context file after every "
            "turn - running /ds-wrap on a zero-substance session duplicates that work with a "
            "hand-curated version of nothing)",
            (
                f"- Do NOT write project-local context.md for a zero-substance session. The current "
                f"Codex Stop hook already writes raw continuity to `{CODEX_CONTEXT_PATH}`; "
                f"project-local automatic writing is deferred to `{CONTEXT_WRITER_MIGRATION}`."
            ),
        ),
        ("Preserved by Stop hook.", "Managed only by `$dinostack-codex-wrap`."),
        (
            '- `interrupt_reason`: enum `unknown | null` — only `unknown` is a writable value '
            "(other values reserved for future writers; the Stop hook cannot distinguish "
            "rate-limit vs crash at hook time).",
            (
                "- `interrupt_reason`: enum `unknown | null`. The current Codex Stop hook does "
                "not write this field; stale active state uses the age-based resume path until "
                f"`{CONTEXT_WRITER_MIGRATION}` ships."
            ),
        ),
        (
            '**If the file exists and `status == "active"` with `last_updated` more than 10 '
            'minutes ago:** treat as implicitly interrupted (the Stop hook may not have fired).',
            (
                '**If the file exists and `status == "active"` with `last_updated` more than 10 '
                "minutes ago:** treat as implicitly interrupted. The current Codex Stop hook "
                "does not write interruption state."
            ),
        ),
        (
            '`"interrupted"` (Stop hook or crash)',
            (
                '`"interrupted"` (a supported harness interruption writer or age-based crash '
                "recovery; not the current Codex Stop hook)"
            ),
        ),
        (
            "> Note: `paused_at` and `pause_reason` are written by Phase 12a on graceful handoff. "
            "`interrupted_at` and `interrupt_reason` are written by the Stop hook on session-exit "
            "crash. These are two distinct paths; `last_summary` is only populated on graceful "
            "pause (the Stop hook cannot synthesize it).",
            (
                "> Note: `paused_at` and `pause_reason` are written by Phase 12a on graceful "
                "handoff. The current Codex Stop hook does not write `interrupted_at`, "
                "`interrupt_reason`, or `last_summary`; age-based recovery handles stale active "
                f"state until `{CONTEXT_WRITER_MIGRATION}` ships."
            ),
        ),
    )
    for token, generated in token_rules:
        for match in re.finditer(re.escape(token), doc.text):
            add_occurrence(
                found,
                occupied,
                doc,
                match.start(),
                match.end(),
                "codex-stop-hook-contract",
                token,
                generated,
                "operational",
                "codex-stop-hook-runtime",
                CODEX_CONTEXT_PATH,
                "codex-harness",
            )


def render_runtime_guidance(text: str, repo: Path) -> str:
    text = re.sub(r"(?<![\w./-])/wrap\b", "$dinostack-codex-wrap", text)
    doc = Document("generated:.codex/AGENTS.md", text)
    found = inventory_document(doc, repo)
    rendered = transform(text, found, repo)
    remaining = sorted(set(re.findall(r"(?<![\w./-])/ds-[a-z0-9-]+\b", rendered)))
    if remaining:
        raise SkillError(
            "operational bare slash guidance remains in generated .codex/AGENTS.md: "
            + ", ".join(remaining)
        )
    return rendered


# PROCESS-SCOPED MEMO. assembled_methodology() spawns build-methodology.sh and is
# called 12x per build from three sites (reachability_corpus,
# literal_rules_reachability_corpus, documents); nothing in build/check/inventory
# mutates content/sections/**, so all 12 results are identical.
# Why a stale value cannot mask a mutation: every build/check/inventory runs in a
# NEW process with an empty memo, so a mutated tree is always read fresh. The
# mutation gates in scripts/test/test_codex_skills.py each spawn a subprocess per
# assertion; the tests that import this module in-process never reach this function.
# What would break it: any caller that mutates content/sections/** and re-invokes
# IN-PROCESS. Such a caller must clear this dict first.
# bin/tests/test_codex_memo_invariant.py fails CI if any in-process loader in
# scripts/test/test_codex_skills.py ever reaches here.
_ASSEMBLED_METHODOLOGY_MEMO: dict[Path, str] = {}


def assembled_methodology(repo: Path) -> str:
    memo_key = repo.resolve()
    if memo_key in _ASSEMBLED_METHODOLOGY_MEMO:
        return _ASSEMBLED_METHODOLOGY_MEMO[memo_key]
    result = subprocess.run(
        ["bash", str(repo / "scripts/build-methodology.sh")],
        cwd=repo,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if result.returncode:
        raise SkillError(f"methodology assembly failed: {result.stderr.strip()}")
    _ASSEMBLED_METHODOLOGY_MEMO[memo_key] = result.stdout
    return result.stdout


def documents(repo: Path) -> list[Document]:
    docs = [
        Document("content/SKILL.md", read_text(repo / "content/SKILL.md")),
        Document("assembled:METHODOLOGY.md", assembled_methodology(repo)),
    ]
    docs.extend(Document(path, read_text(repo / path)) for path in WORKFLOWS.values())
    return docs


def line_fingerprint(text: str, start: int, token: str, occurrence_class: str, source: str) -> str:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", start)
    if line_end < 0:
        line_end = len(text)
    line = text[line_start:line_end]
    ordinal = text[line_start:start].count(token)
    payload = "\0".join((source, occurrence_class, token, line, str(ordinal))).encode()
    return sha256(payload)


def add_occurrence(
    found: list[Occurrence], occupied: list[tuple[int, int]], doc: Document,
    start: int, end: int, occurrence_class: str, token: str, generated: str,
    kind: str, mode: str, target: str,
    scope: str = "canonical-source",
) -> None:
    if any(start < right and end > left for left, right in occupied):
        return
    occupied.append((start, end))
    found.append(Occurrence(
        doc.source, start, end, occurrence_class, token, generated, kind, mode, target, scope,
        line_fingerprint(doc.text, start, token, occurrence_class, doc.source),
    ))


def add_project_path_inventory(
    found: list[Occurrence], doc: Document, span_start: int, span_text: str,
) -> None:
    """Record project-path scope inside a larger paragraph-level transformation."""
    pattern = re.compile(r"(?<![~\w/])(\.(?:agentic|claude)(?:/[A-Za-z0-9_.*<>\[\]-]+)*/?|\.gitignore)")
    for match in pattern.finditer(span_text):
        token = match.group(1).rstrip(".,;:")
        if token.startswith(".claude") and not doc.source.startswith("content/commands/"):
            continue
        start = span_start + match.start(1)
        found.append(Occurrence(
            doc.source, start, start + len(token), "inventory-only-project-path", token,
            f"$AE_PROJECT_DIR/{token}", "operational", "invoked-project-path", token,
            "invoked-project", line_fingerprint(doc.text, start, token,
                                                  "inventory-only-project-path", doc.source),
        ))


def codexify_project_paths(text: str, include_claude: bool) -> str:
    names = "agentic|claude" if include_claude else "agentic"
    pattern = re.compile(
        rf"(?:<cwd>/|\[cwd\]/)?(\.(?:{names})(?:/[A-Za-z0-9_.*<>\[\]-]+)*/?)"
    )
    rendered = pattern.sub(lambda match: f"$AE_PROJECT_DIR/{match.group(1)}", text)
    return re.sub(r"(?<![/\w])\.gitignore\b", "$AE_PROJECT_DIR/.gitignore", rendered)


def shell_occurrences(doc: Document, found: list[Occurrence], occupied: list[tuple[int, int]], repo: Path) -> None:
    for fence in re.finditer(r"```(?:bash|sh|shell)\s*\n(.*?)```", doc.text, re.I | re.S):
        body = fence.group(1)
        body_start = fence.start(1)
        heredoc: str | None = None
        cursor = 0
        for raw_line in body.splitlines(keepends=True):
            line = raw_line.rstrip("\r\n")
            stripped = line.strip()
            if heredoc is not None:
                if stripped == heredoc:
                    heredoc = None
                cursor += len(raw_line)
                continue
            delimiter = re.search(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", line)
            segments = re.finditer(r"(?:^|&&|\|\||[;|])([^;&|]*)", line)
            for segment_match in segments:
                segment = segment_match.group(1)
                match = re.match(
                    r"\s*(?:(?:if|then|elif|while|until|!|do)\s+)?"
                    r"(?:(?:[A-Za-z_][A-Za-z0-9_]*=(?:'[^']*'|\"[^\"]*\"|\S+))\s+)*"
                    r"([A-Za-z0-9_./$-]+)",
                    segment,
                )
                if match:
                    token = match.group(1)
                    local = segment_match.start(1) + match.start(1)
                    start = body_start + cursor + local
                    if token == "claude":
                        generated = "$AE_REPO_DIR/bin/ds-codex-dispatch legacy-cli claude"
                        mode, target, kind = "shimmed", "bin/ds-codex-dispatch", "operational"
                    elif token.startswith(("agentic-", "ds-")):
                        generated = token
                        mode, target, kind = "repository-owned", f"bin/{token}", "operational"
                    elif token in PATH_BINARIES:
                        generated = token
                        mode, target, kind = "PATH-provided", token, "operational"
                    elif token.startswith(("bin/", "hooks/", "scripts/", ".codex/")):
                        generated = f"$AE_REPO_DIR/{token}"
                        mode, target, kind = "repository-owned", token, "operational"
                    else:
                        generated = token
                        mode, target, kind = "display-only", "hashed-source-occurrence", "display-only"
                    add_occurrence(found, occupied, doc, start, start + len(token), "fenced-shell-binary",
                                   token, generated, kind, mode, target)
            if delimiter:
                heredoc = delimiter.group(1)
            cursor += len(raw_line)


def inventory_document(doc: Document, repo: Path) -> list[Occurrence]:
    found: list[Occurrence] = []
    occupied: list[tuple[int, int]] = []
    if doc.source == "generated:.codex/AGENTS.md":
        binding_preamble = re.search(
            r"(?ms)^## Codex runtime binding preamble\n.*?(?=^\*\*Note:\*\*)",
            doc.text,
        )
        if binding_preamble:
            add_occurrence(
                found,
                occupied,
                doc,
                binding_preamble.start(),
                binding_preamble.end(),
                "codex-binding-preamble",
                binding_preamble.group(0),
                binding_preamble.group(0),
                "operational",
                "codex-binding-preamble",
                "$HOME/.codex/AGENTS.md",
                "codex-harness",
            )
    add_codex_stop_hook_occurrences(doc, found, occupied)

    model_routing_rules = (
        (
            "pass `model: fable` when `availableModels` is absent or lists it, else `model: opus`",
            (
                "pass explicit Tier 4 task-brief intent, falling back to Tier 3 when the "
                "provider lacks a Tier 4 model"
            ),
        ),
        (
            "model-param mapping",
            "tier-intent and role-routing mapping",
        ),
        (
            "`model: fable`",
            "explicit Tier 4 task-brief intent",
        ),
        (
            "`model: opus`",
            "explicit Tier 3 task-brief intent",
        ),
    )
    for token, generated in model_routing_rules:
        for match in re.finditer(re.escape(token), doc.text):
            add_occurrence(
                found,
                occupied,
                doc,
                match.start(),
                match.end(),
                "unsupported-spawn-field",
                token,
                generated,
                "operational",
                "codex-role-routing",
                "spawn_agent message",
                "codex-harness",
            )

    for match in re.finditer(r"\*\*All delegated tasks run in the background by default\.\*\*.*?(?=\n\n)", doc.text, re.S):
        add_occurrence(
            found, occupied, doc, match.start(), match.end(), "spawn-semantics",
            match.group(0), CODEX_SPAWN_CONTRACT.rstrip(), "operational",
            "codex-spawn-contract", "spawn_agent", "codex-harness",
        )

    for pattern in WORKTREE_PARAGRAPHS:
        for match in re.finditer(pattern, doc.text, re.S):
            generated = match.group(0)
            generated = re.sub(
                r"Every concurrent (`engineer`, `qa-engineer`, and `release-orchestrator`) spawn MUST set "
                r"`isolation: \"worktree\"` on the Agent tool call",
                r"Before every concurrent \1 spawn, execute the Codex spawn contract above",
                generated,
            )
            generated = re.sub(
                r"Every (`engineer`, `qa-engineer`, and `release-orchestrator`) spawn MUST set "
                r"`isolation: \"worktree\"` on the Agent tool call",
                r"Before every \1 spawn, execute the Codex spawn contract above",
                generated,
            )
            generated = generated.replace(
                "The Agent tool call spawning the engineer MUST set `isolation: \"worktree\"`",
                "Before spawning the engineer, execute the Codex spawn contract above",
            )
            generated = generated.replace(
                "The Agent tool call MUST set `isolation: \"worktree\"`",
                "Before calling `spawn_agent`, execute the Codex spawn contract above",
            )
            generated = generated.replace(
                "The Trivial-path solo `engineer` spawn is also `isolation: \"worktree\"`",
                "The Trivial-path solo `engineer` spawn must also execute the Codex spawn contract above",
            )
            generated = generated.replace(
                "the Trivial-path solo `engineer` spawn is also `isolation: \"worktree\"`",
                "the Trivial-path solo `engineer` spawn must also execute the Codex spawn contract above",
            )
            generated = generated.replace(
                "inside its own worktree (`isolation: \"worktree\"`)",
                "inside the pre-created worktree required by the Codex spawn contract above",
            )
            generated = generated.replace(
                "are created by the Agent tool when `isolation: \"worktree\"` is set",
                "are created explicitly by the conductor with `git worktree add` before `spawn_agent`, "
                "as required by the Codex spawn contract above",
            )
            generated = generated.replace(
                "Keep the background default of `run_in_background` (never pass `false`) "
                "and wait for the completion notification",
                "Spawn per the asynchronous Codex spawn contract above and wait for completion",
            )
            generated = generated.replace(
                "`engineer` and `qa-engineer` spawns set `isolation: \"worktree\"`",
                "`engineer` and `qa-engineer` spawns execute the Codex spawn contract above",
            )
            generated = generated.replace(
                "One `engineer` per unit, in order, `isolation: \"worktree\"`,",
                "One `engineer` per unit, in order, each after the Codex spawn contract above,",
            )
            generated = generated.replace(
                "Spawn `qa-engineer` (`isolation: \"worktree\"`)",
                "Spawn `qa-engineer` (after the Codex spawn contract above)",
            )
            generated = generated.replace("; conductor-created ones live under `.agentic/worktrees/*`.", ".")
            generated = generated.replace("(`.claude/worktrees/*`)", "(`.agentic/worktrees/*` on Codex)")
            generated = codexify_project_paths(
                generated, include_claude=doc.source.startswith("content/commands/")
            )
            if generated == match.group(0) or "isolation:" in generated:
                raise SkillError(f"incomplete Codex worktree paragraph mapping in {doc.source}")
            add_project_path_inventory(found, doc, match.start(), match.group(0))
            add_occurrence(
                found, occupied, doc, match.start(), match.end(), "spawn-semantics",
                match.group(0), generated, "operational", "codex-spawn-contract",
                "git worktree add + spawn_agent", "codex-harness",
            )

    for match in re.finditer(
        r"\*\*Routing enforcement differs by harness\.\*\*.*?(?=\n\n)", doc.text, re.S
    ):
        generated = (
            "**Routing enforcement differs by harness.** Claude Code's `PreToolUse` hooks enforce "
            "its legacy Agent and Task behavior, but those hooks do not mediate Codex `spawn_agent`. "
            "On Codex, the conductor follows the binding prose contract and, for a role routed to "
            "another harness, executes discover -> dispatch -> status -> collect without silently "
            "falling back to a native spawn. See "
            "`$AE_REPO_DIR/content/references/cross-harness-teams.md` for the full decision rule, "
            "config schema, "
            "self-containment guard, dispatch table, and enforcement-status table."
        )
        add_occurrence(
            found, occupied, doc, match.start(), match.end(), "spawn-semantics",
            match.group(0), generated, "operational", "codex-spawn-contract",
            "cross-harness dispatch contract", "codex-harness",
        )

    for match in re.finditer(
        r"(?ims)^3\. \*\*On busy:.*?(?=^4\. Liveness)",
        doc.text,
    ):
        if any(match.start() < right and match.end() > left for left, right in occupied):
            continue
        generated, replacements = re.subn(
            r"Run the acquire helper again,\s*this time as a BACKGROUND command\s*"
            r"\(\s*`run_in_background:\s*true`\s*\)",
            CODEX_BACKGROUND_COMMAND_CONTRACT,
            match.group(0),
            count=1,
            flags=re.IGNORECASE,
        )
        if replacements != 1:
            continue
        generated = generated.replace("$CLAUDE_CODE_SESSION_ID", "$AE_SESSION_ID")
        generated = codexify_project_paths(generated, include_claude=True)
        generated = re.sub(r"(?<![\w.])/wrap\b", "$dinostack-codex-wrap", generated)
        if any(
            forbidden in generated
            for forbidden in (
                "run_in_background",
                "CLAUDE_CODE_SESSION_ID",
                "CLAUDE_SESSION_UUID",
                "AGENTIC_SESSION_ID",
            )
        ):
            raise SkillError(f"incomplete Codex busy-lock paragraph mapping in {doc.source}")
        add_project_path_inventory(found, doc, match.start(), match.group(0))
        add_occurrence(
            found, occupied, doc, match.start(), match.end(), "spawn-semantics",
            match.group(0), generated, "operational", "codex-session-polling",
            "exec_command + conditional session polling + write_stdin", "codex-harness",
        )

    for match in re.finditer(
        r"(?ims)^5\. \*\*`--session-id`.*?(?=^\*\*Self-heal on acquire)",
        doc.text,
    ):
        if any(match.start() < right and match.end() > left for left, right in occupied):
            continue
        generated = match.group(0).replace(
            "$CLAUDE_CODE_SESSION_ID",
            "$AE_SESSION_ID",
        )
        generated, replacements = re.subn(
            r"Use `?CLAUDE_CODE_SESSION_ID`? and only that variable\s*-\s*"
            r"`?AGENTIC_SESSION_ID`? and `?CLAUDE_SESSION_UUID`? are both empty in a live "
            r"session \(`?bin/ds-migrate`? reads them and is already silently degraded as "
            r"a result\)\.",
            "Use `AE_SESSION_ID` only. It is the Codex session binding derived by passing hook "
            "JSON to `$AE_REPO_DIR/bin/ds-codex-session-id`.",
            generated,
            count=1,
        )
        if replacements != 1:
            continue
        generated = re.sub(
            r"Nothing here is harness-specific beyond the variable name: adapters that do not "
            r"export it simply get the fallback\.",
            "If session-ID derivation yields no identifier, the documented empty-value fallback "
            "applies.",
            generated,
            count=1,
        )
        generated = codexify_project_paths(generated, include_claude=True)
        if any(
            forbidden in generated
            for forbidden in (
                "CLAUDE_CODE_SESSION_ID",
                "CLAUDE_SESSION_UUID",
                "AGENTIC_SESSION_ID",
            )
        ):
            raise SkillError(f"incomplete Codex session-variable paragraph mapping in {doc.source}")
        add_project_path_inventory(found, doc, match.start(), match.group(0))
        add_occurrence(
            found, occupied, doc, match.start(), match.end(), "session-variable",
            match.group(0), generated, "operational", "runtime-helper",
            "bin/ds-codex-session-id", "codex-harness",
        )

    for match in re.finditer(r".*?`run_in_background:\s*true`.*?(?=\n)", doc.text):
        if any(match.start() < right and match.end() > left for left, right in occupied):
            continue
        generated = match.group(0).replace(
            "run the acquire helper as a BACKGROUND command (`run_in_background: true`)",
            CODEX_BACKGROUND_COMMAND_CONTRACT,
        )
        if generated == match.group(0):
            continue
        if "run_in_background" in generated:
            raise SkillError(f"incomplete Codex background-command mapping in {doc.source}")
        generated = codexify_project_paths(generated, include_claude=True)
        generated = re.sub(r"(?<![\w.])/wrap\b", "$dinostack-codex-wrap", generated)
        add_project_path_inventory(found, doc, match.start(), match.group(0))
        add_occurrence(
            found, occupied, doc, match.start(), match.end(), "spawn-semantics",
            match.group(0), generated, "operational", "codex-session-polling",
            "exec_command + write_stdin", "codex-harness",
        )

    for match in re.finditer(r"\bAgent tool call\b", doc.text, re.IGNORECASE):
        if any(match.start() < right and match.end() > left for left, right in occupied):
            continue
        add_occurrence(
            found,
            occupied,
            doc,
            match.start(),
            match.end(),
            "unsupported-spawn-field",
            match.group(0),
            "`spawn_agent` invocation",
            "operational",
            "codex-spawn-contract",
            "spawn_agent",
            "codex-harness",
        )

    for pattern, cls, generated, mode, target_kind, target, scope in LITERAL_RULES:
        for match in re.finditer(pattern, doc.text):
            add_occurrence(found, occupied, doc, match.start(), match.end(), cls, match.group(0),
                           generated, "operational", mode, target, scope)

    explicit_project = re.compile(
        r"(?:<cwd>|\[cwd\])/(\.(?:claude|agentic)(?:/[A-Za-z0-9_.*<>\[\]-]+)*/?|\.gitignore)"
    )
    for match in explicit_project.finditer(doc.text):
        token = match.group(1).rstrip(".,;:)")
        end = match.start(1) + len(token)
        add_occurrence(found, occupied, doc, match.start(), end, "project-path", match.group(0)[:end-match.start()],
                       f"$AE_PROJECT_DIR/{token}", "operational", "invoked-project-path", token,
                       "invoked-project")

    scoped_path = re.compile(r"(?<![~\w/])(\.(?:claude|agentic)(?:/[A-Za-z0-9_.*<>\[\]-]+)*/?)")
    for match in scoped_path.finditer(doc.text):
        token = match.group(1).rstrip(".,;:)")
        end = match.start(1) + len(token)
        is_project = token.startswith(".agentic") or doc.source.startswith("content/commands/")
        if is_project:
            generated, mode, scope = f"$AE_PROJECT_DIR/{token}", "invoked-project-path", "invoked-project"
        else:
            generated, mode, scope = f"$AE_REPO_DIR/{token}", "validated-repository", "dinostack-repository"
        add_occurrence(found, occupied, doc, match.start(1), end, "scoped-path", token,
                       generated, "operational", mode, token, scope)

    for match in re.finditer(r"(?<![/\w])\.gitignore\b", doc.text):
        add_occurrence(found, occupied, doc, match.start(), match.end(), "project-path", ".gitignore",
                       "$AE_PROJECT_DIR/.gitignore", "operational", "invoked-project-path",
                       ".gitignore", "invoked-project")

    for match in re.finditer(r"isolation:\s*[\"']worktree[\"']", doc.text):
        if any(match.start() < right and match.end() > left for left, right in occupied):
            continue
        raise SkillError(f"unmapped isolation literal in {doc.source}; map its paragraph in WORKTREE_PARAGRAPHS")
    for match in re.finditer(r"run_in_background(?:\s*:\s*(?:true|false))?", doc.text):
        add_occurrence(found, occupied, doc, match.start(), match.end(), "unsupported-spawn-field",
                       match.group(0), "the asynchronous Codex spawn contract above",
                       "operational", "codex-spawn-contract", "spawn_agent", "codex-harness")

    add_workflow_occurrences(doc, repo, found, occupied)

    all_slashes = re.compile(r"(?<![\w./:-])/([a-z][a-z0-9-]+)\b")
    display_slashes = {
        "attachments", "blob", "browse", "context", "dev", "docs", "empty", "file", "issue", "issues", "jira", "null",
        "operators", "proceed", "pull", "rest", "settings", "staleness", "tmp", "unavailable", "view",
        "wrap-internal",
    }
    for match in all_slashes.finditer(doc.text):
        if any(match.start() < right and match.end() > left for left, right in occupied):
            continue
        name = match.group(1)
        line_start = doc.text.rfind("\n", 0, match.start()) + 1
        line_end = doc.text.find("\n", match.end())
        if line_end < 0:
            line_end = len(doc.text)
        line = doc.text[line_start:line_end]
        quoted = (match.start() > 0 and doc.text[match.start() - 1] == "`") or (
            match.end() < len(doc.text) and doc.text[match.end()] == "`"
        )
        operational = quoted or bool(re.search(r"\b(?:run|invoke|execute|command|use)\b", line, re.I))
        if name == "exit":
            add_occurrence(found, occupied, doc, match.start(), match.end(), "slash-workflow",
                           match.group(0), match.group(0), "operational", "codex-built-in",
                           "Codex CLI /exit", "codex-harness")
        elif name in display_slashes or not operational:
            add_occurrence(found, occupied, doc, match.start(), match.end(), "slash-token",
                           match.group(0), match.group(0), "display-only", "display-only",
                           "hashed-source-occurrence", "display-only")
        else:
            raise SkillError(
                f"unsupported operational slash workflow {match.group(0)!r} in {doc.source}; "
                "add an explicit native, manual-resource, cleanup-resource, or Codex built-in mapping"
            )

    for match in re.finditer(r"(?<![/\w.-])METHODOLOGY\.md\b", doc.text):
        add_occurrence(found, occupied, doc, match.start(), match.end(), "methodology-reference",
                       match.group(0), "$AE_CORE_SKILL_ROOT/METHODOLOGY.md", "operational",
                       "mapped-resource", "METHODOLOGY.md")

    repo_pattern = r"(?<![\w$./-])((?:content/(?:rules|commands|agents|references|sections)/[A-Za-z0-9_./*-]+)|(?:(?:bin|hooks|scripts|\.codex)/[A-Za-z0-9_./*-]+))"
    for match in re.finditer(repo_pattern, doc.text):
        token = match.group(1).rstrip(".,;:)")
        end = match.start(1) + len(token)
        add_occurrence(found, occupied, doc, match.start(1), end, "repository-path", token,
                       f"$AE_REPO_DIR/{token}", "operational", "validated-repository", token)

    tool_pattern = r"`(Agent|Task|Read|Glob|Grep|Bash|Edit|Write|AskUserQuestion)`"
    for match in re.finditer(tool_pattern, doc.text):
        token = match.group(1)
        line_start = doc.text.rfind("\n", 0, match.start()) + 1
        line_end = doc.text.find("\n", match.end())
        if line_end < 0:
            line_end = len(doc.text)
        line = doc.text[line_start:line_end]
        claude_historical = token in {"Agent", "Task"} and bool(
            re.search(r"Claude Code|PreToolUse|hook|legacy", line, re.I)
        )
        if claude_historical:
            generated = "Claude Agent" if token == "Agent" else "legacy Claude Task"
            mode, target, scope = "claude-harness-reference", token, "claude-harness"
        else:
            generated = TOOL_MAP[token]
            mode, target, scope = "codex-tool", TOOL_MAP[token], "codex-harness"
        add_occurrence(found, occupied, doc, match.start(1), match.end(1), "agent-tool",
                       token, generated, "operational", mode, target, scope)

    semantic_pattern = r"\b(Agent|Task|Read|Glob|Grep|Bash|Edit|Write|AskUserQuestion)\b"
    for match in re.finditer(semantic_pattern, doc.text):
        token = match.group(1)
        if token in {"Agent", "Task"}:
            add_occurrence(found, occupied, doc, match.start(1), match.end(1), "agent-tool",
                           token, token, "semantic-reference", "canonical-prose",
                           token, "canonical-source")
            continue
        generated, mode = token, "compatibility-preamble"
        add_occurrence(found, occupied, doc, match.start(1), match.end(1), "agent-tool",
                       token, generated, "semantic-reference", mode, TOOL_MAP[token], "codex-harness")

    shell_occurrences(doc, found, occupied, repo)
    return sorted(found, key=lambda item: item.start)


# PROCESS-SCOPED MEMO. current_inventory() runs 26+ regex passes over every source
# document and is called 3x per build (render_tree, plus twice via
# load_compatibility -> compatibility_payload) on identical, unmutated sources.
# Why a stale value cannot mask a mutation: same invariant as
# _ASSEMBLED_METHODOLOGY_MEMO above - build/check/inventory each run in a NEW
# process with an empty memo, so a mutated tree is read fresh every time. Both
# reachability assertions still run at least once per process, before the memo is
# populated, so neither enforcement floor is weakened - only repeated.
# Inputs are content/**, .codex/build.sh and scripts/build-methodology.sh only;
# this function never reads the generated tree, so sync_tree()'s rewrite of it
# between build() and _check() cannot invalidate a memoized value.
# What would break it: mutating content/ (or the two files above) and
# re-invoking IN-PROCESS. Such a caller must clear this dict first.
# bin/tests/test_codex_memo_invariant.py fails CI if any in-process loader in
# scripts/test/test_codex_skills.py ever reaches here.
# Entries are treated as read-only by every caller; do not mutate the returned
# records list or by_source mapping in place.
_CURRENT_INVENTORY_MEMO: dict[Path, tuple[list[dict[str, str]], dict[str, list[Occurrence]]]] = {}


def current_inventory(repo: Path) -> tuple[list[dict[str, str]], dict[str, list[Occurrence]]]:
    memo_key = repo.resolve()
    if memo_key in _CURRENT_INVENTORY_MEMO:
        return _CURRENT_INVENTORY_MEMO[memo_key]
    assert_paragraph_rules_reachable(repo)
    assert_literal_rules_reachable(repo)
    by_source: dict[str, list[Occurrence]] = {}
    scanned: list[str] = []
    for doc in documents(repo):
        by_source[doc.source] = inventory_document(doc, repo)
        scanned.append(doc.text)
    dead = [pattern for pattern in WORKTREE_PARAGRAPHS
            if not any(re.search(pattern, text, re.S) for text in scanned)]
    if dead:
        raise SkillError("WORKTREE_PARAGRAPHS pattern(s) matched no document: " + ", ".join(dead))
    records = [item.record() for items in by_source.values() for item in items]
    records.sort(key=lambda item: (item["source"], item["occurrence_hash"], item["source_token"]))
    _CURRENT_INVENTORY_MEMO[memo_key] = (records, by_source)
    return records, by_source


def compatibility_path(repo: Path) -> Path:
    return repo / ".codex/skill-compatibility.yml"


def compatibility_payload(repo: Path) -> dict[str, object]:
    records, _ = current_inventory(repo)
    return {
        "magic": "DINOSTACK_CODEX_SKILL_COMPATIBILITY",
        "schema_version": 1,
        "sources": [doc.source for doc in documents(repo)],
        "occurrences": records,
    }


def load_compatibility(repo: Path) -> dict[str, object]:
    path = compatibility_path(repo)
    try:
        payload = json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise SkillError(f"{path} must be JSON-compatible YAML: {exc}") from exc
    expected = compatibility_payload(repo)
    if payload != expected:
        old = {item.get("occurrence_hash") for item in payload.get("occurrences", []) if isinstance(item, dict)}
        new = {item["occurrence_hash"] for item in expected["occurrences"]}
        missing, stale = sorted(new - old), sorted(old - new)
        raise SkillError(
            "compatibility inventory drift: "
            f"{len(missing)} unmapped/new and {len(stale)} stale occurrences; "
            "review `python3 scripts/codex-skills.py inventory --repo .`"
        )
    return payload


def transform(
    text: str,
    occurrences: Iterable[Occurrence],
    repo: Path | None = None,
) -> str:
    rendered = text
    for item in sorted(occurrences, key=lambda value: value.start, reverse=True):
        if item.occurrence_class.startswith("inventory-only-"):
            continue
        if rendered[item.start:item.end] != item.source_token:
            raise SkillError(f"transform identity mismatch in {item.source}: {item.source_token!r}")
        rendered = rendered[:item.start] + item.generated_token + rendered[item.end:]
    if repo is not None:
        rendered = rewrite_workflow_references(rendered, repo)
    return rendered


CODEX_WORKFLOW_ENTRY = """## Run a DinoStack workflow in Codex

Select the `dinostack-codex` skill from the `$` picker. Send
`$dinostack-codex workflow` to list workflows, or append an exact workflow name
and any arguments, for example `$dinostack-codex workflow ds-init-project`.
A DinoStack desktop custom prompt can select a workflow through this same entry.

For these explicit requests, validate the runtime bindings above first. Read the
public workflow inventory with
`python3 "$AE_REPO_DIR/.codex/lib/prompt-wrappers.py" inventory --repo "$AE_REPO_DIR"`.
For a list request, `ds-help`, or an unknown name, show the available names and
Codex invocation syntax and exit without running activation or another workflow.
Do not infer a workflow from its arguments.

For a desktop custom prompt, resolve the physical Codex home from `CODEX_HOME`
or, if unset or empty, from the validated user's `~/.codex`. If it differs from
`AE_CODEX_CONFIG_DIR`, report the profile mismatch and stop before executing the
workflow. Use matching desktop and DinoStack config paths. Native skill
invocations use the validated runtime binding.

Before running activation, check the workflow against the validated bindings
and available tools. When the bound activation config differs from the shared
`~/.claude/agentic-engineering.json`, stop if the request is `ds-config`,
`ds-status`, or `ds-disable --global`. Those helpers use the shared config.
`ds-cost` and `ds-failure-audit` report Claude Code telemetry. If the workflow
needs an unavailable capability or its helper targets a different harness or
profile, report the specific blocker before activation or writes.

Route `ds-brief` to `$dinostack-codex-brief`, `ds-implement-ticket` to
`$dinostack-codex-implement-ticket`, and `ds-wrap` to `$dinostack-codex-wrap`.
For other listed names, run
`"$AE_REPO_DIR/bin/ds-codex-dispatch" command <name>` from `$AE_PROJECT_DIR` to
read the selected workflow. Treat the remaining input as workflow arguments,
never as shell input. For `ds-init-project`, follow its Codex entry instructions
and onboarding dialogue before any scaffolding. For other workflows that
require activation, run their normal activation preflight before executing
the workflow. Resolve activation and writes to active global settings against
`AE_ACTIVATION_CONFIG`, and use the Codex tool mappings above.

"""


def frontmatter(repo: Path, name: str) -> str:
    path = repo / ".codex/skill-frontmatter" / f"{name}.yml"
    text = read_text(path)
    match = re.fullmatch(r"---\nname: ([a-z0-9-]+)\ndescription: ([^\n]+)\n---\n", text)
    if not match or match.group(1) != name or not match.group(2).strip():
        raise SkillError(f"invalid Codex skill frontmatter: {path}")
    return text


def preamble(name: str) -> str:
    workflow = name != "dinostack-codex"
    shared = "resources" if workflow else "."
    return f"""
<!-- Generated by scripts/codex-skills.py. Do not edit directly. -->

Use this skill only in Codex. In another harness, do not execute its workflow or dispatch
instructions; use that harness’s DinoStack integration.

## Codex resource resolution

Before executing this skill, resolve the physical directory containing this loaded `SKILL.md`
(follow the installed skill-directory symlink) and bind it as `AE_SKILL_ROOT`. Set
`AE_CORE_SKILL_ROOT` to `{shared}` beneath that physical root and validate its
`.dinostack-skill.json` marker has `magic={MAGIC}`, `adapter=codex`,
`name=dinostack-codex`, and `schema_version={SCHEMA}`. Resolve every logical resource through
the adjacent `RESOURCE-MAP.json`; reject missing, escaping, symlink-loop, or wrong-type targets.
Derive `AE_REPO_DIR` from the validated core marker plus its mapped `bin` resource and require the
repository signature (`content/SKILL.md`, `.codex`, and the dispatch helper); never fall back to
the process working directory. Bind `AE_PROJECT_DIR` to the absolute invoked project root before
changing directories (`git rev-parse --show-toplevel` when inside a repository, otherwise the
verified invocation directory). Project `.claude/**`, `.agentic/**`, `.gitignore`, QA, settings,
compression, and migration state resolve only beneath `AE_PROJECT_DIR`, never beneath
`AE_REPO_DIR`. Evaluate
`$AE_REPO_DIR/bin/ds-codex-dispatch runtime-bindings "<absolute-invocation-directory>"`
before any operational step. Require its `AE_REPO_DIR` and `AE_PROJECT_DIR` values to match the
independently validated paths above, then consume the same JSON object to bind
`AE_CODEX_CONFIG_DIR`, `AE_SHARED_CONFIG_DIR`, and `AE_ACTIVATION_CONFIG`; fail closed on any
mismatch. Map canonical filesystem tools to Codex filesystem reads, `rg --files`, `rg`, shell, and
`apply_patch`; ask one bounded direct question only after default derivation.
Derive `AE_SESSION_ID` by passing hook JSON to
`$AE_REPO_DIR/bin/ds-codex-session-id`. Native workflows are invoked with `$` syntax.
Other DinoStack workflows remain manual command resources loaded with
`$AE_REPO_DIR/bin/ds-codex-dispatch command <name>`; do not claim bare slash registration.
Use an explicit `agent_type` for Codex `spawn_agent`. Put Tier and model intent
in the task brief or resolve it through role routing before the spawn; never pass Claude-only spawn
fields. When isolation is required, the conductor creates the worktree manually before spawning.

{CODEX_SPAWN_CONTRACT}

"""


def resource_map(name: str) -> dict[str, object]:
    if name == "dinostack-codex":
        resources = {
            "METHODOLOGY.md": {"path": "METHODOLOGY.md", "type": "file"},
            "agents": {"path": "agents", "type": "directory"},
            "bin": {"path": "bin", "type": "directory"},
            "commands": {"path": "commands", "type": "directory"},
            "hooks": {"path": "hooks", "type": "directory"},
            "project-scaffolding.yml": {"path": "project-scaffolding.yml", "type": "file"},
            "references": {"path": "references", "type": "directory"},
            "rules": {"path": "rules", "type": "directory"},
            "scripts": {"path": "scripts", "type": "directory"},
            "sections": {"path": "sections", "type": "directory"},
            "templates/.agentic/config.json": {"path": "templates/.agentic/config.json", "type": "file"},
            "templates/.agentic/learnings.md": {"path": "templates/.agentic/learnings.md", "type": "file"},
            "templates/.agentic/skill-candidates.md": {
                "path": "templates/.agentic/skill-candidates.md",
                "type": "file",
            },
        }
    else:
        command = WORKFLOWS[name]
        resources = {
            "core": {"path": "resources", "type": "directory"},
            "workflow": {"path": f"resources/{command.removeprefix('content/')}", "type": "file"},
        }
    return {
        "resources": resources,
        "schema_version": 1,
        "skill": name,
    }


def marker(name: str) -> dict[str, object]:
    return {"adapter": "codex", "magic": MAGIC, "name": name, "schema_version": SCHEMA}


def canonical_root_marker() -> dict[str, object]:
    return {
        "adapter": "codex",
        "binding": {"kind": "repo-relative", "path": ".codex/skills"},
        "magic": ROOT_MAGIC,
        "schema_version": SCHEMA,
        "skills": list(SKILLS),
    }


def arbitrary_root_marker(repo: Path, output: Path, nonce: str) -> dict[str, object]:
    return {
        "adapter": "codex",
        "binding": {
            "kind": "absolute",
            "nonce": nonce,
            "output": str(output),
            "repo": str(repo),
        },
        "magic": ROOT_MAGIC,
        "schema_version": SCHEMA,
        "skills": list(SKILLS),
    }


def canonical_output(repo: Path) -> Path:
    return repo / ".codex/skills"


def is_canonical_output(repo: Path, output: Path) -> bool:
    return output == canonical_output(repo)


def registry_path(repo: Path) -> Path:
    return repo / ROOT_REGISTRY


def validate_registry_ancestors(repo: Path, *, create_parent: bool) -> Path:
    parent = registry_path(repo).parent
    current = repo
    for component in parent.relative_to(repo).parts:
        current /= component
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            if not create_parent:
                raise SkillError(f"ownership registry parent missing: {current}")
            current.mkdir(mode=0o700)
            info = os.lstat(current)
        except OSError as exc:
            raise SkillError(f"cannot inspect ownership registry ancestor {current}: {exc}") from exc
        if (
            stat.S_ISLNK(info.st_mode)
            or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
        ):
            raise SkillError(f"unsafe ownership registry ancestor: {current}")
    return parent


def load_root_registry(
    repo: Path,
    *,
    required: bool,
    create_parent: bool = False,
) -> dict[str, object]:
    path = registry_path(repo)
    validate_registry_ancestors(repo, create_parent=create_parent)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        if required:
            raise SkillError(f"ownership registry missing: {path}")
        return {
            "magic": ROOT_REGISTRY_MAGIC,
            "roots": {},
            "schema_version": SCHEMA,
        }
    except OSError as exc:
        raise SkillError(f"cannot inspect ownership registry {path}: {exc}") from exc
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != 0o600
    ):
        raise SkillError(
            f"ownership registry must be an owned mode-0600 single-link regular file: {path}"
        )
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as handle:
            opened_info = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(opened_info.st_mode)
                or opened_info.st_nlink != 1
                or opened_info.st_uid != os.geteuid()
                or stat.S_IMODE(opened_info.st_mode) != 0o600
                or (opened_info.st_dev, opened_info.st_ino) != (info.st_dev, info.st_ino)
            ):
                raise SkillError(
                    "ownership registry changed or became unsafe while opening: "
                    f"{path}"
                )
            raw_registry = handle.read()
            payload = json.loads(raw_registry.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SkillError(f"invalid ownership registry {path}: {exc}") from exc
    if (
        not isinstance(payload, dict)
        or payload.get("magic") != ROOT_REGISTRY_MAGIC
        or payload.get("schema_version") != SCHEMA
        or not isinstance(payload.get("roots"), dict)
    ):
        raise SkillError(f"invalid ownership registry schema: {path}")
    if raw_registry != canonical_json(payload):
        raise SkillError(f"ownership registry does not use exact canonical bytes: {path}")
    return payload


def write_root_registry(repo: Path, payload: dict[str, object]) -> None:
    path = registry_path(repo)
    parent = validate_registry_ancestors(repo, create_parent=True)
    if os.path.lexists(path):
        load_root_registry(repo, required=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(canonical_json(payload))
            handle.flush()
            os.fsync(handle.fileno())
        validate_registry_ancestors(repo, create_parent=False)
        if os.path.lexists(path):
            load_root_registry(repo, required=True)
        os.replace(temp_name, path)
        directory_fd = os.open(parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if os.path.lexists(temp_name):
            os.unlink(temp_name)


def registry_binding(
    repo: Path,
    output: Path,
    *,
    required: bool,
) -> tuple[dict[str, object], dict[str, object] | None]:
    registry = load_root_registry(repo, required=required, create_parent=not required)
    roots = registry["roots"]
    assert isinstance(roots, dict)
    binding = roots.get(str(output))
    if binding is not None and not isinstance(binding, dict):
        raise SkillError(f"invalid ownership registry binding for {output}")
    return registry, binding


def set_registry_binding(repo: Path, output: Path, nonce: str) -> None:
    registry, _ = registry_binding(repo, output, required=False)
    roots = registry["roots"]
    assert isinstance(roots, dict)
    roots[str(output)] = {"nonce": nonce, "repo": str(repo)}
    write_root_registry(repo, registry)


def safe_link(path: Path, target: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, path)


def render_tree(
    repo: Path,
    output: Path,
    staging: Path,
    ownership_marker: dict[str, object],
) -> None:
    load_compatibility(repo)
    records, by_source = current_inventory(repo)
    docs = {doc.source: doc.text for doc in documents(repo)}
    (staging / ROOT_MARKER).write_bytes(canonical_json(ownership_marker))
    core = staging / "dinostack-codex"
    core.mkdir(parents=True)
    core_body = transform(docs["content/SKILL.md"], by_source["content/SKILL.md"], repo)
    methodology = transform(
        docs["assembled:METHODOLOGY.md"],
        by_source["assembled:METHODOLOGY.md"],
        repo,
    )
    (core / "SKILL.md").write_text(
        frontmatter(repo, "dinostack-codex") + preamble("dinostack-codex") + CODEX_WORKFLOW_ENTRY + core_body,
        encoding="utf-8",
    )
    (core / "METHODOLOGY.md").write_text(methodology, encoding="utf-8")
    (core / "RESOURCE-MAP.json").write_bytes(canonical_json(resource_map("dinostack-codex")))
    (core / ".dinostack-skill.json").write_bytes(canonical_json(marker("dinostack-codex")))

    target_paths = {
        "rules": repo / "content/rules", "commands": repo / "content/commands",
        "agents": repo / "content/agents", "references": repo / "content/references",
        "sections": repo / "content/sections", "bin": repo / "bin", "hooks": repo / "hooks",
        "scripts": repo / "scripts", "project-scaffolding.yml": repo / "content/project-scaffolding.yml",
        "templates/.agentic/config.json": repo / "content/templates/.agentic/config.json",
        "templates/.agentic/learnings.md": repo / "content/templates/.agentic/learnings.md",
        "templates/.agentic/skill-candidates.md": (
            repo / "content/templates/.agentic/skill-candidates.md"
        ),
    }
    for rel, target in target_paths.items():
        final_path = output / "dinostack-codex" / rel
        safe_link(core / rel, os.path.relpath(target, final_path.parent))

    for name, source in WORKFLOWS.items():
        skill = staging / name
        skill.mkdir()
        body = transform(docs[source], by_source[source], repo)
        (skill / "SKILL.md").write_text(frontmatter(repo, name) + preamble(name) + body, encoding="utf-8")
        (skill / "RESOURCE-MAP.json").write_bytes(canonical_json(resource_map(name)))
        (skill / ".dinostack-skill.json").write_bytes(canonical_json(marker(name)))
        safe_link(skill / "resources", "../dinostack-codex")


def scan_tree(root: Path) -> dict[str, tuple[str, bytes | str]]:
    result: dict[str, tuple[str, bytes | str]] = {}
    if root.is_symlink():
        raise SkillError(f"generated root must be a real directory: {root}")
    if not root.exists():
        return result
    if not root.is_dir():
        raise SkillError(f"generated root must be a real directory: {root}")
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        mode = os.lstat(path).st_mode
        if stat.S_ISLNK(mode):
            result[rel] = ("link", os.readlink(path))
        elif stat.S_ISREG(mode):
            result[rel] = ("file", path.read_bytes())
        elif stat.S_ISDIR(mode):
            result[rel] = ("directory", b"")
        else:
            raise SkillError(f"special file in generated tree: {path}")
    return result


def validate_resources(root: Path) -> None:
    generated_root = root.resolve(strict=True)
    repository = (root / "dinostack-codex/bin").resolve(strict=True).parent
    for name in SKILLS:
        skill = root / name
        if json.loads((skill / ".dinostack-skill.json").read_text()) != marker(name):
            raise SkillError(f"invalid marker for {name}")
        resource_data = json.loads((skill / "RESOURCE-MAP.json").read_text())
        physical = skill.resolve(strict=True)
        for logical, descriptor in resource_data["resources"].items():
            candidate = physical / descriptor["path"]
            resolved = candidate.resolve(strict=True)
            if descriptor["type"] == "file" and not resolved.is_file():
                raise SkillError(f"resource {name}:{logical} is not a file")
            if descriptor["type"] == "directory" and not resolved.is_dir():
                raise SkillError(f"resource {name}:{logical} is not a directory")
            if (
                not resolved.is_relative_to(repository)
                and not resolved.is_relative_to(physical)
                and not resolved.is_relative_to(physical.parent)
                and not resolved.is_relative_to(generated_root)
            ):
                raise SkillError(f"resource escapes validated repository: {name}:{logical}")


def validate_link_mirror(source: Path, destination: Path, relative_prefix: str) -> None:
    if destination.is_symlink() or not destination.is_dir():
        raise SkillError(f"Codex mirror must be a real directory: {destination}")
    expected = {path.name for path in source.glob("*.md")}
    actual = {path.name for path in destination.iterdir()}
    if actual != expected:
        raise SkillError(
            f"Codex mirror drift at {destination}: "
            f"missing={sorted(expected - actual)}, unexpected={sorted(actual - expected)}"
        )
    for name in sorted(expected):
        link = destination / name
        if not link.is_symlink():
            raise SkillError(f"Codex mirror entry must be a symlink: {link}")
        expected_target = f"{relative_prefix}/{name}"
        if os.readlink(link) != expected_target:
            raise SkillError(
                f"Codex mirror target drift at {link}: "
                f"expected={expected_target!r}, actual={os.readlink(link)!r}"
            )


def validate_adapter_mirrors(repo: Path) -> None:
    validate_link_mirror(
        repo / "content/commands", repo / ".codex/commands", "../../content/commands"
    )
    validate_link_mirror(
        repo / "content/references", repo / ".codex/references", "../../content/references"
    )
    hook = repo / ".codex/hooks/skill-auto-load-check.sh"
    if not hook.is_symlink():
        raise SkillError(f"Codex shared hook mirror must be a symlink: {hook}")
    expected_target = "../../hooks/skill-auto-load-check.sh"
    if os.readlink(hook) != expected_target:
        raise SkillError(
            f"Codex shared hook target drift: expected={expected_target!r}, "
            f"actual={os.readlink(hook)!r}"
        )


def validate_generated_root_path(
    output: Path,
    *,
    required: bool,
    expected_marker: dict[str, object] | None = None,
) -> dict[str, object] | None:
    try:
        root_info = os.lstat(output)
    except FileNotFoundError:
        if required:
            raise SkillError(f"generated root missing or unsafe: {output}")
        return None
    except OSError as exc:
        raise SkillError(f"cannot inspect generated root {output}: {exc}") from exc
    if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode):
        raise SkillError(f"generated root must be a real directory: {output}")
    if root_info.st_uid != os.geteuid() or root_info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise SkillError(f"generated root has unsafe ownership or mode: {output}")

    entries = list(os.scandir(output))
    if not entries:
        if required:
            raise SkillError(f"generated root ownership marker missing: {output / ROOT_MARKER}")
        return None

    marker_path = output / ROOT_MARKER
    try:
        marker_info = os.lstat(marker_path)
    except FileNotFoundError as exc:
        raise SkillError(
            f"unowned generated root is populated and has no ownership marker: {output}"
        ) from exc
    except OSError as exc:
        raise SkillError(f"cannot inspect generated root ownership marker: {exc}") from exc
    if (
        not stat.S_ISREG(marker_info.st_mode)
        or marker_info.st_nlink != 1
        or marker_info.st_uid != os.geteuid()
        or marker_info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    ):
        raise SkillError(
            f"generated root ownership marker is not a safe single-link regular file: {marker_path}"
        )
    try:
        marker_bytes = marker_path.read_bytes()
        marker_payload = json.loads(marker_bytes)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SkillError(f"cannot read generated root ownership marker: {marker_path}: {exc}") from exc
    if not isinstance(marker_payload, dict) or marker_bytes != canonical_json(marker_payload):
        raise SkillError(f"invalid generated root ownership marker: {marker_path}")
    comparison = dict(marker_payload)
    if comparison.get("skills") == list(LEGACY_SKILLS):
        comparison["skills"] = list(SKILLS)
    if expected_marker is not None and comparison != expected_marker:
        raise SkillError(f"generated root ownership marker binding mismatch: {marker_path}")
    return marker_payload


def validate_arbitrary_binding(
    repo: Path,
    output: Path,
    marker_payload: dict[str, object],
) -> None:
    binding = marker_payload.get("binding")
    if (
        marker_payload.get("adapter") != "codex"
        or marker_payload.get("magic") != ROOT_MAGIC
        or marker_payload.get("schema_version") != SCHEMA
        or marker_payload.get("skills") not in (list(SKILLS), list(LEGACY_SKILLS))
        or not isinstance(binding, dict)
        or binding.get("kind") != "absolute"
        or binding.get("repo") != str(repo)
        or binding.get("output") != str(output)
        or not isinstance(binding.get("nonce"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", binding["nonce"])
    ):
        raise SkillError(f"generated root ownership marker binding mismatch: {output / ROOT_MARKER}")
    _, stored = registry_binding(repo, output, required=True)
    expected = {"nonce": binding["nonce"], "repo": str(repo)}
    if stored != expected:
        raise SkillError(f"ownership registry binding mismatch for generated root: {output}")


def prepare_root_ownership(
    repo: Path,
    output: Path,
    *,
    required: bool,
) -> tuple[dict[str, object], bool]:
    if is_canonical_output(repo, output):
        expected = canonical_root_marker()
        validate_generated_root_path(
            output,
            required=required,
            expected_marker=expected,
        )
        return expected, False

    marker_payload = validate_generated_root_path(output, required=required)
    if marker_payload is not None:
        validate_arbitrary_binding(repo, output, marker_payload)
        return dict(marker_payload, skills=list(SKILLS)), False

    if required:
        raise SkillError(f"generated root missing or unsafe: {output}")

    registry, stored = registry_binding(repo, output, required=False)
    if stored is not None:
        if (
            not isinstance(stored, dict)
            or stored.get("repo") != str(repo)
            or not isinstance(stored.get("nonce"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", stored["nonce"])
        ):
            raise SkillError(f"invalid ownership registry binding for {output}")
        nonce = stored["nonce"]
    else:
        nonce = secrets.token_hex(32)
    return arbitrary_root_marker(repo, output, nonce), stored is None


def sync_tree(
    staging: Path,
    output: Path,
    ownership_marker: dict[str, object],
) -> None:
    validate_generated_root_path(
        output,
        required=False,
        expected_marker=ownership_marker,
    )
    output.mkdir(parents=True, exist_ok=True)
    expected = scan_tree(staging)
    actual = scan_tree(output)
    for rel, (kind, value) in expected.items():
        destination = output / rel
        if actual.get(rel) == (kind, value):
            continue
        if kind == "directory":
            if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
                raise SkillError(f"cannot replace non-directory generated path: {destination}")
            destination.mkdir(parents=True, exist_ok=True)
        elif kind == "file":
            destination.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(value if isinstance(value, bytes) else value.encode())
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_name, destination)
            finally:
                if os.path.lexists(temp_name):
                    os.unlink(temp_name)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            temp = destination.parent / f".{destination.name}.link.{os.getpid()}"
            if os.path.lexists(temp):
                os.unlink(temp)
            os.symlink(str(value), temp)
            os.replace(temp, destination)
    stale = sorted(set(actual) - set(expected), key=lambda rel: (rel.count("/"), rel), reverse=True)
    for rel in stale:
        path = output / rel
        mode = os.lstat(path).st_mode
        if stat.S_ISLNK(mode) or stat.S_ISREG(mode):
            path.unlink()
        elif stat.S_ISDIR(mode):
            path.rmdir()
        else:
            raise SkillError(f"refusing to prune special generated path: {path}")


def build(repo: Path, output: Path) -> None:
    ownership_marker, register = prepare_root_ownership(repo, output, required=False)
    output_parent = output.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".codex-skills-render-", dir=output_parent) as temp:
        staging = Path(temp)
        render_tree(repo, output, staging, ownership_marker)
        validate_resources(staging)
        if register:
            binding = ownership_marker["binding"]
            assert isinstance(binding, dict)
            nonce = binding["nonce"]
            assert isinstance(nonce, str)
            set_registry_binding(repo, output, nonce)
        sync_tree(staging, output, ownership_marker)
    _check(repo, output, revalidate_render=False)


def _check(repo: Path, output: Path, *, revalidate_render: bool) -> None:
    load_compatibility(repo)
    validate_adapter_mirrors(repo)
    ownership_marker, _ = prepare_root_ownership(repo, output, required=True)
    if revalidate_render:
        with tempfile.TemporaryDirectory(prefix="codex-skills-check-") as temp:
            expected_root = Path(temp)
            render_tree(repo, output, expected_root, ownership_marker)
            expected = scan_tree(expected_root)
            actual = scan_tree(output)
            if expected != actual:
                missing = sorted(set(expected) - set(actual))
                unexpected = sorted(set(actual) - set(expected))
                changed = sorted(rel for rel in set(actual) & set(expected) if actual[rel] != expected[rel])
                raise SkillError(f"generated skill drift: missing={missing}, unexpected={unexpected}, changed={changed}")
    validate_resources(output)
    with tempfile.TemporaryDirectory(prefix="codex-skill-home-") as home, tempfile.TemporaryDirectory(prefix="codex-skill-cwd-") as cwd:
        install = Path(home) / ".agents/skills"
        install.mkdir(parents=True)
        for name in SKILLS:
            os.symlink(output / name, install / name)
        previous = Path.cwd()
        try:
            os.chdir(cwd)
            validate_resources(install)
        finally:
            os.chdir(previous)


def check(repo: Path, output: Path) -> None:
    _check(repo, output, revalidate_render=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "check", "inventory", "runtime-guidance"):
        sub = subparsers.add_parser(command)
        sub.add_argument("--repo", required=True, type=Path)
        if command in {"build", "check"}:
            sub.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    repo = args.repo.expanduser().resolve(strict=True)
    output = getattr(args, "output", None)
    if output is None:
        output = repo / ".codex/skills"
    elif not output.is_absolute():
        output = Path.cwd() / output
    output = output.expanduser()
    output = output.parent.resolve(strict=False) / output.name
    try:
        if args.command == "inventory":
            sys.stdout.buffer.write(inventory_json(compatibility_payload(repo)))
        elif args.command == "runtime-guidance":
            sys.stdout.write(render_runtime_guidance(sys.stdin.read(), repo))
        elif args.command == "build":
            build(repo, output)
            print(f"built exactly {len(SKILLS)} Codex skills in {output}")
        else:
            check(repo, output)
            print(f"Codex skill check: OK ({len(SKILLS)} skills)")
    except SkillError as exc:
        print(f"codex-skills: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
