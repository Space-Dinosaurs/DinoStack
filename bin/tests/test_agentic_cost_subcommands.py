#!/usr/bin/env python3
"""
Tests for agentic-cost session/task/project/operator subcommands.
(retro and team are covered by test_agentic_cost_retro.py and
test_agentic_cost_team.py respectively.)

Run with: python3 bin/tests/test_agentic_cost_subcommands.py
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import types
from io import StringIO
from pathlib import Path

_COST_PATH = Path(__file__).parent.parent / "agentic-cost"
loader = importlib.machinery.SourceFileLoader("agentic_cost", str(_COST_PATH))
spec = importlib.util.spec_from_loader("agentic_cost", loader)
if spec is None:
    raise RuntimeError(f"Cannot build spec for agentic-cost from {_COST_PATH}")
_mod = importlib.util.module_from_spec(spec)
loader.exec_module(_mod)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_hook_spawn_start(
    agent: str,
    session_uuid: str | None,
    ts: str,
    spawn_id: str | None = None,
) -> str:
    """Hook-emitted spawn_start event (no tokens, no wall_seconds)."""
    data = {
        "source": "hook",
        "session_uuid": session_uuid,
        "tokens_note": "unavailable (harness)",
        "tool_use_id": None,
        "parent_agent_id": None,
    }
    if spawn_id is not None:
        data["spawn_id"] = spawn_id
    return json.dumps({
        "ts": ts,
        "phase": "hook",
        "event": "spawn_start",
        "agent": agent,
        "task_id": None,
        "data": data,
    })


def _make_spawn_complete(
    agent: str,
    task_id: str | None,
    session_uuid: str | None,
    ts: str,
    input_tokens: int = 100,
    output_tokens: int = 50,
    wall_seconds: float = 10.0,
    model: str = "claude-sonnet",
) -> str:
    return json.dumps({
        "ts": ts,
        "phase": "test",
        "event": "spawn_complete",
        "agent": agent,
        "task_id": task_id,
        "data": {
            "session_uuid": session_uuid,
            "model": model,
            "wall_seconds": wall_seconds,
            "tokens": {
                "input": input_tokens,
                "output": output_tokens,
                "cache_creation": 0,
                "cache_read": 0,
            },
        },
    })


def _make_hook_spawn_complete(
    agent: str,
    session_uuid: str | None,
    ts: str,
    paired_spawn_id: str | None = None,
    wall_seconds: float = 3.0,
    tokens: dict | None = None,
) -> str:
    """Hook-emitted spawn_complete event (DS-160; from subagent-stop-spawn-emit.js).

    tokens=None (the default) mirrors an unresolved transcript - the event
    carries tokens_note, never a zero-filled tokens object. Pass a real
    tokens dict to simulate the post-DS-160 token-resolution path where the
    hook found and summed the subagent's own transcript.
    """
    data = {
        "source": "hook",
        "session_uuid": session_uuid,
        "tool_use_id": None,
        "agent_id": None,
        "paired_spawn_id": paired_spawn_id,
        "wall_seconds": wall_seconds,
    }
    if tokens is not None:
        data["tokens"] = tokens
    else:
        data["tokens_note"] = "unavailable (transcript not found)"
    return json.dumps({
        "ts": ts,
        "phase": "hook",
        "event": "spawn_complete",
        "agent": agent,
        "task_id": None,
        "data": data,
    })


def _make_session_line(
    developer_id: str,
    session_uuid: str,
    project_slug: str,
    ts: str,
    wall: float = 60.0,
    input_tokens: int = 1000,
    output_tokens: int = 500,
) -> str:
    return json.dumps({
        "ts": ts,
        "phase": "session_end",
        "event": "session_total",
        "agent": None,
        "task_id": None,
        "developer_id": developer_id,
        "session_uuid": session_uuid,
        "project_slug": project_slug,
        "branch": "main",
        "data": {
            "wall_seconds": wall,
            "tokens": {
                "input": input_tokens,
                "output": output_tokens,
                "cache_creation": 0,
                "cache_read": 0,
            },
            "spawn_count": 1,
            "by_agent": {},
        },
    })


def _capture_cmd(cmd_fn, args_ns, events_path: Path | None = None,
                 session_log_dir: Path | None = None,
                 global_log_dir: Path | None = None) -> tuple[int, str, str]:
    old_stdout = sys.stdout
    old_stderr = sys.stderr
    out_cap = StringIO()
    err_cap = StringIO()
    sys.stdout = out_cap
    sys.stderr = err_cap

    orig_events = _mod.EVENTS_PATH
    orig_session = _mod.SESSION_LOG_DIR
    orig_global = _mod.GLOBAL_SESSION_LOG_DIR

    if events_path is not None:
        _mod.EVENTS_PATH = events_path
    if session_log_dir is not None:
        _mod.SESSION_LOG_DIR = session_log_dir
    if global_log_dir is not None:
        _mod.GLOBAL_SESSION_LOG_DIR = global_log_dir

    try:
        rc = cmd_fn(args_ns)
    finally:
        sys.stdout = old_stdout
        sys.stderr = old_stderr
        _mod.EVENTS_PATH = orig_events
        _mod.SESSION_LOG_DIR = orig_session
        _mod.GLOBAL_SESSION_LOG_DIR = orig_global

    return rc, out_cap.getvalue(), err_cap.getvalue()


# ---------------------------------------------------------------------------
# cmd_session tests
# ---------------------------------------------------------------------------

def test_session_no_events_empty_table():
    """session with missing events.jsonl -> exit 0, TOTAL row at zero."""
    with tempfile.TemporaryDirectory() as tmp:
        nonexistent = Path(tmp) / "events.jsonl"
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=nonexistent)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "TOTAL" in out, f"Expected TOTAL row even with no events: {out!r}"
    print("PASS test_session_no_events_empty_table")


def test_session_all_events_aggregated():
    """session with no UUID filter aggregates all spawn_complete events."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text(
            _make_spawn_complete("engineer", "T-1", "uuid-A", "2026-05-01T10:00:00Z",
                                  input_tokens=200, output_tokens=100) + "\n"
            + _make_spawn_complete("skeptic", "T-1", "uuid-A", "2026-05-01T10:01:00Z",
                                   input_tokens=150, output_tokens=80) + "\n"
        )
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "engineer" in out, f"Expected engineer row: {out!r}"
        assert "skeptic" in out, f"Expected skeptic row: {out!r}"
        assert "TOTAL" in out
    print("PASS test_session_all_events_aggregated")


