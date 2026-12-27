#!/usr/bin/env bash
# Purpose: Assert that .claude/install.sh wires the Stop hook with
#          --cadence=turn (the per-turn liveness-refresh dispatch) and that
#          the SessionEnd hook still names session-end-wrap.js (the
#          once-per-session terminal interrupted-mark writer).
#
# CRITICAL: this assertion MUST read the GENERATED $FAKE_HOME/.claude/settings.json,
# NEVER .claude/install.sh's own source text. Reading the source would only
# prove the string is present in the script, not that install.sh actually
# wires it into the installed config - the failure mode this test exists to
# catch is a Python f-string typo or a stale upsert_hook() match that leaves
# the OLD command in place on re-install.
#
# Public API: ./bin/tests/test_install_stop_cadence.sh
#             Exits 0 on all pass, 1 on any failure.
#
# Upstream deps: bash, python3, git, node (transitively, via build.sh), mktemp.
#
# Downstream consumers: developer running locally before commit; CI.
#
# Failure modes: any assertion failure prints the failing assertion and exits
#                1. A temporary fake HOME is used; the real ~/.claude is never
#                touched. install.sh requires FIVE distinct prompt-suppression
#                seeds (see below) across THREE mechanisms - `< /dev/null`
#                alone does NOT suppress ae_confirm, which reads /dev/tty
#                directly. Re-derive the seed list if this test starts
#                hanging: `grep -nE '/dev/tty|ae_confirm|read -p'
#                .claude/install.sh scripts/lib/identity.sh` (a bare
#                `/dev/tty` grep on install.sh alone finds only 1 of 4).
#
# Performance: ~10-15 s wall time (one .claude/install.sh run, which builds
#              all adapters via .claude/build.sh + .cursor/build.sh).

set -uo pipefail

REPO_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=bin/tests/lib/precommit-hook-guard.sh
. "$REPO_DIR/bin/tests/lib/precommit-hook-guard.sh"
precommit_hook_guard_save "$REPO_DIR"

PASS=0
FAIL=0

_fail() {
  echo "FAIL: $1" >&2
  FAIL=$((FAIL + 1))
}

_pass() {
  echo "PASS: $1"
  PASS=$((PASS + 1))
}

TMP_ROOT="$(mktemp -d)"
_cleanup() {
  precommit_hook_guard_restore
  rm -rf "$TMP_ROOT"
}
trap _cleanup EXIT

FAKE_HOME="$TMP_ROOT/home"
mkdir -p "$FAKE_HOME/.claude"

# ---------------------------------------------------------------------------
# Seed 1: skill_auto_load key present -> suppresses the ae_write_config
# /dev/tty prompt (gated `if "skill_auto_load" not in config:`).
# ---------------------------------------------------------------------------
cat > "$FAKE_HOME/.claude/agentic-engineering.json" <<'EOF'
{"skill_auto_load": false}
EOF

# ---------------------------------------------------------------------------
# Seed 2: ~/.claude.json with both MCP servers pre-configured -> suppresses
# both MCP ae_confirm gates (they check $HOME/.claude.json). The
# chrome-devtools entry must classify as already configured (it names the
# package and carries both flags the migration writes, --headless and
# --isolated), not merely exist: anything the migration would rewrite is
# offered a prompt, and that prompt reads /dev/tty, which blocks an
# interactive run.
# ---------------------------------------------------------------------------
cat > "$FAKE_HOME/.claude.json" <<'EOF'
{"mcpServers":{"chrome-devtools":{"type":"stdio","command":"npx","args":["chrome-devtools-mcp@latest","--headless","--isolated"],"env":{}},"mcp-atlassian":{}}}
EOF

# ---------------------------------------------------------------------------
# Seed 3: no-op executables for the five CLI_TOOLS on PATH -> suppresses the
# five ae_confirm "Install <tool>?" prompts (command -v succeeds for all 5).
# ---------------------------------------------------------------------------
FAKE_BIN="$TMP_ROOT/fakebin"
mkdir -p "$FAKE_BIN"
for tool in gh agent-browser lc jira rclone; do
  cat > "$FAKE_BIN/$tool" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  chmod +x "$FAKE_BIN/$tool"
done

# ---------------------------------------------------------------------------
# Seed 4: ~/.claude/settings.json with permissions.defaultMode already set to
# bypassPermissions -> suppresses the tty_input permissions-configuration
# prompt (its gate reads perms.get("defaultMode"), which is otherwise only
# ever written inside that same prompt's own yes-branch).
#
# Seed 5, the same file: an env object carrying AGENT_BROWSER_IDLE_TIMEOUT_MS
# -> suppresses the agent-browser daemon idle-timeout prompt, which is offered
# only when that key is absent. Any value suppresses it; dropping this key
# makes every run block on the prompt whenever /dev/tty is a real terminal.
# ---------------------------------------------------------------------------
cat > "$FAKE_HOME/.claude/settings.json" <<'EOF'
{"permissions":{"defaultMode":"bypassPermissions"},"env":{"AGENT_BROWSER_IDLE_TIMEOUT_MS":"1800000","CLAUDE_CODE_AUTO_BACKGROUND_TIMEOUT_MS":"60000"}}
EOF

