#!/usr/bin/env bash
# Purpose: Regression spec for bin/ds-qa-evidence-publish (the Phase 8.5 QA
#          evidence publish) against scratch repositories with local bare
#          origins, run under /bin/bash, the PATH bash and zsh, called
#          through a link to its agentic-* link so the install path
#          resolves through both: a steady-state publish lands the
#          screenshots on origin's qa-evidence branch and prints one URL
#          record per screenshot on stdout, retires its worktree and
#          deletes the consumed files and the --devserver-log file (a
#          scratch path, never the real /tmp log); the first publish
#          creates the branch on origin itself, including through a
#          relative-path origin URL; no origin publishes nothing and says
#          so; mixed batches publish only unambiguous PASS evidence,
#          and a rejected push prints no URLs and keeps the input;
#          nothing to copy publishes nothing; missing flags exit 2.
#
# Public API: none (standalone script;
#             `bash bin/tests/test_qa_evidence_publish.sh`).
#
# Upstream deps: bin/ds-qa-evidence-publish (under test),
#                bin/ds-retire-carrier, real git, python3, jq, zsh (hard-required
#                under ${CI}, skipped with a notice locally when absent).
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
SCRATCH="$(mktemp -d)"
# Called the way an operator install does: a link in another directory to
# the agentic-* link, so REPO_DIR must come from resolving both links.
mkdir -p "$SCRATCH/link-bin"
ln -s "$REPO_ROOT/bin/agentic-qa-evidence-publish" "$SCRATCH/link-bin/ds-qa-evidence-publish"
CLI="$SCRATCH/link-bin/ds-qa-evidence-publish"
trap 'chmod -R u+w "$SCRATCH" 2>/dev/null; find "$SCRATCH" -depth -delete 2>/dev/null' EXIT
unset REPO_DIR AE_SESSION_ID CLAUDE_CODE_SESSION_ID GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL

fail_count=0
assert() {
  if [ "$?" -eq 0 ]; then
    echo "  PASS: $1"
  else
    echo "  FAIL: $1"
    fail_count=$((fail_count + 1))
  fi
}

# build_repo <name> [fresh]: a clone of a bare origin that already has
# qa-evidence, or has none with `fresh`.
build_repo() {
  local origin="$SCRATCH/$1-origin.git" repo="$SCRATCH/$1"
  git init -q --bare -b main "$origin"
  git clone -q "$origin" "$repo" 2>/dev/null
  git -C "$repo" config user.email spec@example.com
  git -C "$repo" config user.name spec
  echo init > "$repo/README.md"
  printf '/.agentic/*\n' > "$repo/.gitignore"
  git -C "$repo" add README.md .gitignore
  git -C "$repo" commit -q -m init
  git -C "$repo" push -q -u origin main
  [ "${2:-}" = fresh ] || git -C "$repo" push -q origin main:qa-evidence
  echo "$repo"
}

entry() {
  jq -cn --arg p "$1" --arg d "$2" --arg c "$3" '{path:$p, description:$d, criterion_id:$c, result:"PASS"}'
}

