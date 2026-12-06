"""Purpose: Regress lane signal ownership, legacy recovery, and exit persistence.
Public API: pytest bin/tests/test_lane_runtime_safety.py.
Upstream dependencies: pytest, Git, Bash, jq, ps, POSIX processes; _lane_runtime.
Downstream consumers: bin-tests.yml pytest bin/tests/ discovery.
Failure modes: mismatched process records, nested/missing legacy provenance,
and an exit between list observations fail assertions; subprocesses are reaped.
"""

import importlib.util
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("lane_runtime", ROOT / "bin/_lane_runtime.py")
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


def write_meta(path, **fields):
    path.write_text("".join(f"{key}={value}\n" for key, value in fields.items()))


@pytest.fixture
def processes():
    children = []

    def start(*args):
        child = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        children.append(child)
        return child

    yield start
    for child in children:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=5)


def test_stop_rejects_inconsistent_pid_records(tmp_path, processes):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    run = tmp_path / "run"
    run.mkdir()
    owned = processes("/bin/sh", "-p", "-c", "while :; do sleep 1; done")
    decoy = processes("sleep", "60")
    birth = subprocess.check_output(["ps", "-p", str(owned.pid), "-o", "lstart="], text=True)
    write_meta(
        run / "owned.meta", claude_bin="/bin/sh", pid=decoy.pid, pid_start=runtime.re.sub(" +", " ", birth).rstrip("\n")
    )
    (run / "owned.pid").write_text(str(owned.pid) + "\n")
    result = subprocess.run(
        [str(ROOT / "bin/ds-lane"), "stop", "owned"],
        cwd=tmp_path,
        env={**os.environ, "DS_LANE_RUN_DIR": str(run)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    try:
        decoy.wait(timeout=0.3)
    except subprocess.TimeoutExpired:
        pass
    assert decoy.poll() is None, "stop signaled the unvalidated metadata PID"
    assert owned.poll() is None


@pytest.mark.parametrize("nested_first", [False, True])
def test_legacy_recovers_one_top_level_init(tmp_path, monkeypatch, nested_first):
    monkeypatch.setenv("DS_LANE_LEGACY_CLAUDE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "legacy.meta"
    write_meta(path, claude_bin=shutil.which("sh"), session_id="original")
    top = dict(
        type="system",
        subtype="init",
        parent_tool_use_id=None,
        session_id="original",
        permissionMode="default",
        cwd=str(tmp_path),
    )
    nested = {
        **top,
        "parent_tool_use_id": "nested-tool",
        "session_id": "subagent",
        "permissionMode": "bypassPermissions",
        "cwd": "/",
    }
    previous = {**top, "session_id": "previous", "permissionMode": "acceptEdits", "cwd": "/"}
    records = [previous, nested, top] if nested_first else [previous, top, nested]
    path.with_suffix(".jsonl").write_text("".join(json.dumps(e) + "\n" for e in records))
    saved = runtime.saved(str(path))
    assert saved["permission_mode"] == "default"
    assert saved["runtime_cwd"] == str(tmp_path)
    assert saved["config_dir"] == str(tmp_path)


@pytest.mark.parametrize("missing", ["session_id", "permissionMode", "cwd", "top-level", "matching-session"])
def test_legacy_refuses_missing_or_conflicting_provenance(tmp_path, monkeypatch, missing):
    monkeypatch.setenv("DS_LANE_LEGACY_CLAUDE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "legacy.meta"
    write_meta(path, claude_bin=shutil.which("sh"), session_id="original")
    top = dict(
        type="system",
        subtype="init",
        parent_tool_use_id=None,
        session_id="original",
        permissionMode="default",
        cwd=str(tmp_path),
    )
    if missing == "top-level":
        top["parent_tool_use_id"] = "nested-tool"
    elif missing == "matching-session":
        top["session_id"] = "different"
    else:
        del top[missing]
    path.with_suffix(".jsonl").write_text(json.dumps(top) + "\n")
    with pytest.raises(ValueError):
        runtime.saved(str(path))


@pytest.mark.parametrize(
    "fields, valid",
    [
        ({"config_env_set": "0"}, True),
        ({"config_env_set": "1", "config_env": "/explicit"}, True),
        ({"config_env_set": "1"}, False),
        ({"config_env_set": "0", "config_env": "/explicit"}, False),
        ({"config_env_set": "yes", "config_env": "/explicit"}, False),
        ({"config_env_set": "true"}, False),
    ],
)
def test_saved_config_environment_is_validated(tmp_path, fields, valid):
    path = tmp_path / "lane.meta"
    sh = str(Path(shutil.which("sh")).resolve())
    write_meta(
        path,
        harness="claude",
        executable=sh,
        claude_bin=sh,
        config_dir=tmp_path,
        runtime_cwd=tmp_path,
        permission_mode="default",
        bg_ceiling="0",
        **fields,
    )
    if valid:
        assert runtime.saved(str(path))["config_env_set"] == fields["config_env_set"]
    else:
        with pytest.raises(ValueError, match="saved config environment"):
            runtime.saved(str(path))


def test_feeder_signals_the_pid_it_validated(tmp_path, processes):
    decoy = processes("sleep", "60")
    infile = tmp_path / "owned.in"
    infile.touch()
    feeder = processes("tail", "-n", "+1", "-f", str(infile))
    (tmp_path / "owned.tailpid").write_text(str(feeder.pid))
    source = (ROOT / "bin/ds-lane").read_text()
    functions = "is_live_feeder()" + source.split("is_live_feeder()", 1)[1].split("is_live_lane()", 1)[0]
    script = (
        """RUN_DIR="$1"
ps() { printf '%s\\n' "tail -n +1 -f $RUN_DIR/owned.in"; printf '%s' "$2" > "$RUN_DIR/owned.tailpid"; }
""".replace('"$2" >', str(decoy.pid) + " >")
        + functions
        + "\nkill_feeder owned\n"
    )
    subprocess.run(["bash", "-c", script, "_", str(tmp_path)], check=True)
    try:
        decoy.wait(timeout=0.3)
    except subprocess.TimeoutExpired:
        pass
    assert decoy.poll() is None, "feeder cleanup signaled a PID read after validation"


def test_list_persists_failure_when_process_exits_between_observations(tmp_path, processes):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    run = tmp_path / "run"
    run.mkdir()
    owned = processes("/bin/sh", "-p", "-c", "while :; do sleep 1; done")
    birth = subprocess.check_output(["ps", "-p", str(owned.pid), "-o", "lstart="], text=True)
    write_meta(
        run / "owned.meta",
        claude_bin="/bin/sh",
        pid=owned.pid,
        status="running",
        pid_start=runtime.re.sub(" +", " ", birth).rstrip("\n"),
    )
    (run / "owned.pid").write_text(str(owned.pid))
    (run / "owned.jsonl").write_text(json.dumps(dict(type="result", is_error=True)) + "\n")
    stub = tmp_path / "stub"
    stub.mkdir()
    ps = stub / "ps"
    ps.write_text(
        '''#!/bin/sh
if [ "$4" = lstart= ]; then
  if [ -e "$DS_TEST_PS_COUNT" ]; then exit 1; fi
  touch "$DS_TEST_PS_COUNT"
fi
exec "'''
        + shutil.which("ps")
        + """" "$@"
"""
    )
    ps.chmod(0o755)
    result = subprocess.run(
        [str(ROOT / "bin/ds-lane"), "list", "owned"],
        cwd=tmp_path,
        env={
            **os.environ,
            "DS_LANE_RUN_DIR": str(run),
            "PATH": str(stub) + os.pathsep + os.environ["PATH"],
            "DS_TEST_PS_COUNT": str(tmp_path / "ps-count"),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "dead" in result.stdout and "down" in result.stdout
    assert runtime.metadata(run / "owned.meta")["status"] == "dead"


def assistant(text):
    return dict(type="assistant", parent_tool_use_id=None, message=dict(content=[dict(type="text", text=text)]))


RESULT = dict(type="result", parent_tool_use_id=None, subtype="success", is_error=False)
FATAL = dict(type="result", parent_tool_use_id=None, subtype="error_during_execution", is_error=True)


def guarded(tmp_path, capsys, log, mode="marker", **meta):
    path = tmp_path / "lane.meta"
    write_meta(path, harness="claude", claude_bin="/bin/sh", **meta)
    path.with_suffix(".jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    capsys.readouterr()
    runtime.events(str(path), mode)
    return capsys.readouterr().out.strip()


def test_marker_needs_a_trailing_result(tmp_path, capsys):
    assert guarded(tmp_path, capsys, [RESULT, assistant("LANE-DONE early")]) == ""
    assert guarded(tmp_path, capsys, [RESULT, assistant("LANE-DONE ok"), RESULT]) == "done"
    assert guarded(tmp_path, capsys, [assistant("LANE-BLOCKED why?"), RESULT]) == "blocked"


def test_fatal_result_after_the_marker_suppresses_it(tmp_path, capsys):
    assert guarded(tmp_path, capsys, [assistant("LANE-DONE ok"), FATAL]) == ""
    assert guarded(tmp_path, capsys, [assistant("LANE-DONE ok"), RESULT, FATAL]) == ""


def test_marker_before_the_last_needed_turn_is_ignored(tmp_path, capsys):
    first_turn = [assistant("LANE-DONE first"), RESULT]
    assert guarded(tmp_path, capsys, first_turn, results_needed=2) == ""
    assert guarded(tmp_path, capsys, first_turn + [assistant("ack"), RESULT], results_needed=2) == ""
    later = first_turn + [assistant("LANE-DONE second"), RESULT]
    assert guarded(tmp_path, capsys, later, results_needed=2) == "done"


def test_merged_input_marker_counts_after_the_grace_period(tmp_path, capsys, monkeypatch):
    merged = [assistant("LANE-DONE merged"), RESULT]
    monkeypatch.setenv("DS_LANE_MIDTURN_GRACE_S", "1")
    assert guarded(tmp_path, capsys, merged, results_needed=2) == ""
    log = tmp_path / "lane.jsonl"
    os.utime(log, (log.stat().st_atime - 5, log.stat().st_mtime - 5))
    runtime.events(str(tmp_path / "lane.meta"), "marker")
    assert capsys.readouterr().out.strip() == "done"
    with log.open("a") as stream:
        stream.write(json.dumps(assistant("still going")) + "\n")
    os.utime(log, (log.stat().st_atime - 5, log.stat().st_mtime - 5))
    runtime.events(str(tmp_path / "lane.meta"), "marker")
    assert capsys.readouterr().out.strip() == ""


NOTIFIED = dict(RESULT, origin=dict(kind="task-notification", producer="session-task"))
PEER = dict(RESULT, origin=dict(kind="peer", name="conductor"))


def backdate(tmp_path):
    log = tmp_path / "lane.jsonl"
    os.utime(log, (log.stat().st_atime - 5, log.stat().st_mtime - 5))


def test_pending_counts_only_stdin_answers_since_the_offset(tmp_path, capsys):
    log = [RESULT, assistant("x"), dict(RESULT, parent_tool_use_id="nested"), NOTIFIED, PEER, RESULT]
    assert guarded(tmp_path, capsys, log, mode="pending", marker_offset=1, results_needed=2) == "1 6"
    assert guarded(tmp_path, capsys, log, mode="pending", marker_offset=1, results_needed=1) == "0 6"


def test_notification_results_do_not_answer_a_queued_send(tmp_path, capsys, monkeypatch):
    # The queued send's own turn has not run yet.
    log = [assistant("ack"), RESULT, assistant("LANE-DONE from a notification turn"), NOTIFIED]
    monkeypatch.setenv("DS_LANE_MIDTURN_GRACE_S", "1")
    assert guarded(tmp_path, capsys, log, results_needed=2) == ""
    assert guarded(tmp_path, capsys, log, mode="pending", results_needed=2) == "1 4"


def test_notification_results_cannot_strand_a_marked_lane(tmp_path, capsys, monkeypatch):
    # The send merged into the marked turn; the notification result answers no stdin input.
    log = [assistant("LANE-DONE merged"), RESULT, assistant("noted"), NOTIFIED]
    monkeypatch.setenv("DS_LANE_MIDTURN_GRACE_S", "1")
    assert guarded(tmp_path, capsys, log, results_needed=2) == ""
    backdate(tmp_path)
    runtime.events(str(tmp_path / "lane.meta"), "marker")
    assert capsys.readouterr().out.strip() == "done"
    runtime.events(str(tmp_path / "lane.meta"), "pending")
    assert capsys.readouterr().out.strip() == "0 4"


def test_marker_from_a_notification_turn_counts_once_inputs_are_answered(tmp_path, capsys):
    finished_by_notification = [RESULT, assistant("LANE-DONE task finished"), NOTIFIED]
    assert guarded(tmp_path, capsys, finished_by_notification) == "done"
    stale = [RESULT, assistant("LANE-DONE before the follow-up"), NOTIFIED, assistant("ack"), RESULT]
    assert guarded(tmp_path, capsys, stale, results_needed=2) == ""
    answered = stale + [assistant("LANE-DONE follow-up done"), PEER]
    assert guarded(tmp_path, capsys, answered, results_needed=2) == "done"


# Events Claude writes between turns (shapes from real 2.1.287 lane logs); none starts a turn.
BETWEEN_TURNS = [
    dict(type="command_lifecycle", command_uuid="c1", state="completed", uuid="u1", session_id="s"),
    dict(type="system", subtype="commands_changed", commands=[dict(name="dinostack")], uuid="u2", session_id="s"),
    dict(type="system", subtype="task_progress", task_id="t1", description="Running", uuid="u3", session_id="s"),
    dict(type="system", subtype="background_tasks_changed", tasks=[], uuid="u4", session_id="s"),
]
INIT = dict(type="system", subtype="init", parent_tool_use_id=None, session_id="s")


@pytest.mark.parametrize("trailing", BETWEEN_TURNS, ids=lambda e: e.get("subtype") or e["type"])
def test_events_between_turns_do_not_defeat_the_grace_period(tmp_path, capsys, monkeypatch, trailing):
    monkeypatch.setenv("DS_LANE_MIDTURN_GRACE_S", "1")
    log = [assistant("LANE-DONE merged"), RESULT, trailing]
    assert guarded(tmp_path, capsys, log, results_needed=2) == ""
    backdate(tmp_path)
    runtime.events(str(tmp_path / "lane.meta"), "marker")
    assert capsys.readouterr().out.strip() == "done"
    runtime.events(str(tmp_path / "lane.meta"), "pending")
    assert capsys.readouterr().out.strip() == "0 3"


def test_grace_clock_runs_from_the_turn_not_later_log_writes(tmp_path, capsys):
    # Background tasks keep writing progress events, so the log's mtime is always fresh.
    ended = dict(assistant("LANE-DONE merged"), timestamp="2026-01-01T00:00:00.000Z")
    log = [ended, RESULT] + BETWEEN_TURNS * 3
    assert guarded(tmp_path, capsys, log, results_needed=2) == "done"
    recent = dict(ended, timestamp=datetime.now(timezone.utc).isoformat())
    assert guarded(tmp_path, capsys, [recent, RESULT] + BETWEEN_TURNS, results_needed=2) == ""


@pytest.mark.parametrize(
    "started", [[INIT], [dict(type="system", subtype="task_notification"), INIT], [assistant("working")]]
)
def test_a_started_turn_defeats_the_grace_period(tmp_path, capsys, started):
    ended = dict(assistant("LANE-DONE merged"), timestamp="2026-01-01T00:00:00.000Z")
    log = [ended, RESULT] + BETWEEN_TURNS + started
    assert guarded(tmp_path, capsys, log, results_needed=2) == ""
    assert guarded(tmp_path, capsys, log, mode="pending", results_needed=2).split()[0] == "1"


def test_consecutive_results_close_one_turn(tmp_path, capsys):
    # A real turn ended in two results with no init between them.
    turn = [INIT, assistant("LANE-DONE finished"), dict(NOTIFIED, result_index=7), dict(RESULT, result_index=8)]
    assert guarded(tmp_path, capsys, turn) == "done"
    assert guarded(tmp_path, capsys, [RESULT] + BETWEEN_TURNS + turn, results_needed=2) == "done"


def test_grouped_results_still_end_at_a_turn_boundary(tmp_path, capsys):
    earlier = [INIT, assistant("LANE-DONE before the follow-up"), RESULT]
    later = [INIT, assistant("ack"), NOTIFIED, RESULT]
    assert guarded(tmp_path, capsys, earlier + later, results_needed=2) == ""
    assert guarded(tmp_path, capsys, earlier[1:] + later[1:], results_needed=2) == ""


LIMIT = "You've hit your session limit \u00b7 resets 3:40pm"


def test_usage_limit_result_reports_blocked_with_its_reset_time(tmp_path, capsys):
    log = [assistant("ack"), RESULT, dict(FATAL, result=LIMIT)]
    assert guarded(tmp_path, capsys, log) == "blocked"
    assert guarded(tmp_path, capsys, log, mode="limit") == "usage-limit resets 3:40pm"
    assert guarded(tmp_path, capsys, [assistant(LIMIT), dict(FATAL, result=LIMIT)]) == "blocked"
    curly = "You\u2019ve reached your weekly limit. Resets at 3:40pm (America/Denver)."
    assert guarded(tmp_path, capsys, [assistant(curly), RESULT], mode="limit") == "usage-limit resets 3:40pm (America/Denver)"
    legacy = guarded(tmp_path, capsys, [dict(FATAL, result="Claude AI usage limit reached|1700000000")], mode="limit")
    assert legacy.startswith("usage-limit resets 2023-11-1")


@pytest.mark.parametrize("later", [[INIT], [assistant("working again")], [INIT, assistant("LANE-DONE ok"), RESULT]])
def test_activity_after_a_usage_limit_clears_it(tmp_path, capsys, later):
    assert guarded(tmp_path, capsys, [dict(FATAL, result=LIMIT)]) == "blocked"
    log = [dict(FATAL, result=LIMIT)] + later
    assert guarded(tmp_path, capsys, log, mode="limit") == ""
    assert guarded(tmp_path, capsys, log) == ""


def test_text_that_only_discusses_limits_is_not_a_usage_limit(tmp_path, capsys):
    quoted = assistant('The harness prints "' + LIMIT + '" when an account runs out.')
    assert guarded(tmp_path, capsys, [quoted, RESULT]) == ""
    assert guarded(tmp_path, capsys, [assistant(LIMIT), RESULT]) == "blocked"
    long = assistant(LIMIT + " " + "x" * 300)
    assert guarded(tmp_path, capsys, [long, dict(RESULT, result=long["message"]["content"][0]["text"])]) == ""
    assert guarded(tmp_path, capsys, [assistant(LIMIT), dict(RESULT, result=LIMIT)]) == "blocked"
    assert guarded(tmp_path, capsys, [assistant("LANE-DONE ok"), RESULT]) == "done"


def test_codex_usage_limit_error_reports_blocked(tmp_path, capsys):
    path = tmp_path / "lane.meta"
    write_meta(path, harness="codex", codex_context="{}")
    message = "You've hit your usage limit. Try again at 3:40 PM."
    log = [
        dict(type="thread.started", thread_id="t"),
        dict(type="error", message=message),
        dict(type="turn.failed", error=dict(message=message)),
    ]
    path.with_suffix(".jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    capsys.readouterr()
    runtime.events(str(path), "marker")
    runtime.events(str(path), "limit")
    assert capsys.readouterr().out.split("\n")[:2] == ["blocked", "usage-limit resets 3:40 PM"]


@pytest.mark.parametrize(
    "message, reset",
    [
        ("5-hour limit reached \u2219 resets 3am", "3am"),
        ("Claude usage limit reached. Your limit will reset at 3pm (America/Denver).", "3pm (America/Denver)"),
        ("Weekly limit reached \u2219 resets Oct 30, 8pm", "Oct 30, 8pm"),
        ("Opus weekly limit reached \u2219 resets Oct 30 at 8pm", "Oct 30 at 8pm"),
        ("You've hit your session limit\n\nPreviously the reset was 4pm; resets nothing", "nothing"),
        ("You've hit your session limit. Your limit reset at 5pm", "5pm"),
    ],
)
def test_harness_limit_wordings_report_blocked_with_their_reset(tmp_path, capsys, message, reset):
    log = [INIT, assistant(message), dict(RESULT, result=message)]
    assert guarded(tmp_path, capsys, log) == "blocked"
    assert guarded(tmp_path, capsys, log, mode="limit") == "usage-limit resets " + reset


RETRIES = "You have reached your limit of 3 retries on the flaky test; switching approach."


def test_a_limit_counts_only_once_its_turn_has_a_result(tmp_path, capsys):
    assert guarded(tmp_path, capsys, [INIT, assistant(RETRIES)]) == ""
    assert guarded(tmp_path, capsys, [INIT, assistant(LIMIT)]) == ""
    assert guarded(tmp_path, capsys, [INIT, assistant(LIMIT)], mode="limit") == ""
    assert guarded(tmp_path, capsys, [INIT, assistant(LIMIT), RESULT]) == "blocked"
    assert guarded(tmp_path, capsys, [INIT, assistant(RETRIES), RESULT]) == ""
    rate = "You've hit your rate limit on the GitHub API, retrying later."
    assert guarded(tmp_path, capsys, [INIT, assistant(rate), RESULT]) == ""


def api_error(text, kind, status=None, **fields):
    # Shaped like the CLI's synthetic message in real lane logs.
    message = dict(model="<synthetic>", role="assistant", content=[dict(type="text", text=text)])
    return dict(
        type="assistant",
        parent_tool_use_id=None,
        message=message,
        error=kind,
        is_api_error_message=True,
        api_error_status=status,
        **fields,
    )


def api_failure(text, kind, status=None, **fields):
    return [
        INIT,
        assistant("working"),
        RESULT,
        api_error(text, kind, status, **fields),
        dict(FATAL, subtype="success", result=text, terminal_reason="api_error"),
    ]


FABLE = "You've reached your Fable limit. Switch to another model, or manage usage credits at https://claude.ai/settings/usage?from=cc_cli_limit_message, to continue."
SPEND = "API Error: 400 You have reached your specified API usage limits. You will regain access on 2027-01-01 at 00:00 UTC."
LOGIN = "Failed to authenticate: this login reached its time limit and cannot be renewed. Run `claude auth login` to sign in again."
REJECTED = dict(status="rejected", resetsAt=1796878800, rateLimitType="seven_day")


@pytest.mark.parametrize(
    "text, kind, status, label",
    [
        (FABLE, "rate_limit", 429, "usage-limit"),
        ("Credit balance is too low", "billing_error", 400, "usage-limit credit balance"),
        (SPEND, "unknown", 400, "usage-limit API spend limit resets 2027-01-01 at 00:00 UTC"),
        (LOGIN, "authentication_failed", None, "usage-limit login expired"),
    ],
)
def test_api_error_kind_marks_a_limit_death_blocked(tmp_path, capsys, text, kind, status, label):
    log = api_failure(text, kind, status)
    assert guarded(tmp_path, capsys, log) == "blocked"
    assert guarded(tmp_path, capsys, log, mode="limit") == label


def test_rate_limit_takes_its_reset_from_rate_limit_info(tmp_path, capsys):
    own = api_failure(FABLE, "rate_limit", 429, api_error_params=dict(rate_limit_info=REJECTED))
    assert guarded(tmp_path, capsys, own, mode="limit") == "usage-limit resets " + runtime.local_time(1796878800)
    event = dict(type="rate_limit_event", rate_limit_info=REJECTED)
    log = [event] + api_failure(FABLE, "rate_limit", 429)
    assert guarded(tmp_path, capsys, log, mode="limit") == "usage-limit resets " + runtime.local_time(1796878800)
    billing = [event] + api_failure("Credit balance is too low", "billing_error", 400)
    assert guarded(tmp_path, capsys, billing, mode="limit") == "usage-limit credit balance"


@pytest.mark.parametrize(
    "text, kind, status",
    [
        ("API Error: Can't reach the API server (ENOTFOUND)", "server_error", None),
        ("API Error: Cannot read properties of undefined (reading 'content')", "unknown", None),
        ("API Error: 400 messages: text content blocks must be non-empty", "unknown", 400),
        ("Failed to authenticate. API Error: 403 Attention Required! | Cloudflare", "authentication_failed", 403),
        ("Could not load cloud credentials", "cloud_credential_error", None),
    ],
)
def test_other_api_errors_are_not_limits(tmp_path, capsys, text, kind, status):
    log = api_failure(text, kind, status)
    assert guarded(tmp_path, capsys, log, mode="limit") == ""
    assert guarded(tmp_path, capsys, log) == ""
    assert guarded(tmp_path, capsys, log, mode="fatal") == "1"


def test_a_limit_error_counts_only_when_its_error_result_ends_the_run(tmp_path, capsys):
    log = [INIT, api_error("Credit balance is too low", "billing_error", 400), RESULT]
    assert guarded(tmp_path, capsys, log, mode="limit") == ""


def test_budget_ceiling_result_reports_blocked_with_spend(tmp_path, capsys):
    tripped = dict(FATAL, subtype="error_max_budget_usd", total_cost_usd=0.1234, errors=["Reached maximum budget ($0.1)"])
    log = [INIT, assistant("ok"), tripped]
    assert guarded(tmp_path, capsys, log, max_budget_usd="0.1") == "blocked"
    assert guarded(tmp_path, capsys, log, mode="limit", max_budget_usd="0.1") == "budget $0.12/$0.10"


MODEL_WINDOW_REJECTED = dict(
    status="rejected",
    resetsAt=4102444800,
    rateLimitType="seven_day_overage_included",
    unifiedWindows=dict(
        five_hour=dict(status="allowed", resetsAt=4102444800),
        seven_day=dict(status="allowed_warning", resetsAt=4102444800),
        seven_day_overage_included=dict(status="rejected", resetsAt=4102444800),
    ),
)


def rate_limit_run(tmp_path, *events, config="/cfg"):
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    for i, event in enumerate(events):
        write_meta(run / f"l{i}.meta", harness="claude", config_dir=config)
        info = event if isinstance(event, dict) else dict(status=event[0], resetsAt=event[1], rateLimitType="five_hour")
        (run / f"l{i}.jsonl").write_text(json.dumps(dict(type="rate_limit_event", rate_limit_info=info)) + "\n" + json.dumps(RESULT) + "\n")
        os.utime(run / f"l{i}.jsonl", (1000 + i, 1000 + i))
    return run


@pytest.mark.parametrize(
    "events, config, refused",
    [
        ([("rejected", 4102444800)], "/cfg", True),
        ([("rejected", 4102444800)], "/other", False),
        ([("rejected", 1000)], "/cfg", False),
        ([("rejected", 4102444800), ("allowed", 4102444800)], "/cfg", False),
        ([], "/cfg", False),
        ([MODEL_WINDOW_REJECTED], "/cfg", False),
    ],
)
def test_rate_limited_reads_the_newest_event_for_the_config_dir(tmp_path, capsys, events, config, refused):
    run = rate_limit_run(tmp_path, *events)
    capsys.readouterr()
    runtime.rate_limited(str(run), config)
    out = capsys.readouterr().out.strip()
    assert out == (runtime.local_time(4102444800) + " (five_hour)" if refused else "")


def codex_marker_and_limit(tmp_path, capsys, log):
    path = tmp_path / "lane.meta"
    write_meta(path, harness="codex", codex_context="{}")
    path.with_suffix(".jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    capsys.readouterr()
    runtime.events(str(path), "marker")
    marker = capsys.readouterr().out.strip()
    runtime.events(str(path), "limit")
    return marker, capsys.readouterr().out.strip()


def test_codex_agent_message_limit_needs_a_turn_end(tmp_path, capsys):
    said = [dict(type="thread.started", thread_id="t"), dict(type="turn.started")]
    said.append(dict(type="item.completed", item=dict(type="agent_message", text=LIMIT)))
    assert codex_marker_and_limit(tmp_path, capsys, said) == ("", "")
    ended = said + [dict(type="turn.completed", usage={})]
    assert codex_marker_and_limit(tmp_path, capsys, ended) == ("blocked", "usage-limit resets 3:40pm")


def summary_rows(run, *names):
    out = subprocess.run(
        ["python3", str(ROOT / "bin/_lane_runtime.py"), "summaries", str(run), *names],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [json.loads(line) for line in out.splitlines()]


def events_out(capsys, path, mode):
    capsys.readouterr()
    runtime.events(str(path), mode)
    return capsys.readouterr().out


def write_lane(run, name, log, **meta):
    write_meta(run / (name + ".meta"), **meta)
    if log is not None:
        (run / (name + ".jsonl")).write_text("".join(e if isinstance(e, str) else json.dumps(e) + "\n" for e in log))


CODEX = dict(harness="codex", codex_context="{}")
CLAUDE = dict(harness="claude", claude_bin="/bin/sh")
CODEX_LIMIT = "You've hit your usage limit. Try again at 3:40 PM."
PARITY_LANES = {
    "done": ([INIT, assistant("LANE-DONE ok"), RESULT], CLAUDE),
    "early": ([RESULT, assistant("LANE-DONE early")], CLAUDE),
    "fatal": ([assistant("LANE-DONE ok"), FATAL], dict(CLAUDE, status="dead")),
    "limit": ([INIT, assistant(LIMIT), dict(RESULT, result=LIMIT)], dict(CLAUDE, status="blocked")),
    "limit-stopped": ([INIT, assistant(LIMIT), dict(RESULT, result=LIMIT)], dict(CLAUDE, status="stopped")),
    "second-turn": (
        [assistant("LANE-DONE first"), RESULT, assistant("LANE-DONE second"), RESULT],
        dict(CLAUDE, results_needed=2),
    ),
    "offset": ([INIT, assistant("LANE-BLOCKED why?"), RESULT, assistant("ack"), RESULT], dict(CLAUDE, marker_offset=3)),
    "multiline": ([INIT, assistant("line one\r\n\nline two " + "é" * 200), RESULT], CLAUDE),
    "merged": (
        [assistant("ack"), RESULT, assistant("LANE-DONE from a notification turn"), NOTIFIED],
        dict(CLAUDE, results_needed=2),
    ),
    "malformed": ([INIT, "not json\n", assistant("LANE-DONE ok"), "[1]\n", RESULT], dict(CLAUDE, marker_offset=1)),
    "no-log": (None, CLAUDE),
    "codex-limit": (
        [dict(type="thread.started", thread_id="t"), dict(type="error", message=CODEX_LIMIT)],
        dict(CODEX, status="blocked"),
    ),
    "codex-done": (
        [
            dict(type="thread.started", thread_id="t2"),
            dict(type="item.completed", item=dict(type="agent_message", text="LANE-DONE shipped")),
            dict(type="turn.completed", usage={}),
        ],
        CODEX,
    ),
}


def test_summaries_match_each_events_mode(tmp_path, capsys):
    run = tmp_path / "run"
    run.mkdir()
    for name, (log, meta) in PARITY_LANES.items():
        write_lane(run, name, log, **meta)
    expected = {}
    for name in PARITY_LANES:
        path = run / (name + ".meta")
        texts = [json.loads(line) for line in events_out(capsys, path, "texts").splitlines()]
        expected[name] = dict(
            name=name,
            harness=events_out(capsys, path, "harness").strip(),
            session_id=events_out(capsys, path, "session").strip(),
            fatal=events_out(capsys, path, "fatal").strip(),
            marker=events_out(capsys, path, "marker").strip(),
            limit=events_out(capsys, path, "limit").strip(),
            last_text=runtime.re.sub(r"[\r\n]+", " ", texts[-1])[:150] if texts else "",
        )
    assert not list(run.glob("*.summary"))
    for _ in ("computed", "cached"):
        rows = summary_rows(run, *PARITY_LANES)
        assert [{k: row[k] for k in expected[row["name"]]} for row in rows] == list(expected.values())
    assert expected["limit"]["marker"] == "blocked" and expected["limit-stopped"]["marker"] == ""
    assert expected["codex-done"]["marker"] == "done" and expected["fatal"]["fatal"] == "1"
    # A marker still inside its grace period is never cached; every other finished lane is.
    assert {p.stem for p in run.glob("*.summary")} == set(PARITY_LANES) - {"merged"}
    for name in PARITY_LANES:
        path = run / (name + ".meta")
        for mode, field in runtime.CACHED_EVENTS.items():
            assert events_out(capsys, path, mode).strip() == expected[name][field], (name, mode)


def test_summary_cache_follows_log_and_meta_changes(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    write_lane(run, "lane", [INIT, assistant("LANE-DONE ok"), RESULT], **CLAUDE, status="done")
    (row,) = summary_rows(run, "lane")
    assert (row["marker"], row["last_text"]) == ("done", "LANE-DONE ok")
    assert (run / "lane.summary").exists()
    with (run / "lane.jsonl").open("a") as stream:
        stream.write(json.dumps(assistant("LANE-BLOCKED which one?")) + "\n" + json.dumps(RESULT) + "\n")
    (row,) = summary_rows(run, "lane")
    assert (row["marker"], row["last_text"]) == ("blocked", "LANE-BLOCKED which one?")
    write_meta(run / "lane.meta", **CLAUDE, status="done", marker_offset=5)
    (row,) = summary_rows(run, "lane")
    assert (row["marker"], row["meta_status"]) == ("", "done")
    with (run / "lane.jsonl").open("a") as stream:
        stream.write(json.dumps(assistant(LIMIT)) + "\n" + json.dumps(dict(RESULT, result=LIMIT)) + "\n")
    (row,) = summary_rows(run, "lane")
    assert (row["marker"], row["limit"]) == ("blocked", "usage-limit resets 3:40pm")
    write_meta(run / "lane.meta", **CLAUDE, status="stopped", marker_offset=5)
    (row,) = summary_rows(run, "lane")
    assert (row["marker"], row["meta_status"]) == ("", "stopped")
    # A lane with a .pid file is always read fresh.
    (run / "lane.pid").write_text("1\n")
    stale = json.loads((run / "lane.summary").read_text())
    stale["row"]["marker"] = "done"
    (run / "lane.summary").write_text(json.dumps(stale))
    assert summary_rows(run, "lane")[0]["marker"] == ""


def test_harness_mode_never_opens_the_log(tmp_path, capsys):
    path = tmp_path / "lane.meta"
    write_meta(path, **CLAUDE)
    log = path.with_suffix(".jsonl")
    log.write_text(json.dumps(INIT) + "\n")
    log.chmod(0)
    try:
        assert events_out(capsys, path, "harness") == "claude\n"
    finally:
        log.chmod(0o600)


def test_list_reads_finished_lanes_with_one_helper_call(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    run = tmp_path / "run"
    run.mkdir()
    filler = json.dumps(assistant("working " + "x" * 1000)) + "\n"
    shared = tmp_path / "shared.jsonl"
    shared.write_text(json.dumps(INIT) + "\n" + filler * 1000 + json.dumps(assistant("LANE-DONE ok")) + "\n")
    with shared.open("a") as stream:
        stream.write(json.dumps(RESULT) + "\n")
    names = ["lane%03d" % i for i in range(200)]
    finished = dict(CLAUDE, pid=1, status="done", start_epoch=100, end_epoch=160, session_id="s")
    for name in names:
        write_meta(run / (name + ".meta"), **finished)
        os.link(shared, run / (name + ".jsonl"))
    stub = tmp_path / "stub"
    stub.mkdir()
    calls = tmp_path / "calls"
    (stub / "python3").write_text(
        '#!/bin/sh\ncase "$1" in *_lane_runtime.py) echo "$2" >> "$DS_TEST_CALLS" ;; esac\nexec "'
        + shutil.which("python3")
        + '" "$@"\n'
    )
    (stub / "python3").chmod(0o755)
    env = {
        **os.environ,
        "DS_LANE_RUN_DIR": str(run),
        "PATH": str(stub) + os.pathsep + os.environ["PATH"],
        "DS_TEST_CALLS": str(calls),
    }
    for _ in ("first", "cached"):
        calls.write_text("")
        result = subprocess.run(
            [str(ROOT / "bin/ds-lane"), "list"], cwd=tmp_path, env=env, capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr
        rows = result.stdout.splitlines()[1:]
        assert len(rows) == 200
        assert all(row.split()[2:7] == ["done", "down", "claude", "0h01m00s", "s"] for row in rows)
        # No lane has a .pid file, so none takes a liveness call.
        assert calls.read_text().split() == ["summaries"]