echo ""
echo "=== Running .claude/install.sh against a fully-seeded fake HOME ==="

# DS-231: unset all four harness config-dir vars. Faking $HOME alone is no
# longer sufficient - .claude/install.sh resolves AE_CONFIG_DIR through
# AGENTIC_CONFIG_DIR > CLAUDE_CONFIG_DIR > $HOME/.claude, so a developer
# session with CLAUDE_CONFIG_DIR set (the normal state on a multi-profile
# host) would aim the install at that REAL directory instead of the fake
# HOME, and the assertions below would read a tree the run never wrote.
env -u AGENTIC_CONFIG_DIR -u CLAUDE_CONFIG_DIR -u CODEX_HOME -u PI_CODING_AGENT_DIR \
  PATH="$FAKE_BIN:$PATH" HOME="$FAKE_HOME" bash "$REPO_DIR/.claude/install.sh" \
  --mode=opt-out --profile=default --no-identity \
  < /dev/null > "$FAKE_HOME/.install_out" 2>&1
INSTALL_RC=$?

# Tolerated failure signature (copied from
# bin/tests/test_hooks_snapshot_no_live_rewire.sh lines 68-83): from a git
# worktree, install.sh's UNRELATED "Installing pre-commit hook" step fails
# after the settings.json wiring this test asserts on has already completed.
if [[ $INSTALL_RC -ne 0 ]]; then
  if grep -q "Installing pre-commit hook" "$FAKE_HOME/.install_out" 2>/dev/null && \
     tail -n 5 "$FAKE_HOME/.install_out" | grep -q "\.git/hooks/pre-commit: Not a directory"; then
    echo "  [warn] install.sh exited $INSTALL_RC at the known worktree-only pre-commit-hook step (unrelated, pre-existing) - tolerated" >&2
  else
    echo "  [install.sh output]:" >&2
    cat "$FAKE_HOME/.install_out" >&2
    _fail "install.sh exited $INSTALL_RC for an unexpected reason"
  fi
fi

SETTINGS="$FAKE_HOME/.claude/settings.json"
if [[ -f "$SETTINGS" ]]; then
  _pass "install.sh wrote ~/.claude/settings.json"
else
  echo "  [install.sh output]:" >&2
  cat "$FAKE_HOME/.install_out" >&2
  _fail "install.sh did not write ~/.claude/settings.json"
  echo ""
  echo "Results: $PASS passed, $FAIL failed."
  exit 1
fi

# ---------------------------------------------------------------------------
# THE core assertions - read the GENERATED settings.json, never install.sh's
# own source.
# ---------------------------------------------------------------------------

STOP_CMD="$(python3 -c "
import json
with open('$SETTINGS') as f:
    d = json.load(f)
for block in d.get('hooks', {}).get('Stop', []):
    for h in block.get('hooks', []):
        if 'stop-context.js' in h.get('command', ''):
            print(h['command'])
" 2>/dev/null)"

if [[ -z "$STOP_CMD" ]]; then
  _fail "no Stop hook command found containing stop-context.js in generated settings.json"
elif [[ "$STOP_CMD" =~ /stop-context\.js\ --cadence=turn($|[[:space:]]) ]]; then
  _pass "installed Stop hook command matches /stop-context.js --cadence=turn(\\s|\$): '$STOP_CMD'"
else
  _fail "installed Stop hook command does NOT match /stop-context.js --cadence=turn(\\s|\$): '$STOP_CMD'"
fi

SESSION_END_CMD="$(python3 -c "
import json
with open('$SETTINGS') as f:
    d = json.load(f)
for block in d.get('hooks', {}).get('SessionEnd', []):
    for h in block.get('hooks', []):
        if 'session-end-wrap.js' in h.get('command', ''):
            print(h['command'])
" 2>/dev/null)"

if [[ -n "$SESSION_END_CMD" ]]; then
  _pass "SessionEnd hook still names session-end-wrap.js: '$SESSION_END_CMD'"
else
  _fail "SessionEnd hook does NOT name session-end-wrap.js (generated settings.json has no matching entry)"
fi

# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------
echo ""
echo "Results: $PASS passed, $FAIL failed."
if [[ "$FAIL" -gt 0 ]]; then
  exit 1
fi
exit 0