run_suite() {
  local SH_NAME="$1" SH="$2"
  echo ""
  echo "== $SH_NAME ($SH) =="

  local REPO SHOTS OUT ORIGIN MODE BEFORE DECOY
  DEVLOG="$SCRATCH/$SH_NAME-devserver.log"
  echo log > "$DEVLOG"
  REPO="$(build_repo "$SH_NAME-steady")"
  ORIGIN="$SCRATCH/$SH_NAME-steady-origin.git"
  SHOTS="$SCRATCH/$SH_NAME-shots"
  mkdir -p "$SHOTS"
  echo one > "$SHOTS/qa_one.png"
  echo two > "$SHOTS/qa_two.png"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch feature/zoom/view --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/qa_one.png" 'opens "zoom"' AC1)" "$(entry "$SHOTS/qa_two.png" 'closes' AC2)" \
    2>"$SCRATCH/$SH_NAME-steady.err")"
  assert "steady-state publish exits 0"
  [ "$(git --git-dir="$ORIGIN" show qa-evidence:eng-12/zoom-view/qa_one.png)" = one ] \
    && [ "$(git --git-dir="$ORIGIN" show qa-evidence:eng-12/zoom-view/qa_two.png)" = two ]
  assert "origin qa-evidence holds both screenshots under <ticket-slug>/<branch-slug>/"
  [ "$(printf '%s\n' "$OUT" | grep -c .)" -eq 2 ]
  assert "stdout is exactly one line per screenshot"
  printf '%s\n' "$OUT" | head -1 | jq -e '.url == "https://github.com/o/r/blob/qa-evidence/eng-12/zoom-view/qa_one.png" and .criterion_id == "AC1" and .description == "opens \"zoom\"" and .result == "PASS"' >/dev/null
  assert "each line is a compact {url, criterion_id, description, result} record"
  [ ! -e "$SHOTS/qa_one.png" ] && [ ! -e "$SHOTS/qa_two.png" ]
  assert "consumed screenshot files deleted"
  ! ls -d "$REPO"/.agentic/worktrees/qa-evidence-* >/dev/null 2>&1
  assert "the qa-evidence worktree was retired"
  grep -q '\[phase: qa-evidence | screenshots=2 | urls=2 | branch=qa-evidence\]' "$SCRATCH/$SH_NAME-steady.err"
  assert "breadcrumb on stderr"
  [ ! -e "$DEVLOG" ]
  assert "the --devserver-log file is deleted"

  REPO="$(build_repo "$SH_NAME-first" fresh)"
  ORIGIN="$SCRATCH/$SH_NAME-first-origin.git"
  echo four > "$SHOTS/qa_four.png"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch fix/first --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/qa_four.png" d AC1)" 2>/dev/null)"
  assert "first publish exits 0"
  [ "$(git --git-dir="$ORIGIN" show qa-evidence:eng-12/first/qa_four.png 2>/dev/null)" = four ]
  assert "first publish creates qa-evidence on the real origin"
  [ "$(printf '%s\n' "$OUT" | jq -r .url 2>/dev/null)" = "https://github.com/o/r/blob/qa-evidence/eng-12/first/qa_four.png" ]
  assert "first publish prints the URL of the file that landed on origin"
  ! git -C "$REPO" show-ref --verify --quiet refs/heads/qa-evidence
  assert "first publish leaves no local qa-evidence branch in the checkout"
  [ "$(git --git-dir="$ORIGIN" log --format='%ae %ce' qa-evidence | sort -u)" = "spec@example.com spec@example.com" ]
  assert "first publish commits as the checkout's repo-local identity"

  # Lose the first-create race: origin's hook creates qa-evidence and
  # rejects the first push, as a concurrent creator would.
  REPO="$(build_repo "$SH_NAME-race" fresh)"
  ORIGIN="$SCRATCH/$SH_NAME-race-origin.git"
  cat > "$ORIGIN/hooks/pre-receive" <<'HOOK'
