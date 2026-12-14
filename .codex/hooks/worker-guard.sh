#!/usr/bin/env bash
# Codex treats exit 1 as a hook error and still runs the tool.
python3 -IB "$(dirname "$0")/activation.py" tool || exit 2
