#!/usr/bin/env bash
# Purpose: CLI-level regression spec for bin/ds-ticket-finish: argument
#          handling (flags only, never inherited environment), the
#          `knowledge` and `merge` step wiring end to end against scratch
#          git repositories with local bare origins, and the merge step's
#          carrier retirement (ticket carriers retired, this session's
#          automatic holds re-evaluated, explicit and foreign-session holds
#          left alone, exit code unaffected by holds), a held detached
#          carrier's hold-time pin surviving the immediate and queued squash
#          merges and branch deletion, and the `ledger` and
#          `merge` steps' one `step_outcome` row per exit, written to the
#          primary checkout even for a linked-worktree --repo. The moved blocks
#          themselves are covered region by region in
#          bin/tests/test_phase11e_knowledge_commit_shell.py,
#          bin/tests/test_pr_delivery_record.py and
#          bin/tests/test_ticket_rework_ledger.sh.
#
# Public API: none (standalone script;
#             `bash bin/tests/test_ticket_finish_cli.sh`).
#
# Upstream deps: bin/ds-ticket-finish (under test), bin/ds-retire-carrier,
#                bin/ds-base-sync, real `git`, python3. `gh` and
#                `ds-pr-delivery-record` are stubbed on PATH, so no
#                network call is ever made.
#
# Downstream consumers: CI (bin-sh-tests, auto-collected per
#                       .github/workflows/bin-tests.yml's shell-test glob).
#
# Failure modes: exits 1 when any assertion fails. All state lives under a
#                mktemp directory removed on exit.
#
# Performance: a few seconds (local git only).

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
CLI="$REPO_ROOT/bin/ds-ticket-finish"
RETIRE="$REPO_ROOT/bin/ds-retire-carrier"
SCRATCH="$(mktemp -d)"
trap 'chmod -R u+w "$SCRATCH" 2>/dev/null; rm -rf "$SCRATCH" 2>/dev/null' EXIT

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
# gh answers every query with an empty auto-merge request: the knowledge
# step's queue check passes and the merge step's draft/mergeable gate fails.
printf '%s\n' '#!/bin/sh' "echo '{\"autoMergeRequest\":null}'" > "$SCRATCH/stub-bin/gh"
printf '#!/bin/sh\nexit 1\n' > "$SCRATCH/stub-bin/ds-pr-delivery-record"
chmod +x "$SCRATCH/stub-bin/gh" "$SCRATCH/stub-bin/ds-pr-delivery-record"
export PATH="$SCRATCH/stub-bin:$PATH"
export REPO_DIR="$REPO_ROOT"
unset AE_SESSION_ID
cd "$SCRATCH" || exit 1

# so_last <events-file>: "<rows> <step> <outcome> <pr> <task_id>" of its step_outcome rows.
so_last() {
  printf '%s %s' "$(grep -c '"event":"step_outcome"' "$1" 2>/dev/null)" \
    "$(grep '"event":"step_outcome"' "$1" 2>/dev/null | tail -1 |
      jq -r '[.data.step, .data.outcome, (.data.pr // "null"), .task_id] | map(tostring) | join(" ")')"
}

build_repo() {
  local name="$1"
  local origin="$SCRATCH/${name}-origin.git"
  local repo="$SCRATCH/${name}"
  git init -q --bare -b main "$origin" >/dev/null
  git clone -q "$origin" "$repo" >/dev/null 2>&1
  git -C "$repo" config user.email spec@example.com
  git -C "$repo" config user.name spec
  echo init > "$repo/README.md"
  printf '/.agentic/*\n' > "$repo/.gitignore"
  git -C "$repo" add README.md .gitignore
  git -C "$repo" commit -q -m init
  git -C "$repo" push -q -u origin main
  echo "$repo"
}

# add_carrier <repo> <path> <branch>: a pushed, clean worktree on its own branch.
add_carrier() {
  git -C "$1" worktree add -q "$2" -b "$3"
  git -C "$1" push -q origin "$3"
}

