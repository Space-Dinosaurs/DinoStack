# Updating

## Quick update (recommended)

Run `ds-update` from any directory, no arguments.

What it does: pulls the latest `main`, rebuilds adapters only if something changed under `content/`, `hooks/`, `bin/`, or the build scripts, resets the version-check cache, and runs `ds-doctor --fix` to repair drifted symlinks or hooks. No TTY required.

Flags:

- `--check` - report how many commits behind you are without pulling
- `--no-doctor` - skip the `ds-doctor --fix` repair step
- `--adapters=cursor,codex` - rebuild only the specified adapters

First time? `ds-update` installs itself to `~/.local/bin/` on your next `./update.sh` or `/ds-update` run; after that it works from anywhere.

## Refreshing an open session

Run `ds-update` once to install the hooks. If you already pulled the change, run `ds-doctor --fix` to sync the local hook snapshot. If your adapter lacks its prompt hook, rerun its installer.

In an active Claude Code or Codex conversation, the first ordinary prompt quietly records a baseline of installed guidance. When file metadata stays unchanged, later prompts skip activation and content checks for refresh. Inactive projects without a baseline recheck activation on each ordinary prompt.

When guidance changes, the hook asks the assistant to reread only the changed sections and handle your request without interrupting running workers. Claude keepalives and background notifications leave the update pending for your next prompt. This works with automatic skill reminders or the Codex continuation guard off.

The check covers the installed skill and methodology, plus Codex's required rule files. Commands, roles and references still load on demand. Each profile keeps file metadata and section fingerprints in `dinostack-refresh/` per installation and session. A missing or damaged record starts a new baseline. The record tracks requests for rereads and cannot confirm what the assistant read.

For updates that predate the baseline or to confirm a full reread, send **DinoStack refresh** as the entire message. Capitalization and surrounding whitespace are ignored. Look for a brief report of what the assistant actually read and any limitations. Send a separate message when you want to resume work.

The prompt asks the assistant to reread installed files from disk. It leaves assignments, approvals, pauses, running workers and other sessions alone. It does not pull updates, change hook registration or reload host settings. Generated adapter files can lag the source tree. A host may still require a restart for new tools or settings.

If an older session lacks the current hook or you get no read report, paste this into the active conversation instead.

> Refresh DinoStack guidance in this conversation only. Reread the trusted installed DinoStack skill, required rules and applicable workflow references from disk now. Use current installed command and role sources for future work, respecting host and user instructions. Preserve the assignment, approvals, pauses and workers. Skip startup actions, installation and updates. Report what you read and any missing or stale sources, then stop without resuming work.

## TUI updater (`./update.sh`)

Run `./update.sh` for an interactive update. It pulls the latest `main` branch and refreshes selected adapters. Uses a native Node.js TUI - arrow keys to navigate, space to toggle adapters, enter to confirm. The `.claude` adapter is always-on (locked, non-toggleable); the TUI is for selecting ADDITIONAL adapters to refresh. Your selections are saved to `~/.agentic/agentic-engineering-config.json` for future runs. Warnings are shown (but non-blocking) if you're not on `main` or have a dirty working tree. Failed adapter installs are reported at the end without aborting the others.

## Non-interactive / CI (`./install-all.sh`)

`./install-all.sh` is the non-interactive counterpart to the `./update.sh` TUI. It discovers every adapter (`.claude` first) and runs each adapter's `install.sh` in one shot - no terminal/TTY required, so it works in scripts and CI. It does not pull from git; run `git pull` first if you want the latest `main`. Activation flags are forwarded verbatim to each adapter, and installs continue on error: any failures are listed in a final summary and the script exits non-zero if at least one adapter failed.

```
./install-all.sh --mode=opt-out --profile=default --identity=<handle>
```

## Manual update

```bash
cd ~/DinoStack
git pull
bash .claude/install.sh    # and/or .cursor/install.sh, .opencode/install.sh
```

## Clean manual refresh (prunes stale symlinks)

```bash
bash .claude/uninstall.sh
git pull
bash .claude/install.sh
```

## Health check and repair (`ds-doctor`)

`ds-doctor` is a health inspector that verifies your install is wired correctly; by default it is read-only, and `--fix` mode performs targeted repairs. Run it any time symlinks feel broken, hooks aren't firing, or you've moved the repo to a new path.

```bash
ds-doctor          # read-only scan; exit 0 = healthy, 1 = findings
ds-doctor --fix    # re-point drifted symlinks (or remove stale ones), repair hook paths, and refresh a stale installed output-style copy; exit 0 = all fixed, 2 = some unfixable
ds-doctor --dry-run  # same as the default scan - enumerate findings without changing anything
```

