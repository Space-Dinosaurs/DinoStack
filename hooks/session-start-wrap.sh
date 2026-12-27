#!/usr/bin/env bash
# Purpose: Claude Code SessionStart wrapper for the deferred-wrap feature. It
#          composes NINE concerns into a single fail-open SessionStart hook:
#          (a) the "newer version available" notice (delegated to the existing
#          version-check wrapper); (b) a one-line auth-failed notice when the
#          daemon previously could not authenticate; (c) a one-time migration of
#          deferred-wrap artifacts from the old top-level .agentic/ layout to the
#          new .agentic/wrap/ subdirectory; (d) the self-healing
#          `.agentic/wrap/claude-host` sentinel write (MAJOR-B) plus a guarded,
#          detached launch of the deferred-wrap daemon; (e) a hooks-snapshot
#          staleness nudge (DS-54, hooks/lib/hooks-staleness-core.sh) when the
#          methodology checkout has never been snapshotted, is half-migrated
#          across adapters, or has moved since the last snapshot sync;
#          (f) a deferred-work open-count nudge (bin/ds-defer count) for the
#          Follow-up Ticket Creation Discipline's sink
#          (.agentic/deferred-work.jsonl); (g) a worktree-accumulation
#          nudge (bin/ds-cleanup-worktrees --count-only) when the current
#          project's non-root worktree count is at or above a small
#          threshold - REPORT ONLY, this call site never removes a worktree;
#          (h, DS-189 Unit B) an OPT-IN machine-wide worst-project nudge
#          (bin/ds-cleanup-worktrees --multi-repo --report --count-only
#          --json --max-repos 20), gated on the presence of
#          ~/.agentic/cleanup-worktrees.json, that names the single worst
#          project for stale worktrees across every configured repo when it
#          differs from the current one and clears the same threshold;
#          and (i) the SessionStart worktree sweep: a detached, rate-limited
#          (once per 6 h per repo) `bin/ds-cleanup-worktrees --repo
#          <main-checkout root> --min-age-hours 24` run that DOES remove
#          worktrees its predicate proves removable, logged to
#          ~/.agentic/worktree-reap/<repo>-<sha1(root)[:8]>.log and
#          suppressed by AE_WORKTREE_REAP_DISABLE=1; block (i2) runs the same
#          sweep for every OTHER repo with a log there, claimed by an
#          exclusive per-repo claim file so at most one (i2) run machine-wide
#          sweeps a repo per 6 h (block (i) takes no claim), and skipping any repo that opted out (a
#          .reap-disabled marker written by its own session with the
#          variable set, or the variable in its .claude/settings*.json env).
#          Both worktree nudges (g, h) and the sweeps (i, i2) are skipped when the
#          payload's `source` is `compact`, so compaction does not repeat
#          them; a missing or unreadable `source` keeps them.
#          Claude registers this alongside session-start-memory.py and
#          memory_discovery.py. Only this wrapper runs the version check.
# Public API: bash hooks/session-start-wrap.sh
#             (reads the SessionStart JSON payload on stdin, extracts `cwd`,
#              `source` and `agent_id`;
#              writes a single JSON object to stdout; always exits 0. A
#              non-empty `agent_id` (a subagent compacting) exits at once:
#              no output, no writes, no launches.)
# Upstream deps: hooks/session-start-version-check.sh (version notice),
#                hooks/lib/hooks-staleness-core.sh (hooks-snapshot staleness
#                  nudge),
#                hooks/lib/repo-root.sh (resolve_agentic_root - anchors every
#                  .agentic/ read/write below to the repo root instead of the
#                  raw payload cwd; empty output on resolution failure and
#                  every guarded block SKIPS its write rather than falling
#                  back to $cwd),
#                jq OR a grep/sed fallback (extract `cwd`, `source` and
#                  `agent_id` from stdin),
#                node + hooks/wrap-daemon.js (detached daemon launch),
#                .agentic/config.json (`deferred_wrap_daemon` toggle),
#                AGENTIC_WRAP_DAEMON env var (loop-guard),
#                hooks/lib/wrap-marker.js (wrapLockProvablyStaleLegacy - migration),
#                hooks/lib/repo-dir-fallback.sh (resolve_ae_repo_dir_with_fallback -
#                  locates bin/ds-defer for the deferred-work nudge and
#                  bin/ds-cleanup-worktrees for the worktree-accumulation nudge;
#                  tries scripts/lib/repo-dir.sh first, falls back to reading
#                  $HOME/.agentic/agentic-engineering-config.json via python3
#                  and validating with git when that lib is absent, e.g. the
#                  deployed hooks-snapshot layout),
#                bin/ds-defer (deferred-work open-count query for the nudge;
#                  optional - a missing/unresolvable binary just yields an
#                  empty message piece via the `command -v ds-defer` fallback),
#                bin/ds-cleanup-worktrees (worktree-count query for the nudge,
#                  invoked --count-only, and the detached sweep; optional - a
#                  missing/unresolvable binary just yields an empty message
#                  piece and no sweep via the `command -v ds-cleanup-worktrees`
#                  fallback), python3 (bin/ds-cleanup-worktrees is a Python CLI;
#                  also hashes the sweep log name),
#                ~/.agentic/worktree-reap/<repo>-<sha1(root)[:8]>.log (the
#                  sweep's append-only log; its mtime is the 6 h rate stamp),
#                ~/.agentic/session-notices/{version,deferred-<repo>-
#                  <sha1(root)[:8]>} (local date the notice was last shown;
#                  see notice_due/notice_shown),
#                CLAUDE_CODE_SESSION_ATTENDED, CLAUDE_CODE_ENTRYPOINT (tell a
#                  start the operator sees from a headless one).
# Downstream consumers: Claude Code SessionStart hook, wired via
#                       ~/.claude/settings.json by .claude/install.sh.
# Failure modes: ALWAYS exits 0 (fail-open). A missing field, missing jq,
#                missing config, or a daemon-launch error never blocks the
#                session. The sentinel write is create-if-absent and swallows
#                every fs error. The migration block is fully || true-guarded
#                (set -euo pipefail safe) and never blocks the session. The
#                staleness nudge (hooks-staleness-core.sh) is itself fail-open
#                and always exits 0; a missing script or any internal error
#                just yields an empty message piece. The deferred-work nudge
#                is likewise fail-open: an unresolvable bin/ds-defer, a
#                nonzero exit, or non-numeric output all degrade silently to
#                an empty message piece (`2>/dev/null || true`), never a
#                blocked session. The worktree-accumulation nudge (DS-189
#                Unit B: two failure classes, deliberately NOT symmetric)
#                degrades SILENTLY when DS_CLEANUP_BIN is unresolved (very
#                common in the deployed hooks-snapshot layout, per the
#                Upstream deps note below - no error, this is steady state)
#                or when `cwd` is not inside a git work tree (nothing to
#                report on). It surfaces a VISIBLE message naming the exit
#                code ONLY when the binary IS resolved, `cwd` IS a git work
#                tree, and the subprocess itself genuinely fails - that
#                combination is an actionable signal, not noise. The
#                --count-only call NEVER removes a worktree regardless of
#                the count. The SessionStart worktree sweep is the one
#                mutating call: it is detached with every fd redirected, so
#                its failure or duration never reaches the session; any
#                failure resolving the main-checkout root or the log name,
#                or a log written in the last 6 h, launches nothing. The
#                machine-wide worst-project nudge
#                (DS-189 Unit B, opt-in) is fully fail-open on every path:
#                absent ~/.agentic/cleanup-worktrees.json, unresolved
#                DS_CLEANUP_BIN, exit code outside {0,1} (this includes the
#                usage-error exit 2 a freshly-scaffolded EMPTY --init-config
#                skeleton produces - by design, so an empty config yields
#                silence rather than a failing call every session), a
#                timeout, or unparsable JSON output all degrade silently to
#                no message piece - never a blocked session, and never a
#                mutation (the entire call chain is --count-only/--report,
#                structurally read-only).
#                There is NO stale-sweep (CRITICAL-A): this script never
#                promotes a marker, it only relocates old-layout artifacts once
#                per project, self-heals the sentinel, and conditionally launches
#                the daemon.
# Performance: one subshell to the version-check core (sub-10ms read path, no
#              blocking network), one defensive stdin parse, a migration sweep
#              (fast: mv only needed when old-path files exist), one subshell
#              to the staleness core (a handful of file checks, fail-open), one
#              `bin/ds-defer count` subprocess for the deferred-work nudge (a
#              single-file JSONL read, no network - runs on EVERY session
#              start for EVERY project, not just when the sink is non-empty),
#              one `bin/ds-cleanup-worktrees --count-only` subprocess for the
#              worktree-accumulation nudge - a SINGLE `git worktree list
#              --porcelain` call, no network, no per-entry `git status`/
#              `git ls-remote`/`git merge-base`/`gh` calls of any kind (round-2
#              Skeptic Major 4/5 correction: the FIRST-round implementation
#              used `--dry-run --no-gh`, which still ran full per-entry
#              evaluation including `git ls-remote` - measured 14.94s against
#              this repo's live 38-worktree checkout on 2026-08-11, the exact
#              opposite of "no network" this section previously claimed.
#              `--count-only` measured 55ms against the same checkout at 37
#              worktrees on 2026-08-11 via `time python3 bin/ds-cleanup-worktrees
#              --repo <repo> --count-only` - see bin/ds-cleanup-worktrees's own
#              `--count-only` flag description for the mechanism), runs on
#              EVERY session start for EVERY project, same cadence as the
#              deferred-work nudge, plus (DS-189 Unit B) at most one
#              additional `--multi-repo --report --count-only --json
#              --max-repos 20` subprocess for the machine-wide nudge -
#              OPT-IN (skipped entirely when ~/.agentic/cleanup-worktrees.json
#              is absent, the common case), and bounded even when it does
#              run: `--max-repos 20` caps per-repo git-call cost regardless
#              of config size, and a `timeout`/`gtimeout` 5s wrapper bounds
#              wall-clock when coreutils timeout is available (degrades to
#              the --max-repos bound alone, no wall-clock cap, on stock
#              macOS without Homebrew) - and at most one detached daemon
#              spawn that the hook never waits on. Plus at most two forks for
#              the detached worktree sweeps (i) and (i2): root/log
#              resolution, the rate checks and the claims all run after the
#              fork, so the hook itself waits on none of it. When `source`
#              is `compact`, none of the worktree subprocesses above
#              (`--count-only`, the machine-wide `--multi-repo` call, the
#              sweeps) run at all.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# --- Capture the SessionStart payload from stdin (we need `cwd`) ---
# The version-check wrapper discards stdin; here we must read it. Never block:
# if no payload arrives, `payload` is empty and `cwd` falls back to PWD.
payload=""
payload="$(cat 2>/dev/null || true)"

