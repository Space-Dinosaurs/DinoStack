# DinoStack - Claude Code Adapter

## What this provides

- **Skill** (`/dinostack`) - loads the full engineering methodology on demand
- **Agents** (11) - architect, debugger, engineer, investigator, orchestration-planner, security-auditor, skeptic, adr-drift-detector, adr-generator, qa-engineer, learnings-agent
- **Commands** (5) - skeptic, memory-update, wrap, init-project, implement
- **Hooks** - UserPromptSubmit risk-classification reminder, Stop context saver, SessionStart main-session MEMORY.md delivery (`hooks/session-start-memory.py`, active only in a repo whose root `CLAUDE.md` carries the `<!-- dinostack:memory-main-only -->` line), UserPromptSubmit prompt-cache keepalive for idle conductor sessions (`hooks/cache-keepalive.py`, default off; on via `cache_keepalive: true`, and `AE_CACHE_KEEPALIVE_DISABLE=1` overrides it), SessionStart `compact` skill reload (`hooks/compact-skill-reload.py`, tells the main session to invoke the `dinostack` skill after a compaction, and on PreToolUse denies its first other tool call once)

## Installation

**One-liner (clone + Claude setup in one step):**

```bash
curl -fsSL https://docs.dinostack.ai/install.sh | bash
```

**Or manually:**

```bash
git clone https://github.com/Space-Dinosaurs/DinoStack.git ~/DinoStack
bash ~/DinoStack/.claude/install.sh
```

Then open Claude Code and ask your agent:

```
Run ~/DinoStack/.claude/install.sh
```

Or run manually from the repo root:

```bash
.claude/install.sh
```

This will:
- Symlink agent definitions into `~/.claude/agents/`
- Symlink commands into `~/.claude/commands/`
- Symlink the engineering skill into `~/.claude/skills/dinostack`
- Add hook entries to `~/.claude/settings.json` (preserves all existing entries)

The script is idempotent - safe to run multiple times.

## Recommended Tools

The install script will prompt to install these optional tools that enhance the engineering workflow.

**CLIs:**
- `gh` - GitHub CLI for PRs, issues, repo management. Install: `brew install gh`
- `agent-browser` - browser verification for UI changes. Install: `npm install -g agent-browser`. Its daemons detach from the session that starts them, so the installer offers to set `AGENT_BROWSER_IDLE_TIMEOUT_MS` in `settings.json`'s `env` block (10 minutes) and a daemon shuts itself and its browser down once no command has arrived for that long. The prompt defaults to declining. Separately, the installer wires `hooks/reap-agent-browsers.py` on SubagentStop and SessionEnd, which closes a session an agent provably opened when that agent ends (see `content/references/worktree-lifecycle.md` §Agent-spawned process lifetime ownership); a daemon it cannot attribute to an agent has no upper bound unless the timeout is set. The clock counts idle time between commands, not session length, so an active run keeps resetting it. The cost: an agent that pauses longer than 10 minutes between browser commands (a long build, a test suite, waiting on a review) loses its browser state, and its next command starts a fresh `about:blank` browser with no cookies, no auth state and no navigation position. The rationale for 10 minutes lives beside `AE_BROWSER_IDLE_TIMEOUT_MS_VALUE` in `.claude/install.sh`. To reverse it, unset that variable or raise it; the next daemon start picks the change up. A daemon already running when the value is written ignores it - the effect begins at the next daemon start.
- `lc` (linearctl) - Linear issue tracking CLI. Install: `npm install -g linearctl`
- `rclone` - file sync for Google Drive access. Install: `brew install rclone`

**MCP Servers:**
- `chrome-devtools` - Chrome DevTools access for page inspection, DOM, network, console. Configured in `~/.claude.json`, registered to launch Chrome **headless** on an **isolated** profile (`--headless --isolated`) so an agent-driven browser leaves no window on your desktop. `--isolated` gives each server its own throwaway profile, so concurrent runs stop contending for one profile directory, where sharing one makes a second server's first page-scoped call fail with `The browser is already running for <path>`. Its costs: profile state (cookies, logins, local storage) does not persist between runs, and a server killed without cleanup can leave a temp profile directory behind. You also give up watching an agent's browser live (screenshots and script evaluation are unaffected); remove `--headless` from that entry's `args` to get the window back, or remove `--isolated` from them to get the persistent shared profile back, and the next session picks up either change. If you installed before these flags shipped, re-running the installer offers to add them to your existing entry; declining leaves the file byte-identical. The migration edits an entry only when every one of its `args` names the `chrome-devtools-mcp` package or is one of the two flags it writes, matched by the option name the server itself reads off each argument - a spelling the server ignores, such as `--Headless`, is a flag this installer does not know rather than one it writes. A value on a flag the migration writes bare (`--headless=false` asks for the window) is reported and left alone rather than called configured. Anything else is reported and left byte-identical: a browser connection (`--browser-url`, `--ws-endpoint`, `--auto-connect`) the server never reads `--headless` for, `--user-data-dir` or `--channel`, which the migration no longer writes or reads at all, or simply a flag this installer does not know. A registration whose `args` do not name `chrome-devtools-mcp` is left alone for the same reason, and there the append is what would be dangerous: it would write the flags alone, a registration that cannot launch. Adding `--headless` by hand only helps where the server launches Chrome itself: a registration that connects to a browser you already run never reads it.

