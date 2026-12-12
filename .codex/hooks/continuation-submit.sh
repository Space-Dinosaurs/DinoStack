#!/usr/bin/env bash
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)" || { echo '{}'; exit 0; }
guard="$root/hooks/codex_continuation.py"
if [[ -f "$guard" ]] && result="$(python3 -B "$guard" submit 2>/dev/null)" && [[ -n "$result" ]]; then
  printf '%s\n' "$result"
else
  echo '{}'
fi
