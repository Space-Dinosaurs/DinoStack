#!/usr/bin/env bash
# Purpose: Regression spec for bin/ds-ticket-ci against a scripted fake gh,
#          run under /bin/bash, the PATH bash and zsh: no pass while a
#          required check (from rulesets, enforced branch protection or
#          --required, repeatable, names may hold commas) is absent, however
#          many other checks are green; rules and protection both unreadable
#          exits 4 before polling, one of them readable is enough, a rules
#          read failing other than 403/404 is unknown; app-scoped checks
#          match by name; unenforced protection contexts are not required;
#          a skipped required check is satisfied and disclosed; a flaky
#          one-shot read is retried; changed check observations reset
#          two-poll confirmation; a red check exits 1 naming it;
#          no checks at all pass only with no required checks; repeated
#          unreadable reads exit 4; the only fields requested are ones
#          `gh pr checks` accepts; the script never marks ready or merges;
#          each exit appends exactly one phase-10 `step_outcome` row
#          (passed, no_checks, failed, timeout, usage, unreadable), and a
#          run from a linked worktree appends it to the primary checkout.
#
# Public API: none (standalone script; `bash bin/tests/test_ticket_ci.sh`).
#
# Upstream deps: bin/ds-ticket-ci (under test), jq, zsh (hard-required under
#                ${CI}, skipped with a notice locally when absent).
#
# Downstream consumers: CI (bin-sh-tests, auto-collected per
#                       .github/workflows/bin-tests.yml's shell-test glob).
#
# Failure modes: exits 1 when any assertion fails. All state lives under a
#                mktemp directory removed on exit.
#
# Performance: under a second per shell (--interval 0).

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
CLI="$REPO_ROOT/bin/ds-ticket-ci"
SCRATCH="$(mktemp -d)"
trap 'find "$SCRATCH" -depth -delete 2>/dev/null' EXIT

fail_count=0
assert() {
  if [ "$1" -eq 0 ]; then
    echo "  PASS: $2"
  else
    echo "  FAIL: $2"
    fail_count=$((fail_count + 1))
  fi
}

mkdir -p "$SCRATCH/stub-bin"
# Fake gh. `pr checks` answers from $FAKE/poll.<n> (the last file repeats):
# a JSON array, NOCHECKS (what gh prints for a PR with no checks), or
# anything else verbatim as unparseable output. Field names gh rejects
# fail the way the real CLI does. Rules come from $FAKE/rules.json (none
# when absent) and branch protection from $FAKE/branch.json (unprotected
# when absent); $FAKE/rules.fail (403), $FAKE/rules.502 and $FAKE/branch.fail
# make those reads fail; $FAKE/view.failonce fails one gh pr view.
cat > "$SCRATCH/stub-bin/gh" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$FAKE/calls"
case "$1 $2" in
  "pr view")
    [ -f "$FAKE/view.failonce" ] && { rm "$FAKE/view.failonce"; echo 'gh: HTTP 502' >&2; exit 1; }
    echo main; exit 0 ;;
  "pr ready") exit 0 ;;
  "pr checks")
    case "$*" in *status*|*conclusion*) echo 'Unknown JSON field: "status"' >&2; exit 1 ;; esac
    n=$(cat "$FAKE/n" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "$FAKE/n"
    f="$FAKE/poll.$n"
    [ -f "$f" ] || f=$(ls "$FAKE"/poll.* | sort -t. -k2 -n | tail -1)
    if [ "$(cat "$f")" = NOCHECKS ]; then
      echo "no checks reported on the 'feature/x' branch" >&2; exit 1
    fi
    cat "$f"; exit 8 ;;
  "api --paginate")
    [ "$3" = repos/o/r/rules/branches/main ] || exit 1
    [ -f "$FAKE/rules.fail" ] && { echo 'gh: HTTP 403' >&2; exit 1; }
    [ -f "$FAKE/rules.502" ] && { echo 'gh: HTTP 502' >&2; exit 1; }
    [ -f "$FAKE/rules.json" ] && { cat "$FAKE/rules.json"; exit 0; }
    echo '[]'; exit 0 ;;
  "api repos/o/r/branches/main")
    [ -f "$FAKE/branch.fail" ] && { echo 'gh: HTTP 404' >&2; exit 1; }
    [ -f "$FAKE/branch.json" ] && { cat "$FAKE/branch.json"; exit 0; }
    echo '{"protected":false,"protection":{"enabled":false,"required_status_checks":{"enforcement_level":"off","contexts":[],"checks":[]}}}'; exit 0 ;;