**Plugins:**
- `context7` - library and framework documentation. Enable in Claude Code settings.

All tools are optional. Declining does not affect the core install.

## Permissions

The install script offers to configure `bypassPermissions` mode in `~/.claude/settings.json`. This is the recommended setup for DinoStack - agents need uninterrupted access to Bash, Edit, and Write to work effectively. Constant permission prompts break agent flow and cause subagents to stall.

**What it configures:**

- `defaultMode: "bypassPermissions"` - agents can use tools without prompting
- **Allow list** - `Bash(*)`, the bare `Write` and `Edit` tool rules, and path-scoped `Edit(~/.claude/**)` / `Edit(~/.claude/projects/**)` rules. Only `Edit(path)` rules are matched by Claude Code's file-permission checks - path-scoped `Write(path)` rules are ignored and are migrated out of existing settings that already have the bare `Write` rule (left in place otherwise)
- **Deny list** - blocks destructive commands as a safety net:
  - `git push --force`, `rm -rf`, `git reset --hard`, `git clean -f`
  - `sudo rm`, `dd if=`, `shutdown`, `reboot`
- **Additional directories** - `~/.claude/projects` for cross-session context

The deny list is merged with any existing deny rules - it won't overwrite rules you've already added. You can edit `~/.claude/settings.json` directly to customize.

## Uninstallation

```bash
.claude/uninstall.sh
```

Removes all symlinks and hook entries added by install. Permissions configuration (`bypassPermissions` mode, allow/deny rules) is intentionally preserved - edit `~/.claude/settings.json` manually to revert.

## How it works

The `/dinostack` skill auto-triggers when Claude detects engineering tasks. Each agent and command file includes a prerequisite line that ensures the skill loads first, regardless of entry point.

Rules stay as separate files for maintainability:
- `rules/code-standards.md` - documentation evidence, tool selection, code comments, reuse, quality gates, resource use, and dependencies (per-language defaults, browser verification, and detailed procedures load on trigger from `code-standards-detail.md`)
- `rules/conventions.md` - writing style, project structure, git workflow

Reference docs load on trigger (see Protocol Details in METHODOLOGY.md):
- `references/skeptic-protocol.md`
- `references/subagent-protocol.md`
- `references/agent-team.md`
- `references/design-goals.md`

## Headless conductor lanes

`ds-lane` launches the invoking harness: Codex native `CODEX_THREAD_ID` selects
Codex; Claude native session markers select Claude. Installed binaries never
choose the backend. `AE_ADAPTER` and `DS_LANE_HARNESS=codex|claude` must agree
with native identity. Missing or conflicting identity or live policy refuses
without fallback. `doctor [--json]` reports the selected harness and permission
readiness separately from optional watch views (a detached tmux window inside
tmux; macOS Terminal tabs only with `DS_LANE_VIEWER=terminal`); headless lanes
work without a controlling terminal. Auth and quota are unverified until a run.

Claude uses streaming print mode and accepts live `send`. Codex uses finite
`exec --json` input: live `send` refuses, `close` leaves execution running, and
messages are delivered by `resume` after exit. Both support task markers,
status, tail, reap, wait, stop and exact-session resume. Fatal backend events
override completion markers; a successful turn alone is not task completion.
A Claude lane closes its own input once its turn ends with `LANE-DONE`, so it
exits and frees its slot with no command run. Routine commands reap first,
which also closes a `LANE-BLOCKED` lane's input, so its ruling goes by `resume`
once it has exited. `send` refuses a `done` lane (use `resume` after exit), and
`wait <name>...` blocks until a named lane is done, blocked or dead. `start` and
`resume` end by printing that `ds-lane wait <name>` command, to run as a
background task and again whenever it exits 2 at its ceiling.

Resume uses the original saved executable, config, cwd and permission context,
even when another harness invokes it. Claude preserves its live permission
mode; explicit mode cannot override a different native mode. Codex preserves
supported danger-full-access, read-only or workspace-write sandbox context and
denies unattended escalation (`approval_policy=never`). Unknown policy shapes
refuse. `CODEX_HOME` selects Codex runtime config; `AGENTIC_CONFIG_DIR` remains
an activation binding. Marker-less callers require explicit harness binding
plus Claude `DS_LANE_PERMISSION_MODE` or absolute `DS_LANE_CODEX_CONTEXT_FILE`
containing `{cwd, approval_policy, sandbox_policy}`. Executable overrides are
`DS_LANE_CODEX_BIN` and `DS_LANE_CLAUDE_BIN`. To start a Claude lane on another
account, set `DS_LANE_CLAUDE_CONFIG_DIR` to that account's config dir and leave
`CLAUDE_CONFIG_DIR` as the conductor has it: the lane runs on the lane account,
while its permission mode still comes from the conductor's own transcript.
The variable always sets the lane's `CLAUDE_CONFIG_DIR`, so `~/.claude` there
selects a different macOS keychain entry than an unset variable, and a
conductor with `CLAUDE_CONFIG_DIR` set cannot start a lane with it unset.

Legacy records with `claude_bin` remain Claude. Legacy resume requires
`DS_LANE_LEGACY_CLAUDE_CONFIG_DIR` plus captured Claude init permission mode and
cwd; there is no guessed migration. See the canonical
[runbook conductor procedure](../content/references/runbook-conductor.md) for
launch, pending ruling delivery, and optional watch views. Native Windows
headless detachment and new bridge terminal UI are unsupported.
