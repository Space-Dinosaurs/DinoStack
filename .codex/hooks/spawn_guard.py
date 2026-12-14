"""Adapt native Codex spawns and operator turns to the shared review policies."""

import fcntl
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path


def _hook(name):
    path = Path(__file__).resolve().parents[2] / "hooks" / f"enforce-{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _check_tier(data, project, helpers):
    request = data["tool_input"]
    model = request.get("model")
    if not isinstance(model, str) or not model.strip():
        return
    # Ask the shared policy whether a downgrade matters, without interpreting
    # a Codex model name as a Claude alias.
    if not _hook("tier").would_deny(dict(data, tool_input=dict(request, model="below-floor"))):
        return
    tier = 4
    while tier:
        result = subprocess.run(
            [sys.executable, helpers / "ds-models", "--resolve-tier", str(tier), "--harness", "codex",
             "--project-dir", project, "--json"],
            stdout=subprocess.PIPE, timeout=2,
        )
        if result.returncode != 0:
            return
        mapping = json.loads(result.stdout)
        resolved = mapping["resolved_tier"]
        if resolved is None:
            return
        if mapping["model"] == model.strip():
            if resolved < 3:
                raise ValueError("This role and brief require Tier 3 or above. Omit the model override or use a mapped Tier 3+ model.")
            return
        tier = resolved - 1


def _transcript(event):
    session = event.get("session_id")
    path = event.get("transcript_path")
    if not session or not path:
        return
    with open(path, encoding="utf-8", errors="replace") as stream:
        meta = json.loads(next(stream, "{}"))
        root = meta.get("payload", {})
        if (meta.get("type") != "session_meta" or root.get("id") != session
                or root.get("parent_thread_id") or root.get("session_id", session) != session):
            return
        spawns = set()
        for line in stream:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            payload = record.get("payload", {})
            kind = payload.get("type")
            if record.get("type") == "response_item":
                if kind == "function_call" and payload.get("name") == "spawn_agent":
                    spawns.add(payload.get("call_id"))
                if kind == "function_call_output" and payload.get("call_id") in spawns:
                    yield "result", payload.get("output", "")
            # User-shaped response items include injected context. Only the
            # host's completed UserMessage on the main thread is a grant.
            if (record.get("type") == "event_msg" and kind == "item_completed"
                    and payload.get("thread_id") == session):
                item = payload.get("item", {})
                if item.get("type") == "UserMessage":
                    yield "operator", "\n".join(
                        part["text"] for part in item["content"] if part.get("type") == "text"
                    )


def _granted(cap, event, key, count, token):
    marker = f"{cap._CAP_DENY_HEAD} {count} rounds already spent on unit {key} (max "
    waiting = unit_waiting = approved = False
    try:
        for kind, text in _transcript(event):
            if kind == "result":
                if cap._CAP_DENY_HEAD in text:
                    waiting = True
                    if marker in text:
                        unit_waiting, approved = True, False
                continue
            if token in text.lower():
                return True
            if waiting and cap._is_plain_grant(text):
                if count + 1 <= cap._SESSION_GRANT_CEILING:
                    return True
                approved = unit_waiting or approved
            waiting = unit_waiting = False
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return False
    return approved


def _check_round(data):
    cap = _hook("skeptic-round-cap")
    request = data["tool_input"]
    key = cap._unit_key(request)
    if key is None:
        keyless = cap._keyless_field6_value(request)
        if keyless is not None:
            raise ValueError(cap._DENY_KEYLESS_TEMPLATE.format(value=keyless[:120]))
        return
    path = cap._state_path(data["cwd"], key)
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    # Parallel reviews can read the same count before either atomic replace.
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        state = cap._load_state(path)
        count = state["round_count"]
        token = cap._grant_token(key, count + 1)
        granted = count >= cap._ROUND_CAP and _granted(cap, data, key, count, token)
        allowed, updated, used = cap._decide(state, cap._round_fingerprint(request), granted)
        if not allowed:
            raise ValueError(cap._DENY_CAP_TEMPLATE.format(
                round_count=count, unit_key=key, cap=cap._ROUND_CAP,
                ceiling=cap._SESSION_GRANT_CEILING, token=token,
            ).split("; a prompt sent with claude")[0] + ".")
        tool_id = data.get("tool_use_id")
        persisted = cap._write_state(path, key, cap._append_tool_use_id(updated, tool_id))
        if used and not persisted:
            raise ValueError(cap._DENY_UNPERSISTED_SUFFIX.format(path=path))
    finally:
        os.close(fd)
    cap._update_tuid_index(path.parent, tool_id, key, updated["round_count"])


def check(event, status, helpers):
    native = event["tool_input"]
    role = native.get("agent_type")
    prompt = native.get("message") or "\n".join(
        item["text"] for item in native.get("items") or [] if item.get("type") == "text"
    )
    request = dict(native, prompt=prompt, description=native.get("task_name"), subagent_type=role)
    data = dict(event, tool_name="Agent", tool_input=request)
    reason = _hook("orchestrator-singularity").would_deny(data)
    if reason:
        raise ValueError("Nested subagent launch blocked. Return the request to the main conductor.")
    # Native spawns are asynchronous. Keep the shared foreground exemption
    # and active-team sentinel, excluding Claude-specific harness routing.
    background = dict(request, subagent_type=role if role == "wrap-ticket" else None)
    reason = _hook("background-spawn").would_deny(dict(data, tool_input=background))
    if reason:
        raise ValueError(reason)
    _check_tier(data, status["project_dir"], helpers)
    if role == "skeptic":
        reason = _hook("skeptic-neutrality").would_deny(data)
        if reason:
            raise ValueError(reason)
        _check_round(data)