esac
exit 1
EOF
chmod +x "$SCRATCH/stub-bin/gh"
export PATH="$SCRATCH/stub-bin:$PATH"

# checks <name>=<bucket>...: a check array.
checks() {
  local a out=""
  for a in "$@"; do
    out="$out${out:+,}{\"name\":\"${a%%=*}\",\"state\":\"X\",\"bucket\":\"${a#*=}\"}"
  done
  printf '[%s]\n' "$out"
}

# scenario <name> <poll-file-content>...: a fresh fake state.
scenario() {
  FAKE="$SCRATCH/$SH_NAME-$1"
  export FAKE
  mkdir -p "$FAKE"
  shift
  local i=0 c
  for c in "$@"; do
    i=$((i + 1))
    printf '%s\n' "$c" > "$FAKE/poll.$i"
  done
  cd "$FAKE" || exit 1
}

# so_is <rows> <outcome> <pr|null>: $FAKE/.agentic/events.jsonl holds <rows>
# step_outcome rows and the last is phase-10 with that outcome and pr.
so_is() {
  local f="$FAKE/.agentic/events.jsonl"
  [ "$(grep -c '"event":"step_outcome"' "$f" 2>/dev/null)" = "$1" ] &&
    [ "$(tail -1 "$f" | jq -r '[.data.step, .data.outcome, .data.helper, (.data.pr // "null"), .agent, .task_id] | map(tostring) | join(" ")')" \
      = "implement-ticket/phase-10 $2 ds-ticket-ci $3 null null" ]
}

polls_made() { grep -c '^pr checks' "$FAKE/calls"; }

expect_poll_result() {
  local polls=$1 code=$2 outcome=$3 rc
  shift 3
  OUT="$("$SH" "$CLI" --pr 7 --gh-repo o/r --polls "$polls" --interval 0 "$@" 2>&1)"
  rc=$?
  [ "$rc" -eq "$code" ] && [ "$(polls_made)" -eq "$polls" ] && so_is 1 "$outcome" 7
}

rules_ltb='[{"type":"required_status_checks","parameters":{"required_status_checks":[{"context":"lint"},{"context":"test"},{"context":"build"}]}},{"type":"deletion"}]'
branch_ltb='{"protected":true,"protection":{"enabled":true,"required_status_checks":{"enforcement_level":"non_admins","contexts":["lint","test"],"checks":[{"context":"build","app_id":null}]}}}'