# --- Extract `cwd` defensively: jq when present, else a grep/sed fallback ---
extract_cwd() {
  local json="$1"
  local val=""
  if [[ -z "$json" ]]; then
    return 0
  fi
  if command -v jq >/dev/null 2>&1; then
    val="$(printf '%s' "$json" | jq -r '.cwd // empty' 2>/dev/null || true)"
  fi
  if [[ -z "$val" ]]; then
    # Fallback: first "cwd": "..." occurrence. Tolerates surrounding whitespace.
    val="$(printf '%s' "$json" \
      | grep -o '"cwd"[[:space:]]*:[[:space:]]*"[^"]*"' \
      | head -n1 \
      | sed -E 's/.*:[[:space:]]*"([^"]*)"/\1/' 2>/dev/null || true)"
  fi
  printf '%s' "$val"
}

cwd="$(extract_cwd "$payload")"
# Fall back to the process working directory when the payload omits cwd.
if [[ -z "$cwd" ]]; then
  cwd="${PWD:-.}"
fi

# --- Extract a top-level string field with jq ---
# Only when jq is missing or fails, grep for the key instead. That pattern
# requires an unescaped `"source"` key, so a `\"source\"` inside another string
# value cannot match it, but a key of the same name in a nested object can.
extract_field() {
  local json="$1"
  local key="$2"
  local val=""
  if [[ -z "$json" ]]; then
    return 0
  fi
  if ! val="$(printf '%s' "$json" | jq -r --arg key "$key" '.[$key] // empty' 2>/dev/null)"; then
    val="$(printf '%s' "$json" \
      | grep -o "\"$key\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" \
      | head -n1 \
      | sed -E 's/.*:[[:space:]]*"([^"]*)"/\1/' 2>/dev/null || true)"
  fi
  printf '%s' "$val"
}