def test_session_uuid_filter():
    """session with UUID filter shows only matching events."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text(
            _make_spawn_complete("engineer", "T-1", "uuid-A", "2026-05-01T10:00:00Z",
                                  input_tokens=500) + "\n"
            + _make_spawn_complete("engineer", "T-2", "uuid-B", "2026-05-01T10:01:00Z",
                                   input_tokens=300) + "\n"
        )
        args = types.SimpleNamespace(session_uuid="uuid-A")
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "engineer" in out
        # uuid-B had 300 input tokens; uuid-A had 500. TOTAL should reflect only uuid-A
        assert "500" in out, f"Expected 500 tokens from uuid-A: {out!r}"
    print("PASS test_session_uuid_filter")


def test_session_v1_footer_present():
    """session output always includes the V1 disclosure footer."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text("")
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0
        assert _mod.V1_FOOTER in out, f"V1 footer missing from session output: {out!r}"
    print("PASS test_session_v1_footer_present")


# ---------------------------------------------------------------------------
# cmd_task tests
# ---------------------------------------------------------------------------

def test_task_filters_by_task_id():
    """task subcommand shows only events with the specified task_id."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text(
            _make_spawn_complete("engineer", "TASK-A", None, "2026-05-01T10:00:00Z",
                                  input_tokens=400) + "\n"
            + _make_spawn_complete("engineer", "TASK-B", None, "2026-05-01T10:01:00Z",
                                   input_tokens=200) + "\n"
        )
        args = types.SimpleNamespace(task_id="TASK-A")
        rc, out, _ = _capture_cmd(_mod.cmd_task, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "400" in out, f"Expected 400 tokens for TASK-A: {out!r}"
        assert "200" not in out or "TASK-B" not in out, (
            f"TASK-B tokens should not appear: {out!r}"
        )
    print("PASS test_task_filters_by_task_id")


def test_task_no_matching_events_empty_table():
    """task with non-existent task_id -> exit 0, TOTAL row at zero."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text(
            _make_spawn_complete("engineer", "TASK-X", None, "2026-05-01T10:00:00Z") + "\n"
        )
        args = types.SimpleNamespace(task_id="NO-SUCH-TASK")
        rc, out, _ = _capture_cmd(_mod.cmd_task, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "TOTAL" in out
    print("PASS test_task_no_matching_events_empty_table")


def test_task_v1_footer_present():
    """task output always includes the V1 disclosure footer."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text("")
        args = types.SimpleNamespace(task_id="T-1")
        rc, out, _ = _capture_cmd(_mod.cmd_task, args, events_path=events_path)
        assert rc == 0
        assert _mod.V1_FOOTER in out, f"V1 footer missing: {out!r}"
    print("PASS test_task_v1_footer_present")


# ---------------------------------------------------------------------------
# cmd_project tests
# ---------------------------------------------------------------------------

def test_project_all_events_no_since():
    """project with no --since shows all events."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text(
            _make_spawn_complete("engineer", "T-1", None, "2026-01-01T10:00:00Z",
                                  input_tokens=999) + "\n"
        )
        args = types.SimpleNamespace(since=None)
        rc, out, _ = _capture_cmd(_mod.cmd_project, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "999" in out, f"Expected 999 tokens in output: {out!r}"
    print("PASS test_project_all_events_no_since")


def test_project_since_filter():
    """project --since filters old events."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text(
            _make_spawn_complete("engineer", "OLD", None, "2026-01-01T10:00:00Z",
                                  input_tokens=777) + "\n"
            + _make_spawn_complete("skeptic", "NEW", None, "2026-06-01T10:00:00Z",
                                   input_tokens=333) + "\n"
        )
        args = types.SimpleNamespace(since="2026-05-01")
        rc, out, _ = _capture_cmd(_mod.cmd_project, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "333" in out, f"Expected 333 tokens (NEW event): {out!r}"
        assert "777" not in out, f"777 should be filtered by --since: {out!r}"
    print("PASS test_project_since_filter")


def test_project_invalid_since_returns_two():
    """project with invalid --since date -> exit 2."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text("")
        args = types.SimpleNamespace(since="not-a-date")
        rc, _, err = _capture_cmd(_mod.cmd_project, args, events_path=events_path)
        assert rc == 2, f"Expected rc=2 for invalid date, got {rc}"
        assert "invalid" in err.lower(), f"Expected error message in stderr: {err!r}"
    print("PASS test_project_invalid_since_returns_two")


def test_project_v1_footer_present():
    """project output always includes the V1 disclosure footer."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text("")
        args = types.SimpleNamespace(since=None)
        rc, out, _ = _capture_cmd(_mod.cmd_project, args, events_path=events_path)
        assert rc == 0
        assert _mod.V1_FOOTER in out, f"V1 footer missing: {out!r}"
    print("PASS test_project_v1_footer_present")


# ---------------------------------------------------------------------------
# cmd_operator tests
# ---------------------------------------------------------------------------

def test_operator_no_data_guidance_message():
    """operator with empty global log dir -> exit 0, guidance message."""
    with tempfile.TemporaryDirectory() as tmp:
        global_log = Path(tmp) / "session-log"
        global_log.mkdir()
        args = types.SimpleNamespace(since=None, json=False)
        rc, out, _ = _capture_cmd(_mod.cmd_operator, args, global_log_dir=global_log)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "No operator session data" in out, (
            f"Expected guidance message: {out!r}"
        )
    print("PASS test_operator_no_data_guidance_message")


def test_operator_aggregates_by_developer_and_project():
    """operator aggregates (developer_id, project_slug) across global session logs."""
    with tempfile.TemporaryDirectory() as tmp:
        global_log = Path(tmp) / "session-log"
        global_log.mkdir()
        (global_log / "alice.jsonl").write_text(
            _make_session_line("alice", "uuid-1", "proj-alpha", "2026-05-01T10:00:00Z",
                                input_tokens=1000) + "\n"
            + _make_session_line("alice", "uuid-2", "proj-beta", "2026-05-02T10:00:00Z",
                                  input_tokens=500) + "\n"
        )
        (global_log / "bob.jsonl").write_text(
            _make_session_line("bob", "uuid-3", "proj-alpha", "2026-05-03T10:00:00Z",
                                input_tokens=800) + "\n"
        )
        args = types.SimpleNamespace(since=None, json=False)
        rc, out, _ = _capture_cmd(_mod.cmd_operator, args, global_log_dir=global_log)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "alice" in out, f"Expected alice in output: {out!r}"
        assert "bob" in out, f"Expected bob in output: {out!r}"
        assert "proj-alpha" in out, f"Expected proj-alpha in output: {out!r}"
        assert "proj-beta" in out, f"Expected proj-beta in output: {out!r}"
    print("PASS test_operator_aggregates_by_developer_and_project")


def test_operator_json_mode():
    """operator --json produces valid JSON keyed by developer."""
    with tempfile.TemporaryDirectory() as tmp:
        global_log = Path(tmp) / "session-log"
        global_log.mkdir()
        (global_log / "alice.jsonl").write_text(
            _make_session_line("alice", "uuid-1", "proj-x", "2026-05-01T10:00:00Z") + "\n"
        )
        args = types.SimpleNamespace(since=None, json=True)
        rc, out, _ = _capture_cmd(_mod.cmd_operator, args, global_log_dir=global_log)
        assert rc == 0, f"Expected rc=0, got {rc}"
        data = json.loads(out)
        assert "alice" in data, f"Expected 'alice' in JSON output: {data}"
        assert "proj-x" in data["alice"], f"Expected 'proj-x' in alice's projects: {data}"
    print("PASS test_operator_json_mode")


def test_operator_since_filter():
    """operator --since filters records before cutoff."""
    with tempfile.TemporaryDirectory() as tmp:
        global_log = Path(tmp) / "session-log"
        global_log.mkdir()
        (global_log / "alice.jsonl").write_text(
            _make_session_line("alice", "old", "old-proj", "2026-01-01T10:00:00Z",
                                input_tokens=9999) + "\n"
            + _make_session_line("alice", "new", "new-proj", "2026-06-01T10:00:00Z",
                                  input_tokens=111) + "\n"
        )
        args = types.SimpleNamespace(since="2026-05-01", json=False)
        rc, out, _ = _capture_cmd(_mod.cmd_operator, args, global_log_dir=global_log)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "new-proj" in out, f"Expected new-proj in filtered output: {out!r}"
        assert "old-proj" not in out, f"old-proj should be filtered: {out!r}"
    print("PASS test_operator_since_filter")


def test_operator_since_filters_all_returns_guidance():
    """operator --since that filters everything -> guidance message, exit 0."""
    with tempfile.TemporaryDirectory() as tmp:
        global_log = Path(tmp) / "session-log"
        global_log.mkdir()
        (global_log / "alice.jsonl").write_text(
            _make_session_line("alice", "old", "old-proj", "2026-01-01T10:00:00Z") + "\n"
        )
        args = types.SimpleNamespace(since="2030-01-01", json=False)
        rc, out, _ = _capture_cmd(_mod.cmd_operator, args, global_log_dir=global_log)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "No operator session data" in out, (
            f"Expected guidance message when all filtered: {out!r}"
        )
    print("PASS test_operator_since_filters_all_returns_guidance")


# ---------------------------------------------------------------------------
# _aggregate_operator unit tests
# ---------------------------------------------------------------------------

def test_aggregate_operator_groups_by_dev_and_project():
    """_aggregate_operator groups by (developer_id, project_slug)."""
    records = [
        {"developer_id": "alice", "project_slug": "proj-a",
         "data": {"wall_seconds": 10.0, "tokens": {"input": 100, "output": 50,
                                                     "cache_creation": 0, "cache_read": 0}}},
        {"developer_id": "alice", "project_slug": "proj-a",
         "data": {"wall_seconds": 20.0, "tokens": {"input": 200, "output": 100,
                                                     "cache_creation": 0, "cache_read": 0}}},
        {"developer_id": "alice", "project_slug": "proj-b",
         "data": {"wall_seconds": 5.0, "tokens": {"input": 50, "output": 25,
                                                    "cache_creation": 0, "cache_read": 0}}},
    ]
    agg = _mod._aggregate_operator(records)
    key_aa = ("alice", "proj-a")
    key_ab = ("alice", "proj-b")
    assert key_aa in agg, f"Expected key {key_aa} in agg"
    assert key_ab in agg, f"Expected key {key_ab} in agg"
    assert agg[key_aa]["sessions"] == 2
    assert agg[key_aa]["tokens"]["input"] == 300
    assert agg[key_ab]["sessions"] == 1
    assert agg[key_ab]["tokens"]["input"] == 50
    print("PASS test_aggregate_operator_groups_by_dev_and_project")


def test_aggregate_operator_skips_missing_developer_id():
    """_aggregate_operator skips records without developer_id."""
    records = [
        {"project_slug": "proj-x",
         "data": {"wall_seconds": 5.0, "tokens": {"input": 100, "output": 50,
                                                    "cache_creation": 0, "cache_read": 0}}},
        {"developer_id": "bob", "project_slug": "proj-y",
         "data": {"wall_seconds": 10.0, "tokens": {"input": 200, "output": 80,
                                                     "cache_creation": 0, "cache_read": 0}}},
    ]
    agg = _mod._aggregate_operator(records)
    assert len(agg) == 1, f"Expected 1 bucket (no-dev record skipped), got {len(agg)}"
    assert ("bob", "proj-y") in agg
    print("PASS test_aggregate_operator_skips_missing_developer_id")


def test_filter_records_since():
    """_filter_records_since drops records before cutoff."""
    records = [
        {"ts": "2026-01-01T00:00:00Z", "developer_id": "alice"},
        {"ts": "2026-06-01T00:00:00Z", "developer_id": "bob"},
    ]
    filtered = _mod._filter_records_since(records, "2026-05-01")
    assert len(filtered) == 1, f"Expected 1 record after since filter, got {len(filtered)}"
    assert filtered[0]["developer_id"] == "bob"
    print("PASS test_filter_records_since")


def _legacy_duplicate_lines() -> str:
    """Pre-2026-08-08 shape: one cumulative row per turn for uuid-1, then uuid-2."""
    return "".join(line + "\n" for line in (
        _make_session_line("alice", "uuid-1", "proj-x", "2026-07-01T10:00:00Z",
                           wall=10.0, input_tokens=100),
        _make_session_line("alice", "uuid-1", "proj-x", "2026-07-01T10:05:00Z",
                           wall=20.0, input_tokens=200),
        _make_session_line("alice", "uuid-1", "proj-x", "2026-07-01T10:09:00Z",
                           wall=30.0, input_tokens=300),
        _make_session_line("alice", "uuid-2", "proj-x", "2026-07-02T10:00:00Z",
                           wall=5.0, input_tokens=50),
    ))


def test_team_counts_legacy_duplicate_rows_once():
    with tempfile.TemporaryDirectory() as tmp:
        log_dir = Path(tmp) / "session-log"
        log_dir.mkdir()
        (log_dir / "alice.jsonl").write_text(_legacy_duplicate_lines())
        args = types.SimpleNamespace(json=True)
        rc, out, _ = _capture_cmd(_mod.cmd_team, args, session_log_dir=log_dir)
        assert rc == 0
        alice = json.loads(out)["alice"]
        assert alice["sessions"] == 2, alice
        assert alice["tokens"]["input"] == 350, alice
        assert alice["wall_seconds"] == 35.0, alice


def test_operator_counts_legacy_duplicate_rows_once():
    with tempfile.TemporaryDirectory() as tmp:
        log_dir = Path(tmp) / "session-log"
        log_dir.mkdir()
        (log_dir / "alice.jsonl").write_text(_legacy_duplicate_lines())
        args = types.SimpleNamespace(since=None, json=True)
        rc, out, _ = _capture_cmd(_mod.cmd_operator, args, global_log_dir=log_dir)
        assert rc == 0
        proj = json.loads(out)["alice"]["proj-x"]
        assert proj["sessions"] == 2, proj
        assert proj["tokens"]["input"] == 350, proj
        assert proj["wall_seconds"] == 35.0, proj


def test_session_hook_spawn_tokens_render_na():
    """session with hook spawn_start only (zero tokens) -> n/a in token columns."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        # Hook-emitted spawn_start: no tokens, no wall_seconds.
        # After the aggregator fix, spawn_start events ARE counted: this input
        # yields 1 investigator spawn with zero tokens. The zero-token row
        # renders n/a in the token columns (both agent row and TOTAL row).
        events_path.write_text(
            _make_hook_spawn_start("investigator", "sess-na-001", "2026-06-01T10:00:00Z") + "\n"
        )
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        assert "TOTAL" in out, f"Expected TOTAL row: {out!r}"
        assert "n/a" in out, f"Expected n/a in token columns for zero-token row: {out!r}"
    print("PASS test_session_hook_spawn_tokens_render_na")


_WIDE_TOKENS = {"input": 123456789012, "output": 98765432101,
                "cache_creation": 231155171, "cache_read": 3560900854}
_WIDE_CELLS = ["123456789012", "98765432101", "231155171", "3560900854"]


def _table_cells(line: str) -> list[str]:
    import re
    return re.split(r" {2,}", line.strip())


def _assert_aligned(lines: list[str]) -> None:
    """Every cell after the first ends at the same offset as its header cell."""
    header = lines[0]
    for line in lines[1:]:
        assert len(_table_cells(line)) == len(_table_cells(header)), (header, line)
        for cell in _table_cells(header)[1:]:
            end = header.index(cell) + len(cell)
            assert line[:end].rstrip() == line[:end] and (len(line) == end or line[end] == " "), (cell, line)


def test_team_and_operator_tables_keep_wide_token_columns_apart():
    """Mutation: join format_columns' cells with no separator - the cache
    columns run together again (2311551713560900854)."""
    bucket = {"sessions": 12345, "wall_seconds": 9876543.2, "tokens": dict(_WIDE_TOKENS)}
    small = {"sessions": 1, "wall_seconds": 1.0,
             "tokens": {"input": 1, "output": 1, "cache_creation": 1, "cache_read": 1}}
    team = _mod._render_team_table({"a-developer-with-a-very-long-identifier": bucket, "bob": small})
    header, rule, row, small_row = team.splitlines()
    assert _table_cells(row) == ["a-developer-with-a-very-long-identifier", "12345", *_WIDE_CELLS, "9876543.2"]
    assert _table_cells(header) == ["developer", "sessions", "in_tok", "out_tok", "cache_cr", "cache_rd", "wall(s)"]
    assert rule == "-" * len(row) and "2311551713560900854" not in team
    _assert_aligned([header, row, small_row])

    operator = _mod._render_operator_table({("a-developer-with-a-long-id", "a-long-project-slug"): bucket,
                                            ("bob", "p"): small})
    title, header, rule, row, small_row = operator.splitlines()
    assert title == "Operator rollup (all projects)"
    assert _table_cells(row) == ["a-developer-with-a-long-id/a-long-project-slug", "12345", *_WIDE_CELLS,
                                 "9876543.2"]
    _assert_aligned([header, row, small_row])
    print("PASS test_team_and_operator_tables_keep_wide_token_columns_apart")


def test_agent_tables_keep_wide_token_columns_apart():
    agg = {"a-very-long-agent-type-name": {"spawns": 123456789, "tokens": dict(_WIDE_TOKENS),
                                           "wall_seconds": 12345678901.5, "models": {}},
           "qa": {"spawns": 1, "tokens": {"input": 0, "output": 0, "cache_creation": 0, "cache_read": 0},
                  "wall_seconds": 0.0, "models": {}}}
    lines = _mod._render_table(agg, None, None, None, 0).splitlines()
    assert _table_cells(lines[1]) == ["a-very-long-agent-type-name", "123456789", *_WIDE_CELLS, "12345678901.5"]
    assert _table_cells(lines[2]) == ["qa", "1", "n/a", "n/a", "n/a", "n/a", "n/a"]
    assert _table_cells(lines[3])[0] == "TOTAL"
    _assert_aligned(lines[:4])

    priced = _mod._render_table(agg, {}, None, None, 0).splitlines()
    assert _table_cells(priced[0]) == ["agent", "spawns", "tokens", "$in", "$out", "$cache_cr", "$cache_rd",
                                       "$total", "wall(s)"]
    assert _table_cells(priced[1])[:3] == ["a-very-long-agent-type-name", "123456789", str(sum(_WIDE_TOKENS.values()))]
    _assert_aligned(priced[:4])
    print("PASS test_agent_tables_keep_wide_token_columns_apart")


def test_priced_dollar_columns_sit_under_their_own_headers():
    """Mutation: reverse the dollar columns - every figure lands under another header."""
    import telemetry_v2_fixtures as fixtures
    pricing = {"claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_creation": 5.0, "cache_read": 0.2}}
    toks = fixtures.tokens(input=1000, output=2000, cache_read=1_000_000, cc_5m=100_000, cc_1h=50_000)
    agg = {"engineer": {"spawns": 2, "wall_seconds": 7.5, "models": {"claude-opus-5-5": toks},
                        "tokens": {"input": 1000, "output": 2000, "cache_creation": 150_000,
                                   "cache_read": 1_000_000}}}
    lines = _mod._render_table(agg, pricing, None, None, 0).splitlines()
    header, row, total = (dict(zip(_table_cells(lines[0]), _table_cells(line))) for line in lines[:3])
    for cells in (row, total):
        assert {k: cells[k] for k in ("$in", "$out", "$cache_cr", "$cache_rd", "$total")} == {
            "$in": "0.004", "$out": "0.040", "$cache_cr": "0.900", "$cache_rd": "0.200", "$total": "1.144"}, cells
    assert (row["agent"], row["spawns"], row["tokens"], row["wall(s)"]) == ("engineer", "2", "1153000", "7.5")
    print("PASS test_priced_dollar_columns_sit_under_their_own_headers")


