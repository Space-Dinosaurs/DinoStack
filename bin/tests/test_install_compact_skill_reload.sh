#!/usr/bin/env bash
# Purpose: Drive the real .claude/install.sh and .claude/uninstall.sh against a
#          scratch HOME and assert how the post-compaction skill reload hook
#          (hooks/compact-skill-reload.py) is wired in the settings.json the
#          installer writes.
#
#          C1 - exactly one entry, in a SessionStart "compact" block, in the
#               guarded `test -f ... && python3 ... claude || exit 0` form,
#               "timeout": 5, at a file that exists; no entry in any other
#               block or event
#          C2 - a second install leaves the settings.json "hooks" object
#               unchanged (permissions list order varies between runs)
#          C3 - with CLAUDE_CONFIG_DIR=$home/.claude-alt the entry lands in
#               .claude-alt/settings.json and $home/.claude/settings.json gains
#               none
#          C4 - after uninstall.sh the entry is gone and session-start-wrap.sh
#               remains
#          C5 - the registered command emits the reload for a compact payload
#               and nothing for a startup payload
#
# Public API: ./bin/tests/test_install_compact_skill_reload.sh
#             Exits 0 on all pass, 1 on any failure.
#
# Upstream deps: bash, python3, git, node (transitively, via build.sh), mktemp.
#
# Downstream consumers: CI (the bin/tests/test_*.sh glob in
#                       .github/workflows/bin-tests.yml).
#
# Failure modes: any assertion failure prints the failing assertion and exits
#                1. The real ~/.claude is never touched; the git shim (from
#                test_install_session_start_memory.sh) keeps install.sh and
#                uninstall.sh away from the live checkout's pre-commit hook.

set -uo pipefail

REPO_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=bin/tests/lib/precommit-hook-guard.sh
. "$REPO_DIR/bin/tests/lib/precommit-hook-guard.sh"
precommit_hook_guard_save "$REPO_DIR"
INSTALL_SH="$REPO_DIR/.claude/install.sh"
UNINSTALL_SH="$REPO_DIR/.claude/uninstall.sh"

PASS=0
FAIL=0
_fail() { echo "FAIL: $1" >&2; FAIL=$((FAIL + 1)); }
_pass() { echo "PASS: $1"; PASS=$((PASS + 1)); }

TMP_ROOT="$(mktemp -d)"
_cleanup() {
  precommit_hook_guard_restore
  rm -rf "$TMP_ROOT"
}
trap _cleanup EXIT INT TERM

FAKE_BIN="$TMP_ROOT/fakebin"
mkdir -p "$FAKE_BIN"
for tool in gh agent-browser lc jira rclone; do
  printf '#!/usr/bin/env bash\nexit 0\n' > "$FAKE_BIN/$tool"
  chmod +x "$FAKE_BIN/$tool"
done

REAL_GIT="$(command -v git)"
SCRATCH_HOOKS_DIR="$TMP_ROOT/scratch-git-hooks"
mkdir -p "$SCRATCH_HOOKS_DIR"
cat > "$FAKE_BIN/git" <<EOF
#!/usr/bin/env bash
joined=" \$* "
if [[ "\$joined" == *" rev-parse "* && "\$joined" == *" --git-path "* && "\$joined" == *" hooks"* ]]; then
  echo "$SCRATCH_HOOKS_DIR"
  exit 0
fi
exec "$REAL_GIT" "\$@"
EOF
chmod +x "$FAKE_BIN/git"

# seed_home <home> <settings-dir>: answers every install prompt in advance.
seed_home() {
  local home="$1" sdir="$2"
  mkdir -p "$home/.claude" "$sdir"
  printf '{"skill_auto_load": false}\n' > "$home/.claude/agentic-engineering.json"
  cat > "$home/.claude.json" <<'EOF'
{"mcpServers":{"chrome-devtools":{"type":"stdio","command":"npx","args":["chrome-devtools-mcp@latest","--headless","--isolated"],"env":{}},"mcp-atlassian":{}}}
EOF
  printf '{"permissions":{"defaultMode":"bypassPermissions"},"env":{"AGENT_BROWSER_IDLE_TIMEOUT_MS":"1800000"}}\n' \
    > "$sdir/settings.json"
}

# run_script <script> <home> [claude-config-dir]
run_script() {
  local script="$1" home="$2" ccd="${3:-}" out="$2/.run_out" rc
  if [[ -n "$ccd" ]]; then
    env -u AGENTIC_CONFIG_DIR -u CODEX_HOME -u PI_CODING_AGENT_DIR CLAUDE_CONFIG_DIR="$ccd" \
      PATH="$FAKE_BIN:$PATH" HOME="$home" bash "$script" \
      --mode=opt-out --profile=default --no-identity < /dev/null > "$out" 2>&1
  else
    env -u AGENTIC_CONFIG_DIR -u CLAUDE_CONFIG_DIR -u CODEX_HOME -u PI_CODING_AGENT_DIR \
      PATH="$FAKE_BIN:$PATH" HOME="$home" bash "$script" \
      --mode=opt-out --profile=default --no-identity < /dev/null > "$out" 2>&1
  fi
  rc=$?
  if [[ $rc -ne 0 ]]; then
    # Tolerated: the worktree-only pre-commit step after the settings wiring.
    if grep -q "Installing pre-commit hook" "$out" && \
       tail -n 5 "$out" | grep -q "\.git/hooks/pre-commit: Not a directory"; then
      return 0
    fi
    echo "  [$(basename "$script") exited $rc]" >&2
    tail -20 "$out" >&2
    return 1
  fi
  return 0
}

