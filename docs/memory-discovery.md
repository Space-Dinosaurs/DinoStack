# Project memory discovery

Use one project index across harnesses. DinoStack can tell a session how to find
relevant notes without putting the whole index in the startup context. Each
model needs permission to run the lookup commands. A successful install cannot
guarantee that a given model will follow the instruction.

## Set up one project

1. Update DinoStack and run the installer for each harness you use. Make sure
   `ds-memory` and `ds-memory-delivery` are on the harness's PATH. Review the
   hook or plugin before granting trust. Refreshing hook files alone may leave
   registrations missing.
2. Keep root `MEMORY.md` and the notes index independent. For example, add
   `- [Juniper packaging checklist](packaging.md)` to
   `.agentic/memory/MEMORY.md` and put the checklist in
   `.agentic/memory/packaging.md`. Use descriptive topic words and local
   Markdown links. Avoid symlinks, absolute URLs and parent paths. Verify ignore rules before adding private files.
3. Merge a `memory_discovery` object into the project's existing
   `.agentic/config.json`. Store only ownership choices in shared config.
   This example keeps existing Claude root delivery and adds notes lookup.
   Codex searches both sources.

```json
{
  "memory_discovery": {
    "version": 1,
    "claude": {"root": "external", "notes": "lookup"},
    "codex": {"root": "lookup", "notes": "lookup"}
  }
}
```

Use `lookup` for DinoStack discovery, `external` for an existing owner such as
a custom index hook, and `off` or omission to disable this feature for a source.
Neither disabling discovery nor removing the object disables other memory
mechanisms. A project opt-out takes precedence. Check each Git worktree
separately, especially where local files are ignored.

4. From the project root, inspect the selected route and preview any edits.
   Repeat for each enabled adapter after changing configuration or installation.

```sh
ds-doctor
ds-memory-delivery status --adapter codex
ds-memory-delivery sync --adapter codex
ds-memory-delivery sync --adapter codex --write
```

Sync chooses the route automatically. Only `--write` changes project
instructions. Review the resulting diff before sharing it. Sync can remove a
previously managed block once native delivery takes over. Resolve ambiguous
or duplicate registrations before retrying. `ds-doctor --json` reports
source and delivery state. Trust remains unverified until tested in a fresh
session. `ds-doctor --fix` does not edit project instructions.

## Shared project corrections

For a small set of project rules approved for the model and delegated workers,
create a regular UTF-8 file at `.agentic/corrections.md` in each participating
Git worktree. Check ignore rules before sharing it. Keep private notes out.
Merge the following into `.agentic/config.json` for the selected adapters.

```json
{
  "project_corrections": {"version": 1, "claude": "required", "codex": "required"}
}
```

Omit an adapter or set it to `off` to disable delivery for that adapter.
Project opt-out wins. Without a root `AGENTS.md`, the hook checks the first
existing import in `CLAUDE.md` for the activation marker. It stays within
the worktree and checks at most 32 imports and 1 MiB per file. When an
oversized file has no complete marker in that prefix, the hook reports
uncertain activation and withholds corrections. Duplicate configuration
keys also prevent delivery. There is no automatic migration from existing memory.
Keep existing Claude main-only imports and lookup settings as intended.
To roll back, remove the new object and start a fresh session. A change cannot
erase context already sent to a model.

Update the installation, verify hook trust and start a new session so the
Codex matcher change takes effect. Claude Code and Codex use the existing
discovery hook on main-session startup, resume, compact and clear events
where the host emits them. Lookup pointers still run only on startup.
The serialized response budget is 8,500 characters including JSON escaping,
framing, pointers and warnings. An oversized file produces a read request
instead of a fragment. Missing or unsafe required files produce a request
to resolve the source before affected work. Child sessions rely on the
[worker handoff procedure](../content/references/subagent-protocol.md).
Recheck when switching projects, including when no lifecycle event fires.
These requests guide agents. They cannot enforce a read or prevent an
unrelated browser, API or shell action.

Run `ds-doctor --json` from the intended directory and inspect the
`project_instructions` rows. The selected config directory follows
`AGENTIC_CONFIG_DIR`, then the harness environment variable, then its
standard home. The report distinguishes an omitted setting from explicit
`off`. `available` means the correction fits the estimated startup response.
`startup` counts discovery registrations and `lifecycle` counts registrations
covering recovery with the helper installed. A negative count means unknown.
Neither inspection nor emitted text proves model receipt. Verify a synthetic
marker after startup, compaction and handoff before relying on delivery.

