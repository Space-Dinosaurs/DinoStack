#!/usr/bin/env bash
# Resolve beside the installed snapshot, independent of the project cwd.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)" || exit 0
[[ -f "$root/hooks/memory_discovery.py" ]] || exit 0
python3 "$root/hooks/memory_discovery.py" session-start codex || exit 0