run_suite() {
  SH_NAME="$1"
  SH="$2"
  echo ""
  echo "== $SH_NAME ($SH) =="

  scenario othernames "$(checks lint=pass docs=pass CodeQL=pass)"
  echo "$rules_ltb" > "$FAKE/rules.json"
  OUT="$("$SH" "$CLI" --pr 7 --gh-repo o/r --polls 5 --interval 0 2>&1)"
  [ $? -eq 2 ]
  assert $? "required [lint,test,build] vs green [lint,docs,CodeQL]: timeout (exit 2), never passed"
  echo "$OUT" | grep -q 'required not passing: build, test'
  assert $? "the timeout breadcrumb names the required checks not passing"
  so_is 1 timeout 7
  assert $? "timeout emits one step_outcome: phase-10 timeout pr 7"

  scenario protected "$(checks lint=pass test=pass docs=pass)"
  echo "$branch_ltb" > "$FAKE/branch.json"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 4 --interval 0 >/dev/null 2>&1
  [ $? -eq 2 ]
  assert $? "an enforced branch-protection check (build) absent: never passed"

  scenario bothfail "$(checks lint=pass)"
  touch "$FAKE/rules.fail" "$FAKE/branch.fail"
  OUT="$("$SH" "$CLI" --pr 7 --gh-repo o/r --polls 5 --interval 0 2>&1)"
  [ $? -eq 4 ] && [ "$(polls_made)" -eq 0 ]
  assert $? "rules and protection both unreadable, one green check: exit 4 before polling"
  echo "$OUT" | grep -q 'result: unreadable'
  assert $? "unreadable breadcrumb"
  so_is 1 unreadable 7
  assert $? "unreadable emits one step_outcome: phase-10 unreadable"

  scenario freeplan "$(checks lint=pass)"
  touch "$FAKE/rules.fail"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 4 --interval 0 >/dev/null 2>&1
  [ $? -eq 0 ]
  assert $? "rules 403 with protection readable and nothing required: a green PR passes"
  so_is 1 passed 7
  assert $? "a pass emits one step_outcome: phase-10 passed"

  scenario override "$(checks lint=pass test=pass)"
  touch "$FAKE/rules.fail" "$FAKE/branch.fail"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --required lint --required test --required build --polls 4 --interval 0 >/dev/null 2>&1
  [ $? -eq 2 ]
  assert $? "--required names an absent check: never passed"

  scenario comma "$(checks 'test (u, 18)=pass')"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --required 'test (u, 18)' --polls 4 --interval 0 >/dev/null 2>&1
  [ $? -eq 0 ]
  assert $? "--required takes a name containing a comma"

  scenario appscoped "$(checks build=pass)" "$(checks build=pass)"
  echo '[{"type":"required_status_checks","parameters":{"required_status_checks":[{"context":"build","integration_id":15368}]}}]' > "$FAKE/rules.json"
  OUT="$("$SH" "$CLI" --pr 7 --gh-repo o/r --polls 4 --interval 0 2>&1)"
  [ $? -eq 0 ]
  assert $? "a ruleset check scoped to an app (integration_id) is matched by name: passes when it passes"

  scenario appscopedprot "$(checks build=pass)" "$(checks build=pass)"
  echo '{"protected":true,"protection":{"enabled":true,"required_status_checks":{"enforcement_level":"everyone","contexts":["build"],"checks":[{"context":"build","app_id":15368}]}}}' > "$FAKE/branch.json"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 4 --interval 0 >/dev/null 2>&1
  [ $? -eq 0 ]
  assert $? "a protection check scoped to an app (app_id, vscode-style) is matched by name: passes"

  scenario rules502 "$(checks lint=pass)"
  touch "$FAKE/rules.502"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 4 --interval 0 >/dev/null 2>&1
  [ $? -eq 4 ]
  assert $? "a rules read failing with 502 (not 403/404) leaves the set unknown: exit 4, never a pass"

  scenario viewflake "$(checks lint=pass)"
  touch "$FAKE/view.failonce"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 4 --interval 0 >/dev/null 2>&1
  [ $? -eq 0 ] && [ "$(grep -c '^pr view' "$FAKE/calls")" -eq 2 ]
  assert $? "one transient gh pr view failure is retried: normal pass"

  scenario notenforced "$(checks a=pass)"
  echo '{"protected":true,"protection":{"enabled":false,"required_status_checks":{"enforcement_level":"off","contexts":["ghost"],"checks":[{"context":"ghost","app_id":null}]}}}' > "$FAKE/branch.json"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 4 --interval 0 >/dev/null 2>&1
  [ $? -eq 0 ]
  assert $? "protection contexts with enforcement_level off are not required"

  scenario reqskipped "$(checks lint=pass test=skipping build=pass)"
  echo "$rules_ltb" > "$FAKE/rules.json"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 4 --interval 0 >/dev/null 2>&1
  [ $? -eq 0 ]
  assert $? "a skipped required check counts as satisfied"

  scenario became_skipped "$(checks 'test (u, 18)=pass' lint=pass)" \
    "$(checks 'test (u, 18)=skipping' lint=pass)"
  expect_poll_result 3 0 passed --required 'test (u, 18)'
  assert $? "pass to skip restarts confirmation and emits one pass"
  [ "$(printf '%s\n' "$OUT" | tail -1)" = '[phase: ci-wait | result: passed | checks: 2 | required: 1]' ] &&
    printf '%s\n' "$OUT" | tail -2 | head -1 | sed -n 's/^Skipped checks: //p' | jq -es '. == [["test (u, 18)"]]' >/dev/null
  assert $? "skip list names only skipped checks before the final breadcrumb"

  scenario lazy "$(checks lint=pass test=pass)" "$(checks lint=pass test=pass build=pending)" \
    "$(checks lint=pass test=pass build=pass)" "$(checks lint=pass test=pass build=pass)"
  echo "$rules_ltb" > "$FAKE/rules.json"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 10 --interval 0 >/dev/null 2>&1
  [ $? -eq 0 ] && [ "$(polls_made)" -eq 4 ]
  assert $? "late-registering required check: passes on the second all-green poll with all required (poll 4)"
  ! grep -q '^pr ready' "$FAKE/calls"
  assert $? "a pass does not mark the PR ready (Phase 10b does, after its thread rule)"
  grep -q 'json name,state,bucket' "$FAKE/calls"
  assert $? "requests only name,state,bucket"

  scenario recount "$(checks a=pass b=skipping)" "$(checks a=pass b=skipping c=pass)" "$(checks a=pass b=skipping c=pass)"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 10 --interval 0 >/dev/null 2>&1
  [ $? -eq 0 ] && [ "$(polls_made)" -eq 3 ]
  assert $? "a count change between green polls restarts the confirmation (pass on poll 3)"

  scenario replace "$(checks a=pass b=pass)" "$(checks a=pass c=pass)" "$(checks c=pass a=pass)"
  expect_poll_result 3 0 passed --required a
  assert $? "equal-sized replacement restarts confirmation, reordering does not"

  scenario duplicates "$(checks a=pass a=pass b=pass)" "$(checks a=pass b=pass b=pass)"
  expect_poll_result 3 0 passed
  assert $? "a change in duplicate multiplicities restarts confirmation"

  scenario turnover "$(checks a=pass)" '[{"name":"a","state":"SUCCESS","bucket":"pass"}]' "$(checks a=pass)"
  expect_poll_result 3 2 timeout --required a &&
    printf '%s\n' "$OUT" | grep -qxF 'CI checks did not match across two consecutive polls.'
  assert $? "changing states time out with a confirmation diagnostic despite all required checks passing"

  scenario interrupted "$(checks a=pass)" '[] []' "$(checks a=pass)"
  expect_poll_result 4 0 passed &&
    printf '%s\n' "$OUT" | grep -q 'read-error 1/5 | poll 2/4'
  assert $? "multiple JSON documents interrupt green confirmation as an unreadable poll"

  scenario malformed '[{"state":"X","bucket":"pass"}]' '[{"name":" ","state":"X","bucket":"fail"}]' \
    '[{"name":"a","state":"X"}]' '[{"name":"a","state":"X","bucket":true}]' '[{"name":"a","bucket":"pass"}]'
  expect_poll_result 5 4 unreadable
  assert $? "five malformed check rows in sequence count as consecutive read errors"

  scenario red "$(checks a=pass b=pending c=fail)" "$(checks a=pass b=cancel c=fail)"
  OUT="$("$SH" "$CLI" --pr 7 --gh-repo o/r --polls 10 --interval 0 2>&1)"
  [ $? -eq 1 ]
  assert $? "a red check exits 1"
  echo "$OUT" | grep -q 'result: failed | failing-checks: b, c'
  assert $? "the failed breadcrumb names every fail and cancel check"
  so_is 1 failed 7
  assert $? "a red check emits one step_outcome: phase-10 failed pr 7"
  ! grep -q '^pr ready\|^pr merge' "$FAKE/calls"
  assert $? "a red check neither marks ready nor merges"

  scenario redtimeout "$(checks a=fail b=pending)"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 3 --interval 0 >/dev/null 2>&1
  [ $? -eq 1 ]
  assert $? "a failure still pending others at the poll budget exits 1, not 2"

  scenario nochecks NOCHECKS
  OUT="$("$SH" "$CLI" --pr 7 --gh-repo o/r --polls 10 --interval 0 2>&1)"
  [ $? -eq 0 ] && [ "$(polls_made)" -eq 4 ]
  assert $? "no checks registered and none required: passed-by-default after 4 polls"
  echo "$OUT" | grep -q 'result: passed-by-default | no-checks'
  assert $? "passed-by-default breadcrumb"
  so_is 1 no_checks 7
  assert $? "passed-by-default emits one step_outcome: phase-10 no_checks, not passed"

  scenario interrupted_empty NOCHECKS '[]' '[]' 'gh: HTTP 502' NOCHECKS
  expect_poll_result 8 0 no_checks
  assert $? "a read error resets the four-empty-poll streak"

  scenario nochecksrequired NOCHECKS
  echo "$rules_ltb" > "$FAKE/rules.json"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls 6 --interval 0 >/dev/null 2>&1
  [ $? -eq 2 ]
  assert $? "no checks registered with required checks: timeout"

  scenario unreadable 'gh: HTTP 502'
  OUT="$("$SH" "$CLI" --pr 7 --gh-repo o/r --polls 20 --interval 0 2>&1)"
  [ $? -eq 4 ] && [ "$(polls_made)" -eq 5 ]
  assert $? "five consecutive unreadable reads exit 4"
  echo "$OUT" | grep -q 'read-error 1/5'
  assert $? "an unreadable read is reported, not counted as pending"

  scenario usage "$(checks a=pass)"
  "$SH" "$CLI" --gh-repo o/r >/dev/null 2>&1
  [ $? -eq 3 ]
  assert $? "missing --pr exits 3"
  so_is 1 usage null
  assert $? "a usage error emits one step_outcome: phase-10 usage, no pr"
  "$SH" "$CLI" --pr 7 --gh-repo o/r --polls x >/dev/null 2>&1
  [ $? -eq 3 ]
  assert $? "a non-numeric --polls exits 3"
  so_is 2 usage 7
  assert $? "a second usage error adds exactly one more step_outcome"
}

