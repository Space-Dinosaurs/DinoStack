---
marp: true
theme: default
paginate: true
style: |
  @import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@500;600;700;800;900&family=Nunito+Sans:wght@400;600;700&family=JetBrains+Mono:wght@300;400;500&display=swap');
  section {
    font-family: 'Nunito Sans', system-ui, sans-serif;
    background-color: #02050C;
    background-image:
      radial-gradient(800px 480px at 14% -10%, rgba(24,224,255,0.12), transparent 60%),
      radial-gradient(680px 420px at 100% 0%, rgba(176,107,255,0.10), transparent 58%),
      radial-gradient(720px 560px at 70% 115%, rgba(24,224,255,0.05), transparent 60%);
    color: #eaf1fb;
    color-scheme: dark;
  }
  h1, h2, h3, h4, h5, h6 {
    font-family: 'Orbitron', system-ui, sans-serif;
    color: #ffffff;
    letter-spacing: 0.01em;
  }
  h1 { text-shadow: 0 0 30px rgba(24,224,255,0.35); }
  h2 {
    color: #eaf1fb;
    text-shadow: 0 0 18px rgba(24,224,255,0.20);
    border-bottom: 1px solid rgba(255,255,255,0.12);
    padding-bottom: 0.18em;
  }
  strong { color: #ffffff; }
  a { color: #18E0FF; text-decoration: none; }
  section.lead {
    display: flex;
    flex-direction: column;
    justify-content: center;
    text-align: center;
    color: #eaf1fb;
  }
  section.lead h1 {
    font-size: 2.6em;
    margin-bottom: 0.2em;
    color: #ffffff;
    text-shadow: 0 0 38px rgba(24,224,255,0.45);
  }
  section.lead p {
    font-size: 1.2em;
    color: rgba(234,241,251,0.78);
  }
  section.highlight {
    background-color: #02050C;
  }
  .columns {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 1.5em;
    margin-bottom: 0.8em;
  }
  .columns-3 {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 1em;
    margin-bottom: 0.8em;
  }
  .card {
    background: #0A1020;
    border: 1px solid rgba(255,255,255,0.10);
    border-left: 4px solid #18E0FF;
    border-radius: 12px;
    padding: 1.2em;
    box-shadow: 0 2px 14px rgba(0,0,0,0.45), 0 0 22px rgba(24,224,255,0.06);
    color: #eaf1fb;
  }
  .stat {
    font-size: 2.5em;
    font-weight: bold;
    color: #18E0FF;
    font-family: 'Orbitron', system-ui, sans-serif;
  }
  .label {
    font-size: 0.9em;
    color: #9bb0cc;
    margin-top: 0.2em;
  }
  .callout {
    background: rgba(24,224,255,0.06);
    border-left: 4px solid #18E0FF;
    padding: 0.8em 1.2em;
    border-radius: 0 8px 8px 0;
    margin: 0.4em 0 0.8em 0;
    color: #eaf1fb;
  }
  blockquote {
    border-left: 4px solid #18E0FF;
    padding-left: 1em;
    color: rgba(234,241,251,0.78);
    font-style: italic;
  }
  code {
    font-family: 'JetBrains Mono', monospace;
    background: rgba(255,255,255,0.06);
    color: #9be9ff;
    padding: 0.1em 0.35em;
    border-radius: 4px;
  }
  pre {
    background: #04070F;
    border: 1px solid rgba(255,255,255,0.10);
    border-radius: 8px;
    color: #eaf1fb;
  }
  pre code {
    background: transparent;
    color: #eaf1fb;
    padding: 0;
  }
  table {
    border-collapse: collapse;
    background: transparent;
  }
  table tr {
    background: transparent;
  }
  table tr:nth-child(2n) {
    background: rgba(255,255,255,0.03);
  }
  th, td {
    border: 1px solid rgba(255,255,255,0.12);
    padding: 0.4em 0.8em;
  }
  th {
    background: rgba(255,255,255,0.05);
    color: #ffffff;
    font-family: 'Nunito Sans', system-ui, sans-serif;
  }
  td {
    color: #eaf1fb;
  }
  section::after {
    color: #6a7c97;
  }
  mark {
    background: rgba(233,181,33,0.22);
    color: #ffffff;
  }
  kbd {
    background: rgba(255,255,255,0.08);
    color: #eaf1fb;
    border: 1px solid rgba(255,255,255,0.18);
    border-radius: 4px;
  }
  hr {
    background-color: rgba(255,255,255,0.12);
  }
---

<!-- _class: lead -->

# Worktree Lifecycle

Isolation by default. Clean up by rule.

---

## Why worktree isolation matters

<style scoped>
  ul { font-size: 0.92em; }
  ul li { margin: 0.25em 0; }
  .callout { font-size: 0.88em; padding: 0.5em 1em; margin-top: 0.5em; }
</style>

- The conductor's main worktree holds untracked scaffolding: `.agentic/`, loop-state files - NOT in-flight planning artifacts, which are committed and pushed as soon as they are authored
- A subagent running in the same tree can stage and commit conductor files it was never meant to ship
- This does not surface as a test break - it surfaces as a reviewer asking "why is `.agentic/loop-state.json` in this PR?" days later
- Worktree isolation prevents both pollution and cross-engineer commit contamination when parallel spawns share a tree
- Every `engineer`, `qa-engineer`, and `release-orchestrator` spawn MUST use `isolation: "worktree"`

<div class="callout">
The conductor never edits the shippable tree directly - not even for Trivial one-line changes. Only the execution location moves off the primary checkout.
</div>

---

<!-- _class: highlight -->

## Carriers retire by purpose

<style scoped>
  .columns .card { font-size: 0.82em; line-height: 1.45; padding: 1em 1.1em; }
  .columns .card strong { font-size: 1.05em; }
  .callout { font-size: 0.82em; padding: 0.4em 1em; margin-top: 0.5em; }
</style>

<div class="columns">
<div class="card">
<strong>Temporary carriers</strong><br/>
Engineer, reviewer, QA, plan, scratch and verification checkouts - harness <code>.claude/worktrees/*</code> or conductor-created <code>.agentic/worktrees/*</code>. Owner: the conductor that spawned or created it.<br/><br/>
<strong>Trigger:</strong> completion - the review gates on its output have returned, or the work is abandoned, and its agent gets no further work.
</div>
<div class="card">
<strong>Integration and runtime carriers</strong><br/>
<code>.agentic/worktrees/${FEATURE_BRANCH}</code>, a QA dev-server checkout, evidence a later step reads. Owner: the conductor.<br/><br/>
<strong>Trigger:</strong> the same completion event. Ticket close and PR merge are never the trigger.
</div>
</div>

<div class="callout">
Purpose, not path, sets owner and trigger. Path classification (<code>bin/tests/worktree_model.py</code>'s <code>classify_entry</code>, never branch name) drives only the evidence-gated sweep of leftovers.
</div>

---

## The isolation mandate

<style scoped>
  ul { font-size: 0.88em; }
  ul li { margin: 0.25em 0; }
  .callout { font-size: 0.82em; padding: 0.4em 1em; margin-top: 0.5em; }
  pre { font-size: 0.72em; padding: 0.4em 0.7em; line-height: 1.3; margin: 0.2em 0 0.5em 0; }
</style>

**These roles have no in-place exception.** Document work uses none of them; the mandate applies to every shippable-edit spawn:

- Elevated-risk engineer spawns require isolation (standard case)
- Trivial-path solo engineer spawns also require isolation - the lightweight posture (no Skeptic, no brief) is preserved; only the execution location changes
- qa-engineer spawns require isolation
- release-orchestrator spawns require isolation

The Agent tool creates isolation worktrees automatically when `isolation: "worktree"` is set on the spawn call. No manual `git worktree add` is needed or correct for isolation worktrees - that command is for manually-managed feature/subagent worktrees only.

The version floor matters: on Claude Code builds predating the isolated-worktree own-file fix, an isolated engineer self-denies on its own files and deadlocks. The fix is a hard floor for the delegation model.

<div class="callout">
"Conductor never edits the shippable tree directly" is not a convention. It is the mechanism that prevents scaffolding files from appearing in PRs.
</div>

---

## Cleanup: isolation worktrees

<style scoped>
  ul { font-size: 0.88em; }
  ul li { margin: 0.25em 0; }
  pre { font-size: 0.68em; padding: 0.35em 0.7em; line-height: 1.3; margin: 0.2em 0 0.5em 0; }
  .callout { font-size: 0.82em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

Trigger: the carrier's completion. Phase 8 runs it right after the engineer's push.

```bash
ds-retire-carrier <worktree-path>
# exit 0: checkout removed (usually moved to trash, deleted in background); branch kept
# exit 3: hold recorded (owner, reason, revisit event)
ds-retire-carrier --list-holds        # open holds, at /ds-wrap Step 5 and session start
```

- Removes the checkout only when unlocked, clean, free of protected ignored content (`.agentic/`, `.env*`) and nested worktrees, and every commit it pins keeps a ref
- Never forces, unlocks, prunes, pushes or deletes a branch; a checkout with changes is held

<div class="callout">
An unpinned commit is released by pushing or merging it, or by <code>--pin</code>, which keeps it on a local <code>carrier-pin/*</code> branch. A held detached checkout also pins its branch-held commits there, kept until the base contains them.
</div>

---

## Cleanup: feature worktrees

<style scoped>
  pre { font-size: 0.72em; padding: 0.4em 0.7em; line-height: 1.3; margin: 0.2em 0 0.5em 0; }
  ul { font-size: 0.88em; }
  ul li { margin: 0.2em 0; }
  .callout { font-size: 0.82em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

Integration and feature checkouts retire at the same completion event, through the same command.

```bash
ds-retire-carrier .agentic/worktrees/<branch-name>
# explicit hold for what the tool cannot see (a live server, a pending consumer):
ds-retire-carrier --hold --reason "<why>" --revisit "<event>" <path>
ds-retire-carrier --release <path>   # only after the revisit event
```

- Branch deletion is a separate step with its own proof (ancestor of the live origin tip or of `$FEATURE_BRANCH`, or `bin/ds-branch-prune`)
- `gh pr merge <number> --squash --delete-branch` is the merge protocol, not a cleanup step

Between tasks, no completed carrier stays without a recorded hold.

<div class="callout">
One hold per path: a blanket "preserve every worktree" instruction is not a hold.
</div>

---

## Session-start prune

<style scoped>
  pre { font-size: 0.66em; padding: 0.35em 0.7em; line-height: 1.28; margin: 0.15em 0 0.5em 0; }
  ul { font-size: 0.86em; }
  ul li { margin: 0.15em 0; }
  .callout { font-size: 0.82em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

Run **once at session start** in the conductor preflight - not before every subagent spawn. Cache the resolved base branch for the session:

```bash
git fetch origin
git worktree prune
# Local branch prune - bin/ds-branch-prune (DS-153), covering
# worktree-agent-* branches and every other stale local branch:
command -v ds-branch-prune >/dev/null 2>&1 && ds-branch-prune
```

The **branch prune** (`bin/ds-branch-prune`) runs alongside it - a four-layer, first-match-wins subsumption predicate, never force-deletes unproven work. It resolves its own base branch (shared `resolve_base_branch`, `bin/_lib.py`) rather than assuming `origin/main`, and deletes nothing when that resolution fails:

1. Ancestry - every commit is literally on the resolved base
2. Squash-patch equivalence - the branch's cumulative delta matches a merged PR's squash commit
3. Tip-subsumption - the tip carries no commit beyond the head that was squashed
4. Content-on-main - every file the branch touched is byte-identical to the resolved base

- Re-run the preflight only if the user explicitly switches branches or after 30+ minutes of idle time
- Absence of proof is always a skip (`SKIP_UNPROVEN`) - a bare "a PR merged" signal is never sufficient on its own
- **SessionStart sweep (Claude Code only):** `hooks/session-start-wrap.sh` launches a DETACHED `ds-cleanup-worktrees --min-age-hours 24` against this repo's main checkout and every other repo logged there, at most once per 6 h per repo; output appends to `~/.agentic/worktree-reap/<repo>-<id>.log`. Suppress per repo with `AE_WORKTREE_REAP_DISABLE=1` in its `.claude/settings.json` `env`

<div class="callout">
The aggressive per-session prune is a complement to Claude Code's own 30-day orphan sweep, not a replacement. Stale worktrees accumulate between sweeps.
</div>

---

## Ad-hoc cleanup obligation + the automatic reaper

<style scoped>
  ul { font-size: 0.86em; }
  ul li { margin: 0.2em 0; }
  .callout { font-size: 0.82em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

`/ds-implement-ticket` Phase 8's own cleanup only fires on that command's own success path. Any ad-hoc `isolation: "worktree"` spawn outside it is on the conductor: clean it up at the natural completion point, not "eventually."

`bin/ds-cleanup-worktrees` is the executable form of `/ds-cleanup-worktrees`'s predicate - it delegates the locked/dirty/branch-evidence decision to `worktree_model.disposition_for` (the same normative function the command file cites), never a second copy of that logic:

- Removable only when unlocked, not-self, no other live process's cwd inside, idle past the activity window (default 3h), clean, free of PROTECTED gitignored content (`docs/planning/**`, `.env*`, `*.local` block by default; everything else ignored, including generated adapter output, is disposable - `--strict-ignored` for the old fail-safe-allowlist polarity), AND the branch is MERGED/an ancestor of base, content-subsumed (squash-merged, proven by `ds-branch-prune`'s layers or `git cherry`, PR not OPEN), or unpushed with zero unique commits - an unpushed or CLOSED-PR branch whose content is not proven on the base is always reported, never removed. DS-245: `--min-age-hours` is explicit-supply only, off unless passed, and every unattended caller ends up with it - the SessionStart sweep pins it at the invocation, `--archive-unproven` implies it, and `/ds-wrap` Step 5 gets it from `/ds-cleanup-worktrees` Step 2, which applies it whenever a wrap lock is held
- `.agentic/**` INVERTS the polarity: protected by default, disposable only for a named set of machine-written state (telemetry, hook counters/sentinels, the `context.md` rollup and `context.d/`, `session-log/`, `wrap/`, cache dirs - list and drift test in `bin/ds-cleanup-worktrees`) - round 3's blanket protection measured `removed=0` here since this repo dogfoods itself and every worktree accumulates telemetry; `.agentic/events.jsonl` is salvaged into the primary repo before removal, and a failed salvage blocks removal rather than risking a silent loss
- `--count-only` is the mode both passive triggers use automatically - `ds-base-sync`'s post-merge advisory note and a SessionStart nudge past a small worktree-count threshold - a single `git worktree list` call, no network, no per-entry evaluation
- Neither passive trigger ever removes anything - actual removal stays an explicit `/ds-cleanup-worktrees` or a bare `ds-cleanup-worktrees` (no flags) invocation; `--dry-run` computes and reports without removing anything, and `--dry-run --explain` (not `--explain` alone) is the dry-run report form
- `ds-cleanup-worktrees --multi-repo` sweeps SEVERAL repos in one invocation, in-process - discovers repos via explicit `--repo` xN, positional root-directory scan, or a `~/.agentic/cleanup-worktrees.json` fallback (`--init-config` scaffolds that fallback file for a first-time setup, never overwriting one that already exists), each repo resolving its own base independently; `--max-repos N` caps the discovered-and-deduped list to the first N, bounding git-call cost, not just display; `--multi-repo --report` (optionally `--count-only` for a cheap fast tier, or `--json`) is read-only and ranks repos worst-first - "which project is worst" - the recommended first look before a multi-repo removal run
- The `--count-only` nudges stay report-only. A SEPARATE, mutating sweep is launched, detached, by the same SessionStart hook (see previous slide); every removal first saves eligible Git-ignored files and honors `worktree_archive_exclude_paths`

<div class="callout">
The passive nudges are report-only. The SessionStart sweep is the mutating backstop - suppress it per repo with AE_WORKTREE_REAP_DISABLE=1 if needed.
</div>

---

## The unproven class: archive, don't accumulate

<style scoped>
  ul { font-size: 0.86em; }
  ul li { margin: 0.2em 0; }
  .callout { font-size: 0.82em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

Even a worktree that passes every gate can still be stuck `SKIP_UNPROVEN`: a real, unmerged, never-pushed branch with no matching PR - `disposition_for` correctly refuses to guess. A genuinely unpushed branch with no PR resolves only when its content is proven on the base (content subsumption). **DS-196 qualifies this for the pushed case:** a `SKIP_UNPROVEN` branch that has since been pushed to `origin` and reached a resolved (non-open) PR state can resolve via the new `origin_reachable` evidence source instead (LENIENT-only, evaluated after `pr_state`) - the STRICT branch-deletion path is untouched.

A 2026-08-11 manual one-off operator sweep already solved this for BRANCHES: archive into a verified `git bundle`, prove the restore path, then delete (`.agentic/branch-archive/`, DS-153; `bin/ds-branch-prune` itself does not call `git bundle`). `ds-cleanup-worktrees --archive-unproven` - OPT-IN, never the default - extends that exact pattern to WORKTREES:

- Only `SKIP_NOT_PUSHED`, `SKIP_AMBIGUOUS_NO_PR` and a detached HEAD on no ref qualify - an explicit whitelist, never the whole `SKIP_UNPROVEN` bucket: `SKIP_PR_OPEN` (a hard safety override) and `SKIP_LS_REMOTE_ERROR` (a transient failure) are NEVER archived, even with the flag set
- Refuses to run at all in degraded gh mode (`--no-gh`, or `gh` unavailable/unauthenticated) - without PR evidence it can't tell a genuinely-unprovable branch from one behind an open PR
- `git bundle create` captures the branch (or detached HEAD), then `git bundle verify` and `list-heads` run BEFORE any removal - a failed create or verify blocks removal entirely, same discipline as the telemetry-salvage guard
- **Prerequisite bundle:** commits already on an origin base branch (`origin/HEAD`, `origin/main|master|develop|development`) are excluded - the bundle carries only unique commits. Falls back to full-history (with a `NOTE:` on stderr) when no origin base branch exists locally, the tip shares no history with them, or a concurrent fetch races
- Removes the WORKTREE only, never the branch - `bin/ds-branch-prune` still owns branch deletion
- Prints the exact (braced) restore command: `git fetch <bundle> "refs/heads/${BRANCH}:refs/heads/${BRANCH}"` - a compact bundle's restore additionally requires the recorded prerequisite commit (the fork-point with the base, NOT necessarily the base's own tip) to still be present locally
- An explicit `--base` joins the exclusion only when it matches auto-resolution - an unvalidated ref could be deleted later, orphaning the prerequisite
- Bundles, ignored-file `.tgz`s and `MANIFEST.tsv` live in `~/.agentic/worktree-archive/<repo>/` and grow unbounded - pruning is the operator's job

<div class="callout">
Without --archive-unproven, SKIP_UNPROVEN worktrees are reported and never touched - unchanged default behavior.
</div>

---

## Implicit Trivial batching: open the PR at first push

<style scoped>
  ul { font-size: 0.84em; }
  ul li { margin: 0.2em 0; }
  .callout { font-size: 0.8em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

A series of individually-Trivial changes to the same surface can share one draft PR instead of one PR per tweak:

- The first tweak commits, pushes, and opens a **draft** PR immediately - CI runs on every push, nothing is deferred
- Every continuation detaches the engineer's OWN harness isolation worktree onto the batch's fetched remote tip (`git checkout --detach origin/chore/tweak-<key>`), gated by a mandatory `git status --porcelain` empty-check first (a fresh worktree is clean by construction - free on the normal path, catches a stray rider file otherwise) - no nested worktree, no separate directory; every edit lands inside caller_root by construction, so the write/read isolation hooks admit it trivially
- A detached worktree's bare branch-name push either fails loudly (no local branch) or silently pushes the wrong ref (a stale local branch) - the explicit `HEAD:refs/heads/chore/tweak-<key>` refspec form is mandatory in both cases
- After the push lands, the engineer re-attaches (`git checkout worktree-agent-<id>`) - left detached, the checkout is the only local reference to the tweak commit once the batch branch is deleted, so retirement keeps it
- Draft state mechanically blocks merge (both plain and `--admin` forms) until `gh pr ready` - verified live against this repo (PR #815)
- Two concurrency fixes: a session-scoped `<key>` token so two sessions minting for the same file can never converge, and an origin-visible `tweak-claim:` PR comment so two sessions continuing the same batch don't collide
- Ship triggers: explicit ship-language, a new non-Trivial request (async - the batch ships while the new spawn starts immediately), an end-of-session signal, or next-session rediscovery (a persisted draft PR is never silently lost)

<div class="callout">
Canonical mechanism: content/references/worktree-lifecycle.md §Implicit Trivial batching: open the PR at first push. gh unavailable or under-scoped degrades gracefully - never blocks, never silently unclaims a continuation.
</div>

---

## SKIP_UNREFERENCED_COMMIT: a distinct crash residual

<style scoped>
  ul { font-size: 0.86em; }
  ul li { margin: 0.2em 0; }
  .callout { font-size: 0.82em; padding: 0.4em 1em; margin-top: 0.4em; }
</style>

A crashed continuation leaves ONE artifact - its own harness isolation worktree, detached, possibly with an unpushed commit. No nested worktree, no orphaned second entry.

- `head_reachable` auto-sweeps a leftover whose HEAD a local branch or `origin/*` ref contains, first pinning reflog-only commits on `carrier-pin/*`; otherwise it resolves `SKIP_UNREFERENCED_COMMIT` (or `SKIP_UNPROVEN`, private pin), refused by design
- Triage manually: `git -C <path> branch -r --contains "$(git -C <path> rev-parse HEAD)"` - nonempty means the work already reached `origin` and is safe; empty means this worktree is the sole copy
- Recovery: inspect the tip (`git -C <path> log -1`), then push it to its intended branch or cherry-pick it where it belongs
- Retire via **`ds-retire-carrier <path>`** (`--pin` keeps an unpushed tip) or record a hold - never `--force`; a hold naming uncommitted changes means content `log -1` couldn't show - inspect `status --porcelain` and `diff` first

<div class="callout">
This IS the harness's own locked isolation worktree - a lock refusal is a DIFFERENT case from an uncommitted-content refusal; never unlock/force a still-locked one.
</div>

---

<!-- _class: lead -->

# Isolated. Pruned. Clean.

Every spawn contained. Every merge leaves no trace.

github.com/Space-Dinosaurs/DinoStack