echo "== Usage: flags only =="
REPO0="$(build_repo usage)"
"$CLI" bogus --repo "$REPO0" --branch b >/dev/null 2>&1
[ $? -eq 2 ]
assert $? "unknown step exits 2"
REPO="$REPO0" BRANCH_NAME=b "$CLI" merge >/dev/null 2>&1
[ $? -eq 2 ]
assert $? "inherited REPO/BRANCH_NAME are never read (exit 2 without flags)"
"$CLI" merge --repo "$REPO0" >/dev/null 2>&1
[ $? -eq 2 ]
assert $? "missing --branch exits 2"
[ "$(so_last "$SCRATCH/.agentic/events.jsonl")" = "1 implement-ticket/phase-12 usage null null" ]
assert $? "a merge usage error before --repo parses lands in the current directory; the unknown step emits none"
[ "$(so_last "$REPO0/.agentic/events.jsonl")" = "1 implement-ticket/phase-12 usage null null" ]
assert $? "a merge usage error with --repo given lands in that repo, not the current directory"
"$CLI" ledger --repo "$SCRATCH/no-such-dir" --branch b >/dev/null 2>&1
[ $? -eq 2 ] && [ "$(so_last "$SCRATCH/.agentic/events.jsonl")" = "2 implement-ticket/ticket-rework-ledger-write usage null null" ]
assert $? "a ledger --repo that cannot be entered exits 2 with one ledger usage step_outcome (ds-emit default)"

echo ""
echo "== ledger: step_outcome lands in the primary checkout, also from a linked worktree =="
REPOL="$(build_repo ledger)"
"$CLI" ledger --repo "$REPOL" --branch b --ticket DS-3 --gh-repo o/r --rework-detection false >/dev/null 2>&1
[ $? -eq 0 ] && [ "$(so_last "$REPOL/.agentic/events.jsonl")" = "1 implement-ticket/ticket-rework-ledger-write skipped null DS-3" ]
assert $? "rework detection off: one ledger step_outcome, skipped"
git -C "$REPOL" worktree add -q "$SCRATCH/ledger-linked" -b linked
"$CLI" ledger --repo "$SCRATCH/ledger-linked" --branch linked --gh-repo o/r >/dev/null 2>&1
[ "$(so_last "$REPOL/.agentic/events.jsonl")" = "2 implement-ticket/ticket-rework-ledger-write skipped null null" ] &&
  [ ! -e "$SCRATCH/ledger-linked/.agentic/events.jsonl" ]
assert $? "run against a linked worktree appends to the primary checkout's events.jsonl, not the worktree's"

echo ""
echo "== knowledge: new MEMORY.md rides a chore(knowledge) commit onto the PR branch =="
REPOK="$(build_repo knowledge)"
git -C "$REPOK" push -q origin main:feature/k
git -C "$REPOK" fetch -q origin
echo "a durable fact" > "$REPOK/MEMORY.md"
"$CLI" knowledge --repo "$REPOK" --branch feature/k --ticket DS-1 --gh-repo o/r >/dev/null 2>&1
assert $? "knowledge step exits 0"
git -C "$REPOK" fetch -q origin
git -C "$REPOK" log -1 --format=%s origin/feature/k | grep -q '^chore(knowledge):'
assert $? "origin tip is a chore(knowledge) commit"
[ "$(git -C "$REPOK" show --name-only --format= origin/feature/k)" = "MEMORY.md" ]
assert $? "the commit carries MEMORY.md"
git -C "$REPOK" log -1 --format=%B origin/feature/k | grep -qx "Signed-off-by: spec <spec@example.com>"
assert $? "the commit is DCO-signed from repo-local config"
[ "$(git -C "$REPOK" rev-parse --abbrev-ref HEAD)" = "main" ]
assert $? "the conductor checkout's HEAD never moved"

echo ""
echo "== merge: auto-merge off, open-PR notice, base sync, carrier retirement =="
REPOM="$(build_repo merge)"
BR="feature/m"
add_carrier "$REPOM" "$REPOM/.agentic/worktrees/$BR" "$BR"
add_carrier "$REPOM" "$REPOM/.agentic/worktrees/qa-$BR" qa-branch
echo dirty > "$REPOM/.agentic/worktrees/qa-$BR/dirty.txt"
add_carrier "$REPOM" "$REPOM/.claude/worktrees/auto" auto-branch
add_carrier "$REPOM" "$REPOM/.claude/worktrees/explicit" explicit-branch
add_carrier "$REPOM" "$REPOM/.claude/worktrees/foreign" foreign-branch
echo dirty > "$REPOM/.claude/worktrees/auto/dirty.txt"
echo dirty > "$REPOM/.claude/worktrees/foreign/dirty.txt"
CLAUDE_CODE_SESSION_ID=sess-A "$RETIRE" --repo "$REPOM" "$REPOM/.claude/worktrees/auto" >/dev/null 2>&1
CLAUDE_CODE_SESSION_ID=sess-B "$RETIRE" --repo "$REPOM" "$REPOM/.claude/worktrees/foreign" >/dev/null 2>&1
CLAUDE_CODE_SESSION_ID=sess-A "$RETIRE" --repo "$REPOM" --hold --reason "still needed" \
  --revisit "operator says" "$REPOM/.claude/worktrees/explicit" >/dev/null 2>&1