# entries <settings.json>: one JSON line per compact-skill-reload entry in any
# event, tagged with its event and block matcher.
entries() {
  python3 - "$1" <<'PYEOF'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    sys.exit(0)
for event, blocks in d.get("hooks", {}).items():
    for block in blocks:
        for h in block.get("hooks", []):
            if "compact-skill-reload.py" in h.get("command", ""):
                print(json.dumps({"event": event, "matcher": block.get("matcher"), **h}))
PYEOF
}

hooks_json() {
  python3 -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1])).get("hooks"), sort_keys=True))' "$1"
}

# check_wired <settings.json> <label>
check_wired() {
  local settings="$1" label="$2" found n
  found="$(entries "$settings")"
  n="$(grep -c . <<< "$found")"
  if [[ "$n" -ne 1 ]]; then
    _fail "$label: expected exactly 1 compact-skill-reload entry, found $n"
    return 1
  fi
  if ! python3 - "$found" <<'PYEOF'
import json, os, re, sys
e = json.loads(sys.argv[1])
m = re.fullmatch(r"test -f (\S+/hooks/compact-skill-reload\.py) && python3 (\S+) claude \|\| exit 0",
                 e["command"])
assert e["event"] == "SessionStart" and e["matcher"] == "compact", e
assert m and m.group(1) == m.group(2), e["command"]
assert e.get("timeout") == 5, e
assert os.path.isfile(m.group(1)), m.group(1)
PYEOF
  then
    _fail "$label: entry is not the guarded SessionStart compact form with timeout 5: $found"
    return 1
  fi
}

case_c1_c2_c5() {
  local home="$TMP_ROOT/c1-$RANDOM" settings before cmd repo out
  seed_home "$home" "$home/.claude"
  settings="$home/.claude/settings.json"
  run_script "$INSTALL_SH" "$home" || { _fail "C1: install failed"; return; }
  check_wired "$settings" "C1" && _pass "C1: one guarded entry in the SessionStart compact block"

  before="$(hooks_json "$settings")"
  run_script "$INSTALL_SH" "$home" || { _fail "C2: second install failed"; return; }
  if [[ "$(hooks_json "$settings")" == "$before" ]]; then
    _pass "C2: a second install leaves the hooks unchanged"
  else
    _fail "C2: a second install changed the hooks"
  fi

  cmd="$(entries "$settings" | python3 -c 'import json,sys; print(json.loads(sys.stdin.readline())["command"])')"
  repo="$TMP_ROOT/repo-$RANDOM"
  mkdir -p "$repo" && "$REAL_GIT" init -q "$repo"
  mkdir -p "$home/.claude/skills/dinostack"
  [[ -f "$home/.claude/skills/dinostack/SKILL.md" ]] || printf '# skill\n' > "$home/.claude/skills/dinostack/SKILL.md"
  out="$(printf '{"hook_event_name":"SessionStart","source":"compact","cwd":"%s"}' "$repo" \
    | env -u AGENTIC_CONFIG_DIR -u CLAUDE_CONFIG_DIR HOME="$home" /bin/sh -c "$cmd")"
  if [[ "$out" == *"DINOSTACK COMPACT RELOAD"* ]]; then
    _pass "C5: the registered command emits for a compact payload"
  else
    _fail "C5: the registered command did not emit for a compact payload: $out"
  fi
  out="$(printf '{"hook_event_name":"SessionStart","source":"startup","cwd":"%s"}' "$repo" \
    | env -u AGENTIC_CONFIG_DIR -u CLAUDE_CONFIG_DIR HOME="$home" /bin/sh -c "$cmd")"
  if [[ -z "$out" ]]; then
    _pass "C5: the registered command is silent for a startup payload"
  else
    _fail "C5: the registered command emitted for a startup payload: $out"
  fi
}

case_c3() {
  local home="$TMP_ROOT/c3-$RANDOM"
  seed_home "$home" "$home/.claude-alt"
  run_script "$INSTALL_SH" "$home" "$home/.claude-alt" || { _fail "C3: install failed"; return; }
  check_wired "$home/.claude-alt/settings.json" "C3" || return
  if [[ -n "$(entries "$home/.claude/settings.json")" ]]; then
    _fail "C3: the hook was also written into \$HOME/.claude/settings.json"
    return
  fi
  _pass "C3: entry in .claude-alt, none in \$HOME/.claude"
}

case_c4() {
  local home="$TMP_ROOT/c4-$RANDOM" settings
  seed_home "$home" "$home/.claude"
  settings="$home/.claude/settings.json"
  run_script "$INSTALL_SH" "$home" || { _fail "C4: install failed"; return; }
  run_script "$UNINSTALL_SH" "$home" || { _fail "C4: uninstall failed"; return; }
  if [[ -n "$(entries "$settings")" ]]; then
    _fail "C4: a compact-skill-reload entry survived uninstall"
    return
  fi
  if ! grep -q "session-start-wrap.sh" "$settings"; then
    _fail "C4: uninstall removed session-start-wrap.sh, which it does not own"
    return
  fi
  _pass "C4: entry gone, session-start-wrap.sh kept"
}

case_c1_c2_c5
case_c3
case_c4

echo ""
echo "Results: $PASS passed, $FAIL failed."
[[ "$FAIL" -eq 0 && "$PASS" -eq 6 ]] || exit 1
exit 0