# SessionStart also runs when a subagent compacts; everything below is
# main-session work.
if [[ -n "$(extract_field "$payload" agent_id)" ]]; then
  exit 0
fi

# startup / resume / clear / compact
session_source="$(extract_field "$payload" source)"

# --- Resolve the repo root ONCE, immediately after cwd is known ---
# Anchors every .agentic/ read/write below to the repo root instead of the
# raw payload cwd. On resolution failure resolved_root is an EMPTY STRING
# and every guarded block below SKIPS its .agentic/ write entirely - never
# falls back to $cwd, which would silently reproduce the bug this resolver
# exists to fix. See hooks/lib/repo-root.sh.
# shellcheck source=./lib/repo-root.sh
source "$SCRIPT_DIR/lib/repo-root.sh"
resolved_root="$(resolve_agentic_root "$cwd")"

# --- (a) Version-update notice: reuse the existing version-check wrapper ---
# It emits a JSON object; we want only its `systemMessage` text. Re-feed the
# original payload on stdin (it drains and ignores it). Fail-open to empty.
version_msg=""
VERSION_CHECK="$SCRIPT_DIR/session-start-version-check.sh"
if [[ -f "$VERSION_CHECK" ]]; then
  version_json="$(printf '%s' "$payload" | bash "$VERSION_CHECK" 2>/dev/null || true)"
  if [[ -n "$version_json" ]]; then
    version_msg="$(printf '%s' "$version_json" | python3 -c "
import json, sys
try:
    print(json.load(sys.stdin).get('systemMessage', '') or '')
except Exception:
    print('')
" 2>/dev/null || true)"
  fi
fi

# --- (a2) Hooks-snapshot staleness nudge (DS-54) ---
# Prints at most one line describing the methodology checkout's hook-snapshot
# state (half_applied / never_migrated / stale_but_stable), or nothing when
# current. Fully fail-open; a missing script or any internal error just
# leaves this piece empty.
staleness_msg=""
HOOKS_STALENESS_CORE="$SCRIPT_DIR/lib/hooks-staleness-core.sh"
if [[ -f "$HOOKS_STALENESS_CORE" ]]; then
  staleness_msg="$(bash "$HOOKS_STALENESS_CORE" 2>/dev/null || true)"
fi

