<!--
Purpose: Fibery tracker backend (`TRACKER: fibery`) for `/ds-implement-ticket`
         and the commands that share its tracker resolution - config keys,
         the connector tools, ticket ids and URLs, fetch, state discovery,
         writeback, create, and sweep/triage queries.

Public API: Read-only reference document, addressed by its
            `## Fibery tracker` heading and the subsections `### Config`,
            `### Tools`, `### Ids`, `### Fetch`, `### States`,
            `### Writeback`, `### Create`, `### Sweep and triage queries`,
            which other files cite by name.

Upstream deps: none (prose reference only; no code, no runtime execution).
               bin/ds-tracker implements the Config grammar and guard;
               bin/ds-ticket-setup implements the Ids match.

Downstream consumers: content/commands/ds-implement-ticket.md (Setup stub,
                      Phase 0, Phase 1, Phase 9, Phase 11),
                      content/references/tracker-hand-resolution.md (item 2b),
                      content/references/tracker-writeback.md,
                      content/references/tracker-create.md.

Failure modes: Prose reference; does not auto-execute. A stale copy
               diverges from bin/ds-tracker's parser or bin/ds-ticket-setup's
               id match - keep the three in step.

Performance: n/a (static reference document).
-->

## Fibery tracker

Fibery is reached only through the claude.ai connector. `TICKET_PREFIX` is not read for Fibery; the configured database prefixes take its place.

### Config

`AGENTS.md` `## Tracker` keys:

