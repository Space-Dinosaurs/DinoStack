#!/usr/bin/env bash
# Purpose: Runs the `needs-full-run` gate step of
#          .github/workflows/verify-merged-tree.yml (its `run:` block,
#          extracted from the workflow, not a copy) against a scratch git repo
#          and a stub `gh`, and asserts the run_full it writes for each case:
#          tree match with every required check passed, failed and pending
#          checks, API error, empty and incomplete context sets, pagination
#          in both directions, the changelog-only push, a context with no
#          result at all, latest-run-wins, and a check run and status
#          disagreeing.
#
# Public API: ./bin/tests/test_verify_merged_tree_gate.sh
#             Exits 0 on all pass, 1 on any failure.
#
# Upstream deps: bash, git, jq (the stub applies each `--jq` filter with it,
#                page by page, as `gh api --paginate --jq` does), yq (the gate
#                parses the workflow job keys with it; preinstalled on
#                GitHub's ubuntu runners). Missing jq or yq fails under CI and
#                skips locally.
#
# Downstream consumers: CI (bin-tests.yml's bin-sh-tests-shard auto-discovers
#                        bin/tests/test_*.sh); developer running locally.
#
# Test hygiene: all fixtures live under a mktemp -d directory removed on
#               exit. No network. Does not touch the working tree.

set -uo pipefail

REPO_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
WORKFLOW="$REPO_DIR/.github/workflows/verify-merged-tree.yml"

PASS=0
FAIL=0
_pass() { echo "PASS: $1"; PASS=$((PASS + 1)); }
_fail() { echo "FAIL: $1" >&2; FAIL=$((FAIL + 1)); }

for tool in jq yq; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    if [ -n "${CI:-}" ]; then
      echo "FAIL: $tool not on PATH in CI - the gate cases cannot be skipped here" >&2
      exit 1
    fi
    echo "SKIP: $tool not on PATH - skipping the verify-merged-tree gate cases"
    exit 0
  fi
done

TMP="$(mktemp -d)"
trap 'find "${TMP:?}" -depth -delete 2>/dev/null' EXIT

# --- extract the gate step's run: block ------------------------------------
GATE="$TMP/gate.sh"
awk '
  /^        id: compare$/ { in_step = 1; next }
  in_step && /^        run: \|$/ { in_run = 1; next }
  in_run {
    if ($0 != "" && $0 !~ /^          /) exit
    sub(/^          /, "")
    print
  }
' "$WORKFLOW" > "$GATE"
if ! grep -q '^emit() {' "$GATE" || ! grep -q 'rules/branches/main' "$GATE"; then
  echo "FAIL: could not extract the needs-full-run gate script from $WORKFLOW" >&2
  exit 1
fi
if grep -q '\${{' "$GATE"; then
  echo "FAIL: the gate script contains a \${{ }} expression; pass it through env: so this test runs the real step" >&2
  exit 1
fi
_pass "extracted the gate step ($(wc -l < "$GATE" | tr -d ' ') lines)"

# Run it under the step's own `shell:` key, with {0} as the script path, as
# the runner does. Without the key the runner's default is `bash -e {0}`,
# which this test must not silently stand in for.
STEP_SHELL="$(awk '
  /^        id: compare$/ { in_step = 1; next }
  in_step && /^        run: \|$/ { exit }
  in_step && /^        shell: / { sub(/^        shell: /, ""); print; exit }
' "$WORKFLOW")"
if [ -z "$STEP_SHELL" ]; then
  echo "FAIL: the needs-full-run gate step has no shell: key" >&2
  exit 1
fi
read -r -a SHELL_ARGV <<< "${STEP_SHELL//\{0\}/$GATE}"
_pass "gate step shell: $STEP_SHELL"

# --- stub gh ----------------------------------------------------------------
mkdir -p "$TMP/bin"
cat > "$TMP/bin/gh" <<'STUB'
#!/usr/bin/env bash
# gh api <endpoint> [--paginate] [--jq <filter>]. Pages come from
# $GH_FIXTURE_DIR/<kind>.<n>.json; <kind>.error makes the call fail with the
# error body on stdout, as gh does.
[ "$1" = api ] || { echo "stub gh: unsupported: $*" >&2; exit 2; }
shift
endpoint="" paginate=0 filter="."
while [ $# -gt 0 ]; do
  case "$1" in
    --paginate) paginate=1 ;;
    --jq) filter="$2"; shift ;;
    -*) echo "stub gh: unsupported flag $1" >&2; exit 2 ;;
    *) endpoint="$1" ;;
  esac
  shift
done
case "$endpoint" in
  */commits/*/pulls) kind=pulls ;;
  */rules/branches/main*) kind=rules ;;
  */check-runs*) kind=checks ;;
  */statuses*) kind=statuses ;;
  *) echo "stub gh: unknown endpoint $endpoint" >&2; exit 2 ;;
