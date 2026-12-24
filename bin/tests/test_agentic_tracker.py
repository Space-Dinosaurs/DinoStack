#!/usr/bin/env python3
"""
Purpose: Regression tests for bin/agentic-tracker - the .agentic/tracker.yml
         overlay merge algorithm, parse boundary, credential guard, and
         write-path git-state guard (DS-74).

Public API: none (test module; not imported by other code).

Test letter set (mirrors the plan's test plan table): A, A2, B, C, D, E, F,
G, H, H2, I, J, K, L, L2, L3, L4, L5, L6, L7, M, O, P, Q, Q2, R, S(a-e), T, U,
V, V2, W, X, Y, Z, FB1-FB13. N is permanently vacant. L2-Z cover DS-117 (dev-complete
splits from terminal Done). L6/L7 cover the DS-117 QA-4 fix: a malformed
AGENTS.md-declared pipeline_order (Jira and Linear-shaped) now warns on
stderr, matching the overlay path. FB1-FB13 cover the Fibery tracker
(TRACKER=fibery), including Jira/Linear parser byte-identity against
fixtures/ds_tracker_parser_reference.py.

Upstream deps: bin/agentic-tracker (module under test, loaded via
               SourceFileLoader since it has no .py extension); Python 3
               stdlib only (subprocess, tempfile, unittest-free asserts).
               Every git-touching fixture sets GIT_CONFIG_GLOBAL=/dev/null,
               GIT_CONFIG_SYSTEM=/dev/null, and HOME=<tmpdir> so a
               developer's core.excludesFile cannot make a test pass or
               fail spuriously.

Downstream consumers: none (leaf test module).

Failure modes: each test function raises AssertionError on mismatch;
               the __main__ runner executes all tests sequentially and
               lets the first failure propagate.

Performance: S(a)-(e) and M each shell out to `git` a handful of times in a
             throwaway tmp repo; all other rows are pure in-process calls.

Run with: python3 -m pytest bin/tests/test_agentic_tracker.py -x
       or: python3 bin/tests/test_agentic_tracker.py
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Load agentic-tracker as a module (no .py extension)
# ---------------------------------------------------------------------------
_BIN_PATH = Path(__file__).parent.parent / "agentic-tracker"
_loader = importlib.machinery.SourceFileLoader("agentic_tracker", str(_BIN_PATH))
_spec = importlib.util.spec_from_loader("agentic_tracker", _loader)
if _spec is None:
    raise RuntimeError(f"Cannot build spec for agentic-tracker from {_BIN_PATH}")
_mod = importlib.util.module_from_spec(_spec)
_loader.exec_module(_mod)

_read_overlay = _mod._read_overlay
_read_agents_md = _mod._read_agents_md
_defaults_for = _mod._defaults_for
_resolve_tracker = _mod._resolve_tracker
_git_state = _mod._git_state
_check_ignored = _mod._check_ignored
_validate_write_key = _mod._validate_write_key
_base_result = _mod._base_result
_apply_dev_complete_default = _mod._apply_dev_complete_default
TRACKED_READ_WARNING = _mod.TRACKED_READ_WARNING


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git_env(home: Path) -> dict:
    env = dict(os.environ)
    env["GIT_CONFIG_GLOBAL"] = "/dev/null"
    env["GIT_CONFIG_SYSTEM"] = "/dev/null"
    env["HOME"] = str(home)
    return env


def _init_repo(repo: Path) -> dict:
    repo.mkdir(parents=True, exist_ok=True)
    env = _git_env(repo)
    subprocess.run(["git", "init", "-q"], cwd=str(repo), env=env, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(repo), env=env, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=str(repo), env=env, check=True)
    return env


def _run_cli(args: list[str], cwd: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(_BIN_PATH)] + args,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )


# ---------------------------------------------------------------------------
# A / A2: overlay-independent back-compat sentinels (resolution-level)
# ---------------------------------------------------------------------------

AGENTS_MD_JIRA_FULL = """## Tracker
TRACKER: jira
TICKET_PREFIX: DS
JIRA_BASE_URL: https://solara6.atlassian.net
"""

AGENTS_MD_JIRA_FULL_WITH_QA = """## Tracker
TRACKER: jira
TICKET_PREFIX: DS
JIRA_BASE_URL: https://solara6.atlassian.net
JIRA_STATE_QA: QA
"""

AGENTS_MD_LINEAR_FULL = """## Linear
- Team: FRM
- Workspace: acme
"""

AGENTS_MD_LINEAR_NO_WORKSPACE = """## Linear
- Team: FRM
"""

# DS-117: dev-complete fixtures.
AGENTS_MD_JIRA_DEV_COMPLETE_AND_DONE = """## Tracker
TRACKER: jira
TICKET_PREFIX: DS
JIRA_BASE_URL: https://solara6.atlassian.net
JIRA_STATE_DEV_COMPLETE: Ready for QA
JIRA_STATE_DONE: Shipped
"""

AGENTS_MD_LINEAR_DEV_COMPLETE_AND_DONE = """## Linear
- Team: FRM
- Workspace: acme
- State Dev Complete: Merged
- State Done: Shipped
"""

AGENTS_MD_JIRA_DONE_OVERRIDE_ONLY = """## Tracker
TRACKER: jira
TICKET_PREFIX: DS
JIRA_BASE_URL: https://solara6.atlassian.net
JIRA_STATE_DONE: Ready for QA
"""

AGENTS_MD_LINEAR_DONE_OVERRIDE_ONLY = """## Linear
- Team: FRM
- Workspace: acme
- State Done: Ready for QA
"""


def test_A_no_overlay_jira_agents_md_byte_identical():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_FULL)
        result = _resolve_tracker(cwd)
        assert result["TRACKER"] == "jira"
        assert result["TICKET_PREFIX"] == "DS"
        assert result["JIRA_BASE_URL"] == "https://solara6.atlassian.net"
        assert result["_source"] == "agents-md"
        assert result["_overridden"] == []
        print("PASS test_A_no_overlay_jira_agents_md_byte_identical")


def test_A2_no_overlay_linear_agents_md():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_LINEAR_FULL)
        result = _resolve_tracker(cwd)
        assert result["TRACKER"] == "linear"
        assert result["LINEAR_WORKSPACE"] == "acme"
        assert result["TRACKER_STATE_QA"] == "Testing"
        assert result["_agents_md_guard"] is None
        print("PASS test_A2_no_overlay_linear_agents_md")


# ---------------------------------------------------------------------------
# B: the DS-74 test - overlay alone, no AGENTS.md
# ---------------------------------------------------------------------------

def test_B_overlay_sole_source_no_agents_md():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(
            cwd / ".agentic" / "tracker.yml",
            "tracker: jira\nprefix: DS\nbase_url: https://solara6.atlassian.net\n",
        )
        result = _resolve_tracker(cwd)
        assert result["TRACKER"] == "jira"
        assert result["TICKET_PREFIX"] == "DS"
        assert result["_source"] == "overlay"
        print("PASS test_B_overlay_sole_source_no_agents_md")


# ---------------------------------------------------------------------------
# C: merge, overlay wins on matching keys, _overridden exact
# ---------------------------------------------------------------------------

def test_C_merge_overlay_wins_overridden_exact():
    # AGENTS_MD_JIRA_FULL_WITH_QA declares BOTH TICKET_PREFIX and
    # TRACKER_STATE_QA, so the overlay setting different values for both is
    # a genuine overwrite, not merely an add - distinguishing "overridden"
    # from "added" (a field the overlay sets that AGENTS.md never declared
    # must NOT appear in _overridden).
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_FULL_WITH_QA)
        _write(
            cwd / ".agentic" / "tracker.yml",
            "tracker: jira\nprefix: MYDS\nstate_qa: Testing\n",
        )
        result = _resolve_tracker(cwd)
        assert result["TICKET_PREFIX"] == "MYDS"
        assert result["TRACKER_STATE_QA"] == "Testing"
        assert result["_overridden"] == ["TICKET_PREFIX", "TRACKER_STATE_QA"], result["_overridden"]
        print("PASS test_C_merge_overlay_wins_overridden_exact")


def test_C2_merge_add_not_override():
    # A field the overlay ADDS (absent from AGENTS.md) must not be counted
    # as an override - only a genuinely overwritten (present-in-base,
    # different value) field belongs in _overridden.
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_FULL)  # no qa_assignee declared
        _write(
            cwd / ".agentic" / "tracker.yml",
            "tracker: jira\nqa_assignee: abc123\n",
        )
        result = _resolve_tracker(cwd)
        assert result["JIRA_QA_ASSIGNEE_ACCOUNT_ID"] == "abc123"
        assert result["_overridden"] == [], result["_overridden"]
        print("PASS test_C2_merge_add_not_override")


# ---------------------------------------------------------------------------
# D: type switch discards AGENTS.md fields entirely
# ---------------------------------------------------------------------------

def test_D_type_switch_discards_base_fields():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_FULL)
        _write(
            cwd / ".agentic" / "tracker.yml",
            "tracker: linear\nprefix: FRM\nworkspace: acme\n",
        )
        result = _resolve_tracker(cwd)
        assert result.get("JIRA_BASE_URL") is None
        assert result["LINEAR_WORKSPACE"] == "acme"
        assert result["_source"] == "overlay"
        print("PASS test_D_type_switch_discards_base_fields")


# ---------------------------------------------------------------------------
# E: credential-shaped key rejects the whole file
# ---------------------------------------------------------------------------

def test_E_credential_key_rejects_whole_file():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_FULL)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: MYDS\nbase_url: https://x.atlassian.net\napi_key: xyz\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "unusable"
        assert "credential-shaped key" in reason
        base_result = _resolve_tracker(cwd)
        assert base_result["TICKET_PREFIX"] == "DS"  # AGENTS.md value, not the overlay's
        assert base_result["_source"] == "agents-md"
        print("PASS test_E_credential_key_rejects_whole_file")


# ---------------------------------------------------------------------------
# F: unknown, non-credential key is dropped, not whole-file rejected
# ---------------------------------------------------------------------------

def test_F_unknown_key_dropped_not_whole_file():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\nnickname: bob\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok"
        assert "nickname" not in fields
        assert any("nickname" in w for w in warnings)
        print("PASS test_F_unknown_key_dropped_not_whole_file")


# ---------------------------------------------------------------------------
# G: invalid UTF-8 bytes - no exception, distinct 'unreadable' path
# ---------------------------------------------------------------------------

def test_G_invalid_utf8_no_exception():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_FULL)
        overlay = cwd / ".agentic" / "tracker.yml"
        overlay.parent.mkdir(parents=True, exist_ok=True)
        overlay.write_bytes(b"tracker: jira\n\xff\xfe\x00")
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "unusable"
        assert "unreadable" in reason
        result = _resolve_tracker(cwd)
        assert result["_source"] == "agents-md"
        print("PASS test_G_invalid_utf8_no_exception")


# ---------------------------------------------------------------------------
# H / H2: unusable reasons name what IS accepted
# ---------------------------------------------------------------------------

def test_H_missing_tracker_key_reason():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(overlay, "prefix: DS\n")
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "unusable"
        assert "no 'tracker:' key" in reason
        assert "accepted values: jira, linear, fibery" in reason
        print("PASS test_H_missing_tracker_key_reason")


def test_H2_unknown_tracker_value_reason():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(overlay, "tracker: jyra\nprefix: DS\nbase_url: https://x.atlassian.net\n")
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "unusable"
        assert "unknown tracker 'jyra'" in reason
        assert "accepted values: jira, linear, fibery" in reason
        print("PASS test_H2_unknown_tracker_value_reason")


# ---------------------------------------------------------------------------
# I: empty repo - neither overlay nor AGENTS.md
# ---------------------------------------------------------------------------

def test_I_empty_repo_resolves_none():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        result = _resolve_tracker(cwd)
        assert result["TRACKER"] == "none"
        assert result["_source"] == "none"
        assert result["_overlay_status"] == "absent"
        assert result["_overlay_reason"] is None
        defaults = _defaults_for(None)
        for k in defaults:
            assert result[k] == defaults[k], (k, result[k], defaults[k])
        print("PASS test_I_empty_repo_resolves_none")


# ---------------------------------------------------------------------------
# J: oversized value dropped, then required-field validation fails
# ---------------------------------------------------------------------------

def test_J_oversized_value_dropped_then_unusable():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        long_prefix = "X" * 300
        _write(overlay, f"tracker: jira\nprefix: {long_prefix}\nbase_url: https://x.atlassian.net\n")
        fields, status, warnings, reason = _read_overlay(overlay)
        assert long_prefix not in str(fields)
        result = _resolve_tracker(cwd)
        assert result["_overlay_status"] == "unusable"
        assert "prefix" in result["_overlay_reason"]
        print("PASS test_J_oversized_value_dropped_then_unusable")


# ---------------------------------------------------------------------------
# K: defaults differ by tracker for TRACKER_STATE_QA
# ---------------------------------------------------------------------------

def test_K_defaults_qa_differ_by_tracker():
    assert _defaults_for("jira")["TRACKER_STATE_QA"] == "QA"
    assert _defaults_for("linear")["TRACKER_STATE_QA"] == "Testing"
    # DS-117: dev-complete defaults identically on BOTH trackers (unlike QA)
    # because it inherits the resolved TRACKER_STATE_DONE, which does not
    # vary by tracker.
    assert (
        _defaults_for("jira")["TRACKER_STATE_DEV_COMPLETE"]
        == _defaults_for("linear")["TRACKER_STATE_DEV_COMPLETE"]
        == "Done"
    )
    assert _defaults_for("fibery") == _defaults_for("linear")
    print("PASS test_K_defaults_qa_differ_by_tracker")


# ---------------------------------------------------------------------------
# L: malformed pipeline_order warns and defaults, never raises
# ---------------------------------------------------------------------------

def test_L_malformed_pipeline_order_defaults():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n"
            "pipeline_order: QA, QA, QA\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok"
        assert "TRACKER_PIPELINE_ORDER" not in fields  # malformed -> dropped, default fills in later
        assert any("pipeline_order" in w for w in warnings)
        assert any(
            "ordering of IN_PROGRESS/IN_REVIEW/QA with optional DEV_COMPLETE" in w
            for w in warnings
        ), warnings
        result = _resolve_tracker(cwd)
        assert result["TRACKER_PIPELINE_ORDER"] == "IN_PROGRESS, IN_REVIEW, QA"
        print("PASS test_L_malformed_pipeline_order_defaults")


# ---------------------------------------------------------------------------
# L2-L5: DEV_COMPLETE as an optional 4th pipeline_order token (Decision 1)
# ---------------------------------------------------------------------------

def test_L2_pipeline_order_accepts_optional_dev_complete():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n"
            "pipeline_order: IN_PROGRESS, IN_REVIEW, DEV_COMPLETE, QA\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok", reason
        assert fields["TRACKER_PIPELINE_ORDER"] == "IN_PROGRESS, IN_REVIEW, DEV_COMPLETE, QA"
        assert not any("pipeline_order" in w for w in warnings)
        print("PASS test_L2_pipeline_order_accepts_optional_dev_complete")


def test_L3_pipeline_order_rejects_missing_required_token():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n"
            "pipeline_order: IN_PROGRESS, DEV_COMPLETE, QA\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok", reason
        assert "TRACKER_PIPELINE_ORDER" not in fields
        assert any("pipeline_order" in w for w in warnings)
        print("PASS test_L3_pipeline_order_rejects_missing_required_token")


def test_L4_pipeline_order_rejects_five_tokens_and_unknown_token():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n"
            "pipeline_order: IN_PROGRESS, IN_REVIEW, QA, DEV_COMPLETE, BOGUS\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok", reason
        assert "TRACKER_PIPELINE_ORDER" not in fields
        assert any("pipeline_order" in w for w in warnings)
        print("PASS test_L4_pipeline_order_rejects_five_tokens_and_unknown_token")


def test_L5_pipeline_order_three_token_form_still_valid():
    # SC2/R6 regression: a 3-token declaration stays valid with no warning.
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n"
            "pipeline_order: IN_REVIEW, IN_PROGRESS, QA\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok", reason
        assert fields["TRACKER_PIPELINE_ORDER"] == "IN_REVIEW, IN_PROGRESS, QA"
        assert not any("pipeline_order" in w for w in warnings)
        print("PASS test_L5_pipeline_order_three_token_form_still_valid")


# ---------------------------------------------------------------------------
# L6/L7: DS-117 QA fix - AGENTS.md-declared malformed pipeline_order must
# warn on stderr (both Jira and Linear-shaped surfaces), same as the
# overlay path already does. Regression coverage for the QA-4 gap where
# _parse_jira_section / _parse_linear_shaped silently dropped a None
# _normalize_pipeline_order() result instead of collecting a warning.
# ---------------------------------------------------------------------------

AGENTS_MD_JIRA_MALFORMED_PIPELINE_ORDER = """## Tracker
TRACKER: jira
TICKET_PREFIX: DS
JIRA_BASE_URL: https://solara6.atlassian.net
JIRA_PIPELINE_ORDER: IN_PROGRESS, DEV_COMPLETE
"""

AGENTS_MD_LINEAR_MALFORMED_PIPELINE_ORDER = """## Linear
- Team: FRM
- Workspace: acme
- Pipeline order: IN_PROGRESS, DEV_COMPLETE
"""


def test_L6_agents_md_jira_malformed_pipeline_order_warns():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_MALFORMED_PIPELINE_ORDER)

        fields, guard_error, warnings = _read_agents_md(cwd / "AGENTS.md")
        assert guard_error is None
        assert "TRACKER_PIPELINE_ORDER" not in fields
        assert any(
            "JIRA_PIPELINE_ORDER" in w
            and "ordering of IN_PROGRESS/IN_REVIEW/QA with optional DEV_COMPLETE" in w
            for w in warnings
        ), warnings

        result = _resolve_tracker(cwd)
        assert result["TRACKER_PIPELINE_ORDER"] == "IN_PROGRESS, IN_REVIEW, QA"

        r = _run_cli(["resolve", "--json"], cwd, dict(os.environ))
        assert r.returncode == 0, r.stderr
        assert (
            "WARNING: JIRA_PIPELINE_ORDER 'IN_PROGRESS, DEV_COMPLETE' is not a valid "
            "ordering of IN_PROGRESS/IN_REVIEW/QA with optional DEV_COMPLETE - "
            "using the default order." in r.stderr
        ), r.stderr
        print("PASS test_L6_agents_md_jira_malformed_pipeline_order_warns")


def test_L7_agents_md_linear_malformed_pipeline_order_warns():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_LINEAR_MALFORMED_PIPELINE_ORDER)

        fields, guard_error, warnings = _read_agents_md(cwd / "AGENTS.md")
        assert guard_error is None
        assert "TRACKER_PIPELINE_ORDER" not in fields
        assert any(
            "Pipeline order" in w
            and "ordering of IN_PROGRESS/IN_REVIEW/QA with optional DEV_COMPLETE" in w
            for w in warnings
        ), warnings

        result = _resolve_tracker(cwd)
        assert result["TRACKER_PIPELINE_ORDER"] == "IN_PROGRESS, IN_REVIEW, QA"

        r = _run_cli(["resolve", "--json"], cwd, dict(os.environ))
        assert r.returncode == 0, r.stderr
        assert (
            "WARNING: Pipeline order 'IN_PROGRESS, DEV_COMPLETE' is not a valid "
            "ordering of IN_PROGRESS/IN_REVIEW/QA with optional DEV_COMPLETE - "
            "using the default order." in r.stderr
        ), r.stderr
        print("PASS test_L7_agents_md_linear_malformed_pipeline_order_warns")


# ---------------------------------------------------------------------------
# T: overlay accepts state_dev_complete as a key
# ---------------------------------------------------------------------------

def test_T_overlay_state_dev_complete_key_accepted():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n"
            "state_dev_complete: Ready for QA\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok", reason
        assert fields["TRACKER_STATE_DEV_COMPLETE"] == "Ready for QA"

        result = _resolve_tracker(cwd)
        assert result["TRACKER_STATE_DEV_COMPLETE"] == "Ready for QA"
        assert result["TRACKER_DEV_COMPLETE_DECLARED"] == "true"
        print("PASS test_T_overlay_state_dev_complete_key_accepted")


# ---------------------------------------------------------------------------
# U: JIRA_STATE_DEV_COMPLETE / State Dev Complete: never shadow Done, in
# either direction (label-shadowing guard, both trackers)
# ---------------------------------------------------------------------------

def test_U_agents_md_dev_complete_field_both_trackers():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_DEV_COMPLETE_AND_DONE)
        result = _resolve_tracker(cwd)
        assert result["TRACKER_STATE_DEV_COMPLETE"] == "Ready for QA"
        assert result["TRACKER_STATE_DONE"] == "Shipped"
        assert result["TRACKER_DEV_COMPLETE_DECLARED"] == "true"

    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_LINEAR_DEV_COMPLETE_AND_DONE)
        result = _resolve_tracker(cwd)
        assert result["TRACKER_STATE_DEV_COMPLETE"] == "Merged"
        assert result["TRACKER_STATE_DONE"] == "Shipped"
        assert result["TRACKER_DEV_COMPLETE_DECLARED"] == "true"
    print("PASS test_U_agents_md_dev_complete_field_both_trackers")


# ---------------------------------------------------------------------------
# V: the round-1 Critical pin - dev-complete inherits the RESOLVED Done
# value, never the literal "Done".
# ---------------------------------------------------------------------------

def test_V_dev_complete_inherits_resolved_done_not_literal():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_DONE_OVERRIDE_ONLY)
        result = _resolve_tracker(cwd)
        assert result["TRACKER_STATE_DEV_COMPLETE"] == "Ready for QA"
        assert result["TRACKER_STATE_DEV_COMPLETE"] != "Done"
        assert result["TRACKER_DEV_COMPLETE_DECLARED"] == "false"

    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_LINEAR_DONE_OVERRIDE_ONLY)
        result = _resolve_tracker(cwd)
        assert result["TRACKER_STATE_DEV_COMPLETE"] == "Ready for QA"
        assert result["TRACKER_STATE_DEV_COMPLETE"] != "Done"
        assert result["TRACKER_DEV_COMPLETE_DECLARED"] == "false"
    print("PASS test_V_dev_complete_inherits_resolved_done_not_literal")


# ---------------------------------------------------------------------------
# W: inheritance also flows through an overlay-declared state_done, when
# AGENTS.md declares no Done field.
# ---------------------------------------------------------------------------

def test_W_dev_complete_inheritance_via_overlay_done():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        # Fixture requirement: the overlay must also carry tracker: plus
        # that tracker's REQUIRED_KEYS (prefix + base_url for jira).
        # Without them the sole-source branch hits the missing-required
        # check and falls back to _base_result(base), yielding "Done" for a
        # fixture reason unrelated to what this test pins.
        _write(
            cwd / ".agentic" / "tracker.yml",
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n"
            "state_done: Shipped\n",
        )
        result = _resolve_tracker(cwd)
        assert result["TRACKER_STATE_DONE"] == "Shipped"
        assert result["TRACKER_STATE_DEV_COMPLETE"] == "Shipped"
        assert result["TRACKER_DEV_COMPLETE_DECLARED"] == "false"
        print("PASS test_W_dev_complete_inheritance_via_overlay_done")


# ---------------------------------------------------------------------------
# V2: the round-2 Major pin, part 1 - TRACKER_DEV_COMPLETE_DECLARED is the
# string "true"/"false", never a JSON boolean.
# ---------------------------------------------------------------------------

def test_V2_declared_dev_complete_sets_the_declared_flag():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_DEV_COMPLETE_AND_DONE)
        result = _resolve_tracker(cwd)
        v = result["TRACKER_DEV_COMPLETE_DECLARED"]
        assert v == "true"
        assert isinstance(v, str)

    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_DONE_OVERRIDE_ONLY)
        result = _resolve_tracker(cwd)
        v2 = result["TRACKER_DEV_COMPLETE_DECLARED"]
        assert v2 == "false"
        assert isinstance(v2, str)
    print("PASS test_V2_declared_dev_complete_sets_the_declared_flag")


# ---------------------------------------------------------------------------
# X: a declared dev-complete wins over the inherited default.
# ---------------------------------------------------------------------------

def test_X_declared_dev_complete_wins_over_inheritance():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_DEV_COMPLETE_AND_DONE)
        result = _resolve_tracker(cwd)
        assert result["TRACKER_STATE_DEV_COMPLETE"] == "Ready for QA"
        assert result["TRACKER_STATE_DEV_COMPLETE"] != result["TRACKER_STATE_DONE"]
        print("PASS test_X_declared_dev_complete_wins_over_inheritance")


# ---------------------------------------------------------------------------
# Y: an inherited dev-complete must never be reported as an operator
# override, even on the merge path.
# ---------------------------------------------------------------------------

def test_Y_inherited_dev_complete_is_not_reported_as_override():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_FULL)  # tracker: jira, no dev-complete field
        _write(
            cwd / ".agentic" / "tracker.yml",
            "tracker: jira\nprefix: MYDS\n",
        )
        result = _resolve_tracker(cwd)
        assert result["_source"] == "merged"
        assert "TRACKER_STATE_DEV_COMPLETE" not in result["_overridden"]
        assert "TRACKER_DEV_COMPLETE_DECLARED" not in result["_overridden"]
        assert result["TRACKER_DEV_COMPLETE_DECLARED"] == "false"
        print("PASS test_Y_inherited_dev_complete_is_not_reported_as_override")


# ---------------------------------------------------------------------------
# Z: TRACKER=none still reports _source == "none" after inheritance -
# guards the copy-not-mutate obligation on _base_result's caller-owned dict.
# ---------------------------------------------------------------------------

def test_Z_base_result_source_unaffected_by_inheritance():
    base: dict = {}
    result = _base_result(base)
    assert result["_source"] == "none"
    assert base == {}, base  # caller's dict must not be mutated in place
    assert "TRACKER_STATE_DEV_COMPLETE" not in base

    result2 = _base_result(None)
    assert result2["_source"] == "none"
    print("PASS test_Z_base_result_source_unaffected_by_inheritance")


# ---------------------------------------------------------------------------
# M: write-side key validation ordering - exit 4 regardless of ignore state
# ---------------------------------------------------------------------------

def test_M_write_side_key_validation_exit_4():
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)

        # (ignored repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        subprocess.run(["git", "add", ".gitignore"], cwd=str(repo), env=env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "gitignore"], cwd=str(repo), env=env, check=True)

        r = _run_cli(["set", "api_token", "x"], repo, env)
        assert r.returncode == 4, r.stderr
        assert "credential-shaped key" in r.stderr
        assert not (repo / ".agentic" / "tracker.yml").exists()

        # (unignored repo) - fresh repo, no .gitignore entry
        repo2 = Path(tmp) / "repo2"
        env2 = _init_repo(repo2)
        r2 = _run_cli(["set", "api_token", "x"], repo2, env2)
        assert r2.returncode == 4, r2.stderr
        assert "credential-shaped key" in r2.stderr
        print("PASS test_M_write_side_key_validation_exit_4")


def test_M2_set_unreadable_existing_overlay_degrades_no_traceback():
    # cmd_set reads-then-rewrites an existing overlay; an unreadable file at
    # that point (permission change between _check_ignored and the read, or
    # any other OSError) must degrade to a clear operator-facing message and
    # exit 1, never a raw traceback. Outside the plan's fail-safe invariant
    # (which binds _resolve_tracker only) but a real rough edge on the same
    # file class - see qa-regression note in the fix commit.
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        r_init = _run_cli(
            ["init", "--tracker", "jira", "--prefix", "DS", "--base-url", "https://x.atlassian.net"],
            repo,
            env,
        )
        assert r_init.returncode == 0, r_init.stderr

        overlay_path = repo / ".agentic" / "tracker.yml"
        os.chmod(overlay_path, 0o000)
        try:
            r = _run_cli(["set", "prefix", "Y"], repo, env)
            assert r.returncode == 1, (r.returncode, r.stdout, r.stderr)
            assert "Traceback" not in r.stderr
            assert "cannot read existing" in r.stderr
        finally:
            os.chmod(overlay_path, 0o600)
        print("PASS test_M2_set_unreadable_existing_overlay_degrades_no_traceback")


# ---------------------------------------------------------------------------
# O: comment-skip protects a colon-bearing comment line
# ---------------------------------------------------------------------------

def test_O_comment_skip_before_parsing():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "# api_key: see 1Password\ntracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok", reason
        result = _resolve_tracker(cwd)
        assert result["_overlay_status"] == "ok"
        print("PASS test_O_comment_skip_before_parsing")


# ---------------------------------------------------------------------------
# P: pure defaults helper for the None branch
# ---------------------------------------------------------------------------

def test_P_defaults_for_none():
    d = _defaults_for(None)
    assert d["TRACKER_STATE_QA"] == "Testing"
    assert d["TRACKER_PIPELINE_ORDER"] == "IN_PROGRESS, IN_REVIEW, QA"
    # DS-117: dev-complete defaults to the resolved Done value, pinning the
    # relationship (not just the literal), plus the declared flag default.
    assert d["TRACKER_STATE_DEV_COMPLETE"] == "Done"
    assert d["TRACKER_STATE_DEV_COMPLETE"] == d["TRACKER_STATE_DONE"]
    assert d["TRACKER_DEV_COMPLETE_DECLARED"] == "false"
    print("PASS test_P_defaults_for_none")


# ---------------------------------------------------------------------------
# Q / Q2: required-field validation on the resolved set, sole-source only
# ---------------------------------------------------------------------------

def test_Q_missing_required_field_demotes_to_unusable():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(overlay, "tracker: jira\n")
        result = _resolve_tracker(cwd)
        assert result["_overlay_status"] == "unusable"
        assert "missing required field(s) for tracker 'jira'" in result["_overlay_reason"]
        assert result["TRACKER"] == "none"
        print("PASS test_Q_missing_required_field_demotes_to_unusable")


def test_Q2_empty_value_treated_as_unset():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(overlay, "tracker: jira\nbase_url: https://x.atlassian.net\nprefix:\n")
        result = _resolve_tracker(cwd)
        assert result["_overlay_status"] == "unusable"
        assert "prefix" in result["_overlay_reason"]
        print("PASS test_Q2_empty_value_treated_as_unset")


# ---------------------------------------------------------------------------
# R: legacy guard is terminal and never suppressed by the overlay
# ---------------------------------------------------------------------------

def test_R_legacy_guard_terminal_json_on_stdout():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_LINEAR_NO_WORKSPACE)
        _write(
            cwd / ".agentic" / "tracker.yml",
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n",
        )
        result = _resolve_tracker(cwd)
        assert result["_agents_md_guard"] is not None

        r = _run_cli(["resolve", "--json"], cwd, _git_env(cwd))
        assert r.returncode == 2
        import json as _json
        parsed = _json.loads(r.stdout)
        assert parsed["_agents_md_guard"]
        print("PASS test_R_legacy_guard_terminal_json_on_stdout")


# ---------------------------------------------------------------------------
# Critical regression: an unreadable AGENTS.md must degrade, never raise.
# Fail-safe invariant: _resolve_tracker never raises and never exits/signals
# non-zero for any file-state reason - the only non-zero exit is 2 (legacy
# guard). An unreadable AGENTS.md (e.g. chmod 000) is a file-state reason.
# ---------------------------------------------------------------------------

def test_unreadable_agents_md_never_raises():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        agents_path = cwd / "AGENTS.md"
        _write(agents_path, AGENTS_MD_JIRA_FULL)
        _write(
            cwd / ".agentic" / "tracker.yml",
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n",
        )
        os.chmod(agents_path, 0o000)
        try:
            result = _resolve_tracker(cwd)  # must not raise
            assert result["_source"] == "overlay", result["_source"]
            assert result["TICKET_PREFIX"] == "DS"

            env = _git_env(cwd)
            r = _run_cli(["resolve", "--json"], cwd, env)
            assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
            assert "Traceback" not in r.stderr
        finally:
            # Restore permissions so tempfile cleanup can remove the file.
            os.chmod(agents_path, 0o644)
        print("PASS test_unreadable_agents_md_never_raises")


# ---------------------------------------------------------------------------
# S: write-path git-state guard - five cases
# ---------------------------------------------------------------------------

def test_S_write_path_guard_five_cases():
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)

        # (a) no ignore line -> init exits 3, writes nothing.
        r_a = _run_cli(
            ["init", "--tracker", "jira", "--prefix", "DS", "--base-url", "https://x.atlassian.net"],
            repo,
            env,
        )
        assert r_a.returncode == 3, r_a.stderr
        assert "is NOT gitignored" in r_a.stderr
        assert not (repo / ".agentic" / "tracker.yml").exists()

        # (b) add the ignore line -> init succeeds.
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        r_b = _run_cli(
            ["init", "--tracker", "jira", "--prefix", "DS", "--base-url", "https://x.atlassian.net"],
            repo,
            env,
        )
        assert r_b.returncode == 0, r_b.stderr
        assert (repo / ".agentic" / "tracker.yml").is_file()

        # (c) force-track the file, commit, then `set` -> exits 3 with the
        # git rm --cached remedy, NOT the .gitignore remedy.
        subprocess.run(
            ["git", "add", "-f", ".agentic/tracker.yml"], cwd=str(repo), env=env, check=True
        )
        subprocess.run(
            ["git", "commit", "-q", "-m", "track overlay"], cwd=str(repo), env=env, check=True
        )
        r_c = _run_cli(["set", "prefix", "Y"], repo, env)
        assert r_c.returncode == 3, r_c.stderr
        assert "already TRACKED" in r_c.stderr
        assert "git rm --cached" in r_c.stderr
        assert "add this line to .gitignore" not in r_c.stderr

        # (e) --force-unignored on a fresh ignored-but-not-yet-existing repo
        # exits 0 with a WARNING; test this against a fresh unignored repo
        # since (a)'s repo now has an ignore line.
        repo_e = Path(tmp) / "repo_e"
        env_e = _init_repo(repo_e)
        r_e = _run_cli(
            [
                "init",
                "--tracker",
                "jira",
                "--prefix",
                "DS",
                "--base-url",
                "https://x.atlassian.net",
                "--force-unignored",
            ],
            repo_e,
            env_e,
        )
        assert r_e.returncode == 0, r_e.stderr
        assert (repo_e / ".agentic" / "tracker.yml").is_file()
        assert "WARNING:" in r_e.stderr

        print("PASS test_S_write_path_guard_five_cases (a, b, c, e)")


def test_S_d_unknown_git_state_fails_closed():
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        repo.mkdir(parents=True)
        shim_dir = Path(tmp) / "shim"
        shim_dir.mkdir()
        shim = shim_dir / "git"
        shim.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = "rev-parse" ]; then echo true; exit 0; fi\n'
            'if [ "$1" = "ls-files" ]; then exit 1; fi\n'
            'if [ "$1" = "check-ignore" ]; then exit 128; fi\n'
            "exit 0\n",
            encoding="utf-8",
        )
        shim.chmod(0o755)
        env = _git_env(repo)
        env["PATH"] = f"{shim_dir}:{env.get('PATH', '')}"

        r = _run_cli(
            ["init", "--tracker", "jira", "--prefix", "DS", "--base-url", "https://x.atlassian.net"],
            repo,
            env,
        )
        assert r.returncode == 3, r.stderr
        assert "cannot determine" in r.stderr
        assert not (repo / ".agentic" / "tracker.yml").exists()
        print("PASS test_S_d_unknown_git_state_fails_closed")


# ---------------------------------------------------------------------------
# no-repo state: outside any git work tree, the write-path guard allows and
# warns rather than refuses.
# ---------------------------------------------------------------------------

def test_no_repo_state_allows_and_warns():
    with tempfile.TemporaryDirectory() as tmp:
        # A plain directory with no .git anywhere in its ancestry. Guard
        # against accidentally running this INSIDE the DinoStack repo's own
        # tree (which would make cwd.parent resolve to a real git work
        # tree and defeat the fixture) by asserting the state up front.
        cwd = Path(tmp) / "no-git-here"
        cwd.mkdir()
        overlay_path = cwd / ".agentic" / "tracker.yml"
        overlay_path.parent.mkdir(parents=True)
        state = _git_state(overlay_path)
        assert state == "no-repo", f"fixture precondition failed: git state was {state!r}, not no-repo"

        may_write, returned_state, msg = _check_ignored(overlay_path)
        assert may_write is True
        assert returned_state == "no-repo"
        assert msg, "no-repo must still emit a warning message"
        print("PASS test_no_repo_state_allows_and_warns")


# ---------------------------------------------------------------------------
# Read-side tracked-file warning (plan r2 mitigation for Known limitation 2).
# ---------------------------------------------------------------------------

def test_tracked_overlay_emits_read_side_warning():
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        r_init = _run_cli(
            ["init", "--tracker", "jira", "--prefix", "DS", "--base-url", "https://x.atlassian.net"],
            repo,
            env,
        )
        assert r_init.returncode == 0, r_init.stderr

        subprocess.run(
            ["git", "add", "-f", ".agentic/tracker.yml"], cwd=str(repo), env=env, check=True
        )
        subprocess.run(
            ["git", "commit", "-q", "-m", "track overlay"], cwd=str(repo), env=env, check=True
        )

        result = _resolve_tracker(repo)
        assert result["_git_state"] == "tracked"
        assert TRACKED_READ_WARNING in result["_warnings"], result["_warnings"]

        r_resolve = _run_cli(["resolve", "--json"], repo, env)
        assert r_resolve.returncode == 0, r_resolve.stderr
        assert TRACKED_READ_WARNING in r_resolve.stderr
        print("PASS test_tracked_overlay_emits_read_side_warning")


# ---------------------------------------------------------------------------
# AA1-AA4: `transitions:` automated-transition kill switch key
# ---------------------------------------------------------------------------

def test_AA1_transitions_defaults_to_auto():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        result = _resolve_tracker(cwd)
        assert result["TRACKER_TRANSITIONS_MODE"] == "auto"
        print("PASS test_AA1_transitions_defaults_to_auto")


def test_AA2_transitions_manual_accepted_case_insensitive():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n"
            "transitions: MANUAL\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok"
        assert fields["TRACKER_TRANSITIONS_MODE"] == "manual"
        assert warnings == []
        result = _resolve_tracker(cwd)
        assert result["TRACKER_TRANSITIONS_MODE"] == "manual"
        print("PASS test_AA2_transitions_manual_accepted_case_insensitive")


def test_AA3_transitions_invalid_value_warns_and_defaults():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n"
            "transitions: sometimes\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok"
        assert "TRACKER_TRANSITIONS_MODE" not in fields
        assert any("transitions" in w and "auto" in w for w in warnings), warnings
        result = _resolve_tracker(cwd)
        assert result["TRACKER_TRANSITIONS_MODE"] == "auto"
        print("PASS test_AA3_transitions_invalid_value_warns_and_defaults")


def test_AA4_ds_tracker_set_transitions_round_trip():
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        r_init = _run_cli(
            ["init", "--tracker", "jira", "--prefix", "DS", "--base-url", "https://x.atlassian.net"],
            repo,
            env,
        )
        assert r_init.returncode == 0, r_init.stderr

        r_set = _run_cli(["set", "transitions", "manual"], repo, env)
        assert r_set.returncode == 0, r_set.stderr

        result = _resolve_tracker(repo)
        assert result["TRACKER_TRANSITIONS_MODE"] == "manual"
        print("PASS test_AA4_ds_tracker_set_transitions_round_trip")


def test_AA5_transitions_manual_no_init_no_tracker_key(tmp_path=None):
    """CRITICAL fix regression: `ds-tracker set transitions manual` must be
    honored on a project with NO `init` run and NO `tracker:` key anywhere
    (overlay or AGENTS.md) - the kill switch is not tracker-specific and
    must not be silently discarded by the `tracker:`-key gate. Reproduces
    the exact failing transcript from the round-2 rework brief: `set`
    reports success, but pre-fix `resolve --json` still read back "auto".
    """
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        subprocess.run(["git", "add", ".gitignore"], cwd=str(repo), env=env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "gitignore"], cwd=str(repo), env=env, check=True)

        # No `ds-tracker init` call at all - go straight to `set`.
        r_set = _run_cli(["set", "transitions", "manual"], repo, env)
        assert r_set.returncode == 0, r_set.stderr

        # No AGENTS.md, no tracker key anywhere.
        assert not (repo / "AGENTS.md").exists()
        overlay_text = (repo / ".agentic" / "tracker.yml").read_text(encoding="utf-8")
        assert "tracker:" not in overlay_text

        fields, status, warnings, reason = _read_overlay(repo / ".agentic" / "tracker.yml")
        assert status == "no_tracker", (status, reason)
        assert fields.get("TRACKER_TRANSITIONS_MODE") == "manual"

        result = _resolve_tracker(repo)
        assert result["TRACKER_TRANSITIONS_MODE"] == "manual", result
        assert result["_overlay_status"] == "no_tracker"

        r_resolve = _run_cli(["resolve", "--json"], repo, env)
        assert r_resolve.returncode == 0, r_resolve.stderr
        assert '"TRACKER_TRANSITIONS_MODE": "manual"' in r_resolve.stdout, r_resolve.stdout
        print("PASS test_AA5_transitions_manual_no_init_no_tracker_key")


def test_AA6_set_transitions_invalid_value_rejected_exit_4():
    """MINOR fix regression: write-time value validation for `transitions`
    - a bad value must be refused at `set`, not silently written."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")

        r = _run_cli(["set", "transitions", "manul"], repo, env)
        assert r.returncode == 4, r.stderr
        assert "invalid value 'manul'" in r.stderr
        assert not (repo / ".agentic" / "tracker.yml").exists()
        print("PASS test_AA6_set_transitions_invalid_value_rejected_exit_4")