rm "$REPOM/.claude/worktrees/auto/dirty.txt" "$REPOM/.claude/worktrees/foreign/dirty.txt"
mkdir -p "$REPOM/.agentic"
touch "$REPOM/.agentic/qa.md.snapshot-DS-2"

OUTM="$(CLAUDE_CODE_SESSION_ID=sess-A "$CLI" merge --repo "$REPOM" --branch "$BR" --ticket DS-2 \
  --gh-repo o/r --pr 7 --auto-merge false --base-branch main 2>&1)"
assert $? "merge step exits 0 although carriers are held"
echo "$OUTM" | grep -q "PR #7 is open and ready for review"
assert $? "auto-merge off prints the open-PR notice"
echo "$OUTM" | grep -q "\[phase: base-sync | status="
assert $? "base sync ran"
[ ! -e "$REPOM/.agentic/qa.md.snapshot-DS-2" ]
assert $? "qa.md snapshot removed"
[ ! -d "$REPOM/.agentic/worktrees/$BR" ]
assert $? "ticket integration carrier retired"
[ -d "$REPOM/.agentic/worktrees/qa-$BR" ]
assert $? "dirty QA carrier held, not removed"
[ ! -d "$REPOM/.claude/worktrees/auto" ]
assert $? "this session's automatic hold re-evaluated and retired"
[ -d "$REPOM/.claude/worktrees/explicit" ]
assert $? "explicit hold left alone"
[ -d "$REPOM/.claude/worktrees/foreign" ]
assert $? "another session's hold left alone"
git -C "$REPOM" show-ref --verify --quiet "refs/heads/$BR"
assert $? "retirement never deletes a branch"
[ "$(so_last "$REPOM/.agentic/events.jsonl")" = "1 implement-ticket/phase-12 auto_merge_off 7 DS-2" ]
assert $? "auto-merge off: one phase-12 step_outcome, auto_merge_off, with pr and ticket"

echo ""
echo "== merge: --auto-merge is the only source; config is never read here =="
printf '{"auto_merge_on_ci_green": true}\n' > "$REPOM/.agentic/config.json"
OUTA="$("$CLI" merge --repo "$REPOM" --branch "$BR" --gh-repo o/r --pr 7 --base-branch main 2>&1)"
echo "$OUTA" | grep -q "PR #7 is open and ready for review"
assert $? "flag absent takes the no-merge branch even with config true"
OUTC="$("$CLI" merge --repo "$REPOM" --branch "$BR" --gh-repo o/r --pr 7 --auto-merge true --base-branch main 2>&1)"
echo "$OUTC" | grep -q "\[phase: auto-merge-skipped | isDraft="
assert $? "--auto-merge true enters the auto-merge block (stubbed gh fails its draft gate)"
[ "$(so_last "$REPOM/.agentic/events.jsonl")" = "3 implement-ticket/phase-12 skipped 7 null" ]
assert $? "the auto-merge gate declining records phase-12 skipped"
OUTN="$("$CLI" merge --repo "$REPOM" --branch "$BR" --gh-repo o/r --base-branch main 2>&1)"
echo "$OUTN" | grep -q "\[phase: auto-merge-skipped | reason=no PR number\]"
assert $? "no --pr skips the auto-merge block"
[ "$(so_last "$REPOM/.agentic/events.jsonl")" = "4 implement-ticket/phase-12 no_pr null null" ]
assert $? "no --pr records phase-12 no_pr"
echo "$OUTN" | grep -q "\[phase: base-sync | status="
assert $? "base sync still runs without --pr"

echo ""
echo "== merge: a held detached carrier survives squash merge and branch deletion =="
# The stubbed gh squash-merges the PR branch into origin/main and deletes the
# branch on origin, as a server with branch auto-delete does; the test then
# deletes the local branch. Immediate and queued (--auto) merges both run it.
mkdir -p "$SCRATCH/merge-bin"
cat > "$SCRATCH/merge-bin/gh" <<'GH'
#!/bin/sh
case "$*" in
  *"--json isDraft"*) echo '{"isDraft":false,"mergeable":"MERGEABLE","reviewDecision":"APPROVED"}' ;;
  *"--json commits"*) echo "$T8_TIP_HEADLINE" ;;
  "pr merge"*)
    tree=$(git -C "$T8_ORIGIN" rev-parse "refs/heads/$T8_BRANCH^{tree}") || exit 1
    squash=$(GIT_AUTHOR_NAME=spec GIT_AUTHOR_EMAIL=spec@example.com GIT_COMMITTER_NAME=spec \
      GIT_COMMITTER_EMAIL=spec@example.com git -C "$T8_ORIGIN" commit-tree "$tree" -p main -m squash) || exit 1
    git -C "$T8_ORIGIN" update-ref refs/heads/main "$squash" &&
      git -C "$T8_ORIGIN" branch -D "$T8_BRANCH" >/dev/null ;;
  *) echo '{}' ;;
