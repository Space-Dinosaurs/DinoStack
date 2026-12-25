<!--
Purpose: Full reference for worktree and branch lifecycle command blocks
         extracted from METHODOLOGY.md §Worktree Lifecycle. Contains the
         Carrier lifecycle by purpose section (canonical owner/trigger/hold
         contract), the isolation worktree cleanup commands, feature worktree
         cleanup commands,
         the session-start prune script, the Standing authorizations section
         (the enumerated set of routine-hygiene operations pre-authorized for
         every session, satisfying a harness confirm-first carve-out), the
         local-branch prune block, the Round-N rework mechanic (the
         conductor-side SHA-push recovery procedure and failure-mode table for
         landing a same-approach fix commit on an already-open PR's branch;
         the literal `create_commands` branching forms live in
         content/commands/ds-implement-ticket.md's canonical definition site,
         not here - see the Round-N rework mechanic section itself), the
         Ad-hoc (non-`/ds-implement-ticket`) worktree cleanup obligation
         (the process-discipline trigger for cleaning up an isolation
         worktree spawned outside the ticket flow, where Phase 8's own
         automatic cleanup never fires - closing the single largest
         confirmed source of orphaned worktrees observed in this repo),
         and The unproven class, and archiving it (the opt-in
         `--archive-unproven` mechanism that extends the identical
         verified-git-bundle-then-delete precedent a 2026-08-11 manual
         one-off operator sweep already established for branches
         (DS-153; bin/ds-branch-prune itself does not call `git bundle`)
         from branches to worktrees, for the `SKIP_UNPROVEN` class that
         every other gate cannot resolve), the Implicit Trivial batching
         section (the canonical single-source mechanism for opening one
         draft PR at the first push of a Trivial-tier tweak and
         continuing it by detaching the engineer's OWN harness isolation
         worktree onto the batch's fetched remote tip - no second/nested
         worktree - so the write/read isolation hooks admit every edit
         trivially, across subsequent related tweaks, referenced by a
         pointer from content/sections/04-risk-classification.md §Trivial
         signals), and the SKIP_UNREFERENCED_COMMIT section (the
         disposition a crashed detached harness worktree resolves to when
         no local branch or origin/* ref contains its HEAD; see that
         section for the manual triage/recovery procedure), and the Agent-spawned process
         lifetime ownership section (the canonical rule that a process an
         agent launches - a dev server, a browser - reparents to launchd
         when the launching tool call returns and outlives the agent's run,
         so closing it belongs to the spawning agent - referenced by the
         qa-gate boot pattern and the engineer/qa-engineer runtime
         smoke-test caveats), the Document work section (how one writer
         works in place in a repository kept for documents), and the
         Repositories without a remote section (local base, fix passes and
         delivery when `git remote` prints nothing).

Public API: Read-only reference document. Cross-referenced from:
            content/sections/11-worktree-lifecycle.md (inline pointers replacing
            each bash block),
            content/sections/12-protocol-details.md (Worktree lifecycle Protocol
            Details entry),
            content/sections/02-delegation.md §Standing authorizations,
            content/references/conductor-operating-rules.md:20,
            content/rules/conventions.md §Git Workflow (rework-vs-superseding
            bullet points here for the round-N mechanic; also the
            Implicit Trivial batching exception in the live-testing
            paragraph, "Commit each fix immediately during testing"; and its document-work
            and no-remotes rules),
            content/sections/04-risk-classification.md §Trivial signals
            (pointer to the Implicit Trivial batching section),
            content/references/code-standards-detail.md (browser-verification
            pointer to §Agent-spawned process lifetime ownership),
            content/references/qa-gate.md (dev-server boot pattern pointer
            to §Agent-spawned process lifetime ownership),
            content/agents/qa-engineer.md (dev-server start caveat pointer
            to §Agent-spawned process lifetime ownership),
            content/agents/engineer.md (runtime smoke-test caveat pointer
            to §Agent-spawned process lifetime ownership).

Upstream deps: content/sections/11-worktree-lifecycle.md (parent section; read
               that section first for the carrier lifecycle summary, isolation mandate,
               and session-start prune rule).

Downstream consumers: conductor preflight (session-start prune script and
                      branch prune block); conductor cleanup flows (isolation
                      and feature worktree removal commands);
                      /ds-cleanup-worktrees command (and its executable
                      predicate implementation, bin/ds-cleanup-worktrees);
                      /ds-implement-ticket lifecycle cleanup (Phase 8's
                      single-attempt, refusal-only cleanup block - no
                      unlock, no force); every /ds-implement-ticket fix-pass
                      spawn site that re-seeds an engineer worktree against an
                      already-open PR's branch (Phase 6/6b Skeptic and QA fix
                      passes, Phase 7 quality-gate fix passes) via the Round-N
                      rework mechanic; every ad-hoc isolation-worktree spawn
                      outside `/ds-implement-ticket` (the Ad-hoc worktree
                      cleanup obligation section); bin/ds-base-sync's
                      --count-only advisory note and hooks/session-start-wrap.sh's
                      SessionStart worktree-count nudge (both backstops for
                      this obligation, never a substitute for it);
                      content/references/qa-gate.md (dev-server boot pattern);
                      content/agents/qa-engineer.md (dev-server start caveat);
                      content/agents/engineer.md (runtime smoke-test caveat);
                      content/references/code-standards-detail.md
                      (browser-verification pointer) - all four
                      cross-referencing the Agent-spawned process lifetime
                      ownership section; bin/ds-retire-carrier (implements the
                      Carrier lifecycle by purpose disposition);
                      scripts/codex-skills.py `CODEX_SPAWN_CONTRACT` (restates
                      its completion event for Codex).

Failure modes: Prose + bash blocks; does not auto-execute. Carrier
               retirement goes through bin/ds-retire-carrier, which never
               force-removes; a refusal is a recorded hold.
               The branch prune step (bin/ds-branch-prune, DS-153) proves
               subsumption before deleting - absence of proof is always a
               skip, never a force-delete; see Safe boundary note in that
               section. A locked-but-dir-missing worktree admin entry survives
               a bare `git worktree prune` - the isolation-cleanup and
               session-start-prune paths both unlock before pruning to
               reclaim it. The Ad-hoc worktree cleanup obligation is process
               discipline, not a structural guarantee - a crashed session or
               a forgotten cleanup still relies on the session-start prune,
               bin/ds-branch-prune, and bin/ds-cleanup-worktrees backstops.
               A crashed Implicit Trivial batching continuation leaves its
               own harness isolation worktree detached (possibly with an
               unpushed commit) - a DIFFERENT case from the above: the
               automatic reap removes it only when a local branch or
               origin/* ref contains its HEAD, first pinning on a
               carrier-pin/* branch any commit only its private gitdir
               names; otherwise it resolves SKIP_UNREFERENCED_COMMIT (or
               SKIP_UNPROVEN, private pin, when that pin cannot be
               written or the private gitdir cannot be parsed) and only
               the manual procedure in §SKIP_UNREFERENCED_COMMIT resolves
               it.

Performance: Standard.
-->

> Parent section: METHODOLOGY.md §Worktree Lifecycle. Read that section first for the carrier lifecycle summary, isolation mandate, and session-start prune rule.

# Worktree and Branch Lifecycle - Full Reference

## Carrier lifecycle by purpose

A carrier is any linked checkout created for one job. Its purpose, not its path, decides its owner and when it retires:

| Purpose | Examples | Owner |
|---|---|---|
| Temporary | engineer, reviewer, QA, plan, scratch and verification checkouts (harness `.claude/worktrees/*` or conductor-created `.agentic/worktrees/*`) | the conductor that spawned or created it |
| Integration | `.agentic/worktrees/${FEATURE_BRANCH}` | the conductor |
| Runtime/evidence | a QA dev-server checkout, staged probes, `.agentic/evidence/` a later step reads | the conductor; processes it started belong to the spawning agent (§Agent-spawned process lifetime ownership) |

**Completion event (every purpose).** A carrier's work is complete when the review gates on its output have returned, or the work is abandoned, and its agent will be sent no further work. An agent stopping is not completion, because it may still be sent work, and ticket close and PR merge are never the trigger. On Claude Code a finished agent can be resumed only while its isolation folder exists. Claude Code deletes that folder itself, ignored files included, when the agent finishes with a clean `git status` and no new commits, even on another branch. A resume would then run in the parent's checkout, so `hooks/deny-removed-worktree-resume.py` refuses it: start a new agent.

**Disposition.** At completion run `ds-retire-carrier <path>`. It removes the checkout only, never the branch, and only when it is unlocked, clean (no skip-worktree or assume-unchanged path hiding edits), has no git operation in progress, holds no protected ignored content (authored `.agentic/` files including `.agentic/evidence/`, `docs/planning/`, `.env*`, `*.local`; detached checkouts use the strict allowlist, which the primary checkout's `.agentic/config.json` `worktree_cleanup_strict_allowlist` can extend but never past that protected list, including inside a directory a pattern matches; an ignored directory holding no file at any depth is not content), contains no other registered worktree or nested repository, and every commit named by anything that dies with its private gitdir (its HEAD and other `*_HEAD` files, its per-worktree refs, its reflogs; one that cannot be parsed holds) stays pinned after removal by a local branch, a branch reflog, or a live origin branch tip. A wholly ignored `.agentic/` is checked file by file against the same scratch list. Otherwise it records a hold - path, owner, reason, revisit event - in the primary checkout's `.agentic/worktree-cleanup-skips.jsonl`. Before it records a hold on a detached checkout (automatic or `--hold`, never under `--dry-run`), it pins on `carrier-pin/*` each of those commits that a local branch, a branch reflog or an `origin/*` remote-tracking ref holds at that moment and neither the resolved base nor an existing pin contains, and lists them under the record's `pinned`; deleting that branch later cannot strand the checkout. A commit no ref holds is not pinned this way; that stays `--pin`'s job. Neither is one that only `FETCH_HEAD` names: it arrived with a fetch and is not the checkout's own work, though it is still checked before removal. A harness-locked checkout is held; measurements disagree on whether the harness releases its lock when the agent returns or when the session ends, so re-run at `/ds-wrap` Step 5 or the next session start.

**Releasing holds.** Holds belong to the repo's conductor role; the recorded owner is for audit. Any conductor in the repo may re-run a hold: an automatic hold is re-evaluated against live state on every run. An explicit hold (`--hold`, for what the tool cannot see: a live process, a pending consumer, a planned resume, unknown ownership, a path dependency) is honored until a re-run passes `--release`, which a conductor passes only after observing its revisit event. Unpinned commits are released by pushing or merging them, or by `--pin`, which keeps them on a local `carrier-pin/*` branch. A `carrier-pin/*` branch stays until the base contains its exact commit or it is released by hand (§Branch prune). Protected content, evidence included, is released by copying or deleting it after its consumer has read it. `/ds-wrap` Step 5 and the session-start preflight list open holds with `ds-retire-carrier --list-holds`. One hold per path: a blanket "preserve every worktree" instruction is not a hold - narrow it to per-path holds after checking what each path preserves.

**Branch deletion is a separate step with its own proof** - Phase 8's ancestor-of-live-origin check, the fan-out's ancestor-of-`$FEATURE_BRANCH` check, or `bin/ds-branch-prune`. No cleanup step deletes a branch because a PR merged; the merge command's `--delete-branch` belongs to the merge protocol, not this contract. To free a branch from a checkout that must stay, use the managed handoff: `git -C <path> checkout --detach`, then `ds-retire-carrier <path>`; it retires the checkout or holds it with the branch's commits pinned, so a later merge, server-side branch deletion or prune cannot strand it. Never force-remove, unlock a live checkout, or bulk-prune.

**Exempt:** scratch an agent creates and discards within one step, holding only copies (the Skeptic's scratch checkout, `/ds-wrap` Part G's knowledge-commit worktree), follows its own procedure.

**Backstop and fallback:** the evidence-gated sweep (`bin/ds-cleanup-worktrees`) is unchanged and does not read holds. If `ds-retire-carrier` is not on PATH (the adapter installer has not re-run since this update), call `<dinostack checkout>/bin/ds-retire-carrier` or re-run the installer; never substitute a raw `git worktree remove`. A raw remove deletes in place for seconds to minutes on a large tree, and a kill partway (session end, timeout) leaves the checkout registered with ignored files gone and, late enough, its `.git` link and tracked files gone too. `ds-retire-carrier` instead runs `git worktree move` into `<git-common-dir>/ds-worktree-trash/` (git's own refusals apply: main worktree, locked, submodule or gitlink, invalid), renames the entry to `*.doomed`, unregisters it, and returns; a detached process deletes only `*.doomed` entries. A kill before the move changes nothing. A kill inside git's own move can leave the directory in trash while git still registers the old path; the next sweep marks that directory `.doomed` and reaps it without running any git command on it (its admin id may already belong to a new worktree, so no `git status` or `worktree repair` touches it), and its prune drops the stale registration. A kill after the move leaves a registered staged entry the next sweep finishes; after the `.doomed` rename, an entry that may still be registered (prunable) with no reaper started, which the next sweep prunes and reaps; after the unregister, only `*.doomed` content the next reaper deletes. The sweep prints a `NOTE:` for any trash it has not yet deleted. A tree that is not clean at that moment, sits on another device, or that git refuses to move falls back to the synchronous `git worktree remove`, which can still be killed partway.

## Isolation worktree cleanup commands

Phase 8 of `content/commands/ds-implement-ticket.md` (`bin/ds-ticket-commit`) retires the engineer's checkout through `ds-retire-carrier` (§Carrier lifecycle by purpose). A checkout found by branch lookup is retired right after a verified push; a push that fails or cannot be verified records an explicit `BLOCKED: unpushed commit` hold instead. With `--worktree-path` (and no integration worktree) it acts on that exact checkout, never a branch lookup: it retires the checkout only when its HEAD equals origin's live tip of the PR branch, attached or detached, even when this run's own push failed; holds it `BLOCKED: unpushed commit` (exit 1) when the checkout is on the PR branch or descends from origin's tip or the local branch; and otherwise prints a `MISMATCH` line, touches nothing, and exits 4 after a verified push. Phase 12 (`bin/ds-ticket-finish merge`) retires the ticket's `.agentic/worktrees/<branch>` and `.agentic/worktrees/qa-<branch>` carriers and re-runs this session's automatic holds. Outside that flow the conductor runs the same command at the carrier's completion.

If the worktree is still locked, `git worktree remove` will refuse. That
is expected and safe - it is the correct, permanent outcome for a
refusal, NEVER a signal to unlock or force-remove (`git worktree unlock` may
be used ONLY on a worktree whose directory is already gone - see §Guardrail
below, unchanged by any cleanup block in this document). The refusal is
recorded (the tool's ledger record) so it stays visible in a later session.

## Feature worktree cleanup commands

Integration and feature checkouts retire at completion per §Carrier lifecycle by purpose. Merging first requires the published delivery record in `content/references/delivery-record.md`, then `gh pr merge <number> --squash --delete-branch --match-head-commit "$DELIVERY_PUBLISHED_SHA"` using its validated `published_sha`; that is the merge protocol, not a cleanup step.

Same-PR rework rounds (see §Round-N rework mechanic below) mean one persistent branch per ticket instead of `-rN` siblings that each needed their own worktree, so `-rN` proliferation should drop. This is unaffected by the squash-merge-defeats-prune hazard: the branch-gone-from-origin / four-layer subsumption predicate (§Branch prune below) remains the correct predicate for cleanup either way, and prune logic itself is untouched by this change.

## Round-N rework mechanic

When a Skeptic finding, CI failure, or QA failure needs a fix pass against an already-open PR's branch (round N>=2 of the SAME approach - see `content/rules/conventions.md` §Git Workflow for the rework-vs-superseding boundary test), the fix commit lands on the existing branch's remote tip instead of a fresh branch off `$BASE_BRANCH`. Phase 10a's post-PR CI fix loop already does this ("commit and push to the same branch") - this section generalizes that same mechanic to the pre-PR Phase 6/6b/7 fix-pass spawn sites.

**Branching logic (`worktree_setup.create_commands` population rule).** The literal `create_commands` forms (initial spawn / `PLAN_PRESEEDED` / round-N rework), the already-checked-out guard, and the precheck-gated retirement of the worktree holding the branch are NOT restated here - `content/commands/ds-implement-ticket.md`'s Phase 5 `worktree_setup` field definition (**Elevated contract fields**) is the sole canonical definition site for all of it. See that site for the full form and guard.

Verified empirically (git 2.39.5, scratch repo with a bare-clone origin, a lagging local `feat/test` ref, and a fresh `worktree add`): the `-B` form exits 0 and the resulting worktree's `HEAD` matches `origin/$BRANCH_NAME`'s tip exactly, even when the local `feat/test` ref pointed at an older commit before the run. The already-checked-out fatal (exit 128, `fatal: '<branch>' is already checked out at '<path>'`) reproduces when a second `worktree add` targets a branch already checked out elsewhere under the same `$REPO`, and `git worktree list --porcelain`'s `branch refs/heads/<name>` line reliably identifies the existing worktree path for the guard.

**Recovery procedure (conductor-side, for when the branching logic above wasn't applied or the DS-123 worktree-fallback quirk fired).**

```bash
# 1. Confirm the engineer produced a commit.
ENGINEER_SHA=$(git -C "$ENGINEER_WORKTREE" rev-parse HEAD)

# 2. Confirm this SHA is NOT already an ancestor of the branch remote tip.
git -C "$REPO" fetch origin
if git -C "$REPO" merge-base --is-ancestor "$ENGINEER_SHA" "origin/$BRANCH_NAME"; then
  echo "SHA already on branch - nothing to push."
  exit 0
fi

# 3. Push the engineer's commit SHA directly onto the existing branch remote tip.
#    By explicit SHA, never local branch name (local ref can lag remote tip).
git -C "$REPO" push origin "$ENGINEER_SHA:refs/heads/$BRANCH_NAME"
```

Failure-mode table:

| Failure | Cause | Recovery |
|---|---|---|
| push rejected, non-fast-forward | origin/$BRANCH_NAME moved since worktree seeded | fetch; then (a) cherry-pick $ENGINEER_SHA onto fresh checkout of origin/$BRANCH_NAME and push NEW SHA by-SHA, or (b) re-spawn fix-pass engineer with current branch tip per the branching logic above. NEVER force-push (blanket-denied for conductor and subagents; chat authorization cannot clear it). |
| Engineer worktree silently started from main (branching logic not applied / DS-123) | mis-populated create_commands or harness fallback quirk | Do NOT push the SHA directly - main-based, could silently revert intervening branch commits. Never resolve this by checking out `origin/$BRANCH_NAME` in the primary checkout ($REPO) - fetch, then `git -C $REPO worktree add <scratch-path> origin/$BRANCH_NAME` to create a dedicated scratch worktree, cherry-pick $ENGINEER_SHA there; if the cherry-pick conflicts, re-delegate to a correctly-seeded engineer rather than resolving it conductor-side (no conductor-exempt path exists for shippable-tree conflict resolution - conventions.md's shippable/exempt classifier and `enforce-shippable-edit.py` both deny it); push resulting SHA by-SHA; remove the scratch worktree afterward. |
| DCO fails on pushed commit | commit without -s, or cherry-pick trailer mismatch | Amend BEFORE push: `git commit --amend -s --no-edit`, push new SHA. Never amend a commit already on the shared remote tip - re-derive and re-push. |
| Strict checks: base moved since last green run | orthogonal, governed by near-merge rebase policy | Unchanged: `gh pr update-branch --rebase` before merge. NOT eliminated by this mechanic. |

Deliberately unchanged by this mechanic: Skeptic review rigor (a fresh Skeptic invocation still reviews the same open PR's branch on round N - see `content/references/skeptic-protocol.md`), the CI check set, strict required-checks + near-merge rebase policy, the force-push prohibition, and DCO. Superseding (a wholesale approach replacement) still closes + rebases per `content/rules/conventions.md` §Git Workflow - this mechanic applies to rework only. DS-123 (the harness worktree-fallback quirk) remains open and unresolved by this mechanic; the recovery procedure above is mitigation, not a fix.

## Implicit Trivial batching: open the PR at first push

A Trivial-classified change (`content/sections/04-risk-classification.md` §Trivial
signals) commits and pushes immediately, from a fresh, disposable,
worktree-isolated Trivial-path engineer spawn (per the delegation
kernel's existing spawn contract - the Trivial tier's real contract is
plain prose per the **Trivial engineer** paragraph of
`content/commands/ds-implement-ticket.md` §If work is a single logical
unit (or units must be sequential):; the tier carries no `worktree_setup`
field; the Elevated-only contract in that same section is not used here). The **first** tweak to a surface
opens a **draft** PR immediately. Every continuation is seeded via a
detached-HEAD checkout of the batch's fetched remote tip. CI runs on every
push; nothing is deferred or skipped.

### Pre-spawn continuation judgment

Before spawning, the conductor decides continuation vs. new work from
conversational context - the same judgment class as the precedence rules
below. Ambiguity fails closed to not-a-continuation (mint a fresh
branch/PR rather than risk colliding with an unrelated batch).

### Seeding mechanics

**Continuation** (an existing batch): the Trivial engineer is briefed in
plain prose (per the form of the **Trivial engineer** paragraph in
`content/commands/ds-implement-ticket.md` §If work is a single logical
unit (or units must be sequential):) to run, directly inside its own
harness-provided isolation worktree - no nested worktree, no separate
directory.

**Cleanliness precheck, mandatory, immediately before the detach:**
that section's own porcelain precheck (the already-checked-out guard the
**Trivial engineer** paragraph makes mandatory) was written for a `checkout -B`
force-moving a shared branch ref and is inapplicable to that case - but
this in-place `git checkout --detach` re-invalidates that reasoning for a
different reason: any untracked file already present in the worktree (a
stray build artifact, this repo's own known absolutized-symlink artifact
class) rides along onto the detached HEAD unnoticed and can land in the
tweak commit. Require `git status --porcelain` to print EMPTY output
immediately before running the detach:

```bash
[ -z "$(git status --porcelain)" ] || { echo "BLOCKED: worktree not clean before detach"; exit 1; }
git fetch origin && git checkout --detach origin/chore/tweak-<key>
```

Nonempty output is a hard stop - report `BLOCKED`, do not proceed with
the detach. A freshly-spawned isolation worktree is clean by
construction, so this check costs nothing on the normal path; it exists
only to catch the abnormal one.

`git checkout --detach
origin/main` succeeds; `git symbolic-ref -q HEAD` afterward exits nonzero
(genuinely detached); the engineer's own harness branch ref
(`worktree-agent-<id>`) survives the detach untouched, confirmed via
`git show-ref` before and after. Every edit the engineer makes afterward
lands inside its own `caller_root` by construction, since there is no
second directory - the write/read isolation hooks
(`hooks/enforce-worktree-write.py`, `hooks/enforce-worktree-read.py`)
admit it trivially, with no placement decision, no exemption, and no
kill-switch to reason about.

The engineer edits, commits detached (`git commit -s`), then **pushes by
explicit refspec**:

```bash
git push origin "HEAD:refs/heads/chore/tweak-<key>"
```

Measured: committed on the
detached HEAD, pushed by this exact refspec form to a scratch branch,
confirmed landed via `git ls-remote`, then deleted the scratch ref -
clean round trip. **Binding constraint - braced variables always, and
the explicit refspec is mandatory:** a detached worktree's bare
branch-name push does NOT behave as a uniform silent no-op; it does one
of two things, neither of them the intended push. With NO local branch
named `chore/tweak-<key>` present (the normal case - a detached checkout
never creates one), the bare form FAILS LOUDLY:
`git push -u origin chore/tweak-<key>` exits nonzero with
`error: src refspec chore/tweak-<key> does not match any` - safe, but
wastes the turn. With a STALE local branch of that name already present
(unusual but possible on a reused worktree), the bare form instead pushes
THAT local ref - silently landing the WRONG commit on `origin`, the
genuinely dangerous case. The explicit `HEAD:refs/heads/chore/tweak-<key>`
refspec form is mandatory in **both** cases - it names the exact commit
being pushed regardless of what local branches happen to exist. Do not
simplify this to a bare branch-name form, and **do not substitute
`AGENTS.md:53`'s literal** (`git push -u origin <branch-name>`) here -
that sequence's worker-pushes-then-conductor-acts SEQUENCE carries over
(matching the in-worktree non-fast-forward recovery push in the
`git_finalization` bullet of `content/commands/ds-implement-ticket.md`
§If work is a single logical unit (or units must be sequential):, which uses
this same explicit-refspec form for the same underlying reason), its push
FORM does not.

**Re-attach immediately after the push succeeds, mandatory:**

```bash
git checkout worktree-agent-<id>
```

**Why this exists - never simplify it away:** left detached, the
worktree's HEAD is the pushed tweak commit, whose only references are the
batch branch and its remote-tracking ref. Once the batch merges and that
branch is deleted, nothing but this checkout references the commit, so
`ds-retire-carrier` and the evidence-gated sweep keep it rather than lose
the commit. Re-attaching to the engineer's own harness branch
(`worktree-agent-<id>` - confirmed above to survive the detach) puts HEAD
back on a commit that branch holds, making the worktree an ordinary,
cleanable branch-based entry again before the engineer returns.

The engineer returns the already-landed SHA as confirmation once the
re-attach completes - there is no separate removal step, since there was
never a second worktree to remove; completion-time retirement
(§Carrier lifecycle by purpose, `ds-retire-carrier`) handles the
engineer's worktree exactly as it would for any
other Trivial spawn, now that it is branch-resolvable again. **The
conductor pushes nothing on this path** - its role is to open the draft
PR (minting) or note the landed push (continuation); push-by-SHA from the
primary checkout is reserved for the §Round-N rework mechanic's recovery
procedure above, never used routinely here.

**New work (minting):** an ordinary base-seeded Trivial spawn - the
engineer pushes `HEAD:refs/heads/chore/tweak-<key>` from its own harness
worktree; the conductor then opens the draft PR against the already-pushed
branch, a direct instance of the standard worker-pushes-then-conductor-acts
sequence. On return, the file-overlap scope test
(`git diff --name-only HEAD~1 HEAD` in the engineer's worktree) runs as
**verification only, never the batching decision** - the pre-spawn
continuation judgment above is what decides whether to batch. Unexpected
overlap with another open batch's files recovers via the §Round-N rework
mechanic's scratch-worktree cherry-pick recovery row above (the
main-based-engineer-worktree row of that table); a conflict during that
recovery is re-delegated to a fresh engineer, never resolved
conductor-side.

### Crash paths (stated honestly - one worktree, not two)

Because there is no nested worktree, a crashed continuation spawn leaves
behind exactly ONE artifact: its own ordinary harness isolation worktree,
detached, possibly holding an unpushed commit - not two admin entries,
and no orphaned-nested-entry case to reason about separately. It is
reaped (or not) by the same session-start machinery that governs
any other crashed spawn.

`classify_entry` (`bin/tests/worktree_model.py:443-447`)
is path-prefix-only and never reads `entry.branch` - a detached harness
worktree at `.claude/worktrees/agent-<id>` classifies ISOLATION exactly
like a branched one. `disposition_for`'s detached-HEAD branch
(`bin/tests/worktree_model.py:756-762`) is `ELIGIBLE` only when
`facts.head_reachable == "reachable"`, else `SKIP_UNREFERENCED_COMMIT`.
`bin/ds-cleanup-worktrees`'s `_build_facts` sets `head_reachable` for a
detached entry to `"reachable"` only when a local branch or an
`origin/*` ref contains its HEAD, else `"unreachable"`; patch equivalence
does not count, because nothing keeps a detached commit alive. Before
removal it also runs `bin/ds-retire-carrier`'s gate-7 pin check over the
worktree's private HEAD reflog, `*_HEAD` files and private refs, and a
live sweep pins any commit only those name on a `carrier-pin/*` branch
before removing the worktree. A crash after the push therefore
auto-sweeps. A HEAD no live ref contains resolves
`SKIP_UNREFERENCED_COMMIT`; a contained HEAD whose private gitdir cannot
be parsed, or whose pin cannot be written, resolves `SKIP_UNPROVEN`
(`private pin: ...`). Both are left for manual handling - refused by
design, the same work-preserving discipline as `SKIP_UNPROVEN` below.

**Operator triage for a remaining `SKIP_UNREFERENCED_COMMIT`:** confirm
the commit has not reached `origin` -
`git -C <path> branch -r --contains "$(git -C <path> rev-parse HEAD)"`.
Nonempty output means nothing is at risk - the work is already on
`origin`, and the plain-`git worktree remove` procedure in
§SKIP_UNREFERENCED_COMMIT below (with its dirty-refusal handling) is
sufficient to reclaim the leftover. Empty output means the commit exists
nowhere but this worktree - follow that section's full
inspect-recover-or-discard procedure. See §SKIP_UNREFERENCED_COMMIT below
for both.

**A registered-but-out-of-tree worktree (`OUT_OF_TREE`).** A worktree THIS
repo's own git registered, but which lives physically outside
`repo_root`'s directory tree, is not `UNMANAGED` - `classify_entry`
bifurcates on `host == repo_root` (the not-under-host branch in
`bin/tests/worktree_model.py`'s `classify_entry`): when equal (the sole
real call site's shape) AND the target is not itself a linked worktree
(see below), it classifies `OUT_OF_TREE` and is evidence-gated exactly
like ISOLATION/CONDUCTOR_CREATED, subject to THREE removal paths, not
one: (1) ancestor-of-base merge evidence; (2)
`origin_reachable` (DS-196) for a branched entry, rolled back to the pre-DS-196 evidence
order by `--no-origin-reachable-evidence` for an operator who wants the
more conservative behavior; and (3) `--archive-unproven`, which archives
and removes ANY entry (of any class, including `OUT_OF_TREE`) whose
disposition resolves `SKIP_NOT_PUSHED` or `SKIP_AMBIGUOUS_NO_PR` -
needing no merge evidence at all, since both dispositions mean "the
branch content itself is the only unresolved question" (see
`_ARCHIVABLE_UNPROVEN_DISPOSITIONS`'s own docstring). None of these three
paths are new code; `OUT_OF_TREE` is simply newly subject to all of them,
same as ISOLATION/CONDUCTOR_CREATED always have been. When `host !=
repo_root` (a hypothetical caller relativizing against a different root
than the containment boundary - the genuine cross-repo case), the entry
stays `UNMANAGED`, unchanged - the cross-repo non-collision guarantee this
module documents.

**A linked worktree used as the sweep target is not supported.** `--repo
<path>` (and `--multi-repo` scan discovery, since `_is_git_dir` accepts a
`.git` FILE - exactly a linked worktree's marker) resolves `host` and
`repo_root` via `git rev-parse --show-toplevel`, which returns a LINKED
worktree's OWN directory when run from inside one, not its parent repo's
root. Without a guard, that would make `host == repo_root == <the linked
worktree's own path>`, and every SIBLING worktree of the parent repo would
resolve `OUT_OF_TREE` and become evidence-gated for removal - a
blast-radius expansion onto a repo the operator never named, and one that
also defeats `RepoTarget` dedup for that repo. `_host_is_linked_worktree`
(`bin/ds-cleanup-worktrees`) distinguishes a main worktree from a linked
one via `git rev-parse --git-dir` versus `--git-common-dir` (identical
for the main worktree, different for a linked one) and, when the target
IS a linked worktree, withholds `OUT_OF_TREE` for that run - the
not-under-host branch stays `UNMANAGED` exactly as it did before
`OUT_OF_TREE` existed. Point `--repo` at a repo's main worktree, never at
one of its own linked worktrees.

**Orphaned unregistered directories - decision.** No sweep/report
mechanism was built to find EXISTING orphaned, unregistered worktree
directories on disk (no git object/ref/admin entry survives to verify
"nothing unrecoverable" against). The only mechanism added is
source-hardening: on its synchronous fallback path (taken only when the
move into `ds-worktree-trash` is not, see §Carrier lifecycle by purpose
"Backstop and fallback"), `_salvage_and_remove` attempts an active repair
(an `rmtree` retry) when `git worktree remove` reports success but leaves
the directory present on disk, guarded by a defensive floor that refuses
to `rmtree` a path resolving to or containing `repo_root`. A residual
TOCTOU risk between git's `rc==0` and the `rmtree` call is accepted as
disclosed debt, not closed - see this module's own `_salvage_and_remove`
docstring for the full disclosure. Disposition of any pre-existing
orphan of unknown provenance is left to the operator.

### Discovery: draft-only, with a bounded backstop

Primary: `gh pr list --state open --json headRefName,number,files,isDraft`
filtered to `chore/tweak-*` AND `isDraft: true` - a non-draft open tweak
PR is mid-ship, never a continuation target.

Backstop (covers a create-failure where the push landed but no PR exists
yet): a branch qualifies only when ALL of: (a) `gh pr list --state all`
shows no PR of any state for it (a branch whose PR was explicitly closed
is never a backstop candidate); (b) the tip's author matches the
session's resolved identity; (c) the tip is within the shared recency
window. Read empty stdout, never exit status.

### Concurrency: two routes, two matched fixes

- **Route (i), two sessions minting for the same file:** the
  session-scoped `<key>` token (`<file-basename-slug>-<session-token>`,
  minted only at new-branch time) means the two branches can never
  converge - cost is two draft PRs, a cheap visible failure.
- **Route (ii), two sessions continuing the SAME batch:** an
  origin-visible claim comment. Before continuing, read the PR's comments
  (`gh pr view <n> --json comments`); take the **latest** comment matching
  the `tweak-claim:` pattern, using that comment's own `createdAt` (never
  `updatedAt`, which moves on unrelated PR activity) as the freshness
  signal against the shared recency window. A live foreign claim
  (different token, within the window) -> fail closed to minting a new
  branch. Free or stale -> post
  `gh pr comment <n> --body "tweak-claim:<session-token>"` and continue.
  **Release at ship:** post a `tweak-release:` comment - a **distinct
  pattern from `tweak-claim:`**, never `tweak-claim:released` - so an
  interrupted ship's release comment can never parse as a fresh foreign
  claim (or simply rely on the merge itself removing the PR from the
  open/draft discovery set).

### Draft-PR rationale and the un-draft corollary

The PR opens `--draft`. Both `gh pr merge --squash` and
`gh pr merge --squash --admin` on a draft PR exit 1 with
`GraphQL: Pull Request is still a draft (mergePullRequest)`; draft
enforcement is at the GraphQL mutation layer, upstream of `--admin`'s
bypass scope - so the standing auto-merge-on-CI-green instruction cannot
merge a tweak batch prematurely, and a non-draft open tweak PR would
falsely signal "ready for review" to a human reviewer. **Binding
corollary:** `gh pr ready <number>` MUST precede any merge attempt -
`--admin` never implicitly un-drafts a PR; a merge failing with
`GraphQL: Pull Request is still a draft` means "forgot to un-draft," not a
mystery to investigate.

### Ship-with-teardown

`gh pr ready <number>`, then publish the delivery record per
`content/references/delivery-record.md` and use its validated `published_sha`:
`gh pr merge <number> --squash --delete-branch --match-head-commit "$DELIVERY_PUBLISHED_SHA"`
(`--admin` where required). Post the `tweak-release:` comment (or rely on
the PR leaving the discovery set). **Teardown:** `--delete-branch` deletes
the branch the visibility worktree (if any - see below) has checked out,
so ship re-points or removes it:
`git -C <visibility-worktree> fetch origin && git -C <visibility-worktree> checkout $BASE_BRANCH && git -C <visibility-worktree> pull --ff-only`,
or retire it with `ds-retire-carrier` per §Carrier lifecycle by purpose.

### Operator visibility (recommendation, not machinery)

Optionally, `git worktree add` the `chore/tweak-<key>` branch under
`.agentic/worktrees/` (a feature worktree - path-prefix-classified
CONDUCTOR_CREATED, per `classify_entry` - retired at its completion
per §Carrier lifecycle by purpose), which a dev server can
point at,
fast-forwarded after each push - or simpler, pull the branch into the
main checkout between tweaks. **Created only after the PR is confirmed
`OPEN`** (`gh pr view <branch> --json state -q '.state'` returning the
literal `OPEN`) - the pushed-no-PR window is reap-`ELIGIBLE`, so creating
it earlier risks the reap removing it out from under the operator.
`AE_WORKTREE_REAP_DISABLE=1` suppresses the reap of that repo while a
visibility worktree is in active use - set it in the repo's
`.claude/settings.json` `env`, or start a session there with it set, so
sessions in other repos skip it too. Dev-server hot-reload against an
externally fast-forwarded checkout is a flagged environment assumption.
The visibility worktree (a branch checkout) never collides with
continuation engineers, which are always detached.

### Pillar 4 degradation path

All mechanics are `gh` invocations against a GitHub-backed remote.
**`gh` unavailable, unauthenticated, or a non-GitHub forge -> batching is
inert**: every Trivial change follows today's unbatched pipeline (commit,
push, PR, merge, pull, per change). **Narrower case: `gh` present but
under-scoped for PR comments** (a restricted token) - discovery and the
draft-PR mechanism still function (read + create/edit), but route (ii)'s
claiming falls back to fail-closed-to-new-branch when a comment-post
fails on permissions - degrading toward the already-accepted "extra
branch" cost, never toward blocking or a silent unclaimed continuation.

### Precedence rules

1. Explicit ship-language anywhere -> ships this turn.
2. Explicit urgent/escape-hatch language -> that request skips batching
   entirely.
3. Any Trivial-shaped request never triggers a ship.
4. A non-Trivial request alongside or after an open batch -> **marks the
   batch ready and merges asynchronously** while the non-Trivial spawn
   starts immediately (within seconds, not after the async merge
   completes). Disclosed costs: (i) an ordering gap - the non-Trivial
   branch will not contain the tweaks unless it rebases or they merge
   first; (ii) a base-move hazard - the tweak PR merging mid-flight moves
   the non-Trivial PR's base, requiring `gh pr update-branch --rebase`
   and a full required-checks re-run under strict checks (force-push is
   denied; the default merge-update form fails DCO). This is a disclosed
   cost, not a gate: a pre-spawn file-disjointness gate would need the
   non-Trivial unit's file set before it is spawned - the same
   pre-spawn-guess shape this design rejects elsewhere.
5. A pure question is never a trigger. A compound request ("why...? make
   it 1px") is evaluated on its change-request half only.

### Ship triggers

(a) explicit ship-language; (b) a new non-Trivial request (rule 4, async);
(c) an explicit end-of-session signal; (d) abrupt session end - **NOT**
shipped; the draft PR persists and is surfaced by rediscovery next
session (see §Session-start prune script below).

### Announcement wording (binding)

- Tweak-1 PR-open success: `Opened a draft PR for <what/file> (not ready
  to merge) - say "ship it" to mark it ready, or I'll do it when we move
  to unrelated work or you wrap the session.`
- Tweak-1 PR-open failure: `Committed and pushed <what/file>, but
  couldn't open the PR (<short reason>) - I'll retry automatically; say
  "ship it" to retry now.`
- Reuse (tweak 2+): **silent** - no announcement.
- Rediscovery (see §Session-start prune script below): `Picked up an open
  draft PR from a prior session: <title> (#<number>). Say "ship it" to
  mark it ready and merge, say "not now" and I won't ask again about this
  one, or it folds into the next related change.` An explicit decline
  writes `dismissed pr:<number>` to the tracker.

### Scope

Trivial tier only. The urgent-language escape hatch (precedence rule 2)
exits batching entirely. Theme/token/config/CI files are already excluded
from the Trivial tier by the classifier (§Trivial signals in
`content/sections/04-risk-classification.md`) and therefore never reach
this mechanism.

## Document work

The definition is in `content/rules/conventions.md` §Git Workflow. Both halves must hold: the repository is kept for documents, and the task writes only documents. Helper scripts kept beside the documents do not make it a software repository, but a change to one is code. Agent instructions are never documents: `AGENTS.md`, `CLAUDE.md` and their variants, skills, commands, prompts, and any file the project's instructions import or its configuration names as a fallback. A repository that also holds software is mixed and keeps the isolated route for every task. This applies with or without a remote, before the first commit, and in a folder without Git.

1. **Decide at classification**, from the folder listing and the project instructions, before any fetch, worktree or spawn. State it with the risk as `Document work doc-<id>: <files>`, where `<id>` is 4 hex characters minted once. Run no Git setup and ask no Git question.
2. **Record the starting state.** In the project folder, save `find . -type f -not -path './.git/*' -not -path './.agentic/*' -exec shasum {} + | sort -k 2` to a private `mktemp -d` folder. It covers files that already had edits, and folders without Git.
3. **One writer, at every tier.** Low only drops the Skeptic; the conductor still does not write the files itself. Spawn one general-purpose subagent without isolation (`general-purpose` on Claude Code; on Codex, a `worker` reserved with `--document`, `docs/codex-worker.md`). Name every file it may write, by absolute path. Give each file to one writer at a time. When a Skeptic will review, write an outcome rubric from the user's request, with each row typed `deterministic` or `judgment` (`content/references/planning-artifacts.md` §Brief template), and put it in both the writer's and the reviewer's brief.
4. **Existing files.** The writer works from the file on disk, including uncommitted edits. Before changing one it copies it to its own `mktemp -d` folder and returns that path. It makes targeted edits, never a whole-file rewrite, and touches no other file. Neither the writer nor the conductor runs `git stash`, `checkout`, `restore`, `reset`, `clean`, `add` or `commit`.
5. **Compare.** After the writer returns, run the command from item 2 again and `diff` the two lists. Report any changed file that was not named, and do not revert it: it may be the user's own edit.
6. **Review.** Risk tier is unchanged: a research note or deck is Elevated. Its route is the one the active profile gives (`content/sections/04-risk-classification.md` §Elevated routes). On the full route, which `strict` always takes, the plan is reviewed before the writer is reserved or spawned. On either route a fresh Skeptic reviews the finished files with the document brief of `content/commands/ds-skeptic.md`, plus a check of cited sources. Field 6 is `doc-<id> | <files>` and names the saved copy of each file that existed before. A fix goes to a new writer under these same rules.
7. **Deliver.** The files are already in place. Leave them uncommitted and say where they are. Commit, push or open a PR only when the operator or the project's instructions ask for it.

If a file outside the list or any code turns out to be needed, the writer stops and the conductor reclassifies the task.

## Repositories without a remote

This covers code and every other isolated task when `git remote` prints nothing. A remote with another name is not this case.

- **Base:** the declared `BASE_BRANCH`, else the branch checked out in the primary checkout, also when resolved from a linked worktree. Leftover branches named `develop` or `main` do not count. If the declared branch does not exist, or no branch is checked out, stop and report it. The worktree branches from the base and the diff is reviewed against it. The worker does not see uncommitted edits; name any that matter in the brief.
- **Fix passes:** a new worker continues the unmerged local branch, in its worktree or in a new worktree on that branch, with no fetch or push. This replaces the `origin` steps of "Fix passes" (`content/sections/02-delegation.md`) and §Round-N rework mechanic. Git allows a branch in one worktree only, so before using a new one, retire the old one or run `git checkout --detach` in it. On Codex, reserve with `--ticket-branch <branch>`.
- Without a commit, or without Git, an isolated worker cannot start. Report that and stop; creating the repository or its first commit is the operator's decision.
- `/ds-implement-ticket` delivers by PR and still needs a remote.

**Deliver without a remote.** When `git remote` prints nothing and the branch has passed every check its risk tier requires, run exactly this in the primary checkout, with the base branch checked out:

`git merge --ff-only --no-autostash --no-overwrite-ignore <branch>`

Keep both `--no-` flags: without them Git can replace an ignored local file or stash local edits. The merge is the delivery; there is no PR, and only committed files are delivered. If Git refuses, it has changed nothing. Never stash, commit, move or discard a local file to make it pass. If the base moved, send a fix pass in a new worktree from the new base that cherry-picks the branch's commits. If a local file is in the way, or another branch is checked out, leave the branch and report its name, the reason and the merge command.

## Session-start prune script

Run at session start (conductor preflight) - ONCE per session, not before every subagent spawn:

```bash
# Run at session start (conductor preflight):
git fetch origin
# Unlock any locked entry whose directory is already gone, so prune can actually clear
# the stale admin metadata - a locked-but-dir-missing entry is NOT cleared by a bare
# `git worktree prune`:
git worktree list --porcelain | awk '
  /^worktree /{p=$2; locked=0}
  /^locked/{locked=1}
  /^$/{if (p && locked) print p; p=""}
' | while read -r p; do
  [ -d "$p" ] || git worktree unlock "$p" 2>/dev/null || true
done
git worktree prune
# Worktree reap: not run here. On Claude Code, hooks/session-start-wrap.sh
# launches it at SessionStart for this repo and every other repo with a log in
# ~/.agentic/worktree-reap/ (detached, at most once per 6 h per repo, logged to
# ~/.agentic/worktree-reap/<repo>-<sha1(root)[:8]>.log, suppressed per repo by
# AE_WORKTREE_REAP_DISABLE=1); other harnesses: run /ds-cleanup-worktrees on
# demand - see the paragraph below this block.
# Base branch (BASE_BRANCH) is NOT resolved here - the conductor preflight resolves it; see content/rules/conventions.md, "Base branch resolution".
# Local branch prune (four-layer subsumption predicate - ancestry, squash-patch
# equivalence, tip-subsumption, content-on-main; see §Branch prune below) runs
# here via bin/ds-branch-prune (DS-153), covering worktree-agent-* branches
# and every other stale local branch in one pass. PATH-guarded, non-blocking
# on any exit - absence must not mean no pruning at all this session:
if command -v ds-branch-prune >/dev/null 2>&1; then
  ds-branch-prune
else
  echo "WARNING: ds-branch-prune not found on PATH - re-run your harness's DinoStack install script (<repo>/.claude/install.sh for Claude Code, the equivalent script under your adapter directory otherwise) to wire bin/ onto PATH. Local branch prune skipped this session." >&2
fi
```

**The SessionStart worktree sweep (Claude Code only).** Other harnesses have no automatic sweep - run `/ds-cleanup-worktrees` on demand. On Claude Code, `hooks/session-start-wrap.sh` launches `bin/ds-cleanup-worktrees --repo <main-checkout root> --min-age-hours 24` - the tool's full evidence-gated disposition (lock, self, live process cwd, age floor, activity liveness, dirty/protected-content gates, then branch evidence; see "The unproven class" below and the tool's own docstring) - when the session is not a compaction, `AE_WORKTREE_REAP_DISABLE` is unset, the repo has at least one non-root worktree, and the repo's log `~/.agentic/worktree-reap/<repo-basename>-<sha1(root)[:8]>.log` is absent or older than 6 h. The launch is detached with every file descriptor redirected (stdin from `/dev/null`, output appended to that log under a `=== reap <UTC> pid <pid> root <path> ===` header), so the hook never waits on it; the log's mtime is the rate-limit stamp. `--min-age-hours 24` is pinned DELIBERATELY (DS-245): the age floor is off unless supplied, and no operator watches this run - removing the flag widens what an unattended, destructive pass removes. The root is the MAIN checkout (from `git rev-parse --git-common-dir`), not the worktree a session starts in; the tool's SELF and live-cwd gates keep that worktree. Every removal first saves the worktree's eligible Git-ignored files (see "The unproven class" below). This reverses PR #707's "passive triggers only report" rule for this one call site (operator decision, 2026-10-30); the `--count-only` nudge in the same hook still only reports.

**The sweep is machine-wide; the opt-out is per repo.** The same hook also sweeps every OTHER repo that has a log in `~/.agentic/worktree-reap/` (line 1 of each log names its main checkout), with the same `--min-age-hours 24` and the same 6 h log-mtime rate limit, so a repo nobody reopens is still swept. A repo with no non-root worktree gets a log too (a `=== register ... ===` header), so it is found once it has worktrees. A session in any repo can therefore sweep another, so `AE_WORKTREE_REAP_DISABLE` works per repo rather than per session: a session started with it set writes `<log-stem>.reap-disabled` next to that repo's log and launches nothing, the repo's next session without it deletes the marker, and setting it in the repo's `.claude/settings.json` or `settings.local.json` `env` opts the repo out from every session (a settings file that fails to parse also opts it out). A repo is skipped when its root is gone or no longer a main checkout. Each stale repo is claimed with an exclusive create of `<log-stem>.claim.<epoch/21600>`, so at most one session's cross-repo sweep handles it per 6 h window; claims older than 12 h are pruned. The repo's own in-repo sweep takes no claim, so it can still overlap a cross-repo sweep of the same repo within the narrow window between one run's log-age check and the other's header append, as two in-repo sessions already can.

**Residual, named not fixed: sweep/branch-prune concurrency.** The sweep runs detached while `ds-branch-prune` in the preflight above may run at the same time. Git ref/index lock contention (`.git/index.lock`, a stale `.git/refs/...` lock) can make either transiently fail; both soft-fail by design (the sweep's errors go to its log, and `ds-branch-prune` is PATH-guarded and non-blocking on any exit per the comment above), so contention cannot corrupt state, only silently skip a removal or a prune for that one run - recoverable on the next invocation. A subtler case: the sweep can remove a worktree mid-pass while `ds-branch-prune`'s subsumption predicate is still evaluating branches, changing which branches it is willing to delete out from under it (a branch whose only checked-out worktree existed at the START of the branch-prune run may be gone by the time it reaches that branch). There is no data-loss path either way - removal on both sides is always evidence-gated, and `ds-branch-prune`'s own ledger records every deletion.

**Tweak-PR rediscovery.** Runs in the same preflight, modeled on the
skill-candidate sweep's `open`/`dismissed` idiom
(`content/rules/conventions.md` §Session Context and Memory,
skill-candidate sweep) - co-located here rather than restated there
because both are worktree/branch lifecycle facts, not session-context
facts: `gh pr list --state open --json headRefName,number,title,isDraft`
filtered to `chore/tweak-*`, plus the bounded backstop (see §Implicit
Trivial batching: open the PR at first push above), diffed against the
session-scoped, gitignored tracker `.agentic/.tweak-pr-surfaced`
(`<session_id> pr:<number>` - announced this session;
`<session_id> branch:<name>` - create-failure backstop record;
`dismissed pr:<number>` - permanent cross-session suppression on an
explicit operator decline). Lookup order: `dismissed` -> permanently
suppressed; else a current-session line -> suppressed this session; else
announce once (the Rediscovery wording in §Implicit Trivial batching
above) and append. Entries whose PR is no longer open are pruned each
preflight, keeping the tracker bounded. **Pagination is explicitly
waived here**, unlike the meta-divergence and skill-candidate sweeps: the
donor set (`gh pr list --state open`, filtered to one narrow branch
prefix) is inherently small and remote-bounded, not a locally-growing log
file, so there is no vicious-loop risk to defend against.

## Ad-hoc (non-`/ds-implement-ticket`) worktree cleanup obligation

Outside `/ds-implement-ticket` there is no Phase 8. The conductor applies §Carrier lifecycle by purpose at each ad-hoc spawn's completion.

**Round-N rework coverage.** The Round-N rework mechanic above already establishes that rework rounds reuse the SAME branch (each fix pass retires the prior round's worktree first) rather than creating a fresh `-rN` sibling each round - this is what makes `-rN` proliferation a legacy failure mode rather than a live one. When a round is genuinely SUPERSEDED (a wholesale approach replacement per `content/rules/conventions.md` §Git Workflow's rework-vs-superseding test, not a same-approach fix), the superseded round's worktree is now abandoned and is complete at that moment: retire or hold it - the close+rebase step that supersedes it is exactly the natural completion point this obligation attaches to, not a "later" pass.

**Backstop, not a substitute:** the session-start prune script, `bin/ds-branch-prune`, and `bin/ds-cleanup-worktrees` (invoked directly, via `/ds-cleanup-worktrees`, surfaced by the `ds-base-sync` advisory note and the SessionStart worktree-count nudge, or launched by the SessionStart hook (detached, per §Session-start prune script, so it never blocks), a fourth trigger path - see their own docs) all remain in place specifically because this obligation is process discipline, not a structural guarantee - a crashed session, an interrupted spawn, or a conductor that simply forgets still needs a backstop that eventually reclaims the worktree without relying on the obligation having been honored.

**A directory git has forgotten is outside every backstop above.** Each of those paths starts from `git worktree list`, so a directory under `.claude/worktrees/`/`.agentic/worktrees/` that git no longer has a registration for - the residue of a `git worktree remove` that unregistered it without deleting it, or of an administrative prune - is never classified, never gated, and never reclaimed by any of them. `bin/ds-cleanup-worktrees` now REPORTS these (a `NOTE:` with the count on every run, the paths under `--explain`) so they at least stop being invisible. It does not remove them and prints no removal command, deliberately: disposition is a human decision per path, and a report that cannot destroy anything is the right shape for a predicate whose descent logic is newer than the gates around it. Detection is depth-agnostic - this repo's own `.agentic/worktrees/<branch-name>` convention nests one level deeper for `feature/`, `fix/`, and `chore/` prefixes, so a shallow scan would name the PARENT of a live worktree.

Implicit Trivial batching (§Implicit Trivial batching: open the PR at
first push above) needs no special case here: each continuation spawn is
an ordinary Trivial engineer running in its own harness isolation
worktree, so the completion event in §Carrier lifecycle by purpose
already covers it - there is no second worktree to separately account
for. A crash before push instead leaves the `SKIP_UNREFERENCED_COMMIT`
residual documented below.

## The unproven class, and archiving it (`--archive-unproven`)

Even with every prior gate passing (unlocked, not self, no live process cwd inside, idle past the activity window, clean, not protected-content), `bin/ds-cleanup-worktrees` still refuses to remove a worktree whose branch carries real, unmerged commits that were never pushed anywhere and have no matching PR - `disposition_for` correctly reports `SKIP_UNPROVEN` rather than guessing. A squash-merged branch is not in this class: `content_subsumption` resolves it when `bin/ds-branch-prune`'s `subsumption_layer` or the `git cherry` rule proves its content is on the base and its PR query answered MERGED, CLOSED or NONE (see `content/commands/ds-cleanup-worktrees.md`). Measured against this repo's own live checkout, this is the dominant remaining blocker once the `.agentic/`-content correction landed: `skipped-protected-content` dropped to 0, but `removed` stayed 0, because most of the remaining worktrees carry exactly this class of branch (default-named `worktree-agent-<id>` branches and legacy `ds-round8`..`ds-round12` rework branches). Left alone by this predicate, `SKIP_UNPROVEN` worktrees do not resolve on their own. **This is now qualified, not absolute (DS-196):** a `SKIP_UNPROVEN` branch that has since been pushed to `origin` and reached a resolved (non-open) PR state can resolve via the separate `origin_reachable` evidence source, which is LENIENT-only and evaluated after `pr_state` - `SKIP_UNPROVEN` itself, produced by the STRICT branch-deletion path, is untouched by this; only the worktree-removal path gains the new resolution route. A branch that is genuinely unpushed, with no PR, resolves only when `content_subsumption` proves its content is already on the base (the squash-merged case above); otherwise it never resolves.

**`SKIP_RECENT_ACTIVITY` masking note:** the file-activity liveness gate (`--activity-window-hours`, default 3.0) is checked after the lock, self and age gates and before the dirty check, so a worktree that is BOTH recently active AND dirty reports only `SKIP_RECENT_ACTIVITY` in a plain run - the dirty fact is still true but not the reported reason. A locked worktree now always reports `SKIP_LOCKED` (DS-245 moved the lock gate ahead of self, age and activity), so it can no longer be masked by this gate or by the age floor. This is the same masking class as the pre-existing `SKIP_TOO_YOUNG` age-floor gate; `--explain` surfaces the full evidence for a given entry regardless of which single-reason bucket it lands in.

This repo already solved the identical problem for BRANCHES: a 2026-08-11 manual one-off operator sweep (DS-153) archived 75 branches its own four-layer subsumption predicate could not prove into one verified `git bundle` (`.agentic/branch-archive/`) before deleting them, rather than leaving them unresolved forever - `bin/ds-branch-prune` itself does not call `git bundle`. `bin/ds-cleanup-worktrees --archive-unproven` extends that exact pattern to WORKTREES - OPT-IN, never the default:

1. For each `SKIP_UNPROVEN` entry on the archive whitelist (`SKIP_NOT_PUSHED`, `SKIP_AMBIGUOUS_NO_PR`, and a detached HEAD on no ref, `SKIP_UNREFERENCED_COMMIT`), `git bundle create` writes `~/.agentic/worktree-archive/<repo>/<dir>__<branch>__<sha12>.bundle` - outside the repo, so the archive survives the checkout - capturing the branch (or, for a detached worktree, `HEAD`). The bundle excludes every commit already reachable from an origin base branch present locally (`origin/HEAD`'s target, `origin/main`, `origin/master`, `origin/develop`, `origin/development`, and the resolved base when it is an `origin/*` ref): a prerequisite bundle carrying only the commits no origin base branch holds. A full-history bundle is produced instead, with a NOTE on stderr, when no origin base branch exists locally, the tip shares no history with them, or a concurrent `git fetch` advanced one past the tip between the pre-create measurement and the bundle creation (a TOCTOU race - retried once without exclusion rather than left stuck).
2. The bundle is VERIFIED with `git bundle verify`, and `git bundle list-heads` must record the tip it was asked for, BEFORE any removal - a create failure, a missing/empty bundle, or a failed check leaves the entry `SKIP_UNPROVEN`, worktree untouched, same discipline as the telemetry-salvage guard: a failed archive must never become a silent deletion of the only copy of unproven work.
3. Only then is the worktree removed - and ONLY the worktree, after the ignored-file archive below. `bin/ds-cleanup-worktrees` never deletes the branch itself; the archived branch's own local ref remains `bin/ds-branch-prune`'s responsibility to resolve, same as every other branch in this repo.
4. The exact restore command is printed, braced per this repo's own documented zsh refspec gotcha: `git fetch <bundle> "refs/heads/${BRANCH}:refs/heads/${BRANCH}"`, or `git fetch <bundle> "HEAD:refs/heads/restored-<dir>"` for a detached worktree. For a compact bundle, the printed line also carries a parenthetical: restoring it requires the commit `git bundle` actually recorded as the bundle's prerequisite - the boundary/fork-point commit between the branch and the excluded base at archive time, which is NOT necessarily the base ref's own tip (measured: base at tip `8afc5cf` recorded a prerequisite of `b3e48266`) - to still be present in this repo's object store. `git bundle verify` at archive time only proves that commit exists locally right now, not permanently - a later force-push/rewrite-and-gc of the base branch could still invalidate an already-archived compact bundle. A full-history bundle (no exclusion applied) has no such dependency and is self-contained.
5. **An explicit `--base` is never compacted against unless it resolves to the same commit auto-resolution would have picked (round-N, DS-191 MAJOR-2 fix).** `resolve_base_branch` returns an explicit `--base` unvalidated - nothing constrains it to a durable ref, so compacting against an arbitrary caller-supplied ref (e.g. a feature branch later deleted and gc'd) would create a bundle whose sole prerequisite can vanish, making the archive permanently unrestorable. Such a `--base` is left out of the exclusion set; the origin base branches above still apply.
6. Each removal that left an archive (a bundle or an ignored-file archive) appends a row to `~/.agentic/worktree-archive/<repo>/MANIFEST.tsv`: time, worktree path, branch (or `DETACHED`), commit, bundle, size, ignored-file archive, and `prereq=<refs>; <restore command>`.

**Ignored-file archive (every removal path).** Before ANY removal - the plain REMOVE pass (including the SessionStart sweep), `--archive-unproven`, and `bin/ds-retire-carrier` - the tool saves the worktree's gitignored files to `~/.agentic/worktree-archive/<repo>/<dir>__<branch>__<sha12>.ignored.tgz`, leaving out regenerable build output, dependency trees and caches (`node_modules`, `build`, `dist`, `.next`, `.venv`, `__pycache__`, `target`, `coverage`, `.cache`, and tool caches). Projects can also set `worktree_archive_exclude_paths` in the primary checkout's `.agentic/config.json` to omit reproducible ignored paths such as `["backend/src/generated/", "admin/src/generated/"]`. Entries match literal checkout-relative paths and their descendants. This option preserves protected files and protected directory contents, including under collapsed Git ignore entries, and leaves removal eligibility and existing archives unchanged. See `docs/configuration-reference.md` for validation and lookup rules. The archive is re-read and every member checked; if listing, writing or checking fails, that removal is skipped and reported (`SKIP_PROTECTED_CONTENT` with an `ignored-archive-failed:` offender; a hold for `ds-retire-carrier`). A worktree with no such files writes no archive. Gitignored content that is not protected (for example an untracked `evals/` tree) would otherwise be deleted with the worktree.

`~/.agentic/worktree-archive/` grows unbounded, exactly like `.agentic/branch-archive/` before it - pruning it is the operator's own responsibility, not something either tool does automatically. Without `--archive-unproven`, `SKIP_UNPROVEN` entries are reported and never touched - this is unchanged default behavior. See `bin/ds-cleanup-worktrees`'s own module docstring ("Archiving unproven branches") for the full mechanism.
`--archive-unproven` implies the 24h age fallback when `--min-age-hours` is not supplied alongside it (DS-245, `_resolve_min_age_hours`): unlike a plain sweep, this path removes an entry that no gate cleared - its branch evidence is unresolved by construction - so the floor is doing work no other gate does there, and the flag is unattended by its nature. Pass `--min-age-hours 0` explicitly to override it. Not every non-`ELIGIBLE` branch-evidence outcome lands in `SKIP_UNPROVEN`, and `--archive-unproven` only ever considers entries that do. A worktree whose `gh pr list` query genuinely FAILED for that one branch (rate limit, auth hiccup, network blip - `gh` itself remains available) resolves to its own `SKIP_PR_QUERY_ERROR` outcome instead, on every run mode, not only under `--archive-unproven` - a query failure is a distinct fact from "no PR exists" and treating it as absence would let a worktree behind a live OPEN PR be silently archived (or, on the lenient MERGED-is-sufficient worktree-removal path, removed outright with no flags at all). See `bin/ds-cleanup-worktrees`'s own module docstring, Removal predicate gate 10, for the full mechanism.

## `SKIP_UNREFERENCED_COMMIT`: a distinct detached-HEAD-commit class

The route into this disposition (§Implicit Trivial batching: open the PR
at first push above) is a detached HARNESS ENGINEER WORKTREE that crashed
before its push - no nested worktree, just the engineer's own
`.claude/worktrees/agent-<id>` left with `git symbolic-ref -q HEAD`
failing and possibly an uncommitted-nowhere-else commit sitting on top.
That leftover is a distinct disposition from `SKIP_UNPROVEN` above - it
is not a checked-out branch with unproven ancestry, it is a **detached
HEAD**. `disposition_for` reports it as `SKIP_UNREFERENCED_COMMIT`,
refused by the same work-preserving discipline as `SKIP_UNPROVEN`. **A
leftover reaches this disposition only when `head_reachable` fails** - no
local branch or `origin/*` ref contains its HEAD (see §Crash paths
above), so this worktree may hold the sole copy of the work. A checkout
held while detached keeps its ref-held commits on hold-time pins
(§Carrier lifecycle by purpose), so deleting its branch afterwards does not
send it here; one first held or swept after its branch is gone still
lands here. Auto-deleting an entry in this disposition is never
acceptable; the one removal path is the operator-invoked `--archive-unproven`,
which bundles that HEAD first (§The unproven class above).

**Manual recovery/discard procedure:**

0. **Triage first - check whether the work is already safe:**
   `git -C <path> branch -r --contains "$(git -C <path> rev-parse HEAD)"`.
   Nonempty output means the commit already reached `origin` on some ref -
   nothing is at risk, and step 3 (`ds-retire-carrier`) alone is
   sufficient; skip step 2. Empty output means this worktree is the sole
   copy - continue through steps 1-3 in full.
1. Inspect the committed tip: `git -C <path> log -1`.
2. Recover the work either by pushing it to its intended destination from
   inside the worktree - `git -C <path> push origin "HEAD:refs/heads/<intended-branch>"`
   (braced variables, explicit refspec - the same binding constraint as
   the routine push in §Implicit Trivial batching above) - or by
   cherry-picking the commit onto wherever it belongs.
3. **Retire via `ds-retire-carrier <path>`** (after inspection,
   `ds-retire-carrier --pin <path>` keeps a still-unpushed tip on a
   `carrier-pin/*` branch), or record a hold - never `--force`. A hold
   naming uncommitted changes means there is work that step 1's `log -1`
   inspection structurally cannot show (a detached HEAD's committed tip
   says nothing about the working tree on top of it); inspect
   `git -C <path> status --porcelain` and `git -C <path> diff`, then
   commit, copy out or delete that content and re-run.

**Note - this is the harness's own isolation worktree, unlike the
now-deleted nested-worktree design, so the §Guardrail: never
force-override the harness lock rule above applies directly here, not as
an unrelated aside.** If `ds-retire-carrier` instead holds citing the
lock, that is a DIFFERENT hold from the uncommitted-content one in step
3 - do not unlock or force-remove it; follow §Isolation worktree cleanup
commands above ("that is expected and safe... NEVER a signal to unlock or
force-remove") and re-run once the lock is released.

### Advisory: sharing node_modules across worktrees (pnpm)

For JS/Web-UI projects using a worktree-per-feature workflow, per-worktree `node_modules` is the dominant raw-disk driver - roughly 2G per worktree is typical, and that cost multiplies by every open worktree. npm and yarn both install a full independent copy of `node_modules` per worktree, so disk usage scales linearly with worktree count.

pnpm avoids this by installing from a single machine-wide content-addressable store and linking (hard links) each worktree's `node_modules` from it, so N worktrees cost roughly one full copy plus cheap links rather than N full copies.

Migrating an existing project to pnpm (`pnpm import` from an existing lockfile, or simply switching the install command) is a per-project decision and is out of DinoStack's scope to automate - this is advisory only, not an enforced or default behavior. Nothing in the worktree cleanup or prune tooling assumes or requires pnpm.

## Cross-repo mode: `--multi-repo` and `--report`

`bin/ds-cleanup-worktrees --multi-repo` extends every gate and mechanism documented above (locked/self/age-fallback/activity/dirty/protected-content, `SKIP_UNPROVEN`, `--archive-unproven`) to sweep several repos in one call, sequentially, each resolving its OWN base independently (`--base` combined with `--multi-repo` is a usage error - a single global base would silently leak one repo's base into every other repo's evaluation). `--multi-repo --report` (with or without `--count-only`) is the read-only, ranked cross-repo visibility companion - "which project is worst" - and is the recommended first step before a multi-repo sweep; see `content/commands/ds-cleanup-worktrees.md` for the full flag reference and the two cost tiers. The standalone `bin/ds-reap-all` subprocess-per-repo sweep wrapper has been retired - this in-process mode is the sole cross-repo mechanism.

## Guardrail: never force-override the harness lock

No cleanup or prune path in this document may call `git worktree remove -f -f` (double force, which overrides a lock). `git worktree unlock` may be used ONLY on a worktree whose directory is already gone - at that point there is nothing left to protect (this is exactly what the isolation-cleanup and session-start-prune steps do to reclaim a stale locked admin entry). Never unlock, or double-force-remove, a worktree whose directory still exists: the harness's lock is load-bearing cross-session protection - overriding it reintroduces exactly the mid-task-deletion risk. No path in this document currently does this; the note is a guardrail against future regression.

## Agent-spawned process lifetime ownership

Nothing an agent launches is bounded by that agent's run. A background process booted with a trailing `&` - qa-engineer's dev-server boot pattern, engineer's runtime smoke test, any ad-hoc verification - reparents to pid 1 (launchd) when the tool call that started it returns, and is still running after that call and after the agent's run ends. Measured directly against this repo's own documented boot pattern. The same holds for a browser an agent launches (the `chrome-devtools` MCP's Chrome, an `agent-browser` session's Chrome): its parent is not the agent that started it, and no harness closes it when the agent exits.

Closing what you spawned is therefore the spawning agent's responsibility: the harness does not supply it, and the one backstop below covers only part of it. Two consequences:

- **A dev server is not automatically reaped.** Nothing in this repo targets one, and no discriminator separates an agent's server from the operator's own server on the same port, so a wrong guess would kill the operator's process. The spawning agent kills what it booted, by the pid it recorded at launch; a kill by port is a fallback only when that pid is gone, and only for the port its own server bound.
- **A browser is closed at the agent's exit in one case only.** On Claude Code with DinoStack installed, `hooks/reap-agent-browsers.py` closes an `agent-browser` session an agent opened by name when that subagent stops with no background work of its own still in flight, or when the main session ends, provided the session's daemon started during that agent's own `open`. The same run ends orphaned automation Chrome on a temp agent-browser or Playwright profile, plus headless orphans on a temp profile the project names in `browser_profile_markers` (`docs/configuration-reference.md`). A subagent resumed after that stop gets a fresh browser on its next command for that session, with no cookies, auth state or navigation position. This is a backstop, not a substitute: it misses a session opened through an unparsed wrapper or a script file, the `default` session, every harness other than Claude Code, and the `chrome-devtools` MCP's Chrome, which nothing closes at the agent's exit. So close what you opened, and otherwise treat a browser session as still open until that agent, the tool that owns it, the reaper, or the session's own idle timeout closes it: an `agent-browser` CLI daemon shuts itself and its browser down once `AGENT_BROWSER_IDLE_TIMEOUT_MS` has passed with no command, when that variable is set (this repo's installer offers 10 minutes). That bounds a leftover daemon; it does not end the agent's obligation to close one, and a daemon already running when the variable was written does not see it.

Two rules make closing possible:

- **Record the pid at launch.** Save `$!` in the same Bash call that starts a background process, and kill that pid at teardown. Before killing, confirm it is still your process (`ps -p <pid> -o command=` matches what you launched); if not, do not kill it. A name pattern (`pkill -f`) can match a process you did not start. A launcher that forks its server (`npm run dev`) leaves the child running when only the recorded pid dies, so kill its children first (`pkill -P <pid>`, then `kill <pid>`).
- **Close each chrome-devtools page you created.** Every `new_page` you call gets a matching `close_page` before you return. Never close a page you did not open: the operator and other agents share that Chrome, and its pages are theirs.

Treat "restarted and verified" from an agent as a claim about the moment it was verified, never as a promise of availability afterward: the process does survive the run, and closing it stays the booting agent's job.

## Standing authorizations

These are authorized once, for every session, and are never an operator choice:

- Deleting a local branch that `bin/ds-branch-prune`'s four-layer subsumption
  predicate (§Branch prune below) proves DELETE-eligible - ancestry, squash-
  patch equivalence, tip-subsumption, or content-on-main, first match wins.
  Absence of proof is always a skip; a bare "a PR merged" signal is never
  sufficient on its own (see the predicate's terminal `SKIP_PR_MERGED_UNPROVEN`
  outcome in §Branch prune below).
- Deleting the corresponding remote branch as part of `gh pr merge --delete-branch`.
- Removing an isolation or feature worktree per §Isolation worktree cleanup
  commands / §Feature worktree cleanup commands above.
- Running the session-start worktree prune, branch prune, and `git fetch --prune`.
  Note: `git fetch --prune` removes stale remote-tracking refs, and origin-
  reachability evidence (see §Session-start prune script above) depends on those
  refs surviving locally - as `fetch.prune` runs, coverage for this evidence
  source shrinks toward pre-DS-196 behavior (fail-closed, no data loss), not
  silently wrong; this is a consequence of an already-standing authorization,
  not a hypothetical.
- Running the automatic SessionStart worktree sweep (`bin/ds-cleanup-worktrees`,
  launched by `hooks/session-start-wrap.sh`, see §Session-start prune script
  above) against worktrees other than the current session's own, in this
  repo and in every other repo with a log in `~/.agentic/worktree-reap/` -
  suppressible per repo via `AE_WORKTREE_REAP_DISABLE=1`. Every gate re-evaluates
  fresh git/filesystem state on each run, so a later run cannot remove
  anything a fresh run would not independently judge safe at that moment -
  a worktree that became active in the interim is re-protected by the
  activity gate. **Residual, named not fixed:** a live session's own or a
  second live session's clean, pushed, idle-past-window worktree (including
  a session's own non-cwd feature worktree, since `SKIP_SELF` and
  `SKIP_LIVE_CWD` only protect a worktree some live process has as its cwd)
  can be reaped out from under it by a sweep another session starts. No commits are ever lost
  (removal is worktree-only, evidence-gated); the activity window is the
  deliberate defense; no cross-session-branch-skip gate is added, since the
  tool has no visibility into other sessions' branches beyond the locked
  flag.
- Permanently deleting only verified disposable scratch this session created outside Git working trees, after last use. Follow `conventions.md` §Temp-file ownership for private directories, separate inventory and literal-path `unlink` and `rmdir` operations. Never use Trash or recursive deletion.

The boundary is unchanged and is not restated here - see §Guardrail: never
force-override the harness lock above and the Safe boundary paragraph in
§Branch prune below.

These authorizations are methodology-owned and not project-overridable,
consistent with §Project-override policy below, and are the durable-authorization
form which **satisfies** a harness confirm-first carve-out rather than overriding
it - a harness default of "confirm first unless durably authorized" is met on its
own terms by this section, not superseded by it.

Parent clause: `content/sections/02-delegation.md` §Standing authorizations.

## Branch prune (stale local branches)

Run at session start alongside the session-start prune script, via
`bin/ds-branch-prune` (DS-153) - never inline shell. The script proves, for
each local branch, that its tip's content is subsumed by the RESOLVED base
branch via a four-layer, first-match-wins predicate (ancestry, squash-patch equivalence,
tip-subsumption, content-on-main); absence of proof is always a skip, never
a force-delete. See the script's own module docstring (`bin/ds-branch-prune`)
and `.agentic/ds-153-plan.md` (DS-153) for the full normative predicate.

Every branch's outcome additionally routes through
`disposition_for_orphan_branch()` (`bin/tests/worktree_model.py`) so this
script and every other branch-deletion caller share one normative
ELIGIBLE/`SKIP_CARRIER_PIN`/`SKIP_PR_MERGED_UNPROVEN` definition rather than
two representations that can silently disagree - see that module's docstring. A bare
`pr_state == "MERGED"` alone is never sufficient: reaching the PR-state check
means ancestry and content-subsumption were both already inconclusive, so
`disposition_for_orphan_branch` resolves it to the terminal
`SKIP_PR_MERGED_UNPROVEN`, not `ELIGIBLE`.

**Carrier pins.** A `carrier-pin/*` branch resolves `SKIP_CARRIER_PIN`
unless the base contains its exact commit (L1); L2-L4 never run for it,
because a squash-equivalent patch on the base does not keep the pinned
commit ID reachable. Pins written by the sweep, by `--pin` and at hold time
are treated alike, so they accumulate until released. Release one by hand
only after verifying an independent exact ref
(`git for-each-ref --contains <sha>`), a verified bundle covering the
commit, or an operator decision to drop it, then `git branch -D <pin>`.

```bash
if command -v ds-branch-prune >/dev/null 2>&1; then
  ds-branch-prune
else
  echo "WARNING: ds-branch-prune not found on PATH - re-run your harness's DinoStack install script (<repo>/.claude/install.sh for Claude Code, the equivalent script under your adapter directory otherwise) to wire bin/ onto PATH. Local branch prune skipped this session." >&2
fi
```

Pass `--explain` for a per-branch reason list, `--dry-run` to compute and
report without deleting anything, or `--no-gh` to force the degraded mode.
Degraded means NO merged-PR window was obtained at all - `--no-gh`, `gh`
absent or unauthenticated, an unresolvable repository slug, or the very
first page failing - so only ancestry and content-on-main evidence (L1/L4)
remains, the run's `mode=` field gains a `degraded (gh unavailable)` part,
and a NOTE naming that degradation is printed. `mode=` composes every axis
that held rather than reporting one of them, so that part appears alongside
any other (a degraded `--dry-run` reads `mode=degraded (gh unavailable),
dry-run`); read the field for the presence of the part, not as a whole
string. A PARTIAL window is a distinct, weaker state: when pagination
retrieves some pages and then cannot prove the window complete (a mid-run
API error, a `totalCount` mismatch, a GraphQL `errors` array, a per-call or
whole-fetch timeout, or exhausting the page bound), the rows already
fetched are RETAINED, L2/L3 stay live against them, and the run prints an
incompleteness NOTE instead. Incompleteness is not a degradation and
contributes NO part to `mode=`, so an otherwise-plain run still reads
`mode=live` (an incomplete `--dry-run` reads `mode=dry-run`); the two NOTE
lines are separate.

Both states share the one guarantee that matters: either can only delete
FEWER branches than a fully-proven run, never more. The operative cause is
candidate ABSENCE, not any `pr_state` value. L2 and L3 each iterate the
merged-PR candidates matched to the branch, so a branch whose row is
missing from a short or absent window has no candidate for either layer to
fire on; it can then only be proven by L1/L4, which read local history
alone and are window-independent, and otherwise falls through to
`SKIP_UNPROVEN`. A smaller window therefore starves evidence layers rather
than fabricating them.

Recording `pr_state=not_checked` rather than the affirmative `NONE` in that
situation is a separate, contract-correctness measure: it withholds a "no
merged PR exists for this branch" claim the tool has just finished proving
it could not enumerate. On the strict branch-deletion path that downgrade
is currently INERT - `_check_pr_state_strict` treats `not_checked` and
`NONE` alike as inconclusive, and `origin_reachable`, the only gate that
reads the distinction, is absent from the `MERGE_EVIDENCE_ORDER` tuple
`disposition_for_orphan_branch` uses. It is kept anyway, precisely so the
guarantee above never comes to depend on that coincidence of the present
gates. Do not remove the candidate-absence handling on the strength of this
downgrade: candidate absence is what actually holds the guarantee up.
Either way, the run always names the condition rather than staying silent.

**Safe boundary:** a branch the predicate cannot prove subsumed resolves to
`SKIP_UNPROVEN` - reported, never force-deleted. This includes a branch
whose only evidence is "a PR merged": that proves the PR merged, not that
THIS local tip's content is on the resolved base - precisely the predicate
this script was built to eliminate (see the plan's Core decision). An
UNRESOLVABLE base is the same safe boundary one level up: the run prints
`base=unresolved mode=skipped ... branches=0 deletions=0 skips=0` (the
`mode=` field composes every axis that held, so a `--dry-run` or degraded
run stays distinguishable there), deletes nothing,
writes no ledger entry, and exits 0.

**Base resolution: this script resolves its own base.** The session-start
call site above still passes no `--base`, but that no longer means
`origin/main` is assumed. `bin/ds-branch-prune` calls the same shared
`resolve_base_branch` (`bin/_lib.py`) that `bin/ds-cleanup-worktrees` uses -
an `AGENTS.md` `BASE_BRANCH:` declaration (authoritative), then
`refs/remotes/origin/HEAD`, then a local `develop`, then a local
`development`, then `main` falling back to `master` - and prints the
resolved value in its summary line on every run. Until that landed it
hardcoded `origin/main`, so on a repo whose integration branch is not
`main` every branch was evaluated against the wrong base and the run proved
nothing. G0's guard set is now built from the ACTUALLY-resolved base, which
retires the old residual recorded here (a custom `BASE_BRANCH` such as
`integration`/`staging`/`release` being deleted via L1 because a name-based
guard could not see it).

**Residual hazard, disclosed not hidden: a stray local `develop` can switch
the base.** With `refs/remotes/origin/HEAD` unset locally and no `AGENTS.md`
declaration, the tier order reaches the local-`develop` tier, so a
`main`-based repo that happens to carry an unrelated local `develop` branch
silently resolves to `origin/develop`. This risk already existed for
`bin/ds-cleanup-worktrees`; sharing the resolver extends it to branch
DELETION, which is more consequential. It is bounded, not closed:
`develop`/`development` remain in G0's guard set UNCONDITIONALLY (so
neither is ever the branch deleted), the resolved base is printed every
run, and an explicit `--base` overrides. Run `git remote set-head origin -a`
or declare `BASE_BRANCH:` in `AGENTS.md` to make resolution deterministic.

**Recovery (Amendment B3):** `git branch -D` deletes the branch's own reflog
(`.git/logs/refs/heads/<branch>`) outright, so the default 90-day
`gc.reflogExpire` does NOT govern recovery here - that setting applies to
REACHABLE reflog entries, and a deleted branch's own reflog does not survive
the deletion. What actually governs a deleted branch's now-dangling commit is
`gc.reflogExpireUnreachable` (default 30 days) and `gc.pruneExpire` (default
2 weeks) - and for a branch created inside an isolation worktree since
pruned, the per-worktree `HEAD` reflog may be gone too, leaving no reflog
entry anywhere. The real recovery path is the deletion ledger every
successful `ds-branch-prune` run writes: `<branch> <tip-sha>`, appended to
both stdout and `.agentic/branch-prune-ledger.txt`, so recovery is always
`git branch <name> <sha>` regardless of reflog state.

**Why this supersedes the old `[gone]` signal:** after a history rewrite
(such as the 2026-06-14 pre-OSS filter-repo purge), squash-merged
pre-rewrite branches are not ancestors of the rewritten `main`, so ancestry
alone misses them - the same gap the old `[gone]`-upstream-marker fallback
existed to paper over. `[gone]` is an inferred signal (the remote ref is
gone, not proof of content) and cannot distinguish a branch that predates a
rewrite from one simply deleted without merging. The squash-patch-equivalence
and tip-subsumption layers close this gap with actual proof instead of
inference: they compare the branch's own diff, or its tip's ancestry, against
a known-merged PR's squash commit - independent of both local-`main`
ancestry and upstream-tracking state.

## Version floor: isolated-worktree own-file edits (load-bearing)

DinoStack's mandatory-isolation rule (every `engineer`/`qa-engineer`/`release-orchestrator` spawn runs in its own worktree) depends on a Claude Code fix that lets an isolated subagent read and edit files inside its OWN worktree. On builds predating that fix, an isolated engineer self-denies on its own files and deadlocks - it cannot edit the very tree it was spawned to change. On such a build, `hooks/enforce-worktree-isolation-spawn.py` compounds this into a TOTAL deadlock: it denies a non-isolated spawn of the three mandated roles, and isolation itself deadlocks per the paragraph above, leaving no permitted action. The escape hatch is that hook's kill-switch, `AE_WORKTREE_ISOLATION_GUARD_DISABLE=1` (set in the environment that launches Claude Code, then restart) - not a substitute for the Claude Code fix, only a way to fall back to the pre-spawn stash fallback below while the operator is stuck on a pre-fix build. Treat the fix as a hard floor for the delegation model. Keep the aggressive per-session worktree prune above regardless of Claude Code's own 30-day orphan sweep: the sweep cleans Claude Code's isolation worktrees on a monthly cadence and is a backstop, not a replacement; stale worktrees accumulate between sweeps.

## Project-override policy

Worktree lifecycle rules - classification (`classify_entry`) and disposition (`disposition_for` / `disposition_for_orphan_branch`, all in `bin/tests/worktree_model.py`) - are methodology-owned and NOT overridable by a project `AGENTS.md`. A project may add non-conflicting project-specific conventions (e.g. pruning its own generated artifacts) but may NOT redefine which path prefixes mean ISOLATION/CONDUCTOR_CREATED, change the disposition gate order, or otherwise contradict the classification or trigger rules in this document.

This is a deliberate absence from the small set of items a project MAY declare - e.g. `BASE_BRANCH:` per `content/rules/conventions.md` §Git Workflow. Unlike the base branch, worktree lifecycle touches cross-session safety: the harness's own lock behavior, branch-rename mapping across sessions, and another session's live work. A per-project override could not safely account for any of those, so none is offered and no declaration form is defined for it.

## Pre-spawn stash fallback

Pre-spawn safety net (fallback, not a substitute for isolation): before a non-isolated spawn of `engineer`, `qa-engineer` or `release-orchestrator` that the conductor cannot avoid, the conductor stashes its scaffolding to keep it out of the subagent's working tree. Use it only when every uncommitted file is the conductor's own; otherwise do not spawn. No other role uses it, and document work never does. On Claude Code, a non-isolated spawn of `engineer`/`qa-engineer`/`release-orchestrator` is mechanically DENIED by `hooks/enforce-worktree-isolation-spawn.py`, so for those three roles this fallback is reachable only via that hook's kill-switch for the two documented emergency cases below. Other adapters have no such hook and rely on this prose alone (Claude Code's legacy `Task` tool name is also unenforced by this hook - see that hook's own Trigger docstring note):

```bash
git stash push --include-untracked --keep-index --message 'conductor-scaffolding-pre-spawn'
# ... spawn returns ...
git stash pop
```

This is a fallback only. Worktree isolation is the primary mechanism; the stash dance exists for the rare case where isolation is genuinely not possible (e.g. the Trivial carve-out interleaving with an unexpected concurrent spawn).

On Claude Code specifically, the kill-switch is `AE_WORKTREE_ISOLATION_GUARD_DISABLE=1` (set before launching Claude Code, then restart), reachable only for the two documented emergency cases where the hook itself would otherwise deadlock the session (§Version floor above; a build where the harness genuinely does not honor the worktree-isolation spawn parameter at all). Do not reach for the kill-switch merely because a spawn is inconvenient to isolate - it disables the enforcement mechanism for the whole session, not just the one spawn, and its use should be rare and short-lived (unset it, or restart without it, as soon as the emergency case is past).