def test_AB1_transitions_manual_survives_unknown_tracker_value():
    """MAJOR 1 fix regression: an overlay declaring an unknown `tracker:`
    value (e.g. `bogus`) must still honor `transitions: manual` - the kill
    switch is tracker-independent and must not be discarded just because
    the overlay's `tracker:` value is unusable. Reproduces the exact
    failure the round-2 rework brief measured: `set` reports success, but
    `resolve --json` reads back "auto"."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        subprocess.run(["git", "add", ".gitignore"], cwd=str(repo), env=env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "gitignore"], cwd=str(repo), env=env, check=True)

        overlay = repo / ".agentic" / "tracker.yml"
        _write(overlay, "tracker: bogus\n")
        r_set = _run_cli(["set", "transitions", "manual"], repo, env)
        assert r_set.returncode == 0, r_set.stderr

        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "no_tracker", (status, reason)
        assert fields.get("TRACKER_TRANSITIONS_MODE") == "manual"

        result = _resolve_tracker(repo)
        assert result["TRACKER_TRANSITIONS_MODE"] == "manual", result
        assert result["_overlay_status"] == "no_tracker"

        r_resolve = _run_cli(["resolve", "--json"], repo, env)
        assert r_resolve.returncode == 0, r_resolve.stderr
        assert '"TRACKER_TRANSITIONS_MODE": "manual"' in r_resolve.stdout, r_resolve.stdout
        print("PASS test_AB1_transitions_manual_survives_unknown_tracker_value")


def test_AB6_effective_view_surfaces_transitions_mode():
    """MINOR fix regression: `show --scope effective` and `resolve`
    (non-JSON) previously never printed TRACKER_TRANSITIONS_MODE - only the
    project-scope `show` surfaced it, from the raw overlay. The effective
    view is where an operator confirms the kill switch is in force AFTER the
    AGENTS.md/overlay merge, so a `manual` value must appear there with its
    consequence."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")

        # auto (no overlay at all) - the value is still disclosed.
        for args in (["show", "--scope", "effective"], ["resolve"]):
            r = _run_cli(args, repo, env)
            assert r.returncode == 0, r.stderr
            assert "TRANSITIONS:   auto" in r.stdout, (args, r.stdout)
            assert "no automatic tracker state transition" not in r.stdout, args

        assert _run_cli(["set", "transitions", "manual"], repo, env).returncode == 0

        for args in (["show", "--scope", "effective"], ["resolve"]):
            r = _run_cli(args, repo, env)
            assert r.returncode == 0, r.stderr
            assert "TRANSITIONS:   manual" in r.stdout, (args, r.stdout)
            assert "no automatic tracker state transition will fire" in r.stdout, args
            assert "ds-tracker set transitions auto" in r.stdout, args

        # --json is unaffected: the field was already there.
        r = _run_cli(["resolve", "--json"], repo, env)
        assert json.loads(r.stdout)["TRACKER_TRANSITIONS_MODE"] == "manual"
        print("PASS test_AB6_effective_view_surfaces_transitions_mode")