def test_render_table_na_for_zero_tokens():
    """_render_table renders n/a in token columns when agent has all-zero tokens."""
    agg = {
        "investigator": {
            "spawns": 1,
            "tokens": {"input": 0, "output": 0, "cache_creation": 0, "cache_read": 0},
            "wall_seconds": 0.0,
            "models": [],
        },
    }
    out = _mod._render_table(agg, None, None, None, 0)
    assert "n/a" in out, f"Expected n/a for zero-token agent row: {out!r}"
    # TOTAL row should also be n/a since all tokens are zero.
    lines = out.splitlines()
    total_line = next((l for l in lines if l.startswith("TOTAL")), None)
    assert total_line is not None, "TOTAL row missing"
    assert "n/a" in total_line, f"Expected n/a in TOTAL row: {total_line!r}"
    print("PASS test_render_table_na_for_zero_tokens")


def test_render_table_no_na_when_tokens_present():
    """_render_table uses numeric columns when tokens > 0 (no spurious n/a)."""
    agg = {
        "engineer": {
            "spawns": 1,
            "tokens": {"input": 500, "output": 250, "cache_creation": 0, "cache_read": 0},
            "wall_seconds": 12.5,
            "models": [],
        },
    }
    out = _mod._render_table(agg, None, None, None, 0)
    # Token columns should show real numbers.
    assert "500" in out, f"Expected 500 tokens: {out!r}"
    assert "250" in out, f"Expected 250 tokens: {out!r}"
    # Should NOT have n/a when tokens are present.
    lines = [l for l in out.splitlines() if l.startswith("engineer")]
    assert lines, "engineer row missing"
    assert "n/a" not in lines[0], f"Unexpected n/a in non-zero token row: {lines[0]!r}"
    print("PASS test_render_table_no_na_when_tokens_present")


