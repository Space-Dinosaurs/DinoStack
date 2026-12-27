---
name: ds-update
description: "Pull the latest dinostack (DinoStack) release and reinstall selected adapters, or perform a fresh clone-and-install if no existing install is detected. Use this when you want to update an existing ins"
user-invocable: true
---
# /ds-update

> Run the Activation preflight from `METHODOLOGY.md` before proceeding. If inactive, no-op and exit.

Pull the latest dinostack (DinoStack) release and reinstall selected adapters, or perform a fresh clone-and-install if no existing install is detected. Use this when you want to update an existing install to the current `main`, or when setting up dinostack for the first time inside a Claude Code session.

Find the procedure file:

```bash
REPO_DIR="$(python3 -c 'import json, os; print(json.load(open(os.path.expanduser("~/.agentic/agentic-engineering-config.json"))).get("repo_dir", ""))' 2>/dev/null)"
for d in "$REPO_DIR/content" "$HOME/DinoStack/content" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/dinostack"; do
  f="$d/references/ds-update-procedure.md"
  [ -f "$f" ] && echo "$f" && break
done
```

If it prints nothing, fetch the file with `curl -fsSL https://raw.githubusercontent.com/Space-Dinosaurs/DinoStack/main/content/references/ds-update-procedure.md`; if that fails too, stop and say so.

Read the whole file before doing anything else, then follow it from Step 0. If the session compacts mid-run, read it again and continue from the step you were on.