# --- (b) One-time migration: relocate old-layout artifacts to .agentic/wrap/ ---
# Runs BEFORE the .claude-host self-heal and daemon launch so no lock is held yet.
# Every command is || true-guarded (set -euo pipefail safety; a failure must never
# abort the SessionStart hook or skip the daemon launch).
# ACCEPTED cross-version window: if an OLD-code session and a NEW-code session run
# concurrently during an in-place upgrade, they may use different lock paths
# (.agentic/wrap.lock vs .agentic/wrap/lock). This race is bounded to a transient
# recency-label discrepancy in context.md (a convenience label, not committed work).
# It self-heals on the next clean SessionStart once both sessions use new-code.
# No "lost-update" of committed work occurs; the window is accepted and documented.
if [[ -n "$resolved_root" ]]; then
{
  wd="$resolved_root/.agentic"
  STALE_MS=1800000  # 30 * 60 * 1000 ms - matches daemon default reclaim window

  # Ensure destination directories exist (idempotent).
  mkdir -p "$wd/wrap" "$wd/wrap/heartbeats" 2>/dev/null || true

  # --- Simple file/dir relocation (OLD -> NEW, idempotent via [ ! -e NEW ]) ---
  [ -e "$wd/.last-wrap"              ] && [ ! -e "$wd/wrap/last-wrap"             ] && mv "$wd/.last-wrap"              "$wd/wrap/last-wrap"              || true
  [ -e "$wd/wrap-daemon.pid"         ] && [ ! -e "$wd/wrap/daemon.pid"            ] && mv "$wd/wrap-daemon.pid"         "$wd/wrap/daemon.pid"             || true
  [ -e "$wd/wrap-daemon.log"         ] && [ ! -e "$wd/wrap/daemon.log"            ] && mv "$wd/wrap-daemon.log"         "$wd/wrap/daemon.log"             || true
  [ -e "$wd/wrap-daemon.log.1"       ] && [ ! -e "$wd/wrap/daemon.log.1"          ] && mv "$wd/wrap-daemon.log.1"       "$wd/wrap/daemon.log.1"           || true
  [ -e "$wd/wrap-daemon-auth-failed" ] && [ ! -e "$wd/wrap/daemon-auth-failed"    ] && mv "$wd/wrap-daemon-auth-failed" "$wd/wrap/daemon-auth-failed"     || true
  [ -e "$wd/.stop-deferred-activity.jsonl" ] && [ ! -e "$wd/wrap/deferred-activity.jsonl" ] && mv "$wd/.stop-deferred-activity.jsonl" "$wd/wrap/deferred-activity.jsonl" || true
  [ -e "$wd/.claude-host"                  ] && [ ! -e "$wd/wrap/claude-host"              ] && mv "$wd/.claude-host"                  "$wd/wrap/claude-host"              || true

  # --- Marker relocation: wrap-pending-<sid>.json -> wrap/pending-<sid>.json ---
  # Strip the "wrap-" prefix from the basename when moving into the new directory.
  for old_marker in "$wd"/wrap-pending-*.json; do
    [ -e "$old_marker" ] || continue
    b="$(basename "$old_marker")"
    new_marker="$wd/wrap/${b#wrap-}"
    [ ! -e "$new_marker" ] && mv "$old_marker" "$new_marker" || true
  done

  # --- Heartbeat relocation: .heartbeats/<sid> -> wrap/heartbeats/<sid> ---
  if [ -d "$wd/.heartbeats" ]; then
    for hb in "$wd/.heartbeats/"*; do
      [ -e "$hb" ] || continue
      mv "$hb" "$wd/wrap/heartbeats/$(basename "$hb")" 2>/dev/null || true
    done
    rmdir "$wd/.heartbeats" 2>/dev/null || true
  fi

  # --- Lock relocation: only when PROVABLY stale (never yanks a live lock) ---
  # Uses wrapLockProvablyStaleLegacy from the lib (exit 0 = stale = move; else KEEP).
  # Fail-open: any node error is treated as KEEP (|| true).
  if [ -e "$wd/wrap.lock" ] && [ ! -e "$wd/wrap/lock" ]; then
    if node -e 'try{const l=require(process.argv[1]); process.exit(l.wrapLockProvablyStaleLegacy(process.argv[2], Number(process.argv[3]))?0:1)}catch(_){process.exit(1)}' "$SCRIPT_DIR/lib/wrap-marker.js" "$resolved_root" "$STALE_MS" 2>/dev/null; then
      mv "$wd/wrap.lock" "$wd/wrap/lock" || true
    fi
  fi

  # --- Drain-temp sweep: remove orphaned rename-drain temps from any path ---
  # NEW path (post-migration):
  rm -f "$wd/wrap/deferred-activity.jsonl.draining."* 2>/dev/null || true
  # OLD path (one-time, for sessions that crashed mid-drain before migration):
  rm -f "$wd/.stop-deferred-activity.jsonl.draining."* 2>/dev/null || true
} || true
fi

# --- (b) Auth-failed notice: surface a one-liner when the daemon flagged it ---
auth_msg=""
if [[ -n "$resolved_root" ]] && [[ -f "$resolved_root/.agentic/wrap/daemon-auth-failed" ]]; then
  auth_msg="deferred-wrap daemon could not authenticate; run \`claude auth login\` (see .agentic/wrap/daemon-auth-failed)."
fi

# --- (c) Self-heal the .agentic/wrap/claude-host sentinel (MAJOR-B) ---
# UNCONDITIONAL: not suppressed by the AGENTIC_WRAP_DAEMON loop-guard. Writing a
# true fact is harmless; it only gates Step-0a staging (itself guard-suppressed).
# create-if-absent, fully fail-open. This is what activates the feature on
# existing installs without an install.sh re-run. Guarded on resolved_root:
# this is the single highest-volume litter producer in the repo when
# unguarded (unconditional mkdir -p at a drifted cwd).
if [[ -n "$resolved_root" ]]; then
{
  mkdir -p "$resolved_root/.agentic/wrap" 2>/dev/null || true
  if [[ ! -f "$resolved_root/.agentic/wrap/claude-host" ]]; then
    : > "$resolved_root/.agentic/wrap/claude-host" 2>/dev/null || true
  fi
} || true
fi

# --- (d) Launch the deferred-wrap daemon detached (toggle true, not guarded) ---
# Gate 1: never spawn a daemon from inside a daemon-driven headless run.
# Gate 2: only when `deferred_wrap_daemon` is true in the project config.
# Mirrors the version-check-core.sh detached fire-and-forget pattern.
daemon_enabled() {
  [[ -n "$resolved_root" ]] || return 1
  local config="$resolved_root/.agentic/config.json"
  [[ -f "$config" ]] || return 1
  python3 -c "
import json, sys
try:
    with open(sys.argv[1]) as f:
        sys.exit(0 if json.load(f).get('deferred_wrap_daemon') is True else 1)
except Exception:
    sys.exit(1)
" "$config" 2>/dev/null
}