# ---------------------------------------------------------------------------
# Hook spawn counting + double-count guard tests  (a, b, c)
# ---------------------------------------------------------------------------

def test_hook_spawn_counted_in_ad_hoc_session():
    """(a) Ad-hoc session (only hook spawn_start) -> per-agent spawn count > 0."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        # Pure ad-hoc session: two hook spawn_start events, no spawn_complete.
        events_path.write_text(
            _make_hook_spawn_start("investigator", "adhoc-uuid-1", "2026-06-01T10:00:00Z") + "\n"
            + _make_hook_spawn_start("architect", "adhoc-uuid-1", "2026-06-01T10:01:00Z") + "\n"
        )
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        # Both agents must appear with spawn count 1.
        assert "investigator" in out, f"Expected investigator row: {out!r}"
        assert "architect" in out, f"Expected architect row: {out!r}"
        # Spawn count must not be 0 (the bug this fixes).
        lines = out.splitlines()
        inv_line = next((l for l in lines if l.startswith("investigator")), None)
        assert inv_line is not None, "investigator row missing"
        # Field 2 (0-indexed after strip) is the spawns column.
        fields = inv_line.split()
        assert fields[1] == "1", f"Expected spawns=1 for investigator, got: {inv_line!r}"
        arch_line = next((l for l in lines if l.startswith("architect")), None)
        assert arch_line is not None, "architect row missing"
        arch_fields = arch_line.split()
        assert arch_fields[1] == "1", f"Expected spawns=1 for architect, got: {arch_line!r}"
    print("PASS test_hook_spawn_counted_in_ad_hoc_session")


def test_double_count_guard_ticketed_session():
    """(b) Ticketed session (has spawn_complete) with co-present hook spawn_start
    -> count NOT inflated by hook events."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        # Same session uuid: one spawn_complete + one hook spawn_start.
        # The hook spawn_start must be ignored because spawn_complete is present.
        events_path.write_text(
            _make_spawn_complete("engineer", "T-1", "ticket-uuid-1",
                                  "2026-06-01T10:00:00Z", input_tokens=200) + "\n"
            + _make_hook_spawn_start("engineer", "ticket-uuid-1",
                                      "2026-06-01T09:59:00Z") + "\n"
        )
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        lines = out.splitlines()
        eng_line = next((l for l in lines if l.startswith("engineer")), None)
        assert eng_line is not None, "engineer row missing"
        fields = eng_line.split()
        # Must be exactly 1 spawn (the spawn_complete), not 2.
        assert fields[1] == "1", (
            f"Expected spawns=1 (no double-count), got: {eng_line!r}"
        )
        # Tokens must be present (200 input from spawn_complete).
        assert "200" in out, f"Expected 200 tokens from spawn_complete: {out!r}"
    print("PASS test_double_count_guard_ticketed_session")