What it checks (`<config-dir>` below is the active harness config dir: the first of `$AGENTIC_CONFIG_DIR` or `$CLAUDE_CONFIG_DIR` that is set, else `~/.claude`. `install.sh` resolves the same chain, so the two agree for any env-resolved install. They do NOT agree when install.sh was run with its `--config-dir=<dir>` flag, which outranks both env vars and leaves nothing for `ds-doctor` to read - pass the same `AGENTIC_CONFIG_DIR` to `ds-doctor` in that case):

- `repo_dir` in `~/.agentic/agentic-engineering-config.json` points to a valid git repo
- Every managed symlink under `<config-dir>/agents/`, `<config-dir>/commands/`, and `<config-dir>/skills/dinostack/` resolves into `repo_dir`
- Every hook command path in `<config-dir>/settings.json` points into `repo_dir`
- `~/.local/bin/ds-*` and `~/.local/bin/agentic-*` wrappers exist and point into `repo_dir/bin/`
- `~/.local/bin` is on PATH and `ds-lane` resolves to the executable `repo_dir/bin/ds-lane`. A failure exits nonzero even with `--fix` if unresolved. Claude installs also print the result in non-interactive runs. Check `command -v ds-lane`, add `export PATH="$HOME/.local/bin:$PATH"` to your shell profile if needed, then start a new terminal. `--fix` can restore missing links but never edits your profile.
- The git pre-commit hook at `<repo_dir>/.git/hooks/pre-commit` is linked to the managed hook
- The installed `dinostack` output style at `<config-dir>/output-styles/dinostack.md` (a plain-file copy, not a symlink) matches its `repo_dir` source byte-for-byte; `--fix` overwrites it in place when stale
- No enabled Claude Code plugin registers a `PreToolUse` hook on the `Agent`/`Task` spawn tools (a foreign hook of this shape can silently rewrite subagent spawn instructions before Claude Code launches the subagent). **Known limitation:** only `PreToolUse` is checked - a plugin's `SessionStart` or `UserPromptSubmit` hook can inject unconditional context into every session regardless of matcher, and is not detected here; review those hooks by hand for a plugin you don't fully trust. Also, only plugins enabled via the top-level settings.json sibling of the resolved plugins directory (`<config-dir>/settings.json`) are checked - a plugin enabled only in a project-local `.claude/settings.json` is not detected.
- The installed Claude Code CLI (`claude --version`) is outside 2.1.259 to <2.1.287. In transcripts, versions in that range (2.1.261, 2.1.278 and 2.1.280 observed) re-load an isolation worktree's `CLAUDE.md`/`AGENTS.md`/`MEMORY.md` into each subagent, roughly doubling its context; 2.1.258 and earlier showed no reload, and 2.1.287 is the earliest version observed clean. Unobserved versions inside the range are assumed affected, so both bounds are conservative rather than exact. This is a non-blocking WARN that `--fix` cannot repair - run `claude update`. When `claude` is not on PATH (another harness) or its version cannot be read, the check is skipped.

Real files (not symlinks) and symlinks pointing outside any DinoStack repo are skipped rather than flagged.

`--fix` repairs only links and paths that belong to DinoStack. It never runs `install.sh` or rebuilds adapters. Reach for it after moving the repo or if a partial install left something dangling. If a managed symlink's expected in-repo target no longer exists (e.g. a renamed command), `--fix` deletes the stale symlink rather than re-pointing it.

## Safeguards

**Split-brain guard:** bootstrap detects an existing valid install before cloning. If `~/.agentic/agentic-engineering-config.json` already records a live DinoStack git repo at a different path, bootstrap aborts without cloning and prints an update-in-place message like:

```
To update in place: AE_DEST_DIR=<existing> <bootstrap.sh>, or run <existing>/update.sh.
```

The exact message echoes how you invoked bootstrap (the `<bootstrap.sh>` token is whatever you actually ran).

This prevents two clones from diverging while adapters and config point at the wrong one.

**Self-heal on reinstall:** re-running an adapter installer (e.g. `bash .claude/install.sh`) repairs drifted symlinks and stale hook paths instead of clobbering your config. `repo_dir` is updated when stale and never clobbered when it already points at another valid clone, so moving the repo and reinstalling is safe.

**Fast-path on `update.sh`:** `./update.sh` skips the adapter rebuild step when no adapter source has changed since the last pull, so routine updates complete faster.

## Agent-driven update

Ask your coding agent:

```
Pull the latest changes to DinoStack and re-run the installer
```

The agent handles the git pull and runs the installer. It's idempotent - existing symlinks and settings are preserved, new ones are added, and build artifacts are regenerated.

For a clean refresh that also prunes stale symlinks for files removed upstream, ask:

```
Do a clean refresh of DinoStack - uninstall, pull, then reinstall
```