def test_AB3_transitions_manual_with_agents_md_declared_tracker_and_no_tracker_overlay():
    """MINOR 7 fix regression: an AGENTS.md-declared tracker combined with a
    tracker-less overlay (only `transitions:`, no `tracker:` key) - AA5's
    fixture has no AGENTS.md at all, so this shape was previously untested.
    TRACKER must still resolve from AGENTS.md (`_source` stays "agents-md"),
    while `TRACKER_TRANSITIONS_MODE` is honored from the overlay."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / "AGENTS.md", AGENTS_MD_JIRA_FULL)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        subprocess.run(["git", "add", "AGENTS.md", ".gitignore"], cwd=str(repo), env=env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "agents-md"], cwd=str(repo), env=env, check=True)

        r_set = _run_cli(["set", "transitions", "manual"], repo, env)
        assert r_set.returncode == 0, r_set.stderr

        overlay_text = (repo / ".agentic" / "tracker.yml").read_text(encoding="utf-8")
        assert "tracker:" not in overlay_text

        result = _resolve_tracker(repo)
        assert result["TRACKER"] == "jira", result
        assert result["_source"] == "agents-md", result
        assert result["TRACKER_TRANSITIONS_MODE"] == "manual", result
        assert result["_overlay_status"] == "no_tracker"
        print("PASS test_AB3_transitions_manual_with_agents_md_declared_tracker_and_no_tracker_overlay")


def test_AB2_transitions_manual_survives_missing_required_fields():
    """MAJOR 1 fix regression: a sole-source overlay declaring a valid
    tracker but missing that tracker's required fields (e.g. `tracker:
    jira` with no `prefix`/`base_url`) must still honor `transitions:
    manual` - the kill switch survives every shape of overlay that is
    otherwise unusable for tracker-resolution purposes, not just the
    missing-`tracker:`-key shape."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        subprocess.run(["git", "add", ".gitignore"], cwd=str(repo), env=env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "gitignore"], cwd=str(repo), env=env, check=True)

        overlay = repo / ".agentic" / "tracker.yml"
        _write(overlay, "tracker: jira\n")
        r_set = _run_cli(["set", "transitions", "manual"], repo, env)
        assert r_set.returncode == 0, r_set.stderr

        result = _resolve_tracker(repo)
        assert result["TRACKER_TRANSITIONS_MODE"] == "manual", result
        assert result["_overlay_status"] == "no_tracker"
        assert "missing required field(s) for tracker 'jira'" in result["_overlay_reason"]

        r_resolve = _run_cli(["resolve", "--json"], repo, env)
        assert r_resolve.returncode == 0, r_resolve.stderr
        assert '"TRACKER_TRANSITIONS_MODE": "manual"' in r_resolve.stdout, r_resolve.stdout
        print("PASS test_AB2_transitions_manual_survives_missing_required_fields")


def test_AB4_explicit_transitions_auto_resolves_to_auto():
    """Surviving-mutation regression: every prior `transitions` test reached
    `auto` only by DEFAULT (no overlay, or an invalid value falling back).
    None wrote an explicit `transitions: auto`, so hardcoding the resolved
    mode to "manual" inside _translate_transitions_field's valid-value
    branch passed the whole suite. Pin that an explicitly declared `auto`
    round-trips as `auto`, with no warning."""
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        overlay = cwd / ".agentic" / "tracker.yml"
        _write(
            overlay,
            "tracker: jira\nprefix: DS\nbase_url: https://x.atlassian.net\n"
            "transitions: auto\n",
        )
        fields, status, warnings, reason = _read_overlay(overlay)
        assert status == "ok"
        assert fields["TRACKER_TRANSITIONS_MODE"] == "auto", fields
        assert warnings == [], warnings
        result = _resolve_tracker(cwd)
        assert result["TRACKER_TRANSITIONS_MODE"] == "auto", result
        print("PASS test_AB4_explicit_transitions_auto_resolves_to_auto")


def test_AB5_no_tracker_path_discloses_transitions_override():
    """Surviving-mutation regression: zeroing `_overridden` in
    _no_tracker_result passed the whole suite, silently dropping the
    "tracker-independent overrides" disclosure that tells the operator
    which fields the overlay actually contributed. Pin both the field and
    the rendered line."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / "AGENTS.md", AGENTS_MD_JIRA_FULL)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        subprocess.run(["git", "add", "AGENTS.md", ".gitignore"], cwd=str(repo), env=env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "agents-md"], cwd=str(repo), env=env, check=True)

        r_set = _run_cli(["set", "transitions", "manual"], repo, env)
        assert r_set.returncode == 0, r_set.stderr

        result = _resolve_tracker(repo)
        assert result["_overlay_status"] == "no_tracker", result
        assert result["_overridden"] == ["TRACKER_TRANSITIONS_MODE"], result

        r_resolve = _run_cli(["resolve"], repo, env)
        assert r_resolve.returncode == 0, r_resolve.stderr
        combined = r_resolve.stdout + r_resolve.stderr
        assert "tracker-independent overrides: TRACKER_TRANSITIONS_MODE" in combined, combined
        print("PASS test_AB5_no_tracker_path_discloses_transitions_override")


# ---------------------------------------------------------------------------
# FB: Fibery tracker (TRACKER=fibery)
# ---------------------------------------------------------------------------

FIBERY_GUARD_MESSAGE = _mod.FIBERY_GUARD_MESSAGE
_REF_PARSER = Path(__file__).parent / "fixtures" / "ds_tracker_parser_reference.py"


def _fibery_agents_md(extra: str = "", databases: str | None = "PM/Task, Bug=PM/Bug",
                      workspace: str | None = "tuckernuck") -> str:
    lines = ["## Tracker", "TRACKER: fibery"]
    if workspace is not None:
        lines.append(f"FIBERY_WORKSPACE: {workspace}")
    if databases is not None:
        lines.append(f"FIBERY_DATABASES: {databases}")
    return "\n".join(lines) + "\n" + extra


def test_FB1_workspace_forms_resolve_to_slug():
    for form in ("https://Tuckernuck.fibery.io/", "http://tuckernuck.fibery.io",
                 "tuckernuck.fibery.io", "tuckernuck"):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            _write(cwd / "AGENTS.md", _fibery_agents_md(workspace=form))
            result = _resolve_tracker(cwd)
            assert result["FIBERY_WORKSPACE"] == "tuckernuck", (form, result)
            assert result["_agents_md_guard"] is None, form
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            _write(cwd / ".agentic" / "tracker.yml",
                   f"tracker: fibery\nworkspace: {form}\ndatabases: PM/Task\n")
            result = _resolve_tracker(cwd)
            assert result["_overlay_status"] == "ok", (form, result)
            assert result["FIBERY_WORKSPACE"] == "tuckernuck", (form, result)
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", _fibery_agents_md(workspace="https://.fibery.io/"))
        result = _resolve_tracker(cwd)
        assert result["_agents_md_guard"] == FIBERY_GUARD_MESSAGE.format(
            detail="missing FIBERY_WORKSPACE"), result
        assert result["TRACKER"] == "none"
    print("PASS test_FB1_workspace_forms_resolve_to_slug")


def test_FB2_state_keys_map_on_both_surfaces():
    pairs = (
        ("IN_PROGRESS", "in_progress"), ("IN_REVIEW", "in_review"), ("QA", "qa"),
        ("DEV_COMPLETE", "dev_complete"), ("BLOCKED", "blocked"), ("DONE", "done"),
    )
    agents_extra = "".join(f"FIBERY_STATE_{u}: F {u}\n" for u, _ in pairs)
    overlay_extra = "".join(f"state_{l}: O {l}\n" for _, l in pairs)
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", _fibery_agents_md(agents_extra))
        result = _resolve_tracker(cwd)
        for u, _ in pairs:
            assert result[f"TRACKER_STATE_{u}"] == f"F {u}", (u, result)
        assert result["TRACKER_DEV_COMPLETE_DECLARED"] == "true"
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / ".agentic" / "tracker.yml",
               "tracker: fibery\nworkspace: t\ndatabases: PM/Task\n" + overlay_extra)
        result = _resolve_tracker(cwd)
        for u, l in pairs:
            assert result[f"TRACKER_STATE_{u}"] == f"O {l}", (u, result)
        assert result["TRACKER_DEV_COMPLETE_DECLARED"] == "true"
    # Undeclared dev-complete inherits Done and is not declared, as on Jira.
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", _fibery_agents_md("FIBERY_STATE_DONE: Shipped\n"))
        result = _resolve_tracker(cwd)
        assert result["TRACKER_STATE_DEV_COMPLETE"] == "Shipped"
        assert result["TRACKER_DEV_COMPLETE_DECLARED"] == "false"
    print("PASS test_FB2_state_keys_map_on_both_surfaces")


def test_FB3_overlay_view_and_create_fields_map():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / ".agentic" / "tracker.yml",
               "tracker: fibery\nworkspace: t\ndatabases: PM/Task\nview: My View\n"
               "create_fields: Project=abc-123\nprefix: Task\n")
        result = _resolve_tracker(cwd)
        assert result["_overlay_status"] == "ok", result
        assert result["FIBERY_VIEW"] == "My View"
        assert result["FIBERY_CREATE_FIELDS"] == "Project=abc-123"
        assert "TICKET_PREFIX" not in result, result
    print("PASS test_FB3_overlay_view_and_create_fields_map")


def test_FB4_agents_md_fibery_resolves_normalized():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", _fibery_agents_md("TICKET_PREFIX: AAI\n"))
        result = _resolve_tracker(cwd)
        assert result["TRACKER"] == "fibery"
        assert result["_source"] == "agents-md"
        assert result["_agents_md_guard"] is None
        assert result["FIBERY_DATABASES"] == "Task=PM/Task, Bug=PM/Bug"
        assert "TICKET_PREFIX" not in result
        r = _run_cli(["resolve", "--json"], cwd, _git_env(cwd))
        assert r.returncode == 0, r.stderr
        parsed = json.loads(r.stdout)
        assert parsed["FIBERY_DATABASES"] == "Task=PM/Task, Bug=PM/Bug"
        assert parsed["FIBERY_WORKSPACE"] == "tuckernuck"
        assert "TICKET_PREFIX" not in parsed
    print("PASS test_FB4_agents_md_fibery_resolves_normalized")


def test_FB5_pipeline_order_warns_on_both_surfaces():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", _fibery_agents_md("FIBERY_PIPELINE_ORDER: QA, QA\n"))
        r = _run_cli(["resolve"], cwd, _git_env(cwd))
        assert r.returncode == 0, r.stderr
        assert "WARNING: FIBERY_PIPELINE_ORDER 'QA, QA' is not a valid ordering" in r.stderr, r.stderr
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / ".agentic" / "tracker.yml",
               "tracker: fibery\nworkspace: t\ndatabases: PM/Task\npipeline_order: QA, QA\n")
        r = _run_cli(["resolve"], cwd, _git_env(cwd))
        assert r.returncode == 0, r.stderr
        assert "WARNING: pipeline_order 'QA, QA' is not a valid ordering" in r.stderr, r.stderr
    print("PASS test_FB5_pipeline_order_warns_on_both_surfaces")


def test_FB6_agents_md_guard_exits_2_without_linear_fallthrough():
    linear = "\n## Linear\n- Team: FRM\n- Workspace: acme\n"
    cases = (
        (_fibery_agents_md(linear, databases=None), "missing FIBERY_DATABASES"),
        (_fibery_agents_md(linear, workspace=None), "missing FIBERY_WORKSPACE"),
        (_fibery_agents_md(linear, databases="S/User Story"), "invalid FIBERY_DATABASES: "),
        (_fibery_agents_md(databases="S/User Story"), "invalid FIBERY_DATABASES: "),
    )
    for text, detail in cases:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            _write(cwd / "AGENTS.md", text)
            # A valid overlay never suppresses the guard.
            _write(cwd / ".agentic" / "tracker.yml",
                   "tracker: fibery\nworkspace: t\ndatabases: PM/Task\n")
            result = _resolve_tracker(cwd)
            guard = result["_agents_md_guard"]
            assert guard and guard.startswith("Fibery tracker config invalid: " + detail), guard
            assert guard.endswith(
                " - fix the TRACKER: fibery section in AGENTS.md (see tracker-fibery.md §Config)."
            ), guard
            assert result["TRACKER"] == "none"
            for cmd in (["resolve", "--json"], ["show", "--scope", "effective"]):
                r = _run_cli(cmd, cwd, _git_env(cwd))
                assert r.returncode == 2, (cmd, r.stdout, r.stderr)
                assert guard in r.stderr, (cmd, r.stderr)
            parsed = json.loads(_run_cli(["resolve", "--json"], cwd, _git_env(cwd)).stdout)
            assert parsed["TRACKER"] == "none"
    print("PASS test_FB6_agents_md_guard_exits_2_without_linear_fallthrough")


def test_FB7_sole_source_overlay_invalid_or_missing_databases_unusable():
    for body, reason in (
        ("databases: S/User Story\n", "invalid FIBERY_DATABASES: "),
        ("databases: Task=S/Task, task=S/Bug\n", "invalid FIBERY_DATABASES: duplicate prefix"),
        ("", "missing required field(s) for tracker 'fibery': databases"),
    ):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            _write(cwd / ".agentic" / "tracker.yml", "tracker: fibery\nworkspace: t\n" + body)
            result = _resolve_tracker(cwd)
            assert result["_overlay_status"] == "unusable", result
            assert result["_overlay_reason"].startswith(reason), result
            assert result["TRACKER"] == "none"
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            _write(cwd / ".agentic" / "tracker.yml",
                   "tracker: fibery\nworkspace: t\ntransitions: manual\n" + body)
            result = _resolve_tracker(cwd)
            assert result["_overlay_status"] == "no_tracker", result
            assert result["_overlay_reason"].startswith(reason), result
            assert result["TRACKER_TRANSITIONS_MODE"] == "manual"
    print("PASS test_FB7_sole_source_overlay_invalid_or_missing_databases_unusable")


def test_FB8_merged_invalid_databases_discards_overlay():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", _fibery_agents_md())
        _write(cwd / ".agentic" / "tracker.yml",
               "tracker: fibery\ndatabases: S/User Story\nview: V\n")
        result = _resolve_tracker(cwd)
        assert result["_overlay_status"] == "unusable", result
        assert result["_overlay_reason"].startswith("invalid FIBERY_DATABASES: "), result
        assert result["FIBERY_DATABASES"] == "Task=PM/Task, Bug=PM/Bug", result
        assert "FIBERY_VIEW" not in result
        assert result["_source"] == "agents-md"
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", _fibery_agents_md())
        _write(cwd / ".agentic" / "tracker.yml",
               "tracker: fibery\ndatabases: S/User Story\ntransitions: manual\n")
        result = _resolve_tracker(cwd)
        assert result["_overlay_status"] == "no_tracker", result
        assert result["FIBERY_DATABASES"] == "Task=PM/Task, Bug=PM/Bug", result
    # A valid, equivalent spelling is normalized and is not an override.
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", _fibery_agents_md())
        _write(cwd / ".agentic" / "tracker.yml",
               "tracker: fibery\ndatabases: PM/Task,Bug=PM/Bug\n")
        result = _resolve_tracker(cwd)
        assert result["_overlay_status"] == "ok", result
        assert result["_source"] == "merged"
        assert result["FIBERY_DATABASES"] == "Task=PM/Task, Bug=PM/Bug"
        assert result["_overridden"] == [], result
    print("PASS test_FB8_merged_invalid_databases_discards_overlay")


def test_FB9_merged_jira_overridden_order_unchanged():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        _write(cwd / "AGENTS.md", AGENTS_MD_JIRA_FULL)
        _write(cwd / ".agentic" / "tracker.yml",
               "tracker: jira\nprefix: MYDS\nbase_url: https://other.atlassian.net\n")
        result = _resolve_tracker(cwd)
        assert result["_overridden"] == ["TICKET_PREFIX", "JIRA_BASE_URL"], result["_overridden"]
    print("PASS test_FB9_merged_jira_overridden_order_unchanged")


def test_FB10_init_fibery_writes_overlay():
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        r = _run_cli(["init", "--tracker", "fibery", "--workspace", "https://Tuckernuck.fibery.io",
                      "--databases", "PM/Task, Bug=PM/Bug", "--view", "Sprint"], repo, env)
        assert r.returncode == 0, r.stderr
        text = (repo / ".agentic" / "tracker.yml").read_text(encoding="utf-8")
        assert "tracker: fibery\nworkspace: tuckernuck\ndatabases: Task=PM/Task, Bug=PM/Bug\nview: Sprint\n" in text, text
        result = _resolve_tracker(repo)
        assert result["_overlay_status"] == "ok" and result["TRACKER"] == "fibery", result

        r2 = _run_cli(["init", "--tracker=fibery", "--workspace", "t"], repo, env)
        assert r2.returncode == 2, r2.stderr
        assert any(line.startswith("usage: ds-tracker init") for line in r2.stderr.splitlines()), r2.stderr

        r3 = _run_cli(["init", "--tracker", "fibery", "--workspace", "t",
                       "--databases", "S/User Story", "--force"], repo, env)
        assert r3.returncode == 4, r3.stderr

        r4 = _run_cli(["init", "--tracker", "fibery", "-h"], repo, env)
        assert r4.returncode == 0 and "--databases" in r4.stdout, r4.stdout
    print("PASS test_FB10_init_fibery_writes_overlay")


def test_FB11_set_invalid_databases_exits_4():
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        env = _init_repo(repo)
        _write(repo / ".gitignore", ".agentic/tracker.yml\n")
        r = _run_cli(["set", "databases", "S/User Story"], repo, env)
        assert r.returncode == 4, r.stderr
        assert not (repo / ".agentic" / "tracker.yml").exists()
        r2 = _run_cli(["set", "databases", "Story=S/User Story"], repo, env)
        assert r2.returncode == 0, r2.stderr
    print("PASS test_FB11_set_invalid_databases_exits_4")


def test_FB12_parser_byte_identity_with_reference():
    env = dict(os.environ, COLUMNS="80", PYTHON_COLORS="0", NO_COLOR="1")
    for args in (["init", "-h"], ["init"], ["init", "--tracker", "jira"],
                 ["init", "--tracker", "jyra"], ["init", "--track", "fibery"], []):
        live = subprocess.run([sys.executable, str(_BIN_PATH)] + args,
                              capture_output=True, text=True, env=env)
        ref = subprocess.run([sys.executable, str(_REF_PARSER)] + args,
                             capture_output=True, text=True, env=env)
        assert (live.stdout, live.stderr, live.returncode) == (
            ref.stdout, ref.stderr, ref.returncode), (args, live, ref)
    print("PASS test_FB12_parser_byte_identity_with_reference")


def test_FB13_databases_grammar():
    parse = _mod._parse_fibery_databases
    entries, err = parse(" Space A/Task , Story=Space A/User Story ")
    assert err is None and entries == [("Task", "Space A", "Task"), ("Story", "Space A", "User Story")]
    for bad in ("S/User Story", "Task", "/Task", "S/", "1x=S/T", "S/T,", "T=S/T, t=S/B"):
        entries, err = parse(bad)
        assert err and entries == [], bad
    print("PASS test_FB13_databases_grammar")


if __name__ == "__main__":
    test_A_no_overlay_jira_agents_md_byte_identical()
    test_A2_no_overlay_linear_agents_md()
    test_B_overlay_sole_source_no_agents_md()
    test_C_merge_overlay_wins_overridden_exact()
    test_C2_merge_add_not_override()
    test_D_type_switch_discards_base_fields()
    test_E_credential_key_rejects_whole_file()
    test_F_unknown_key_dropped_not_whole_file()
    test_G_invalid_utf8_no_exception()
    test_H_missing_tracker_key_reason()
    test_H2_unknown_tracker_value_reason()
    test_I_empty_repo_resolves_none()
    test_J_oversized_value_dropped_then_unusable()
    test_K_defaults_qa_differ_by_tracker()
    test_L_malformed_pipeline_order_defaults()
    test_L2_pipeline_order_accepts_optional_dev_complete()
    test_L3_pipeline_order_rejects_missing_required_token()
    test_L4_pipeline_order_rejects_five_tokens_and_unknown_token()
    test_L5_pipeline_order_three_token_form_still_valid()
    test_L6_agents_md_jira_malformed_pipeline_order_warns()
    test_L7_agents_md_linear_malformed_pipeline_order_warns()
    test_T_overlay_state_dev_complete_key_accepted()
    test_U_agents_md_dev_complete_field_both_trackers()
    test_V_dev_complete_inherits_resolved_done_not_literal()
    test_W_dev_complete_inheritance_via_overlay_done()
    test_V2_declared_dev_complete_sets_the_declared_flag()
    test_X_declared_dev_complete_wins_over_inheritance()
    test_Y_inherited_dev_complete_is_not_reported_as_override()
    test_Z_base_result_source_unaffected_by_inheritance()
    test_M_write_side_key_validation_exit_4()
    test_M2_set_unreadable_existing_overlay_degrades_no_traceback()
    test_O_comment_skip_before_parsing()
    test_P_defaults_for_none()
    test_Q_missing_required_field_demotes_to_unusable()
    test_Q2_empty_value_treated_as_unset()
    test_R_legacy_guard_terminal_json_on_stdout()
    test_unreadable_agents_md_never_raises()
    test_S_write_path_guard_five_cases()
    test_S_d_unknown_git_state_fails_closed()
    test_no_repo_state_allows_and_warns()
    test_tracked_overlay_emits_read_side_warning()
    test_AA1_transitions_defaults_to_auto()
    test_AA2_transitions_manual_accepted_case_insensitive()
    test_AA3_transitions_invalid_value_warns_and_defaults()
    test_AA4_ds_tracker_set_transitions_round_trip()
    test_AA5_transitions_manual_no_init_no_tracker_key()
    test_AA6_set_transitions_invalid_value_rejected_exit_4()
    test_AB1_transitions_manual_survives_unknown_tracker_value()
    test_AB2_transitions_manual_survives_missing_required_fields()
    test_AB4_explicit_transitions_auto_resolves_to_auto()
    test_AB5_no_tracker_path_discloses_transitions_override()
    test_AB3_transitions_manual_with_agents_md_declared_tracker_and_no_tracker_overlay()
    test_AB6_effective_view_surfaces_transitions_mode()
    test_FB1_workspace_forms_resolve_to_slug()
    test_FB2_state_keys_map_on_both_surfaces()
    test_FB3_overlay_view_and_create_fields_map()
    test_FB4_agents_md_fibery_resolves_normalized()
    test_FB5_pipeline_order_warns_on_both_surfaces()
    test_FB6_agents_md_guard_exits_2_without_linear_fallthrough()
    test_FB7_sole_source_overlay_invalid_or_missing_databases_unusable()
    test_FB8_merged_invalid_databases_discards_overlay()
    test_FB9_merged_jira_overridden_order_unchanged()
    test_FB10_init_fibery_writes_overlay()
    test_FB11_set_invalid_databases_exits_4()
    test_FB12_parser_byte_identity_with_reference()
    test_FB13_databases_grammar()