def test_hook_spawn_wall_and_tokens_render_na():
    """(c) Hook-only rows render n/a for both token and wall_seconds columns."""
    agg = {
        "investigator": {
            "spawns": 2,
            "tokens": {"input": 0, "output": 0, "cache_creation": 0, "cache_read": 0},
            "wall_seconds": 0.0,
            "models": {},
        },
    }
    out = _mod._render_table(agg, None, None, None, 0)
    lines = out.splitlines()
    inv_line = next((l for l in lines if l.startswith("investigator")), None)
    assert inv_line is not None, "investigator row missing"
    # Both token and wall columns must be n/a.
    assert "n/a" in inv_line, f"Expected n/a in hook-only agent row: {inv_line!r}"
    # Count n/a occurrences: expect at least 5 (4 token cols + 1 wall col).
    na_count = inv_line.count("n/a")
    assert na_count >= 5, (
        f"Expected >=5 n/a fields (tokens + wall), got {na_count}: {inv_line!r}"
    )
    # TOTAL row must also be all n/a.
    total_line = next((l for l in lines if l.startswith("TOTAL")), None)
    assert total_line is not None, "TOTAL row missing"
    assert "n/a" in total_line, f"Expected n/a in TOTAL row: {total_line!r}"
    print("PASS test_hook_spawn_wall_and_tokens_render_na")