- Required: `TRACKER: fibery`, `FIBERY_WORKSPACE`, `FIBERY_DATABASES`.
- Optional: `FIBERY_VIEW`, `FIBERY_CREATE_FIELDS`, `FIBERY_STATE_IN_PROGRESS`, `FIBERY_STATE_IN_REVIEW`, `FIBERY_STATE_QA`, `FIBERY_STATE_DEV_COMPLETE`, `FIBERY_STATE_BLOCKED`, `FIBERY_STATE_DONE` (each maps to its resolved state value as the `JIRA_STATE_*` keys do; defaults as Linear's), `FIBERY_PIPELINE_ORDER` (same syntax, validation, and default as `JIRA_PIPELINE_ORDER`).
- `FIBERY_WORKSPACE` is the subdomain slug, e.g. `tuckernuck`. Parsing trims whitespace, strips a leading `https://` or `http://` (case-insensitive), a trailing `/`, and a trailing `.fibery.io` (case-insensitive), then lowercases, so `https://Tuckernuck.fibery.io/`, `tuckernuck.fibery.io` and `tuckernuck` all resolve to `tuckernuck`. Its only error is absence (empty after stripping).
- `FIBERY_DATABASES` is comma-separated `[Prefix=]Space/Database`. An omitted prefix defaults to the text after the last `/`. Every prefix must match `^[A-Za-z][A-Za-z0-9_]*$`, so a database named `User Story` needs an explicit `Prefix=`. Space and Database must be non-empty, and prefixes must be unique case-insensitively. Once valid, the value is normalized to explicit entries, e.g. `Task=Space/Task, Bug=Space/Bug`.
- `FIBERY_CREATE_FIELDS` is comma-separated `Field=<entity-uuid>`. Each is set on create only when the target database has a field ending `/<Field>`.
- `FIBERY_VIEW` names a view used by §Sweep and triage queries.

`.agentic/tracker.yml` overlay: reused keys `workspace`, `state_*`, `pipeline_order`, `transitions`; new keys `databases`, `view`, `create_fields`. `prefix` is silently ignored. A sole-source overlay needs `workspace` and a valid `databases`, or keeps none of its tracker fields; when `AGENTS.md` also declares `fibery`, an invalid merged `databases` discards the overlay.

Init: `ds-tracker init --tracker fibery --workspace W --databases D [--view V] [--create-fields F] [--force] [--force-unignored]` (help: `ds-tracker init --tracker fibery -h`; the full `--tracker fibery` or `--tracker=fibery` spelling is required). An invalid `--databases` exits 4.

Guard: a `TRACKER: fibery` section with `FIBERY_WORKSPACE` or `FIBERY_DATABASES` missing, or an invalid `FIBERY_DATABASES`, stops resolution like the `## Linear` guard, with no fall-through to `## Linear`, and the overlay never suppresses it. `ds-tracker resolve` exits 2 with `TRACKER=none` and this text in the tracker object's `_agents_md_guard`:

`Fibery tracker config invalid: <missing FIBERY_WORKSPACE | missing FIBERY_DATABASES | invalid FIBERY_DATABASES: <detail>> - fix the TRACKER: fibery section in AGENTS.md (see tracker-fibery.md §Config).`

### Tools

The connector tools are `mcp__claude_ai_Fibery__*`, loaded as deferred tools: run ToolSearch with `select:` and the tool names before the first call. When they are unavailable, soft-fail with `Fibery connector unavailable - sign in via /mcp.` and treat the tracker step as a fetch or write error. Take argument shapes from the live tool schema.

### Ids

The canonical `TICKET_ID` is `<Prefix>-<fibery/public-id>`, e.g. `Task-4958` or `Bug-947`; the public id is unique per database.

- Id match: `^[A-Za-z][A-Za-z0-9_]*-[0-9]+$`, and the prefix must equal a configured prefix exactly, case included (`task-4958` and `TASK-4958` are not tickets when the prefix is `Task`).
- URL match, e.g. `https://<ws>.fibery.io/Program_Management_(PM)/Task/4958`: the host equals `<FIBERY_WORKSPACE>.fibery.io` (case-insensitive); percent-decode the path and strip `?query` and `#fragment`; match the last three segments `/<S>/<D>/<last>` against each configured database with spaces turned into underscores, Space AND Database both; the public id is the trailing digit run of `<last>` (`^(?:.*-)?(\d+)$`). The id is that database's prefix plus the public id.
- The entity URL for a PR reference block is `https://<FIBERY_WORKSPACE>.fibery.io/<Space>/<Database>/<public-id>`, spaces as underscores.

### Fetch

Call `fetch_by_url` with the entity URL; on failure fall back to `query` on the ticket's database by `fibery/public-id`. On error set `W1_FETCH_FAILED=true`. Put the rich-text fields into the ticket body, each labelled by its field name. Read the comments: those containing `QA` and one of `FAIL`, `PARTIAL`, `BLOCKED`, `failed`, `re-work` go to `PRIOR_QA_COMMENTS`; `COMMENT_THREAD_SUMMARY` is all bodies, 2000 chars max; both are empty on error.

### States

Call `get_databases` with `forQuerying: true` for each configured database; its workflow/state field lists the state names, types and ids. State ids differ per database, so match by name within the ticket's own database. Types: Not started, Started, Finished. A typical Task/Bug workflow: Not started `New`, `Grooming`, `Ready for Dev`, `Blocked`; Started `In Progress`, `Code Review`, `Ready for QA`, `Ready for UAT`, `Ready for Release`; Finished `Done`, `Won't Do`.

### Writeback

Follows `tracker-writeback.md` §Tracker Writeback Helper with `tracker: fibery`:

1. Pre-read the ticket's workflow/state name and type.
2. Rank: Not started < Started < Finished. A BLOCKED-named state ranks as Started. A Finished-type state with a cancellation-type name (Won't Do, Cancelled, Duplicate) is terminal.
3. Transition with `update_entities`, setting the state field to the id of the state whose name matches `target_state` in the ticket's own database (from §States). No match: no write; the diagnostic names the states that list does hold.
4. Comments use `add_comment` with markdown; the PR link goes in as a comment. There is no assignee step.

### Create

The Tracker Create Helper's Fibery branch (`tracker-create.md`): the target database is the one whose prefix case-insensitively equals `TICKET_TYPE` (`feature`, `bug`, `task`), else the first listed database; `TICKET_BODY` goes into its `/Description` field, else into the first comment; apply `FIBERY_CREATE_FIELDS` (a Task needs Feature and Project, a Bug needs Project); `CREATED_TICKET_ID` is `<Prefix>-<public-id>`.

### Sweep and triage queries

With `FIBERY_VIEW` set, read it via `fetch_view_data`. Otherwise `query` each configured database for entities whose state type is not Finished, capped at 100 per database. "Mine" means the `get_me` user appears in the entity's assignments/assignees field; when the database has no such field, say so and ask the operator to pass an explicit list.
