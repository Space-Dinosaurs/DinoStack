#!/usr/bin/env bash
# Purpose: Drive the real .claude/install.sh and .claude/uninstall.sh against a
#          scratch HOME and assert how the post-compaction skill reload hook
#          (hooks/compact-skill-reload.py) is wired in the settings.json the
#          installer writes.
#
#          C1 - exactly two entries: one in a SessionStart "compact" block, in
#               the guarded `test -f ... && python3 ... claude || exit 0` form,
#               and one in a PreToolUse "*" block running the POSIX sh
#               marker fast-path; both "timeout": 5, at a file that exists;
#               no entry in any other block or event
#          C2 - a second install leaves the settings.json "hooks" object
#               unchanged (permissions list order varies between runs)
#          C3 - with CLAUDE_CONFIG_DIR=$home/.claude-alt the entry lands in
#               .claude-alt/settings.json and $home/.claude/settings.json gains
#               none
#          C4 - after uninstall.sh both entries are gone and
#               session-start-wrap.sh remains
#          C5 - the registered SessionStart command emits the reload for a
#               compact payload and nothing for a startup payload; under
#               /bin/sh, dash and zsh (each when present; zsh required under
#               CI) the PreToolUse command exits 0 on every path, is silent
#               for another session's call while a marker exists, denies the
#               marked session's next call once, then stays silent with an
#               empty marker directory and with none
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
EXPECTED_PASS=7
CMD_COMPACT=""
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
  printf '{"permissions":{"defaultMode":"bypassPermissions"},"env":{"AGENT_BROWSER_IDLE_TIMEOUT_MS":"1800000","CLAUDE_CODE_AUTO_BACKGROUND_TIMEOUT_MS":"60000"}}\n' \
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

# command_for <settings.json> <event>: the compact-skill-reload command in <event>.
command_for() {
  entries "$1" | python3 -c 'import json,sys; print(next(e["command"] for e in map(json.loads, sys.stdin) if e["event"] == sys.argv[1]))' "$2"
}

# check_wired <settings.json> <label>
check_wired() {
  local settings="$1" label="$2" found n
  found="$(entries "$settings")"
  n="$(grep -c . <<< "$found")"
  if [[ "$n" -ne 2 ]]; then
    _fail "$label: expected exactly 2 compact-skill-reload entries, found $n"
    return 1
  fi
  if ! python3 - "$found" <<'PYEOF'
import json, os, re, sys
rows = {}
for line in sys.argv[1].splitlines():
    e = json.loads(line)
    rows[(e["event"], e["matcher"])] = e
assert set(rows) == {("SessionStart", "compact"), ("PreToolUse", "*")}, rows
e = rows[("SessionStart", "compact")]
m = re.fullmatch(r"test -f (\S+/hooks/compact-skill-reload\.py) && python3 (\S+) claude \|\| exit 0",
                 e["command"])
assert m and m.group(1) == m.group(2), e["command"]
assert os.path.isfile(m.group(1)), m.group(1)
g = rows[("PreToolUse", "*")]
paths = set(re.findall(r"\S+/hooks/compact-skill-reload\.py", g["command"]))
assert paths == {m.group(1)}, g["command"]
assert "python3 " + m.group(1) + " claude" in g["command"], g["command"]
assert all(r.get("timeout") == 5 for r in rows.values()), rows
PYEOF
  then
    _fail "$label: entries are not the SessionStart compact and PreToolUse * forms with timeout 5: $found"
    return 1
  fi
}

