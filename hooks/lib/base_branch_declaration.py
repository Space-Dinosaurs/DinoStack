"""
Purpose: Read the `BASE_BRANCH:` declaration from AGENTS.md text, for every
         DinoStack tool and hook. It lives under hooks/ because an installed
         hooks snapshot has no bin/.

Public API: _parse_base_branch_declaration(text) returns the first declared
            branch, or None.

Upstream deps: Python 3.9+ stdlib.

Downstream consumers: bin/_lib.py, hooks/lib/worker_reservation.py.

Failure modes: none raised; text it does not recognize is not a declaration.

Performance: one pass over the lines.
"""

from __future__ import annotations

import re
from typing import List, Optional

#: Matches a `BASE_BRANCH:` declaration line, tolerating an optional
#: leading backtick before the label (a whole-phrase inline-code span, a
#: common markdown convention), an optional matching quote/backtick pair
#: wrapping just the value, and an optional `refs/heads/`/`origin/`
#: prefix. The `trailer` group captures everything after the value so
#: `_ALLOWED_DECL_TRAILER_RE` below can distinguish a genuine declaration
#: from a prose sentence that merely MENTIONS `BASE_BRANCH:` (e.g.
#: "BASE_BRANCH: resolution rules.", the round-2 false-match defect).
_BASE_BRANCH_DECL_RE = re.compile(
    r"`?BASE_BRANCH:\s*"
    r"(?P<quote>[`\"']?)"
    r"(?P<value>(?:refs/heads/|origin/)?[A-Za-z0-9][A-Za-z0-9_./-]*)"
    r"(?P=quote)"
    r"`?"  # closes an optional whole-phrase-wrapping leading backtick above
    r"(?P<trailer>.*)$"
)

#: A declaration's trailer is allowed to be empty, a bare closing period,
#: and/or a `#`- or `//`-prefixed trailing comment - anything else (extra
#: prose words) means the whole line was a mention, not a declaration.
_ALLOWED_DECL_TRAILER_RE = re.compile(r"^\s*(\.\s*)?(#.*|//.*)?\s*$")


def _strip_fenced_and_indented_lines(text: str) -> List[str]:
    """Blank out fenced (``` / ~~~) and 4-space/tab-indented code regions
    so a `BASE_BRANCH:` mention inside an illustrative example can never
    match - only a genuine declaration in prose can. Line COUNT and ORDER
    are preserved (fenced/indented lines become empty strings, never
    removed), so a real declaration appearing AFTER a fenced example in
    the same file is still reachable on its own line."""
    lines = text.splitlines()
    out: List[str] = []
    in_fence = False
    for line in lines:
        stripped = line.lstrip(" \t")
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            out.append("")
            continue
        if in_fence:
            out.append("")
            continue
        if line[:4] == "    " or line[:1] == "\t":
            out.append("")
            continue
        out.append(line)
    return out


def _parse_base_branch_declaration(agents_md_text: str) -> Optional[str]:
    """Extract a `BASE_BRANCH:` declaration's value from AGENTS.md prose.
    Returns None when no genuine declaration is found (no matching line,
    every match is inside a fenced/indented example, or every match is a
    prose mention that fails the trailer check)."""
    for line in _strip_fenced_and_indented_lines(agents_md_text):
        m = _BASE_BRANCH_DECL_RE.search(line)
        if not m:
            continue
        if not _ALLOWED_DECL_TRAILER_RE.match(m.group("trailer")):
            continue
        value = m.group("value")
        if value.startswith("refs/heads/"):
            value = value[len("refs/heads/"):]
        elif value.startswith("origin/"):
            value = value[len("origin/"):]
        # Branch names never legitimately end in "." (git rejects them,
        # git-check-ref-format(1)) - the value char class allows "." mid-
        # token (e.g. "release-1.2") so a trailing sentence period gets
        # greedily consumed into the value at true end-of-line; strip
        # exactly one.
        if len(value) > 1 and value.endswith("."):
            value = value[:-1]
        return value
    return None