echo ""
echo "== linked worktree: the row lands in the primary checkout =="
PRIMARY="$SCRATCH/primary"
git init -q "$PRIMARY"
git -C "$PRIMARY" -c user.name=spec -c user.email=spec@example.com commit -q --allow-empty -m init
git -C "$PRIMARY" worktree add -q "$SCRATCH/linked" -b linked
SH_NAME=worktree
scenario linked "$(checks a=pass)"
cd "$SCRATCH/linked" || exit 1
"$CLI" --pr 9 --gh-repo o/r --polls 4 --interval 0 >/dev/null 2>&1
[ $? -eq 0 ] && [ "$(grep -c '"step":"implement-ticket/phase-10"' "$PRIMARY/.agentic/events.jsonl" 2>/dev/null)" = 1 ] &&
  [ ! -e "$SCRATCH/linked/.agentic/events.jsonl" ]
assert $? "run from a linked worktree appends to the primary checkout's events.jsonl, not the worktree's"
cd "$SCRATCH" || exit 1

run_suite bash3 /bin/bash
run_suite bash "$(command -v bash)"
if command -v zsh >/dev/null 2>&1; then
  run_suite zsh "$(command -v zsh)"
elif [ -n "${CI:-}" ]; then
  echo "  FAIL: zsh not installed under CI"
  fail_count=$((fail_count + 1))
else
  echo "NOTICE: zsh not installed; zsh suite skipped"
fi

grep -q 'pr merge\|pr ready\|git push' "$CLI"
[ $? -ne 0 ]
assert $? "ds-ticket-ci has no merge, ready or push call"

echo ""
if [ "$fail_count" -eq 0 ]; then
  echo "ALL PASS"
  exit 0
fi
echo "$fail_count FAILED"
exit 1
