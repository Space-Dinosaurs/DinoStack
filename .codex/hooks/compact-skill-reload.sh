#!/usr/bin/env bash
# Resolve beside the installed snapshot, independent of the project cwd.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)" || exit 0
[[ -f "$root/hooks/compact-skill-reload.py" ]] || exit 0
payload="$(cat)" || exit 0
# Start Python only for a compact payload or one naming a pending session marker.
if [[ "$payload" != *'"compact"'* ]]; then
  hit=
  for marker in "$HOME/.agentic/compact-reload"/*; do
    [[ -f "$marker" ]] || continue
    name="${marker##*/}"
    [[ "$name" == *.* ]] && continue
    if [[ "$payload" == *"$name"* ]]; then
      hit=1
      break
    fi
  done
  [[ -n "$hit" ]] || exit 0
fi
printf '%s' "$payload" | python3 "$root/hooks/compact-skill-reload.py" codex || exit 0
