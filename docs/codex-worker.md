# Preparing a Codex writer

The conductor runs these steps automatically in the invoking project. Use the
installed DinoStack dispatcher from that project. Follow the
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
revision is the remote base itself.

Preparation checks the advertised revision against any approval before
fetching, verifies a clean linked worktree on a dedicated branch at that
revision and reserves it in the common Git directory. If the base moved,
prepare a fresh worktree and renew any obsolete review. Preserve outstanding work.

The returned `message_prefix` is two lines. Paste both lines unchanged as the
first characters of the native `spawn_agent` message, then a real newline, then
the worker brief, and set `agent_type` explicitly to the prepared role. Retain
the returned `dispatch_id`. Any `agent_type` outside the read-only roles
(`adr-drift-detector`, `architect`, `debugger`, `dependency-auditor`,
`goal-condition-evaluator`, `investigator`, `orchestration-planner`,
`perf-analyst`, `security-auditor`, `skeptic`) and the capture roles
(`learnings-agent`, `learning-extractor`, `wrap-ticket`) needs `prepare-worker`
first, including `explorer`, `default` and an omitted `agent_type`.
Omit `items`, even an empty list, and use a real newline rather than a literal
`\n`. The trusted PreToolUse hook calls `claim-worker` with the event on stdin. It
rechecks the reservation, evidence, checkout and local tracking ref before
allowing one asynchronous launch. It does not fetch again.

Each rejected launch names the failed check: event shape, hook phase, launch
tool, nested child identity, missing session or call identity, working
directory, `items`, message type, encoded message, literal separator,
missing prefix, a
dispatch line not on its own line after the first prefix line, malformed
or unknown dispatch ID, claim state, role or prefix mismatch. These launch
checks report no event values, paths, dispatch ID or brief. A rejected launch
does not consume the reservation. A message without a dispatch prefix and an
unknown dispatch ID both direct you to `prepare-worker`. A single-line message
of more than 64 Base64URL characters is denied as "reached the hook encoded":
the hook never decodes it, so it cannot verify the dispatch prefix; send the
prefix and brief as plain text.

The PostToolUse hook calls `bind-worker` with the matching session and tool call.
Codex v1 returns the child ID directly. For v2 the hook resolves the task path
against the parent's recorded start event. A failed binding leaves the worker
unable to patch. Stop the worker before releasing its checkout.

Use `apply_patch` for source changes, with absolute paths in the assigned
worktree. The patch hook checks the bound child identity, role and branch via
`worker-checkout`. Every target, including both sides of a move, must be inside
the reserved checkout. Avoid parent traversal, symlink aliases, hardlinked
files and Git metadata. The conductor can still update local planning and
instruction files, but cannot patch worker worktrees.

When the worker has stopped or the launch has conclusively failed, release
the reservation from the same repository, including after an interrupted
session. Release immediately revokes the worker's patch access.

```sh
"$AE_REPO_DIR/bin/ds-codex-dispatch" release-worker "$dispatch_id"
```

This prevents accidental concurrent dispatch to the same checkout through
the supported path. Codex may start a worker in its parent's directory.
Each worker must explicitly select its assigned checkout for every operation.
These checks cover trusted launch and patch events. Shell commands, external
tools and other filesystem writes remain outside their scope. They cannot
protect against mislabelled roles, early release or disabled hooks. Keep the check until the
host enforces equivalent prerequisite and exclusive-checkout guarantees.
