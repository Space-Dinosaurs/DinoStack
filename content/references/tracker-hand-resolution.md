<!--
Purpose: Hand resolution of the tracker config for `/ds-implement-ticket`
         Setup - the AGENTS.md tracker chain and the `.agentic/tracker.yml`
         overlay merge the conductor applies when the Setup call returns a
         null `tracker` object - moved verbatim out of
         content/commands/ds-implement-ticket.md so a run whose Setup call
         resolved the tracker does not carry it. Adds the `TRACKER: fibery`
         branch (item 2b).

Public API: Read-only reference document, addressed by its
            `## Hand resolution` heading. The `**Tracker.**` paragraph, the
            `transitions:` paragraph, the `## Linear` shape guard and the
            Setup print stay inline in
            content/commands/ds-implement-ticket.md Setup, which points here.

Upstream deps: none (prose reference only; no code, no runtime execution).
               Mirrors bin/ds-tracker's resolve chain; item 2b defers to
               content/references/tracker-fibery.md §Config.

Downstream consumers: content/commands/ds-implement-ticket.md (Setup
                      pointer); bin/ds-tracker (prose-chain comment).

Failure modes: Prose reference; does not auto-execute. A conductor that
               skips the pointer with a null `tracker` object resolves no
               tracker fields. A stale copy diverges from bin/ds-tracker's
               chain - keep the two in step.

Performance: n/a (static reference document).
-->

## Hand resolution

1. If a `## Tracker` section exists in `AGENTS.md` and contains `TRACKER: jira`: `TRACKER=jira`; read `TICKET_PREFIX`, `JIRA_BASE_URL`, optional `JIRA_QA_ASSIGNEE_ACCOUNT_ID`/`JIRA_QA_TRANSITION`, and optional `JIRA_STATE_IN_PROGRESS`/`_IN_REVIEW`/`_QA`/`_DEV_COMPLETE`/`_BLOCKED`/`_DONE` (defaults `In Progress`, `In Review`, `QA`, the RESOLVED `TRACKER_STATE_DONE` value for this project, `Blocked`, `Done`). `TRACKER_DEV_COMPLETE_DECLARED` is `true` when `JIRA_STATE_DEV_COMPLETE` (or overlay `state_dev_complete`) is declared, tested BEFORE applying the inherited default. A dev-complete lane that sits BEFORE your QA lane needs `JIRA_PIPELINE_ORDER` (e.g. `IN_PROGRESS, IN_REVIEW, DEV_COMPLETE, QA`). Also extract an optional pipeline-order override: `JIRA_PIPELINE_ORDER` -> `TRACKER_PIPELINE_ORDER` (3 or 4 distinct tokens: `IN_PROGRESS`, `IN_REVIEW`, `QA`, optional `DEV_COMPLETE`; default `IN_PROGRESS, IN_REVIEW, QA` when absent); a malformed value prints `WARNING: JIRA_PIPELINE_ORDER '<value>' is not a valid ordering of IN_PROGRESS/IN_REVIEW/QA with optional DEV_COMPLETE - using the default order.`
2. Else if a `## Tracker` section exists with `TRACKER: linear`: as item 3, reading the same fields (state overrides and `Pipeline order:`) from `## Tracker`.
2b. Else if a `## Tracker` section exists with `TRACKER: fibery`: `TRACKER=fibery`; read the keys in `tracker-fibery.md` §Config (`FIBERY_WORKSPACE`, `FIBERY_DATABASES`, optional `FIBERY_VIEW`, `FIBERY_CREATE_FIELDS`, the six `FIBERY_STATE_*` overrides with item 3's defaults, and `FIBERY_PIPELINE_ORDER`, same syntax, validation, and default as `JIRA_PIPELINE_ORDER`); `TICKET_PREFIX` is not read. `TRACKER_DEV_COMPLETE_DECLARED` is `true` when `FIBERY_STATE_DEV_COMPLETE` (or overlay `state_dev_complete`) is declared, tested BEFORE applying the inherited default. A missing or invalid `FIBERY_WORKSPACE`/`FIBERY_DATABASES` stops the run like the `## Linear` guard, with no fall-through to item 3, and prints one line: `Fibery tracker config invalid: <missing FIBERY_WORKSPACE | missing FIBERY_DATABASES | invalid FIBERY_DATABASES: <detail>> - fix the TRACKER: fibery section in AGENTS.md (see tracker-fibery.md §Config).`
3. Else if a `## Linear` section exists: `TRACKER=linear`; `Team` -> `TICKET_PREFIX`, `Workspace` -> `LINEAR_WORKSPACE`, optional `QA assignee ID`, and optional `State In Progress:`/`State In Review:`/`State QA:` (default `Testing`)/`State Dev Complete:` (default the RESOLVED `TRACKER_STATE_DONE` value for this project)/`State Blocked:`/`State Done:`. `TRACKER_DEV_COMPLETE_DECLARED` is `true` when `State Dev Complete:` (or overlay `state_dev_complete`) is declared, tested BEFORE applying the inherited default; a dev-complete lane that sits BEFORE your QA lane needs `Pipeline order:`. Also extract an optional pipeline-order override: `Pipeline order:` -> `TRACKER_PIPELINE_ORDER`, same syntax, validation, and default as the Jira `JIRA_PIPELINE_ORDER` field above.
4. Else: set `TRACKER=none`. States take their defaults (QA `Testing`, `TRACKER_STATE_DEV_COMPLETE="Done"` (the resolved `TRACKER_STATE_DONE` value)); `TRACKER_DEV_COMPLETE_DECLARED=false`; set `TRACKER_PIPELINE_ORDER` to its default `IN_PROGRESS, IN_REVIEW, QA`.

Then merge `.agentic/tracker.yml` (flat `key: value`, case-insensitive keys, `#` lines skipped; a credential-shaped key rejects the whole file): it is sole source when no `AGENTS.md` section resolved or its `tracker:` differs, else its set fields win field by field. A sole-source tracker lacking `TICKET_PREFIX` (plus `JIRA_BASE_URL` or `LINEAR_WORKSPACE`) keeps none of its tracker fields. A sole-source `fibery` tracker needs `FIBERY_WORKSPACE` and a valid `FIBERY_DATABASES` instead, or keeps none; when both sides declare `fibery`, an invalid merged `FIBERY_DATABASES` discards the overlay. The `## Linear` shape guard in `/ds-implement-ticket` Setup runs first and the overlay never suppresses it; nor does it suppress the item 2b Fibery guard.
