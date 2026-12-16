#!/usr/bin/env bash
# Resolve beside the installed snapshot, independent of the project cwd.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)" || exit 0
[[ -f "$root/hooks/compact-skill-reload.py" ]] || exit 0
python3 "$root/hooks/compact-skill-reload.py" codex || exit 0