esac
GH
printf '%s\n' '#!/bin/sh' 'echo "{\"published_sha\":\"$(git -C "$T8_ORIGIN" rev-parse "refs/heads/$T8_BRANCH")\"}"' \
  > "$SCRATCH/merge-bin/ds-pr-delivery-record"
chmod +x "$SCRATCH/merge-bin/gh" "$SCRATCH/merge-bin/ds-pr-delivery-record"
for T8_MODE in immediate queued; do
  REPOH="$(build_repo "held-$T8_MODE")"
  T8_BRANCH="feature/held"
  T8_WT="$REPOH/.claude/worktrees/held"
  git -C "$REPOH" worktree add -q "$T8_WT" -b "$T8_BRANCH"
  echo work > "$T8_WT/work.txt"
  git -C "$T8_WT" add work.txt
  git -C "$T8_WT" commit -q -m work
  T8_SHA="$(git -C "$T8_WT" rev-parse HEAD)"
  git -C "$T8_WT" push -q origin "$T8_BRANCH"
  git -C "$T8_WT" checkout -q --detach
  mkdir -p "$T8_WT/.agentic"
  echo plan > "$T8_WT/.agentic/plan.md"
  CLAUDE_CODE_SESSION_ID=sess-H "$RETIRE" --repo "$REPOH" "$T8_WT" >/dev/null 2>&1
  [ $? -eq 3 ] && [ -n "$(git -C "$REPOH" for-each-ref --contains "$T8_SHA" refs/heads/carrier-pin/)" ]
  assert $? "$T8_MODE: the held detached carrier's pushed tip is pinned at hold time"
  T8_HEADLINE="feat: work"
  [ "$T8_MODE" = queued ] && T8_HEADLINE="chore(knowledge): notes"
  OUTH="$(PATH="$SCRATCH/merge-bin:$PATH" T8_ORIGIN="$SCRATCH/held-$T8_MODE-origin.git" T8_BRANCH="$T8_BRANCH" \
    T8_TIP_HEADLINE="$T8_HEADLINE" CLAUDE_CODE_SESSION_ID=sess-H "$CLI" merge --repo "$REPOH" \
    --branch "$T8_BRANCH" --gh-repo o/r --pr 5 --auto-merge true --base-branch main \
    --delivery-record-input "$SCRATCH/none.json" 2>&1)"
  T8_EXPECT="[phase: auto-merged | pr=5]"
  [ "$T8_MODE" = queued ] && T8_EXPECT="[phase: auto-merge-queued | pr=5"
  printf '%s\n' "$OUTH" | grep -qF "$T8_EXPECT" &&
    [ -z "$(git -C "$SCRATCH/held-$T8_MODE-origin.git" for-each-ref "refs/heads/$T8_BRANCH")" ]
  assert $? "$T8_MODE: the stubbed merge ran and deleted the branch on origin"
  git -C "$REPOH" branch -q -D "$T8_BRANCH"
  git -C "$REPOH" fetch -q --prune origin
  [ -d "$T8_WT" ] && [ "$(git -C "$REPOH" for-each-ref --contains "$T8_SHA" --format='%(refname)' \
    refs/heads/ refs/remotes/ | sed 's#/[^/]*$##' | sort -u)" = "refs/heads/carrier-pin" ]
  assert $? "$T8_MODE: after branch deletion the checkout is kept and only its carrier-pin holds the commit"
  rm "$T8_WT/.agentic/plan.md"
  "$RETIRE" --repo "$REPOH" "$T8_WT" >/dev/null 2>&1 && [ ! -d "$T8_WT" ] &&
    git -C "$REPOH" cat-file -e "$T8_SHA^{commit}"
  assert $? "$T8_MODE: once the hold clears a plain re-run retires the checkout and the commit survives"
done

echo ""
if [ "$fail_count" -eq 0 ]; then
  echo "PASS: all ds-ticket-finish CLI scenarios passed"
  exit 0
fi
echo "FAIL: $fail_count assertion(s) failed"
exit 1