#!/bin/sh
git rev-parse -q --verify refs/heads/qa-evidence >/dev/null && exit 0
env -u GIT_QUARANTINE_PATH git update-ref refs/heads/qa-evidence refs/heads/main
exit 1
HOOK
  chmod +x "$ORIGIN/hooks/pre-receive"
  echo seven > "$SHOTS/qa_seven.png"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch fix/race --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/qa_seven.png" d AC1)" 2>/dev/null)"
  [ "$(git --git-dir="$ORIGIN" show qa-evidence:eng-12/race/qa_seven.png 2>/dev/null)" = seven ] \
    && [ "$(printf '%s\n' "$OUT" | jq -r .url 2>/dev/null)" = "https://github.com/o/r/blob/qa-evidence/eng-12/race/qa_seven.png" ]
  assert "a first publish that loses the create race adopts origin's branch and still lands with its URL"

  REPO="$(build_repo "$SH_NAME-relative" fresh)"
  ORIGIN="$SCRATCH/$SH_NAME-relative-origin.git"
  git -C "$REPO" remote set-url origin "../$SH_NAME-relative-origin.git"
  echo five > "$SHOTS/qa_five.png"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch fix/rel --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/qa_five.png" d AC1)" 2>/dev/null)"
  [ "$(git --git-dir="$ORIGIN" show qa-evidence:eng-12/rel/qa_five.png 2>/dev/null)" = five ] && [ -n "$OUT" ]
  assert "a relative-path origin URL resolves against the checkout: first publish lands on origin"

  DECOY="$REPO/.agentic/worktrees/$SH_NAME-relative-origin.git"
  git init -q --bare -b main "$DECOY"
  printf '#!/bin/sh\nif [ ! -e rejected ]; then touch rejected; exit 1; fi\n' > "$ORIGIN/hooks/pre-receive"
  chmod +x "$ORIGIN/hooks/pre-receive"
  echo second > "$SHOTS/second.png"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch fix/rel --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/second.png" d AC2)" 2>/dev/null)"
  test -f "$ORIGIN/rejected" &&
    test "$(git --git-dir="$ORIGIN" show qa-evidence:eng-12/rel/second.png 2>/dev/null)" = second &&
    test ! -e "$SHOTS/second.png" && test -n "$OUT"
  assert "steady publish and retry use the original checkout's relative origin"
  test -d "$DECOY" && ! git --git-dir="$DECOY" show-ref --quiet
  assert "no push reaches a same-named repository relative to the carrier"

  REPO="$(build_repo "$SH_NAME-obstacles")"
  ORIGIN="$SCRATCH/$SH_NAME-obstacles-origin.git"
  mkdir -p "$REPO/a/test/zdir.png"
  ln -s absent "$REPO/a/test/zbad.png"
  echo protected > "$REPO/a/test/zdir.png/child"
  git -C "$REPO" add a
  git -C "$REPO" commit -qm obstacles
  git -C "$REPO" push -q origin HEAD:qa-evidence
  echo good > "$SHOTS/good.png"
  echo blocked > "$SHOTS/zbad.png"
  echo blocked > "$SHOTS/zdir.png"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket A --branch test --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/good.png" d AC1)" "$(entry "$SHOTS/zbad.png" d AC2)" \
    "$(entry "$SHOTS/zdir.png" d AC3)" 2>"$SCRATCH/$SH_NAME-obstacles.err")"
  printf '%s\n' "$OUT" | jq -se 'length == 1 and .[0].criterion_id == "AC1"' >/dev/null &&
    grep -q 'screenshots=3 | urls=1' "$SCRATCH/$SH_NAME-obstacles.err" &&
    test "$(git --git-dir="$ORIGIN" show qa-evidence:a/test/good.png 2>/dev/null)" = good &&
    test ! -e "$SHOTS/good.png"
  assert "a valid sibling publishes despite linked and directory destinations"
  test "$(git --git-dir="$ORIGIN" show qa-evidence:a/test/zbad.png)" = absent &&
    test "$(git --git-dir="$ORIGIN" show qa-evidence:a/test/zdir.png/child)" = protected &&
    test -f "$SHOTS/zbad.png" && test -f "$SHOTS/zdir.png"
  assert "unsafe destinations and their sources remain unchanged"
  ! ls -d "$REPO"/.agentic/worktrees/qa-evidence-* >/dev/null 2>&1
  assert "unsafe destinations leave no dirty carrier"
  BEFORE="$(git --git-dir="$ORIGIN" rev-parse qa-evidence)"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket A --branch test --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/zbad.png" d AC2)" 2>/dev/null)"
  test -z "$OUT" && test -f "$SHOTS/zbad.png" &&
    test "$(git --git-dir="$ORIGIN" rev-parse qa-evidence)" = "$BEFORE"
  assert "a batch with no safe destinations publishes nothing"

  REPO="$(build_repo "$SH_NAME-noorigin" fresh)"
  git -C "$REPO" remote remove origin
  echo six > "$SHOTS/qa_six.png"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch fix/none --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/qa_six.png" d AC1)" 2>"$SCRATCH/$SH_NAME-noorigin.err")"
  [ -z "$OUT" ] && grep -q 'no origin remote; QA evidence not published' "$SCRATCH/$SH_NAME-noorigin.err"
  assert "no origin: no URL, and stderr says why"

  REPO="$(build_repo "$SH_NAME-reject")"
  ORIGIN="$SCRATCH/$SH_NAME-reject-origin.git"
  printf '#!/bin/sh\nexit 1\n' > "$ORIGIN/hooks/pre-receive"
  chmod +x "$ORIGIN/hooks/pre-receive"
  echo three > "$SHOTS/qa_three.png"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch fix/x --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/qa_three.png" d AC1)" 2>/dev/null)"
  assert "rejected push still exits 0 (soft-fail)"
  [ -z "$OUT" ]
  assert "rejected push prints no URL records"
  test -f "$SHOTS/qa_three.png"
  assert "failed transport leaves evidence available for retry"

  REPO="$(build_repo "$SH_NAME-filter" fresh)"
  ORIGIN="$SCRATCH/$SH_NAME-filter-origin.git"
  mkdir "$SHOTS/other"
  for MODE in first steady; do
    echo good > "$SHOTS/qa_good.png"
    echo admin > "$SHOTS/admin.png"
    echo collision > "$SHOTS/collision.png"
    echo another > "$SHOTS/other/collision.png"
    echo malformed > "$SHOTS/malformed.png"
    ln -s "$SHOTS/admin.png" "$SHOTS/$MODE-link.png"
    OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch "feature/$MODE" --gh-repo o/r --devserver-log "$DEVLOG" -- \
      "$(entry "$SHOTS/qa_good.png" 'guest view' 1 | jq -c '.criterion_id=1')" \
      "$(entry "$SHOTS/admin.png" 'guest blocked' 2 | jq -c '.result="FAIL"')" \
      "$(entry "$SHOTS/malformed.png" d 3 | jq -c 'del(.result)')" \
      "$(entry "$SHOTS/collision.png" d 4)" "$(entry "$SHOTS/other/collision.png" d 5)" \
      "$(entry "$SHOTS/$MODE-link.png" d 6)" "$(entry "$SHOTS/missing.png" d 7)" \
      "$(entry "$SHOTS/$(printf '%0260d' 0).png" d 8)" \
      'not JSON' 2>"$SCRATCH/$SH_NAME-$MODE-filter.err")"
    assert "$MODE mixed batch soft-fails invalid entries"
    printf '%s\n' "$OUT" | jq -se 'length == 1 and .[0].result == "PASS" and .[0].criterion_id == "1" and (.[0].url | endswith("/qa_good.png"))' >/dev/null
    assert "$MODE emits one URL for the eligible screenshot only"
    test "$(git --git-dir="$ORIGIN" ls-tree -r --name-only qa-evidence -- "eng-12/$MODE/")" = "eng-12/$MODE/qa_good.png" &&
      test "$(git --git-dir="$ORIGIN" show "qa-evidence:eng-12/$MODE/qa_good.png")" = good
    assert "$MODE publishes exactly the eligible bytes"
    test ! -e "$SHOTS/qa_good.png" && test -L "$SHOTS/$MODE-link.png" &&
      test -f "$SHOTS/malformed.png" && test -f "$SHOTS/admin.png" &&
      test -f "$SHOTS/collision.png" && test -f "$SHOTS/other/collision.png"
    assert "$MODE keeps rejected and ambiguous inputs"
  done

  BEFORE="$(git --git-dir="$ORIGIN" rev-parse qa-evidence)"
  echo excluded > "$SHOTS/denied.png"
  echo target > "$SHOTS/other/target.png"
  ln -s "$SHOTS/other" "$SHOTS/linked"
  echo invalid > "$SHOTS/invalid.png"
  echo hidden > "$SHOTS/.hidden.png"
  echo text > "$SHOTS/unrelated.txt"
  echo duplicate > "$SHOTS/duplicate.png"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch fix/denied --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/linked/target.png" d AC2)" \
    "$(entry "$SHOTS/invalid.png" d AC3 | jq -c '.criterion_id=true')" \
    "$(entry "$SHOTS/.hidden.png" d AC4)" "$(entry "$SHOTS/unrelated.txt" d AC5)" \
    "$(entry "$SHOTS/duplicate.png" d AC6 | sed 's/"result":/"result":"FAIL","result":/')" \
    "$(entry "$SHOTS/denied.png" d AC1 | jq -c '.result="BLOCKED"')" 2>/dev/null)"
  test -z "$OUT" && test -f "$SHOTS/denied.png" &&
    test -f "$SHOTS/other/target.png" && test -f "$SHOTS/invalid.png" &&
    test -f "$SHOTS/.hidden.png" && test -f "$SHOTS/unrelated.txt" && test -f "$SHOTS/duplicate.png" &&
    test "$(git --git-dir="$ORIGIN" rev-parse qa-evidence)" = "$BEFORE"
  assert "rejected-only batch leaves remote and input unchanged"

  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch fix/.. --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/denied.png" d AC1)" 2>/dev/null)"
  test -z "$OUT" && test -f "$SHOTS/denied.png" &&
    test "$(git --git-dir="$ORIGIN" rev-parse qa-evidence)" = "$BEFORE"
  assert "unsafe branch slug cannot redirect accepted evidence"

  REPO="$(build_repo "$SH_NAME-empty")"
  ORIGIN="$SCRATCH/$SH_NAME-empty-origin.git"
  OUT="$("$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch fix/x --gh-repo o/r --devserver-log "$DEVLOG" -- \
    "$(entry "$SHOTS/missing.png" d AC1)" 2>/dev/null)"
  assert "nothing to copy exits 0"
  [ -z "$OUT" ] && [ "$(git --git-dir="$ORIGIN" rev-parse qa-evidence)" = "$(git --git-dir="$ORIGIN" rev-parse main)" ]
  assert "nothing to copy publishes nothing"

  "$SH" "$CLI" --repo "$REPO" --ticket ENG-12 --branch fix/x >/dev/null 2>&1
  [ $? -eq 2 ]
  assert "missing --gh-repo exits 2"
}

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

echo ""
if [ "$fail_count" -eq 0 ]; then
  echo "ALL PASS"
  exit 0
fi
echo "$fail_count FAILED"
exit 1