def test_ticketed_session_hook_complete_not_double_counted():
    """(DS-160 Critical) Conductor spawn_complete PLUS a hook-emitted
    spawn_complete for the SAME spawn -> counted once, not twice."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text(
            _make_spawn_complete("engineer", "T-1", "ticket-uuid-2",
                                  "2026-06-01T10:00:00Z", input_tokens=200,
                                  wall_seconds=300.0) + "\n"
            + _make_hook_spawn_start("engineer", "ticket-uuid-2",
                                      "2026-06-01T09:59:00Z", spawn_id="spawn-t-1") + "\n"
            + _make_hook_spawn_complete("engineer", "ticket-uuid-2",
                                         "2026-06-01T10:00:05Z",
                                         paired_spawn_id="spawn-t-1",
                                         wall_seconds=301.0) + "\n"
        )
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        lines = out.splitlines()
        eng_line = next((l for l in lines if l.startswith("engineer")), None)
        assert eng_line is not None, "engineer row missing"
        fields = eng_line.split()
        assert fields[1] == "1", (
            f"Expected spawns=1 (hook spawn_complete excluded), got: {eng_line!r}"
        )
        # wall_seconds column must reflect ONLY the conductor-emitted 300, not 601.
        assert "300" in eng_line, f"Expected wall=300 (not 601): {eng_line!r}"
        assert "601" not in eng_line, f"Must not double-count wall_seconds: {eng_line!r}"
    print("PASS test_ticketed_session_hook_complete_not_double_counted")


def test_adhoc_lost_subagent_stop_still_counts():
    """(DS-160 Critical) Ad-hoc session with one completed spawn and one spawn
    whose SubagentStop never fired -> both spawns counted, not dropped."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text(
            _make_hook_spawn_start("engineer", "adhoc-uuid-2",
                                    "2026-06-01T10:00:00Z", spawn_id="spawn-a") + "\n"
            + _make_hook_spawn_complete("engineer", "adhoc-uuid-2",
                                         "2026-06-01T10:00:42Z",
                                         paired_spawn_id="spawn-a",
                                         wall_seconds=42.0) + "\n"
            # spawn-b's SubagentStop never fires - only a spawn_start, no complete.
            + _make_hook_spawn_start("skeptic", "adhoc-uuid-2",
                                      "2026-06-01T10:01:00Z", spawn_id="spawn-b") + "\n"
        )
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        lines = out.splitlines()
        eng_line = next((l for l in lines if l.startswith("engineer")), None)
        skeptic_line = next((l for l in lines if l.startswith("skeptic")), None)
        assert eng_line is not None, "engineer row missing"
        assert skeptic_line is not None, (
            f"skeptic row missing - lost-SubagentStop spawn was dropped: {out!r}"
        )
        assert eng_line.split()[1] == "1", f"Expected engineer spawns=1: {eng_line!r}"
        assert skeptic_line.split()[1] == "1", f"Expected skeptic spawns=1: {skeptic_line!r}"
    print("PASS test_adhoc_lost_subagent_stop_still_counts")


def test_adhoc_no_session_id_unpaired_complete_not_double_counted():
    """(DS-160 round-2 Major 1) An unpaired hook spawn_complete (paired_spawn_id
    None, session_uuid None - mirrors subagent-stop-spawn-emit.js emitting
    `session_uuid: sessionId or None` when the SubagentStop payload itself
    carried no session_id) co-present with a real spawn_start for the SAME
    visible spawn -> counted once, not twice."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        unpaired_complete = json.dumps({
            "ts": "2026-06-01T10:00:05Z",
            "phase": "hook",
            "event": "spawn_complete",
            "agent": "(unknown)",
            "task_id": None,
            "data": {
                "source": "hook", "session_uuid": None, "tool_use_id": None,
                "agent_id": None, "paired_spawn_id": None, "wall_seconds": None,
                "tokens_note": "unavailable (harness)",
            },
        })
        events_path.write_text(
            _make_hook_spawn_start("engineer", "adhoc-uuid-3",
                                    "2026-06-01T10:00:00Z", spawn_id="spawn-only-real") + "\n"
            + unpaired_complete + "\n"
        )
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        lines = out.splitlines()
        eng_line = next((l for l in lines if l.startswith("engineer")), None)
        unknown_line = next((l for l in lines if l.startswith("(unknown)")), None)
        assert eng_line is not None, "engineer row missing"
        assert unknown_line is None, (
            f"no (unknown) agent row from the unpaired complete: {out!r}"
        )
        assert eng_line.split()[1] == "1", (
            f"Expected engineer spawns=1 (not double-counted), got: {eng_line!r}"
        )
    print("PASS test_adhoc_no_session_id_unpaired_complete_not_double_counted")


def test_paired_complete_resolves_to_nothing_not_double_counted():
    """(DS-160 round-2 Major 1) A spawn_complete whose paired_spawn_id does
    not match any spawn_start in this session's view (e.g. the hook's own
    2MB tail window missed it) -> dropped as completion metadata, does NOT
    create a phantom spawn."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text(
            _make_hook_spawn_start("engineer", "adhoc-uuid-4",
                                    "2026-06-01T10:00:00Z", spawn_id="spawn-real") + "\n"
            + _make_hook_spawn_complete("skeptic", "adhoc-uuid-4",
                                         "2026-06-01T10:00:10Z",
                                         paired_spawn_id="spawn-vanished",
                                         wall_seconds=99.0) + "\n"
        )
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        lines = out.splitlines()
        eng_line = next((l for l in lines if l.startswith("engineer")), None)
        skeptic_line = next((l for l in lines if l.startswith("skeptic")), None)
        assert eng_line is not None, "engineer row missing"
        assert skeptic_line is None, (
            f"no skeptic row from the phantom-paired complete: {out!r}"
        )
        assert eng_line.split()[1] == "1", (
            f"Expected engineer spawns=1 (phantom pairing dropped), got: {eng_line!r}"
        )
    print("PASS test_paired_complete_resolves_to_nothing_not_double_counted")


