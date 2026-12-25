# Preparing a Codex writer

The conductor runs these steps automatically in the invoking project. Use the
installed DinoStack dispatcher from that project. Follow the Codex skill's
planning and worktree steps first. Document work takes the [shorter route
below](#document-work). Other work needs a commit; without one, stop and report
it. A project with no remotes uses its local base branch, so skip the fetch,
never ask for a remote and [merge locally](#deliver-without-a-remote). The
dispatcher picks the base branch without asking. If it refuses, follow its
message. Keep the primary checkout out of the writer pool.

This procedure covers work in the project's own repository. For another
repository, follow "Worker in another repository" in the
[subagent protocol](../content/references/subagent-protocol.md), which uses
`ds-worker prepare` and the `cross-repo-engineer` role.

Follow [project rules at handoff](../content/references/subagent-protocol.md)
when briefing or resuming a worker. Check the [project instruction report](memory-discovery.md#shared-project-corrections)
from the target directory. A successful reservation verifies neither delivery
of the brief nor the worker's application of the rules.

For a full Elevated route, save the Architect plan and record the independent
Skeptic's sign-off as JSON after resolving open questions. Use the actual task,
reviewed base commit and SHA-256 of the plan's file bytes.

```json
{
  "task": "example-42",
  "reviewer": "skeptic",
  "verdict": "approved",
  "open_questions": [],
  "base_commit": "<full commit ID of origin/main>",
  "plan_sha256": "<64 lowercase hex digits>",
  "scope": {
    "source_ref": "ticket:example-42",
    "outcome": "Allow users to export the current selection",
    "acceptance": ["The export contains only the selected rows"],
    "architecture": "preserved",
    "correction_check": "none-applicable"
  }
}
```

Use `operator:<ref>`, `ticket:<ref>` or `decision:<ref>` for the accepted
source. Each reference uses a nonempty identifier without spaces. Summarize
the outcome and observable acceptance criteria without copying messages or
private memory. The independent Skeptic checks for missing and unrequested
behavior against that source. Verify applicable corrections by reading back
the durable entry before briefing a dependent worker. Record `memory-verified`
or `inbox-verified`, or `none-applicable` when no correction applies. Resolve
missing capture before continuing.

Keep the agreed architecture unless the operator explicitly approved a change.
For an approved substitution, replace the architecture field above with both
fields below.

```json
{
  "architecture": "approved-change",
  "approval_ref": "operator:decision-17"
}
```

The reviewer must verify that the cited operator decision authorizes this
specific change. An example, question, agent promise or plan alone cannot
authorize it. An existing explicit decision suffices. The dispatcher checks
the shape of these attestations before fetching and binds the review to the
reservation by digest. It cannot authenticate consent. A change to the
reviewed content requires a new reservation.

```sh
"$AE_REPO_DIR/bin/ds-codex-dispatch" prepare-worker \
  --checkout "$AE_PROJECT_DIR/.agentic/worktrees/example-42" \
  --role engineer --task example-42 --risk Elevated \
  --plan .agentic/example-42/plan.md --review .agentic/example-42/review.json
```

For Low or Trivial work, set the corresponding risk and omit the two files.
Only for an eligible Elevated engineer, replace the files with
`--single-review` to attest that this is initial work without cleanup or a risk
surface under the methodology's risk rules. Architecture changes require full
Elevated review. The strict profile requires the full route for all Elevated
work. Risk classification, authorship, reviewer independence and the content
of the worker instructions remain the conductor's responsibility. Post-change
Skeptic review is a separate obligation.

For a preseeded ticket or rework with an existing branch on origin, add
`--ticket-branch NAME` after verifying ticket ownership. The local branch must
be NAME and match the remote ticket tip, which must descend from the current
remote base. For Elevated work on this path use a full review with
`base_commit` set to that ticket tip. Without this option the required
revision is the remote base itself. With no remotes, NAME is the local branch
and `base_commit` its tip.

Preparation checks the advertised revision against any approval before
fetching, verifies a clean linked worktree on a dedicated branch at that
revision and reserves it in `~/.agentic/workers/`, one private store per user
that Claude Code also uses. If the base moved, prepare a fresh worktree and
renew any obsolete review. Preserve outstanding work. The reservation belongs
to the chat that prepared it (`CODEX_THREAD_ID`), so launch from that chat, in
the checkout's own repository. Preparation refuses a repository whose checks
are too slow to repeat at launch. Preparation and launch are refused while
`~/.agentic` is a symlink or writable by its group or others.

The launch carries the dispatch ID in one of two places, chosen by whether the
`spawn_agent` input has a `task_name` key:

- Codex multi-agent v2 (`spawn_agent` takes `task_name`): set `task_name` to the
  returned `task_name` (`ds_` and the dispatch ID) verbatim and put the checkout
  path and worker brief in `message`. Codex can deliver `message` to the hook
  encrypted, so on this path the dispatcher (`claim-worker` and `bind-worker`)
  never reads or decodes `message` beyond checking that it is a string. The
  shared policy hooks still receive it as the spawn prompt and never decode it.
  Authorization rests on the plaintext `task_name`,
  the role, and the session and tool call recorded at claim. An empty,
  non-string or malformed `task_name` is denied with no fallback to `message`.
- Otherwise (no `task_name` key, as on v1): use the returned `message_prefix`
  verbatim as the start of `message`, append a newline and the worker brief.
  Use a real newline rather than a literal `\n`.

Set `agent_type` explicitly to the prepared role and retain the returned
`dispatch_id`. Omit `items`, even an empty list. The trusted PreToolUse hook
calls `claim-worker` with the event on stdin. It rechecks the reservation,
evidence, checkout and local tracking ref before allowing one asynchronous
launch. It does not fetch again.

Each rejected launch names the failed check: event shape, hook phase, launch
tool, nested child identity, missing session or call identity, working
directory, `items`, message type, empty or non-string `task_name`, a `task_name`
that is not a prepared dispatch name, literal separator, missing prefix,
malformed or unknown dispatch ID, claim state, another chat or repository, role or
prefix mismatch. These
launch checks report no event values, paths, dispatch ID, `task_name` or brief.
A rejected launch does not consume the reservation. A message without a dispatch
prefix and an unknown dispatch ID both direct you to `prepare-worker`.

The PostToolUse hook calls `bind-worker` with the matching session and tool call.
Codex v1 returns the child ID directly. For v2 the hook resolves the task path
against the parent's recorded start event. A failed binding leaves the worker
unable to patch. Stop the worker before releasing its checkout.

Use `apply_patch` for source changes, with absolute paths in the assigned
worktree. The patch hook checks the bound child identity, role and branch via
the shared reservation rules. Every target, including both sides of a move, must
be inside the reserved checkout. Avoid parent traversal, symlink aliases,
hardlinked files, Git metadata and repositories nested in the checkout. The
conductor can still update local planning and instruction files, but cannot
patch worker worktrees.

Two limits hold even where DinoStack is off: a bound worker may patch only its
own checkout, and nobody else may patch a reserved checkout. The hooks see a
shell command as a patch only when Codex does: one `apply_patch` heredoc, alone
or after a single `cd <folder> &&`. Any other form, such as several patches
in one command, runs unchecked. For a worker's shell patch from another folder,
DinoStack counts as on when it is on for that folder or for the chat's folder.

## Document work

Use this when the task meets the document-work definition in
[Git Workflow](../content/rules/conventions.md). It needs no commit, remote,
worktree or Git repository. The rules for the writer and the review are in
[Document work](../content/references/worktree-lifecycle.md#document-work).
Reserve the files the worker may write, in the project folder itself:

```sh
"$AE_REPO_DIR/bin/ds-codex-dispatch" prepare-worker \
  --checkout "$AE_PROJECT_DIR" --role worker --task example-note --risk Elevated \
  --document notes/example.md --document decks/example.md
```

Launch it like any other reserved worker, with `agent_type` set to `worker`,
and put the file paths, the outcome rubric and the brief in `message`. The
patch hook then lets that worker write those files and nothing else. The
dispatcher accepts only text document formats inside the chat's own project. It
refuses hidden files and folders, links, files another worker holds, names
whose part before the first dot is `agents`, `claude`, `gemini`, `memory` or
`skill`, and anything in an `agents`, `commands`, `output-styles`, `prompts` or
`skills` folder. It does not recognize other instruction files, such as ones
that instructions import or configuration names, or tell whether the task
really is document work; those calls stay with the conductor. It takes no plan
or review file, because a Skeptic reviews the finished documents. When the
active profile requires a reviewed plan, as `strict` does, finish that review
before reserving.

## Deliver without a remote

**Deliver without a remote.** When `git remote` prints nothing and the branch
has passed every check its risk tier requires, run exactly this in the primary
checkout, with the base branch checked out:

`git merge --ff-only --no-autostash --no-overwrite-ignore <branch>`

Keep both `--no-` flags: without them Git can replace an ignored local file or
stash local edits. The merge is the delivery; there is no PR, and only
committed files are delivered. If Git refuses, it has changed nothing. Never
stash, commit, move or discard a local file to make it pass. If the base moved,
send a fix pass in a new worktree from the new base that cherry-picks the
branch's commits. If a local file is in the way, or another branch is checked
out, leave the branch and report its name, the reason and the merge command.

## Release

When the worker has stopped or the launch has conclusively failed, release
the reservation from any folder, including after an interrupted session.
Release immediately revokes the worker's patch access. From another chat, a
launched worker's reservation needs `--force`.

```sh
"$AE_REPO_DIR/bin/ds-codex-dispatch" release-worker "$dispatch_id"
```

A reservation made before the per-user store blocks its checkout until you run
the same command from that repository.

This prevents accidental concurrent dispatch to the same checkout through
the supported path. Codex may start a worker in its parent's directory.
Each worker must explicitly select its assigned checkout for every operation.
These checks cover trusted launch and patch events. Shell commands, external
tools and other filesystem writes remain outside their scope. They cannot
protect against mislabelled roles, early release, or disabled or untrusted
hooks, which preparation does not detect. If Codex
kills a hook at its time limit, the call goes ahead; the hooks stop themselves
earlier and refuse. Keep the check until the
host enforces equivalent prerequisite and exclusive-checkout guarantees.