if [[ "${AGENTIC_WRAP_DAEMON:-}" != "1" ]] && daemon_enabled; then
  DAEMON="$SCRIPT_DIR/wrap-daemon.js"
  if [[ -f "$DAEMON" ]] && command -v node >/dev/null 2>&1; then
    # Detached, fully-redirected so the hook returns immediately and never
    # blocks on the daemon. The daemon owns its own singleton pid lock, so a
    # redundant launch is a cheap no-op. Deliberately passes the raw $cwd,
    # not $resolved_root: wrap-daemon.js resolves internally via
    # hooks/lib/repo-root.js (resolveAgenticCwd) at every .agentic/ access.
    nohup node "$DAEMON" "$cwd" </dev/null >/dev/null 2>&1 &
    disown 2>/dev/null || true
  fi
fi

# shellcheck source=./lib/repo-dir-fallback.sh
source "$SCRIPT_DIR/lib/repo-dir-fallback.sh"
resolve_ae_repo_dir_with_fallback

# --- Worktree count: one `ds-cleanup-worktrees --count-only` call, read by
# the SessionStart worktree sweep right below and by the worktree-
# accumulation nudge further down. Runs outside the AGENTIC_QUIET gate
# because the sweep is an action, not output. Skipped on `compact`.
# DS_CLEANUP_BIN resolves from AE_REPO_DIR first, PATH second; the deployed
# hooks-snapshot layout does NOT include the rest of bin/, so it is often
# absent there and everything below silently degrades. ---
nonroot_count=""
cleanup_rc=0
cleanup_summary=""
worktree_count_ran=0
if [[ "$session_source" != "compact" ]]; then
  if [[ -n "${AE_REPO_DIR:-}" ]] && [[ -x "$AE_REPO_DIR/bin/ds-cleanup-worktrees" ]]; then
    DS_CLEANUP_BIN="$AE_REPO_DIR/bin/ds-cleanup-worktrees"
  fi
  if [[ -z "${DS_CLEANUP_BIN:-}" ]] && command -v ds-cleanup-worktrees >/dev/null 2>&1; then
    DS_CLEANUP_BIN="$(command -v ds-cleanup-worktrees)"
  fi
  if [[ -n "${DS_CLEANUP_BIN:-}" ]] && git -C "$cwd" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    # `--count-only` (round-2 Skeptic Major 4): only the `entries=N` count
    # is needed here (N includes the main worktree, so the non-root count
    # is N-1) - zero network calls, zero per-entry `git` calls beyond the
    # single `git worktree list --porcelain` --count-only itself needs.
    worktree_count_ran=1
    cleanup_summary="$(python3 "$DS_CLEANUP_BIN" --repo "$cwd" --count-only 2>/dev/null)" || cleanup_rc=$?
    if [[ $cleanup_rc -eq 0 ]] && [[ "$cleanup_summary" =~ entries=([0-9]+) ]]; then
      nonroot_count=$((BASH_REMATCH[1] - 1))
    fi
  fi
fi

# --- SessionStart worktree sweep: a detached `ds-cleanup-worktrees` run
# against the main checkout, with `--min-age-hours 24` pinned (DS-245: the
# age floor is off unless supplied, and nobody watches this run). Launched
# only when not a compact, AE_WORKTREE_REAP_DISABLE is unset, there is at
# least one non-root worktree, and this repo's sweep log
# ~/.agentic/worktree-reap/<repo-basename>-<sha1(root)[:8]>.log is absent
# or older than 6 h (its mtime is the rate-limit stamp, touched before the
# launch). Everything after the fork - root and log resolution, the rate
# check - runs in the detached subshell, so the hook pays one fork and
# never waits; every fd is redirected, so no harness pipe is held open.
# The inherited cwd is kept deliberately: the tool's SELF gate then also
# protects the worktree this session started in. ---
if [[ -z "${AE_WORKTREE_REAP_DISABLE:-}" ]] && [[ -n "$nonroot_count" ]] && [[ "$nonroot_count" -ge 1 ]]; then
  (
    trap '' HUP
    common_dir="$(git -C "$cwd" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || exit 0
    [[ "$common_dir" == */.git ]] || exit 0
    reap_root="${common_dir%/.git}"
    reap_id="$(python3 -c 'import hashlib, sys; print(hashlib.sha1(sys.argv[1].encode()).hexdigest()[:8])' "$reap_root" 2>/dev/null)" || exit 0
    [[ -n "$reap_id" ]] || exit 0
    reap_log="$HOME/.agentic/worktree-reap/$(basename "$reap_root")-${reap_id}.log"
    if [[ -e "$reap_log" ]] && [[ -z "$(find "$reap_log" -mmin +360 2>/dev/null)" ]]; then
      exit 0
    fi
    mkdir -p "$(dirname "$reap_log")" 2>/dev/null || exit 0
    printf '=== reap %s pid %s root %s ===\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${BASHPID:-$$}" "$reap_root" >>"$reap_log" 2>/dev/null || exit 0
    exec nohup python3 "$DS_CLEANUP_BIN" --repo "$reap_root" --min-age-hours 24 </dev/null >>"$reap_log" 2>&1
  ) </dev/null >/dev/null 2>&1 &
  disown 2>/dev/null || true
fi