# check_gate <label> <shell> <gate-command> <home> <repo>: arm a marker with the
# SessionStart command, then drive the PreToolUse command through every path.
check_gate() {
  local label="$1" shell="$2" gate="$3" home="$4" repo="$5" sid="session-c5-0001" out rc
  local markers="$home/.agentic/compact-reload" failed=""
  _run_gate() {
    out="$(printf '{"hook_event_name":"PreToolUse","session_id":"%s","cwd":"%s","tool_name":"Bash","tool_input":{"command":"ls"}}' \
      "$1" "$repo" | env -u AGENTIC_CONFIG_DIR -u CLAUDE_CONFIG_DIR HOME="$home" "$shell" -c "$gate")"
    rc=$?
    [[ $rc -eq 0 ]] || failed="$failed rc=$rc($2)"
  }
  rm -rf "$markers"
  printf '{"hook_event_name":"SessionStart","source":"compact","cwd":"%s","session_id":"%s"}' "$repo" "$sid" \
    | env -u AGENTIC_CONFIG_DIR -u CLAUDE_CONFIG_DIR HOME="$home" "$shell" -c "$CMD_COMPACT" > /dev/null
  [[ -f "$markers/$sid" ]] || failed="$failed no-marker"
  _run_gate "other-session-0001" "other session"
  [[ -z "$out" && -f "$markers/$sid" ]] || failed="$failed other-session:$out"
  _run_gate "$sid" "deny"
  [[ "$out" == *'"permissionDecision": "deny"'* && ! -e "$markers/$sid" ]] || failed="$failed deny:$out"
  _run_gate "$sid" "after deny, empty marker dir"
  [[ -z "$out" ]] || failed="$failed after-deny:$out"
  rm -rf "$markers"
  _run_gate "$sid" "no marker dir"
  [[ -z "$out" ]] || failed="$failed no-dir:$out"
  if [[ -n "$failed" ]]; then
    _fail "$label: $failed"
  else
    _pass "$label: marked session denied once, other session and missing dir silent, rc 0 throughout"
  fi
}

case_c1_c2_c5() {
  local home="$TMP_ROOT/c1-$RANDOM" settings before cmd repo out
  seed_home "$home" "$home/.claude"
  settings="$home/.claude/settings.json"
  run_script "$INSTALL_SH" "$home" || { _fail "C1: install failed"; return; }
  check_wired "$settings" "C1" && _pass "C1: SessionStart compact and PreToolUse * entries, guarded"

  before="$(hooks_json "$settings")"
  run_script "$INSTALL_SH" "$home" || { _fail "C2: second install failed"; return; }
  if [[ "$(hooks_json "$settings")" == "$before" ]]; then
    _pass "C2: a second install leaves the hooks unchanged"
  else
    _fail "C2: a second install changed the hooks"
  fi

  cmd="$(command_for "$settings" SessionStart)"
  CMD_COMPACT="$cmd"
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
  check_gate "C5 (/bin/sh)" /bin/sh "$(command_for "$settings" PreToolUse)" "$home" "$repo"
  if command -v dash > /dev/null 2>&1; then
    EXPECTED_PASS=$((EXPECTED_PASS + 1))
    check_gate "C5 (dash)" dash "$(command_for "$settings" PreToolUse)" "$home" "$repo"
  fi
  if command -v zsh > /dev/null 2>&1; then
    EXPECTED_PASS=$((EXPECTED_PASS + 1))
    check_gate "C5 (zsh)" zsh "$(command_for "$settings" PreToolUse)" "$home" "$repo"
  elif [[ -n "${CI:-}" ]]; then
    _fail "C5: zsh absent on PATH in CI - the zsh gate run cannot be skipped here"
  else
    echo "SKIP: zsh not found on PATH - skipping the C5 zsh gate run"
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
    _fail "C4: a compact-skill-reload entry survived uninstall: $(entries "$settings")"
    return
  fi
  if ! grep -q "session-start-wrap.sh" "$settings"; then
    _fail "C4: uninstall removed session-start-wrap.sh, which it does not own"
    return
  fi
  _pass "C4: both entries gone, session-start-wrap.sh kept"
}

case_c1_c2_c5
case_c3
case_c4

echo ""
echo "Results: $PASS passed, $FAIL failed."
[[ "$FAIL" -eq 0 && "$PASS" -eq "$EXPECTED_PASS" ]] || exit 1
exit 0
