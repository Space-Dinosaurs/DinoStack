#!/usr/bin/env python3
"""
Spec tests for the Fibery tracker backend's prose (TRACKER=fibery).

Covers:
  - the W1 gate's shell fence in content/commands/ds-implement-ticket.md,
    executed under bash: a Fibery id passes under fibery, Jira and Linear
    ids pass under their trackers, and a Fibery-shaped id fails under jira.
  - content/references/tracker-writeback.md's Fibery category rank, its
    Blocked-as-Started re-rank, and step 4.a's Fibery terminal clause.
  - Phase 11's Fibery Behavior bullet sits directly after the Jira bullet.

Tracker-free: reads static repo files and runs bash on an extracted fence.
"""

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CANONICAL_PATH = REPO_ROOT / "content" / "commands" / "ds-implement-ticket.md"
HELPER_PATH = REPO_ROOT / "content" / "references" / "tracker-writeback.md"

W1_MARKER = "# Phase 1 W1: resolve outcome + reason before dispatch."
KERNEL_JIRA = "> - **Jira:** forward-only guard"
KERNEL_FIBERY = "> - **Fibery:**"

FIBERY_RANK = "   - Fibery: `Not started` < `Started` < `Finished` (via the workflow/state type)."
FIBERY_BLOCKED_RERANK = "A state whose name matches `BLOCKED` ranks as `Started`, whatever its type."
FIBERY_TERMINAL = (
    "A `Finished`-type state whose name matches cancellation semantics "
    "(Won't Do, Canceled, Duplicate) is terminal (never overwritten)."
)
STEP_4A_FIBERY = "or Jira cancellation-semantic, or Fibery cancellation-semantic): **skip** unconditionally."


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _w1_fence() -> str:
    text = _text(CANONICAL_PATH)
    start = text.index(W1_MARKER)
    end = text.index("\n```", start)
    return text[start:end]


def _w1_reason(tracker: str, ticket_id: str) -> str:
    script = (
        f"TRACKER='{tracker}'\nTICKET_ID='{ticket_id}'\nTICKET_PREFIX=''\n"
        + _w1_fence()
        + '\nprintf "%s" "$W1_REASON"\n'
    )
    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
    return proc.stdout


def test_w1_fence_extracted_and_branches_on_tracker():
    fence = _w1_fence()
    assert 'case "${TRACKER:-}" in fibery)' in fence
    assert fence.index("case ") < fence.index('if [ "$TRACKER" = "none" ]')


def test_w1_fence_accepts_fibery_id_under_fibery():
    assert _w1_reason("fibery", "Task-4958") == ""


def test_w1_fence_accepts_jira_and_linear_ids():
    assert _w1_reason("jira", "DS-1") == ""
    assert _w1_reason("linear", "ENG-2") == ""


def test_w1_fence_rejects_fibery_id_under_jira():
    assert _w1_reason("jira", "Task-4958") == "ticket_id_format"


def test_writeback_pins_fibery_rank_rerank_and_terminal():
    text = _text(HELPER_PATH)
    lines = [l for l in text.splitlines() if l.startswith(FIBERY_RANK)]
    assert len(lines) == 1, "Fibery category-rank bullet not found exactly once"
    assert FIBERY_BLOCKED_RERANK in lines[0]
    assert FIBERY_TERMINAL in lines[0]


def test_writeback_step_4a_names_fibery_terminal():
    text = _text(HELPER_PATH)
    step_4a = [l for l in text.splitlines() if l.strip().startswith("a. If current state is terminal")]
    assert len(step_4a) == 1
    assert STEP_4A_FIBERY in step_4a[0]


def test_phase11_fibery_bullet_follows_jira_bullet():
    text = _text(CANONICAL_PATH)
    jira_idx = text.index(KERNEL_JIRA)
    next_line_start = text.index("\n", jira_idx) + 1
    assert text.startswith(KERNEL_FIBERY, next_line_start), (
        "Phase 11's Fibery bullet must be the line right after the Jira bullet"
    )
    fibery_line = text[next_line_start : text.index("\n", next_line_start)]
    assert "Under manual: the comment only" in fibery_line
