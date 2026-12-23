#!/usr/bin/env python3
"""
Purpose: Print the cross-repo-engineer instructions with the full engineer rules
         included, for harnesses whose workers cannot open a DinoStack file by a
         known path. .codex/build.sh joins its own TOML copy.

Public API: python3 scripts/compose-worker-rules.py prints Markdown without
            frontmatter.

Upstream deps: content/agents/cross-repo-engineer.md, content/agents/engineer.md,
               scripts/lib/prereq_strip.py.

Downstream consumers: .opencode/build.sh.

Failure modes: exits 1 when a sentence it replaces is not found exactly once.

Performance: two file reads.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts/lib"))
from prereq_strip import strip_prereq


def body(name):
    text = (ROOT / f"content/agents/{name}.md").read_text(encoding="utf-8")
    return strip_prereq(re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.DOTALL)).lstrip("\n")


def replace(name, text, old, new):
    found = re.findall(old, text, re.MULTILINE)
    if len(found) != 1:
        sys.exit(f"ERROR: {name}.md: expected this text once, found {len(found)}, update {Path(__file__).name}: {old}")
    return re.sub(old, lambda _: new, text, flags=re.MULTILINE)


def main():
    worker, rules = body("cross-repo-engineer"), body("engineer")
    for old, new in (
        (r"^> \*\*`<agents>/<f>`:\*\*.*\n+", ""),
        (r"Read `<agents>/engineer\.md` \(on Codex, .*?This file replaces only what it states\.",
         "Follow all of the Engineer rules at the end of these instructions. Their full text is included, so do not "
         "load them from anywhere else. Where they differ from the sections before them, those sections win."),
        (r"the meanings in `<agents>/engineer\.md`", "the meanings in the Engineer rules"),
    ):
        worker = replace("cross-repo-engineer", worker, old, new)
    rules = replace("engineer", rules, r"^> \*\*`<refs>/<f>`:\*\*.*\n+", "")
    print(worker.rstrip("\n") + "\n\n# Engineer rules\n\nIn these rules, `<refs>`, `content/references` and "
          "`~/DinoStack/.claude/skills/dinostack/references` all mean the folder that "
          "`ds-codex-dispatch path references` prints.\n\n" + rules.rstrip("\n"))


if __name__ == "__main__":
    main()