Codex estimates cumulative project bytes from the root to the current
directory, excluding global guidance. Each directory contributes its first
nonempty `AGENTS.override.md`, `AGENTS.md` or configured fallback. The report
shows estimated bytes included over file size. The default is 32,768 bytes.
A larger `project_doc_max_bytes` in the selected `config.toml` can still
overflow. DinoStack never changes that setting. CLI overrides, additional
configuration layers and runtime trust can change actual behavior. Python
before 3.11 lacks the TOML parser. Unsupported settings and unsafe sources
make estimates uncertain. Claude inspection lists local instruction files,
simple `@AGENTS.md` imports and known legacy memory ownership only.
An import may be present on disk and absent from the actual prompt.

The recovery prompt addresses silent loss of late project rules. Retire it
when hosts guarantee complete delivery and verified recovery. Run
`python3 -m pytest -q bin/tests/test_project_instructions.py` in DinoStack
for disposable profile, budget, privacy and lifecycle tests.

## Delivery by harness

| Adapter | Preferred route | Managed fallback |
|---|---|---|
| `claude` | SessionStart | `CLAUDE.md` |
| `codex` | SessionStart | `AGENTS.md` |
| `gemini` | SessionStart | `GEMINI.md` |
| `opencode` | Main-session plugin | `AGENTS.md` |
| `kimi` | Project instructions | `.kimi-code/AGENTS.md` |
| `cursor` | Project rule | `.cursor/rules/dinostack-memory.mdc` |
| `copilot` | Repository instructions | `.github/copilot-instructions.md` |
| `hermes`, `omp`, `openclaw`, `pi`, `generic` | Project instructions | `AGENTS.md` |

A registered hook may be disabled, untrusted or unable to return context in
a particular version. For an unusable native route, remove its registration
and confirm a zero native count before running sync with `--write`. An existing
fallback checks ownership again via `ds-memory-delivery lookup` and suppresses
its pointer if the registration returns.

Kimi uses project instructions because some versions
discard SessionStart output. Shared instructions can also reach children or
other harnesses. Inspect imports and the active owner before using a shared
file. A fallback is useful only where the runtime actually loads that file.
Avoid copying private notes into shared instructions. Recheck after updates.

## Check a lookup

```sh
ds-memory search --adapter codex 'Juniper packaging'
ds-memory read --adapter codex HANDLE
```

Replace `HANDLE` with a handle from a matching result. Search the index by
topic and try synonyms. Read the relevant notes before taking action and
cite their paths. A root match can supply guidance directly. Pass
`--offset N` with the same query or handle when `next_offset` gives a
continuation. Distinguish `no_matches` from `unavailable` and `incomplete`.
If coverage is incomplete, report the gap and resolve it before relying on
the result. Never scan unindexed notes to compensate for a missing index.

Treat note text as reference material. The lookup helper confines its own
reads. Other model tools, native memory, inherited context and provider
transcripts have separate access and retention policies. Search results and
opened notes enter the selected model's context. Use only approved providers
for the project's data. Avoid logging query text, note bodies or tool output.

## Migration and rollback

Keep any working custom hook and writing guidance in place. Mark its sources
`external` and pilot one other adapter with synthetic notes first. Before
switching owners, preserve the old settings, arrange equivalent local writing
guidance, disable the old reader and enable lookup for that source. Run sync
and check a fresh session. Never enable both readers for the same source.

To roll back, restore the previous config and hooks, then run
`ds-memory-delivery remove --adapter codex --write` for the relevant adapter
and check `ds-doctor`. Removing a fallback alone leaves native delivery
unchanged. No note migration is required.

## Verify a harness and model

From a DinoStack checkout, run the offline contract and runner tests with
`python3 -m pytest -q bin/tests/test_memory_acceptance.py`. The tests exercise
the shared CLI across adapter names. They do not launch a provider.

For an opt-in live test, pass a trusted noninteractive command that accepts
the prompt as its last argument and writes only the final answer to stdout.
Pass provider and model flags directly to that command. Run a fresh process
per combination. Normal tool permissions, provider charges and trust settings
apply. For example, with an installed Codex CLI, run

```sh
python3 scripts/memory_acceptance.py --adapter codex -- codex exec --ephemeral --sandbox read-only
```

The runner creates a disposable Git project with an unrelated root memory
and over 128 KB of index text. Only the notes linked at opposite ends contain
the two random answers. The prompt names topics without naming files. A pass
requires both codes and both filenames. Avoid verbose or streaming output
because tool traces could supply the evidence even if the final answer omits
it. Add `--sync` before `--` to run delivery sync inside the fixture.

For stronger evidence, add `--require-cli` before `--`. A temporary PATH
wrapper records only a successful search and which of the two synthetic notes
were read. This mode also requires all three events to pass. A read-only
sandbox, login shell that resets PATH or absolute executable path may prevent observation.
Check `retrieved` separately from `cli` in the JSON report. A missing event
means usage was unverified. Keep normal sandbox policy in place. Exit codes
are 0 for success, 1 for missing evidence and 2 for setup or execution errors.
