# Preparing a Codex writer

Use the installed DinoStack dispatcher from the conductor's project. Follow the
Codex skill's planning and worktree steps first. If the project has no commit,
origin or agreed remote base, stop and establish that baseline with the owner.
Keep the primary checkout out of the writer pool.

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
  "plan_sha256": "<64 lowercase hex digits>"
}
```

```sh
"$AE_REPO_DIR/bin/ds-codex-dispatch" prepare-worker \
  --checkout "$AE_PROJECT_DIR/.agentic/worktrees/example-42" \
  --role engineer --task example-42 --risk Elevated \
  --plan .agentic/example-42/plan.md --review .agentic/example-42/review.json
```

For Low or Trivial work, set the corresponding risk and omit the two files.
Only for an eligible Elevated engineer, replace the files with
`--single-review` to attest that this is initial work without cleanup or a risk
surface under the methodology's risk rules. Strict profiles require the full
route. Risk classification, authorship, reviewer independence and the content
of the worker instructions remain the conductor's responsibility. Post-change
Skeptic review is a separate obligation.

For a preseeded ticket or rework with an existing branch on origin, add
`--ticket-branch NAME` after verifying ticket ownership. The local branch must
be NAME and match the remote ticket tip, which must descend from the current
remote base. For Elevated work on this path use a full review with
`base_commit` set to that ticket tip. Without this option the required
revision is the remote base itself.

Preparation checks the advertised revision against any approval before
fetching, verifies a clean linked worktree on a dedicated branch at that
revision and reserves it in the common Git directory. If the base moved,
prepare a fresh worktree and renew any obsolete review. Preserve outstanding work.

Use the returned `message_prefix` verbatim as the start of the native
`spawn_agent` message, append a newline and the worker brief, and set
`agent_type` explicitly to the prepared role. Retain the returned `dispatch_id`.
The trusted PreToolUse hook calls `claim-worker` with the event on stdin. It
rechecks the reservation, evidence, checkout and local tracking ref before
allowing one launch. It does not fetch again. When the worker has stopped or
the launch has conclusively failed, release the reservation from the same
repository, including after an interrupted session.

```sh
"$AE_REPO_DIR/bin/ds-codex-dispatch" release-worker "$dispatch_id"
```

This prevents accidental concurrent dispatch to the same checkout through
the supported path. Codex may start a worker in its parent's directory.
Each worker must explicitly select its assigned checkout for every operation.
The hook cannot sandbox writes, monitor other launch paths or protect against
mislabelled roles, early release or disabled hooks. Keep the check until the
host enforces equivalent prerequisite and exclusive-checkout guarantees.