def test_hook_spawn_complete_with_resolved_tokens_renders_real_numbers():
    """(post-DS-160 token resolution) A hook spawn_complete carrying a real
    resolved data.tokens object (not tokens_note) enriches the paired
    spawn_start's row with real token counts, not n/a. Regression gate: a
    prior version of _aggregate_by_agent's ad-hoc branch always passed
    tokens=None into _bump for hook-emitted spawns, hardcoding "harness
    ceiling" even after the hook itself started resolving real tokens."""
    with tempfile.TemporaryDirectory() as tmp:
        events_path = Path(tmp) / "events.jsonl"
        events_path.write_text(
            _make_hook_spawn_start("engineer", "adhoc-uuid-5",
                                    "2026-06-01T10:00:00Z", spawn_id="spawn-tok") + "\n"
            + _make_hook_spawn_complete(
                "engineer", "adhoc-uuid-5", "2026-06-01T10:00:05Z",
                paired_spawn_id="spawn-tok", wall_seconds=5.0,
                tokens={"input": 321, "output": 111, "cache_creation": 0, "cache_read": 0},
            ) + "\n"
        )
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args, events_path=events_path)
        assert rc == 0, f"Expected rc=0, got {rc}"
        lines = out.splitlines()
        eng_line = next((l for l in lines if l.startswith("engineer")), None)
        assert eng_line is not None, "engineer row missing"
        assert "n/a" not in eng_line, (
            f"expected real token numbers, not n/a, once the hook resolved tokens: {eng_line!r}"
        )
        assert "321" in eng_line, f"Expected 321 input tokens in row: {eng_line!r}"
        assert "111" in eng_line, f"Expected 111 output tokens in row: {eng_line!r}"
    print("PASS test_hook_spawn_complete_with_resolved_tokens_renders_real_numbers")


# ---------------------------------------------------------------------------
# DS-246: primary-checkout merge, per-run rollup, model-keyed pricing
# ---------------------------------------------------------------------------

sys.path.insert(0, str(Path(__file__).resolve().parent))
import telemetry_v2_fixtures as fx


def test_worktree_run_includes_spawn_rows_written_to_main_checkout():
    """QA 10: run from a linked worktree, ds-cost also reads the hook spawn rows
    the hooks wrote to the primary checkout; run from main, it reads only main."""
    with tempfile.TemporaryDirectory() as tmp:
        main, worktree = fx.make_linked_worktree(Path(tmp))
        fx.write_jsonl(main / ".agentic" / "events.jsonl", [
            fx.v2_start("2026-09-01T10:00:00Z", "engineer", "s1", "AUT-1"),
            fx.v2_complete("2026-09-01T10:10:00Z", "engineer", "s1", "AUT-1", wall_seconds=600.0,
                           cumulative=fx.tokens(input=4321)),
        ])
        fx.write_jsonl(worktree / ".agentic" / "events.jsonl", [
            fx.v2_start("2026-09-01T09:00:00Z", "architect", "s0", "AUT-1"),
        ])
        args = types.SimpleNamespace(session_uuid=None)
        rc, out, _ = _capture_cmd(_mod.cmd_session, args,
                                  events_path=worktree / ".agentic" / "events.jsonl")
        assert rc == 0
        eng = next(l for l in out.splitlines() if l.startswith("engineer"))
        assert "4321" in eng and "600.0" in eng, eng
        assert any(l.startswith("architect") for l in out.splitlines()), out

        rc, out, _ = _capture_cmd(_mod.cmd_session, args,
                                  events_path=main / ".agentic" / "events.jsonl")
        assert rc == 0
        assert any(l.startswith("engineer") for l in out.splitlines()), out
        assert not any(l.startswith("architect") for l in out.splitlines()), out
    print("PASS test_worktree_run_includes_spawn_rows_written_to_main_checkout")


def test_hook_spawn_resumed_runs_roll_up_with_model():
    """A resumed spawn counts once: wall is the sum of its run walls, tokens the
    last cumulative value, and the resolved model keys the pricing bucket."""
    events = [
        fx.v2_start("2026-09-01T10:00:00Z", "skeptic", "k1", "AUT-2"),
        fx.v2_complete("2026-09-01T10:05:00Z", "skeptic", "k1", "AUT-2", wall_seconds=300.0,
                       cumulative=fx.tokens(output=100), model="claude-sonnet-5"),
        fx.v2_complete("2026-09-01T11:05:00Z", "skeptic", "k1", "AUT-2", run_index=2,
                       wall_seconds=60.0, cumulative=fx.tokens(output=250),
                       run_tokens=fx.tokens(output=150), model="claude-sonnet-5",
                       pair_method="resume"),
    ]
    agg = _mod._aggregate_by_agent(events)
    bucket = agg["skeptic"]
    assert bucket["spawns"] == 1
    assert bucket["wall_seconds"] == 360.0
    assert bucket["tokens"]["output"] == 250
    assert bucket["models"]["claude-sonnet-5"]["output"] == 250
    print("PASS test_hook_spawn_resumed_runs_roll_up_with_model")


