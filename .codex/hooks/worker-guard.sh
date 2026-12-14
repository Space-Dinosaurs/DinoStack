#!/usr/bin/env bash
# Codex treats exit 1 as a hook error and still starts the agent.
python3 -I "$(dirname "$0")/activation.py" launch || exit 2