esac
if [ "$kind" != pulls ] && [ "${endpoint#*per_page=100}" = "$endpoint" ]; then
  echo "stub gh: $endpoint lacks per_page=100" >&2
  exit 1
fi
if [ -f "$GH_FIXTURE_DIR/$kind.error" ]; then
  echo '{"message":"Server Error","status":"500"}'
  exit 1
fi
[ -f "$GH_FIXTURE_DIR/$kind.1.json" ] || { echo '{"message":"Not Found","status":"404"}'; exit 1; }
n=1
while [ -f "$GH_FIXTURE_DIR/$kind.$n.json" ]; do
  jq -r "$filter" "$GH_FIXTURE_DIR/$kind.$n.json" || exit 1
  [ "$paginate" -eq 1 ] || break
  n=$((n + 1))
done
STUB
chmod +x "$TMP/bin/gh"

# --- scratch repo: base, PR head, merged commit, changelog push -------------
export GIT_AUTHOR_NAME=fixture GIT_AUTHOR_EMAIL=fixture@example.com
export GIT_COMMITTER_NAME=fixture GIT_COMMITTER_EMAIL=fixture@example.com
export GIT_CONFIG_NOSYSTEM=1
G=(git -c core.hooksPath=/dev/null -c commit.gpgsign=false)
ORIGIN="$TMP/origin.git"
WORK="$TMP/work"
"${G[@]}" init -q --bare "$ORIGIN"
"${G[@]}" init -q "$WORK"
mkdir -p "$WORK/.github/workflows"
cp "$REPO_DIR/.github/workflows/bin-tests.yml" "$REPO_DIR/.github/workflows/hooks-tests.yml" "$WORK/.github/workflows/"
echo base > "$WORK/CHANGELOG.md"
echo base > "$WORK/feature.txt"
"${G[@]}" -C "$WORK" add -A
"${G[@]}" -C "$WORK" commit -q -m base
BASE="$("${G[@]}" -C "$WORK" rev-parse HEAD)"
echo feature > "$WORK/feature.txt"
"${G[@]}" -C "$WORK" commit -q -am feature
HEAD_SHA="$("${G[@]}" -C "$WORK" rev-parse HEAD)"
"${G[@]}" -C "$WORK" remote add origin "file://$ORIGIN"
"${G[@]}" -C "$WORK" push -q origin "$HEAD_SHA:refs/pull/7/head"
MERGED="$("${G[@]}" -C "$WORK" commit-tree "$HEAD_SHA^{tree}" -p "$BASE" -m "Feature (#7)")"
"${G[@]}" -C "$WORK" checkout -q "$MERGED"
echo regenerated > "$WORK/CHANGELOG.md"
"${G[@]}" -C "$WORK" commit -q -am "chore(changelog): regenerate from merged PRs"
CHANGELOG="$("${G[@]}" -C "$WORK" rev-parse HEAD)"
"${G[@]}" -C "$WORK" checkout -q "$MERGED"

# --- fixture writers ----------------------------------------------------------
DERIVED=(python-bin-tests hooks-python-tests bin-sh-tests wrap-lock-tests hooks-js-tests hooks-sh-tests)

# rules <page> <context>...
rules() {
  local page="$1"; shift
  local ctx items=""
  for ctx in "$@"; do items="$items${items:+,}{\"context\":\"$ctx\"}"; done
  printf '[{"type":"pull_request"},{"type":"required_status_checks","parameters":{"required_status_checks":[%s]}}]\n' \
    "$items" > "$FX/rules.$page.json"
}
# checks <page> <name:id:status:conclusion>...
checks() {
  local page="$1"; shift
  local spec name id st concl items=""
  for spec in "$@"; do
    IFS=: read -r name id st concl <<< "$spec"
    if [ "$concl" = null ]; then concl=null; else concl="\"$concl\""; fi
    items="$items${items:+,}{\"name\":\"$name\",\"id\":$id,\"status\":\"$st\",\"conclusion\":$concl}"
  done
  printf '{"total_count":0,"check_runs":[%s]}\n' "$items" > "$FX/checks.$page.json"
}
# statuses <page> <context:id:state>...
statuses() {
  local page="$1"; shift
  local spec ctx id state items=""
  for spec in "$@"; do
    IFS=: read -r ctx id state <<< "$spec"
    items="$items${items:+,}{\"context\":\"$ctx\",\"id\":$id,\"state\":\"$state\"}"
  done
  printf '[%s]\n' "$items" > "$FX/statuses.$page.json"
}
# A passing check run for every required context except DCO, which passes as
# a commit status.
all_green() {
  local j specs=() id=10
  for j in "${DERIVED[@]}" check-adapter-sync; do
    specs+=("$j:$id:completed:success"); id=$((id + 1))
  done
  checks 1 "${specs[@]}"
  statuses 1 "DCO:1:success"
  rules 1 "${DERIVED[@]}" check-adapter-sync DCO
}
new_case() {
  FX="$TMP/fx-$1"
  mkdir -p "$FX"
  echo '[{"number":7}]' > "$FX/pulls.1.json"
}
# run_case <label> <expected run_full> [merged sha] [subject]
run_case() {
  local label="$1" want="$2" sha="${3:-$MERGED}" subject="${4:-Feature (#7)}"
  local out="$FX/github_output" log="$FX/log" got
  : > "$out"
  ( cd "$WORK" && env PATH="$TMP/bin:$PATH" GH_FIXTURE_DIR="$FX" GH_TOKEN=stub \
      GITHUB_OUTPUT="$out" GITHUB_REPOSITORY=owner/repo EVENT_NAME=push \
      MERGED_SHA="$sha" COMMIT_SUBJECT="$subject" "${SHELL_ARGV[@]}" ) > "$log" 2>&1
  got="$(sed -n 's/^run_full=//p' "$out")"
  if [ "$got" = "$want" ] && [ "$(grep -c . "$out")" -eq 1 ]; then
    _pass "$label: run_full=$got $(grep '^verdict:' "$log" | sed 's/^verdict: run_full=[a-z]* //')"
  else
    _fail "$label: expected run_full=$want, got '${got}'; gate log:
$(cat "$log")"
  fi
}

# 1
new_case 1; all_green
run_case "1 trees match, all checks passed" false

# 2
new_case 2a; all_green
checks 1 "python-bin-tests:10:completed:success" "hooks-python-tests:11:completed:success" \
  "bin-sh-tests:12:completed:failure" "wrap-lock-tests:13:completed:success" \
  "hooks-js-tests:14:completed:success" "hooks-sh-tests:15:completed:success" \
  "check-adapter-sync:16:completed:success"
run_case "2a one check failed" true
new_case 2b; all_green
checks 1 "python-bin-tests:10:completed:success" "hooks-python-tests:11:completed:success" \
  "bin-sh-tests:12:completed:success" "wrap-lock-tests:13:completed:success" \
  "hooks-js-tests:14:in_progress:null" "hooks-sh-tests:15:completed:success" \
  "check-adapter-sync:16:completed:success"
run_case "2b one check pending" true

# 3
new_case 3; all_green
touch "$FX/rules.error"
run_case "3 API error" true

# 4
new_case 4; all_green
echo '[{"type":"pull_request"}]' > "$FX/rules.1.json"
run_case "4 200 with zero contexts" true

# 5
new_case 5; all_green
rules 1 python-bin-tests hooks-python-tests bin-sh-tests hooks-js-tests hooks-sh-tests check-adapter-sync DCO
run_case "5 context list missing a derived job (wrap-lock-tests)" true

# 6
new_case 6; all_green
checks 1 "hooks-python-tests:11:completed:success" "bin-sh-tests:12:completed:success" \
  "wrap-lock-tests:13:completed:success" "hooks-js-tests:14:completed:success" \
  "hooks-sh-tests:15:completed:success" "check-adapter-sync:16:completed:success"
checks 2 "python-bin-tests:10:completed:success"
run_case "6 passing check run only on page 2" false

# 7
new_case 7
echo '[]' > "$FX/pulls.1.json"
touch "$FX/rules.error" "$FX/checks.error" "$FX/statuses.error"
run_case "7 changelog-only push, no PR" false "$CHANGELOG" "chore(changelog): regenerate from merged PRs"

# 8
new_case 8; all_green
echo '[]' > "$FX/statuses.1.json"
run_case "8 required context (DCO) with no check run and no status" true

# 9
new_case 9; all_green
checks 2 "bin-sh-tests:200:completed:failure"
run_case "9 only failing run for a context is on page 2" true

# 10
new_case 10a; all_green
checks 1 "python-bin-tests:10:completed:success" "hooks-python-tests:11:completed:success" \
  "bin-sh-tests:301:completed:failure" "wrap-lock-tests:13:completed:success" \
  "hooks-js-tests:14:completed:success" "hooks-sh-tests:15:completed:success" \
  "check-adapter-sync:16:completed:success" "bin-sh-tests:300:completed:success"
run_case "10a older run succeeded, newer run failed" true
new_case 10b; all_green
checks 1 "python-bin-tests:10:completed:success" "hooks-python-tests:11:completed:success" \
  "bin-sh-tests:12:completed:success" "wrap-lock-tests:13:completed:success" \
  "hooks-js-tests:14:completed:success" "hooks-sh-tests:15:completed:success" \
  "check-adapter-sync:16:completed:success" "DCO:17:completed:success"
statuses 1 "DCO:1:failure"
run_case "10b check run and status disagree for one context" true

echo ""
echo "Results: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
