#!/usr/bin/env bash
# Purpose: Regression test for hooks/pre-commit's eslint step. The step runs
#          only when node_modules/.bin/eslint exists; ESLint 9+ reads only
#          eslint.config.*, so a repo still carrying the eslintrc-era config
#          made eslint exit 2 on any input and blocked every commit staging a
#          hooks/*.js file once `npm ci` had been run.
#
# Public API: ./bin/tests/test_precommit_eslint.sh
#             Exits 0 on all pass, 1 on any failure.
#
# Upstream deps: bash, git, mktemp, node, the repo's own node_modules (`npm ci`;
#                hard-fails under CI when missing, skips locally), the repo's
#                root ESLint config, scripts/check-symlinks-relative.sh (the
#                hook runs it, so the fixture carries relative skill symlinks).
#
# Downstream consumers: developer running locally before commit; CI
#                       (bin-tests.yml auto-discovers bin/tests/test_*.sh).
#
# Failure modes: a clean staged hooks/*.js blocked by the hook, or a staged
#                file with an undefined identifier let through -> FAIL.
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE GIT_OBJECT_DIRECTORY GIT_COMMON_DIR

if [[ ! -f "$REPO_ROOT/node_modules/.bin/eslint" ]]; then
  if [[ -n "${CI:-}" ]]; then
    echo "FAIL: node_modules/.bin/eslint missing under CI (run npm ci)" >&2
    exit 1
  fi
  echo "SKIP: node_modules/.bin/eslint missing (run npm ci)"
  exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

FIXTURE="$TMP/repo"
mkdir -p "$FIXTURE/hooks" "$FIXTURE/scripts"
cp "$REPO_ROOT/hooks/pre-commit" "$FIXTURE/hooks/pre-commit"
cp "$REPO_ROOT/scripts/check-symlinks-relative.sh" "$FIXTURE/scripts/check-symlinks-relative.sh"
for cfg in "$REPO_ROOT"/eslint.config.* "$REPO_ROOT"/.eslintrc*; do
  [[ -e "$cfg" ]] && cp "$cfg" "$FIXTURE/"
done
ln -s "$REPO_ROOT/node_modules" "$FIXTURE/node_modules"
printf "'use strict';\n\nconsole.log(process.argv.length);\n" > "$FIXTURE/hooks/sample.js"
mkdir -p "$FIXTURE/.claude/skills/dinostack"
for link in agents commands references rules; do
  ln -s "../../../content/$link" "$FIXTURE/.claude/skills/dinostack/$link"
done
printf 'node_modules\n' > "$FIXTURE/.gitignore"

git -C "$FIXTURE" init -q
git -C "$FIXTURE" config user.email test@example.com
git -C "$FIXTURE" config user.name Test
git -C "$FIXTURE" add -A
git -C "$FIXTURE" commit -qm fixture --no-verify

FAIL=0

printf "console.log('edit');\n" >> "$FIXTURE/hooks/sample.js"
git -C "$FIXTURE" add hooks/sample.js
if (cd "$FIXTURE" && bash hooks/pre-commit) > "$TMP/clean.out" 2>&1 \
  && grep -q 'eslint passed' "$TMP/clean.out"; then
  echo "PASS: clean staged hooks/*.js passes the eslint step"
else
  echo "FAIL: clean staged hooks/*.js blocked by the eslint step" >&2
  cat "$TMP/clean.out" >&2
  FAIL=1
fi
git -C "$FIXTURE" reset -q --hard HEAD

printf "console.log(crypto.randomUUID(), new Blob([]).size, WebAssembly.Module);\n" >> "$FIXTURE/hooks/sample.js"
git -C "$FIXTURE" add hooks/sample.js
if (cd "$FIXTURE" && bash hooks/pre-commit) > "$TMP/node.out" 2>&1 \
  && grep -q 'eslint passed' "$TMP/node.out"; then
  echo "PASS: Node globals (crypto, Blob, WebAssembly) pass the eslint step"
else
  echo "FAIL: Node globals (crypto, Blob, WebAssembly) blocked by the eslint step" >&2
  cat "$TMP/node.out" >&2
  FAIL=1
fi
git -C "$FIXTURE" reset -q --hard HEAD

printf "console.log(Temporal.Now, navigator.userAgent);\n" >> "$FIXTURE/hooks/sample.js"
git -C "$FIXTURE" add hooks/sample.js
if (cd "$FIXTURE" && bash hooks/pre-commit) > "$TMP/newer.out" 2>&1; then
  echo "FAIL: globals eslint 8 did not define (Temporal, navigator) were not blocked" >&2
  FAIL=1
elif grep -q "'Temporal' is not defined" "$TMP/newer.out" \
  && grep -q "'navigator' is not defined" "$TMP/newer.out"; then
  echo "PASS: Temporal and navigator block the commit"
else
  echo "FAIL: hook blocked the commit, but not on Temporal and navigator" >&2
  cat "$TMP/newer.out" >&2
  FAIL=1
fi
git -C "$FIXTURE" reset -q --hard HEAD

printf "undefinedIdentifier();\n" >> "$FIXTURE/hooks/sample.js"
git -C "$FIXTURE" add hooks/sample.js
if (cd "$FIXTURE" && bash hooks/pre-commit) > "$TMP/bad.out" 2>&1; then
  echo "FAIL: staged hooks/*.js with an undefined identifier was not blocked" >&2
  FAIL=1
elif grep -q "'undefinedIdentifier' is not defined" "$TMP/bad.out"; then
  echo "PASS: no-undef violation blocks the commit"
else
  echo "FAIL: hook blocked the commit, but not on the no-undef violation" >&2
  cat "$TMP/bad.out" >&2
  FAIL=1
fi

if [[ "$FAIL" -ne 0 ]]; then
  echo "test_precommit_eslint: FAIL" >&2
  exit 1
fi
echo "test_precommit_eslint: PASS"