def test_price_row_exact_only_with_1h_cache_split():
    pricing = {"claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_creation": 5.0,
                                   "cache_read": 0.2}}
    toks = fx.tokens(input=1000, output=2000, cache_read=1_000_000, cc_5m=100_000, cc_1h=50_000)
    dollars, missing = _mod._price_row(pricing, {"claude-opus-5-5": toks})
    assert missing == []
    assert abs(dollars["cache_creation"] - 0.9) < 1e-9, dollars   # 0.5 (5m) + 0.4 (1h at 2x input)
    assert abs(dollars["total"] - 1.144) < 1e-9, dollars
    dollars, missing = _mod._price_row(pricing, {"claude-opus-5": toks})
    assert dollars is None and missing == ["claude-opus-5"]
    print("PASS test_price_row_exact_only_with_1h_cache_split")


def test_tiers_lists_fallbacks_and_tolerates_untiered_rows():
    """`tiers` counts a resumed spawn once by its latest row, groups fallbacks
    by agent and requested->resolved pair, and counts rows lacking the tier
    fields (older events) as untiered instead of failing."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "events.jsonl"
        fx.write_jsonl(path, [
            fx.v2_complete("2026-11-01T10:00:00Z", "skeptic", "k1", requested_tier=4, resolved_tier=4),
            fx.v2_complete("2026-11-01T11:00:00Z", "skeptic", "k1", run_index=2,
                           requested_tier=4, resolved_tier=3),
            fx.v2_complete("2026-11-01T12:00:00Z", "skeptic", "k2", requested_tier=4, resolved_tier=3),
            fx.v2_complete("2026-11-01T13:00:00Z", "engineer", "e1", requested_tier=2, resolved_tier=2),
            fx.v2_complete("2026-11-01T14:00:00Z", "engineer", "e2"),
            fx.v2_complete("2026-11-01T15:00:00Z", "debugger", "d1", requested_tier=2, resolved_tier=3),
            fx.v2_complete("2026-11-01T16:00:00Z", "qa-engineer", "q1", requested_tier=4, resolved_tier=None),
            fx.v2_start("2026-11-01T17:00:00Z", "investigator", "i1"),
        ])
        rc, out, _ = _capture_cmd(_mod.cmd_tiers, types.SimpleNamespace(since=None, json=True),
                                  events_path=path)
        assert rc == 0
        agg = json.loads(out)
        assert (agg["completed_spawns"], agg["tiered"], agg["untiered"]) == (6, 4, 2), agg
        assert agg["fallbacks"] == [
            {"agent": "skeptic", "requested_tier": 4, "resolved_tier": 3, "count": 2}], agg
        rc, out, _ = _capture_cmd(_mod.cmd_tiers, types.SimpleNamespace(since=None, json=False),
                                  events_path=path)
        assert rc == 0 and "Fallbacks (resolved below requested): 2" in out, out
        assert any(l.split() == ["skeptic", "4->3", "2"] for l in out.splitlines()), out
    print("PASS test_tiers_lists_fallbacks_and_tolerates_untiered_rows")


def test_tiers_since_drops_earlier_spawns():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "events.jsonl"
        fx.write_jsonl(path, [
            fx.v2_complete("2026-10-01T10:00:00Z", "skeptic", "k1", requested_tier=4, resolved_tier=3),
            fx.v2_complete("2026-11-02T10:00:00Z", "skeptic", "k2", requested_tier=4, resolved_tier=4),
        ])
        rc, out, _ = _capture_cmd(
            lambda _: _mod.main(["ds-cost", "tiers", "--since", "2026-11-01", "--json"]),
            None, events_path=path)
        assert rc == 0
        agg = json.loads(out)
        assert (agg["completed_spawns"], agg["fallbacks"]) == (1, []), agg
        rc, _, err = _capture_cmd(
            lambda _: _mod.main(["ds-cost", "tiers", "--since", "11/01/2026"]), None,
            events_path=path)
        assert rc == 2 and "invalid --since" in err, err
    print("PASS test_tiers_since_drops_earlier_spawns")


if __name__ == "__main__":
    test_tiers_lists_fallbacks_and_tolerates_untiered_rows()
    test_tiers_since_drops_earlier_spawns()
    # DS-246
    test_worktree_run_includes_spawn_rows_written_to_main_checkout()
    test_hook_spawn_resumed_runs_roll_up_with_model()
    test_price_row_exact_only_with_1h_cache_split()
    # session
    test_session_no_events_empty_table()
    test_session_all_events_aggregated()
    test_session_uuid_filter()
    test_session_v1_footer_present()
    # task
    test_task_filters_by_task_id()
    test_task_no_matching_events_empty_table()
    test_task_v1_footer_present()
    # project
    test_project_all_events_no_since()
    test_project_since_filter()
    test_project_invalid_since_returns_two()
    test_project_v1_footer_present()
    # operator
    test_operator_no_data_guidance_message()
    test_operator_aggregates_by_developer_and_project()
    test_operator_json_mode()
    test_operator_since_filter()
    test_operator_since_filters_all_returns_guidance()
    # unit helpers
    test_aggregate_operator_groups_by_dev_and_project()
    test_aggregate_operator_skips_missing_developer_id()
    test_filter_records_since()
    # n/a rendering (hook spawn tokens unavailable)
    test_session_hook_spawn_tokens_render_na()
    test_render_table_na_for_zero_tokens()
    test_render_table_no_na_when_tokens_present()
    # hook spawn counting + double-count guard (a, b, c)
    test_hook_spawn_counted_in_ad_hoc_session()
    test_double_count_guard_ticketed_session()
    test_hook_spawn_wall_and_tokens_render_na()
    # DS-160 Critical fix regression tests
    test_ticketed_session_hook_complete_not_double_counted()
    test_adhoc_lost_subagent_stop_still_counts()
    test_adhoc_no_session_id_unpaired_complete_not_double_counted()
    test_paired_complete_resolves_to_nothing_not_double_counted()
    # post-DS-160 token resolution
    test_hook_spawn_complete_with_resolved_tokens_renders_real_numbers()
    test_priced_dollar_columns_sit_under_their_own_headers()
    # wide values stay in their own columns
    test_team_and_operator_tables_keep_wide_token_columns_apart()
    test_agent_tables_keep_wide_token_columns_apart()
    print("All agentic-cost session/task/project/operator tests passed.")