# --- (i2) Machine-wide worktree sweep: the same `--min-age-hours 24` sweep
# for every OTHER repo with a log in ~/.agentic/worktree-reap/, so a repo
# nobody reopens is still swept. Line 1 of each log names that repo's main
# checkout. A repo is skipped when it is the current one (block (i) owns
# it), its root is no longer a main checkout, its log was written in the
# last 6 h, or it opted out: a <log-stem>.reap-disabled marker (written by
# any session of that repo started with AE_WORKTREE_REAP_DISABLE set,
# cleared by the next one without it), or the variable set in its
# .claude/settings.json or settings.local.json (a file that fails to parse
# counts as opted out). A stale repo is claimed by an O_EXCL create of
# <log-stem>.claim.<epoch/21600>, so at most one (i2) run machine-wide
# sweeps it per 6 h bucket; block (i) takes no claim. Every claim is taken before the first sweep
# runs; the sweeps then run one after another. A repo with no non-root
# worktree writes a `register` header to its own log, since block (i)
# never creates one for it. Launched only when not a compact and
# DS_CLEANUP_BIN resolved; as in block (i), all of it runs after the fork
# with every fd redirected. ---
if [[ "$session_source" != "compact" ]] && [[ -n "${DS_CLEANUP_BIN:-}" ]]; then
  (
    trap '' HUP
    reap_dir="$HOME/.agentic/worktree-reap"
    cur_root=""
    cur_stem=""
    cur_common="$(git -C "$cwd" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || cur_common=""
    if [[ "$cur_common" == */.git ]]; then
      cur_root="${cur_common%/.git}"
      cur_id="$(python3 -c 'import hashlib, sys; print(hashlib.sha1(sys.argv[1].encode()).hexdigest()[:8])' "$cur_root" 2>/dev/null)" || cur_id=""
      if [[ -n "$cur_id" ]]; then
        cur_stem="$reap_dir/$(basename "$cur_root")-${cur_id}"
      fi
    fi
    if [[ -n "${AE_WORKTREE_REAP_DISABLE:-}" ]]; then
      if [[ -n "$cur_stem" ]]; then
        mkdir -p "$reap_dir" 2>/dev/null || exit 0
        : >"$cur_stem.reap-disabled" 2>/dev/null || true
      fi
      exit 0
    fi
    if [[ -n "$cur_stem" ]]; then
      rm -f "$cur_stem.reap-disabled" 2>/dev/null || true
      if [[ "$nonroot_count" == "0" ]] && [[ ! -e "$cur_stem.log" ]]; then
        mkdir -p "$reap_dir" 2>/dev/null || true
        printf '=== register %s pid %s root %s ===\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${BASHPID:-$$}" "$cur_root" >>"$cur_stem.log" 2>/dev/null || true
      fi
    fi
    [[ -d "$reap_dir" ]] || exit 0
    bucket=$(( $(date +%s) / 21600 ))
    claimed_roots=()
    claimed_logs=()
    for log in "$reap_dir"/*.log; do
      if [[ ! -f "$log" ]]; then continue; fi
      if [[ -z "$(find "$log" -mmin +360 2>/dev/null)" ]]; then continue; fi
      stem="${log%.log}"
      root="$(head -n 1 "$log" 2>/dev/null | sed -E -n 's/^=== (reap|register) [^ ]+ pid [0-9]+ root (.*) ===$/\2/p')" || root=""
      if [[ -z "$root" ]] || [[ "$root" == "$cur_root" ]] || [[ ! -d "$root" ]]; then continue; fi
      if [[ "$(git -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" != "$root/.git" ]]; then continue; fi
      if [[ -e "$stem.reap-disabled" ]]; then continue; fi
      if ! python3 -c '
import json, os, sys
for path in sys.argv[1:]:
    if os.path.exists(path):
        with open(path) as handle:
            value = json.load(handle).get("env", {}).get("AE_WORKTREE_REAP_DISABLE")
        if value not in (None, ""):
            sys.exit(1)
' "$root/.claude/settings.json" "$root/.claude/settings.local.json" 2>/dev/null; then continue; fi
      if ! ( set -C; : >"$stem.claim.$bucket" ) 2>/dev/null; then continue; fi
      printf '=== reap %s pid %s root %s ===\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${BASHPID:-$$}" "$root" >>"$log" 2>/dev/null || continue
      claimed_roots+=("$root")
      claimed_logs+=("$log")
    done
    i=0
    while [[ $i -lt ${#claimed_roots[@]} ]]; do
      nohup python3 "$DS_CLEANUP_BIN" --repo "${claimed_roots[$i]}" --min-age-hours 24 </dev/null >>"${claimed_logs[$i]}" 2>&1 || true
      i=$((i + 1))
    done
    find "$reap_dir" -maxdepth 1 -name '*.claim.*' -mmin +720 -delete 2>/dev/null || true
  ) </dev/null >/dev/null 2>&1 &
  disown 2>/dev/null || true
fi

# --- Compose + emit a single JSON object ---
# Join every non-empty message piece (version notice, auth-failed notice,
# hooks-snapshot staleness nudge) with a blank line. When all pieces are
# empty, emit a bare suppressOutput object. AGENTIC_QUIET=1 suppresses the
# user-facing message but still satisfies the SessionStart JSON contract.
combined=""
version_stamp=""
defer_stamp=""
if [[ "${AGENTIC_QUIET:-}" != "1" ]]; then
  # --- Once a day: the version notice machine-wide, the deferred-work notice
  # per project. A stamp holds the local date its notice was last shown; one
  # that is missing or unreadable means "not shown yet". ---
  notice_dir="$HOME/.agentic/session-notices"
  today="$(date +%Y-%m-%d || true)"
  notice_due() {
    [[ "$(cat "$1" 2>/dev/null || true)" != "$today" ]]
  }
  if [[ -n "$version_msg" ]]; then
    version_stamp="$notice_dir/version"
    notice_due "$version_stamp" || version_msg=""
  fi

  # --- Deferred-work open-count nudge (4th contributor). Resolved via
  # hooks/lib/repo-dir-fallback.sh's resolve_ae_repo_dir_with_fallback
  # (shared with hooks/lib/version-check-core.sh; tries scripts/lib/
  # repo-dir.sh's resolve_repo_dir first, falls back inline when that lib
  # is absent) rather than trusting PATH - ~/.local/bin (where install.sh
  # symlinks ds-defer) is not reliably on the PATH a GUI-launched harness
  # inherits, and grepping hooks/ turns up zero existing "command -v ds-*"
  # call sites to imitate. This hook runs from the hooks-snapshot dir in
  # production (~/.agentic/hooks-snapshot/DinoStack-<hash>/hooks/), which
  # sync_hooks_snapshot (scripts/lib/hooks-snapshot.sh) copies `hooks/`
  # wholesale plus bin/ds-identity and, conditionally, .codex/config/hooks.json,
  # .codex/hooks, .gemini/hooks, and .kimi/hooks - NOT the rest of `bin/`,
  # and NOT `scripts/` at all - so
  # both $SCRIPT_DIR/../scripts/lib/repo-dir.sh AND
  # $SCRIPT_DIR/../bin/ds-defer are absent in the deployed layout. The
  # repo-dir-fallback.sh inline branch is therefore what actually resolves
  # AE_REPO_DIR in production, not a rare degraded path; the DS_DEFER_BIN
  # existence check right below is what handles ds-defer itself being
  # absent from the snapshot (falls through to the `command -v ds-defer`
  # branch). AE_REPO_DIR was resolved above, before the worktree count. ---
  defer_msg=""
  if [[ -n "${AE_REPO_DIR:-}" ]] && [[ -x "$AE_REPO_DIR/bin/ds-defer" ]]; then
    DS_DEFER_BIN="$AE_REPO_DIR/bin/ds-defer"
  fi
  if [[ -z "${DS_DEFER_BIN:-}" ]] && command -v ds-defer >/dev/null 2>&1; then
    DS_DEFER_BIN="$(command -v ds-defer)"
  fi
  if [[ -n "${DS_DEFER_BIN:-}" ]]; then
    defer_count="$("$DS_DEFER_BIN" count --repo "$cwd" --status open 2>/dev/null || true)"
    if [[ "$defer_count" =~ ^[0-9]+$ ]] && [[ "$defer_count" -gt 0 ]]; then
      defer_msg="${defer_count} deferred-work item(s) pending in this project - see .agentic/deferred-work.jsonl or run \`ds-defer list --repo .\`."
      defer_root="${resolved_root:-$cwd}"
      defer_id="$(python3 -c 'import hashlib, sys; print(hashlib.sha1(sys.argv[1].encode()).hexdigest()[:8])' "$defer_root" 2>/dev/null || true)"
      if [[ -n "$defer_id" ]]; then
        defer_stamp="$notice_dir/deferred-$(basename "$defer_root")-$defer_id"
        notice_due "$defer_stamp" || defer_msg=""
      fi
    fi
  fi

  # --- Worktree-accumulation nudge (5th contributor). Report-only: it reads
  # the count computed above (report-only for THIS --count-only call site;
  # the SessionStart worktree sweep above is the mutating one).
  #
  # DS-189 Unit B: two-failure-class handling, decided (do not deviate):
  #   - DS_CLEANUP_BIN unresolved (the common case, since the deployed
  #     hooks-snapshot layout omits the rest of bin/) -> SILENT. Not an
  #     error - it's the expected steady state on most machines and
  #     install.sh never mentions this binary.
  #   - $cwd is not inside a git work tree -> SILENT. Not an error either -
  #     nothing worktree-shaped exists to report on.
  #   - DS_CLEANUP_BIN resolved AND $cwd is a git work tree AND the
  #     subprocess itself genuinely fails (nonzero exit, or output that
  #     doesn't parse) -> VISIBLE, names the exit code, points at the
  #     direct command to diagnose. This is the only branch that was
  #     silent before DS-189 and is now surfaced, since a resolved binary
  #     failing inside a real repo is an actionable signal, not noise.
  worktree_msg=""
  WORKTREE_NUDGE_THRESHOLD=5
  if [[ "$worktree_count_ran" -eq 1 ]]; then
    if [[ -z "$nonroot_count" ]]; then
      worktree_msg="worktree-count check failed unexpectedly (ds-cleanup-worktrees exited ${cleanup_rc}) - see \`ds-cleanup-worktrees --repo . --count-only\` directly to diagnose."
    elif [[ "$nonroot_count" -ge "$WORKTREE_NUDGE_THRESHOLD" ]]; then
      worktree_msg="${nonroot_count} non-root git worktrees in this project - consider running \`/ds-cleanup-worktrees\` (removes eligible worktrees by default; pass \`--dry-run --explain\` to \`ds-cleanup-worktrees\` first for a dry-run report)."
    fi
  fi

  # --- Machine-wide worst-project nudge (6th contributor, DS-189 Unit B).
  # Opt-in: gated on the PRESENCE of ~/.agentic/cleanup-worktrees.json
  # (scaffolded by `ds-cleanup-worktrees --init-config`, Unit A) - an
  # operator who has never run --init-config gets nothing extra here, same
  # silence as before this unit shipped. Bounded cost when it does run:
  # `--max-repos 20` (Unit A) caps per-repo git-call cost regardless of how
  # many repos the config lists, and a 5s `timeout`/`gtimeout` wrapper
  # bounds wall-clock when coreutils timeout is available; stock macOS
  # (no Homebrew) has neither binary, so this degrades to running the same
  # bounded (--max-repos 20) call WITHOUT a wall-clock cap rather than
  # disabling the nudge outright - --max-repos already bounds subprocess
  # count on that path, just not wall-clock per call.
  #
  # Exit-code gate accepts rc 0 or 1 only (0 = clean report, 1 = some
  # per-repo errors but rows still populated - see `_run_report`'s return
  # value). rc=2 is the usage-error/no-repos-discovered code, which is ALSO
  # what an operator gets from a freshly-scaffolded EMPTY `--init-config`
  # skeleton (`{"roots": [], "repos": []}`, empty stdout) - this is the
  # intended resolution for the empty-config deadlock: silence on an
  # unpopulated config, not a failing call every session. rc=124 (timeout),
  # 126/127 (python3 missing) also go silent by construction under this
  # same rc-0-or-1 gate.
  machine_worktree_msg=""
  if [[ "$session_source" != "compact" ]]; then
    if [[ -f "$HOME/.agentic/cleanup-worktrees.json" ]] && [[ -n "${DS_CLEANUP_BIN:-}" ]]; then
      TIMEOUT_BIN="$(command -v timeout || command -v gtimeout || true)"
      multi_rc=0
      if [[ -n "$TIMEOUT_BIN" ]]; then
        multi_summary="$("$TIMEOUT_BIN" 5 python3 "$DS_CLEANUP_BIN" --multi-repo --report --count-only --json --max-repos 20 2>/dev/null)" || multi_rc=$?
      else
        # No coreutils timeout (stock macOS): degrade to --max-repos-only cost
        # bounding rather than disabling the machine-wide nudge (works without
        # Homebrew).
        multi_summary="$(python3 "$DS_CLEANUP_BIN" --multi-repo --report --count-only --json --max-repos 20 2>/dev/null)" || multi_rc=$?
      fi
      if [[ $multi_rc -eq 0 || $multi_rc -eq 1 ]] && [[ -n "$multi_summary" ]]; then
        worst_repo_rc=0
        worst_repo_line="$(python3 -c "
import json, sys
try:
    d = json.loads(sys.argv[1])
except (ValueError, TypeError):
    sys.exit(0)
rows = d.get('rows') or []
if rows:
    print(f\"{rows[0]['repo']}|{rows[0]['nonroot_worktrees']}|{1 if d.get('truncated') else 0}\")
" "$multi_summary" 2>/dev/null)" || worst_repo_rc=$?
        if [[ $worst_repo_rc -eq 0 ]] && [[ -n "$worst_repo_line" ]]; then
          worst_repo_path="$(cut -d'|' -f1 <<<"$worst_repo_line")"
          worst_repo_count="$(cut -d'|' -f2 <<<"$worst_repo_line")"
          worst_repo_truncated="$(cut -d'|' -f3 <<<"$worst_repo_line")"
          cwd_toplevel="$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null || echo "$cwd")"
          if [[ "$worst_repo_count" =~ ^[0-9]+$ ]] && [[ "$worst_repo_count" -ge "$WORKTREE_NUDGE_THRESHOLD" ]] && [[ "$worst_repo_path" != "$cwd_toplevel" ]]; then
            if [[ "$worst_repo_truncated" == "1" ]]; then
              machine_worktree_msg="Largest stale-worktree count among the first 20 scanned repos (config lists more than 20 - machine-wide worst may be higher): ${worst_repo_path} (${worst_repo_count} non-root worktrees) - run \`ds-cleanup-worktrees --repo '${worst_repo_path}' --dry-run --explain\` there."
            else
              machine_worktree_msg="Worst project for stale worktrees machine-wide: ${worst_repo_path} (${worst_repo_count} non-root worktrees) - run \`ds-cleanup-worktrees --repo '${worst_repo_path}' --dry-run --explain\` there."
            fi
          fi
        fi
      fi
    fi
  fi

  parts=()
  [[ -n "$version_msg" ]] && parts+=("$version_msg")
  [[ -n "$auth_msg" ]] && parts+=("$auth_msg")
  [[ -n "$staleness_msg" ]] && parts+=("$staleness_msg")
  [[ -n "$defer_msg" ]] && parts+=("$defer_msg")
  [[ -n "$worktree_msg" ]] && parts+=("$worktree_msg")
  [[ -n "$machine_worktree_msg" ]] && parts+=("$machine_worktree_msg")
  if [[ ${#parts[@]} -gt 0 ]]; then
    sep=""
    for part in "${parts[@]}"; do
      combined="${combined}${sep}${part}"
      sep=$'\n\n'
    done
  fi
fi

# Record a notice as shown today, but only when the operator sees this start.
# Claude Code sets CLAUDE_CODE_SESSION_ATTENDED=0 for `claude -p` (lanes, the
# wrap daemon) and the SDK; the entrypoint covers versions that do not set it.
notice_shown() {
  if [[ "${CLAUDE_CODE_SESSION_ATTENDED:-1}" != "1" ]] ||
    [[ "${CLAUDE_CODE_ENTRYPOINT:-}" == sdk-* ]] ||
    [[ "${AGENTIC_WRAP_DAEMON:-}" == "1" ]]; then
    return 0
  fi
  { mkdir -p "$(dirname "$1")" && printf '%s\n' "$today" >"$1.tmp.$$" && mv -f "$1.tmp.$$" "$1"; } 2>/dev/null || true
}

if [[ -n "$combined" ]]; then
  if python3 -c "
import json, sys
print(json.dumps({'systemMessage': sys.argv[1], 'suppressOutput': True}))
" "$combined" 2>/dev/null; then
    [[ -z "$version_msg" ]] || notice_shown "$version_stamp"
    [[ -z "${defer_msg:-}" ]] || [[ -z "$defer_stamp" ]] || notice_shown "$defer_stamp"
  else
    printf '{"suppressOutput": true}\n'
  fi
else
  printf '{"suppressOutput": true}\n'
fi

exit 0
