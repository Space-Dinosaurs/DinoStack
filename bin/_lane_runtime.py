#!/usr/bin/env python3
"""Purpose: Resolve and validate ds-lane's saved harness runtime and backend events.
Public API: Internal resolve, saved, events, summaries, and owns commands used by ds-lane.
    `summaries <run_dir> <name>...` prints one JSON row per lane for `list` (harness,
    session_id, fatal, marker, limit, last_text cut to 150 characters with newlines
    collapsed, and meta_pid/status/start_epoch/end_epoch/session_id), or {name, error};
    each lane's meta and log are read once, and a lane with no .pid reuses
    run/<name>.summary while its log size/mtime and meta values are unchanged, as do
    `events` fatal, marker, limit and session.
    `events <meta> marker` (Claude) prints done/blocked only once a top-level result
    follows the marker and the marker comes from the turn that answered the last of
    results_needed stdin inputs, or a later turn. With fewer answers, it counts once
    no turn has started since the last result for DS_LANE_MIDTURN_GRACE_S (default
    300), counted from that turn's last timestamped event. Only results without
    `origin` answer stdin input. `events <meta> pending` prints "<inputs not yet
    answered since marker_offset> <complete log lines>" from one read. A harness
    usage/session-limit message ending the current run makes `marker` print blocked
    even after a fatal event, unless the lane was stopped or closed; `limit` prints
    "usage-limit[ <reason>][ resets <time>]" for it. A Claude API-error message that
    ends the run (its error result follows it) is a limit by its structured `error`
    kind: rate_limit (reset from the message's rate_limit_info, else the run's latest
    rejected rate_limit_event) and billing_error ("credit balance"); within
    authentication_failed and unknown only the CLI's login-expiry ("login expired")
    and HTTP 400 API spend-limit ("API spend limit", reset from its "regain access
    on") messages count, since neither carries a code of its own. A run ended by --max-budget-usd
    (result subtype error_max_budget_usd) is blocked the same way, `limit` printing
    "budget $<spent>/$<ceiling>" (the log's latest total_cost_usd, which the CLI keeps
    across resume, against the lane-total ceiling). `over-budget <meta> <ceiling>` prints
    that label when the lane's spend is at or over <ceiling>; `budget-left <meta> <ceiling>`
    prints <ceiling> minus that spend, the per-run amount to pass the CLI.
    `rate-limited <run_dir> <config_dir>` prints "<local reset time> (<type>)" when
    the newest rate_limit_event in that config dir's lane logs (the 8 newest logs
    by mtime, the last 8 MB of each, read backwards) has an account-wide window (five_hour
    or seven_day) rejected with a future resetsAt: its unifiedWindows entries when present,
    else its top-level status and rateLimitType; the later reset wins.
Upstream deps: Python stdlib, ps; native Claude transcripts and Codex rollouts.
Downstream consumers: bin/ds-lane, bin/tests/test_ds_lane.sh.
Failure modes: Refuses unknown identity, policy, resources and process ownership.
Performance: Reads the selected transcript and current lane log at most once per call,
    and `events <meta> harness` none; `rate-limited` reads every lane meta and then
    up to 8 lane logs backwards, newest first, 8 MB each, until one holds a rate_limit_event. No model calls.
"""

import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# Harness wording for a stopped run, matched only at the start of a short message so a lane
# that merely discusses limits is not reported blocked.
LIMIT_KIND = r"(?:(?:session|usage|weekly|daily|monthly|5-hour|five-hour|opus|sonnet|plan)\s+)+"
USAGE_LIMIT = re.compile(
    r"(?:you(?:'|\u2019)ve|you\s+have)\s+(?:hit|reached)\s+your\s+"
    r"(?:" + LIMIT_KIND + r"limit\b|limit(?=\s*(?:$|[\u00b7\u2219|.,-]|resets?\b|will\s+reset\b|try\s+again\b)))"
    r"|claude(?:\s+ai)?\s+usage\s+limit\s+reached|" + LIMIT_KIND + r"limit\s+reached",
    re.IGNORECASE,
)
LIMIT_RESET = re.compile(
    r"\bresets\s+(?:at\s+)?(?P<at>[^\n]+)|\bwill\s+reset\s+(?:at\s+)?(?P<will>[^\n]+)"
    r"|\btry\s+again\s+(?:at\s+)?(?P<again>[^\n]+)",
    re.IGNORECASE,
)
LIMIT_RESET_LOOSE = re.compile(r"\breset\s+(?:at\s+)?(?P<at>[^\n]+)", re.IGNORECASE)
LIMIT_EPOCH = re.compile(r"(?:claude\s+ai\s+)?usage\s+limit\s+reached\|(?P<epoch>[0-9]{9,11})\b", re.IGNORECASE)


# The `error` kinds of a Claude synthetic API-error message that are account limits, with the reason
# `limit` shows. Any other kind (server_error, cloud_credential_error, ...) leaves the lane fatal.
LIMIT_KINDS = {"rate_limit": "", "billing_error": "credit balance"}
# These two share a kind with transient or unclassified errors (a Cloudflare 403 is also
# authentication_failed, any unclassified failure is unknown) and carry no structured code of their
# own, so only the CLI's own wording for them counts.
LOGIN_EXPIRED = re.compile(r"(?:failed to authenticate: this login reached its time limit|login expired)\b", re.IGNORECASE)
SPEND_LIMIT = re.compile(r"API Error: 400 You have reached your specified API usage limits\b")
REGAIN = re.compile(r"\bYou will regain access on (?P<at>[^\n]+?)\.?\s*$")


def local_time(epoch):
    return datetime.fromtimestamp(int(epoch)).astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()


def reset_text(message):
    reset = LIMIT_RESET.search(message) or LIMIT_RESET_LOOSE.search(message)
    return next(g for g in reset.groups() if g).strip().rstrip(".,;:!").strip() if reset else ""


def usage_limit(message):
    message = message.strip()
    if len(message) > 300 or not USAGE_LIMIT.match(message):
        return ""
    epoch = LIMIT_EPOCH.match(message)
    if epoch:
        return "usage-limit resets " + local_time(epoch.group("epoch"))
    when = reset_text(message)
    return "usage-limit resets " + when if when else "usage-limit"


def dollars(value):
    try:
        return "$%.2f" % float(value)
    except (TypeError, ValueError):
        return "$?"


def refuse(message):
    raise ValueError(message)


def records(path, strict=False):
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                if strict:
                    refuse("malformed runtime context: " + str(path))
                continue
            if isinstance(value, dict):
                yield value


def directory(value):
    path = Path(value).resolve(strict=True)
    if not path.is_dir():
        refuse("config/cwd is not a directory: " + str(path))
    return str(path)


def executable(value, harness):
    value = value or shutil.which(harness)
    if not value:
        refuse(harness + " CLI not found (set DS_LANE_" + harness.upper() + "_BIN, or put " + harness + " on PATH)")
    path = Path(value).resolve(strict=True)
    if not path.is_file() or not os.access(path, os.X_OK):
        refuse(harness + " CLI not executable at " + str(path))
    return str(path)


def selection():
    env = os.environ
    codex = bool(env.get("CODEX_THREAD_ID"))
    claude = bool(env.get("CLAUDE_CODE_SESSION_ID")) or env.get("CLAUDECODE") == "1"
    if codex and claude:
        refuse("conflicting native Codex and Claude identities")
    native = "codex" if codex else "claude" if claude else ""
    signals = [v for v in (native, env.get("AE_ADAPTER"), env.get("DS_LANE_HARNESS")) if v]
    if not signals:
        refuse("cannot determine invoking harness; explicitly bind DS_LANE_HARNESS=claude|codex")
    if any(v not in ("claude", "codex") for v in signals):
        refuse("unsupported invoking harness: " + ", ".join(signals))
    if len(set(signals)) != 1:
        refuse("conflicting invoking harness bindings: " + ", ".join(signals))
    return signals[0], bool(native)


def codex_policy(context, runtime_cwd=None):
    if not isinstance(context, dict) or set(context) != {"cwd", "approval_policy", "sandbox_policy"}:
        refuse("Codex context requires exactly cwd, approval_policy, sandbox_policy")
    approval = context["approval_policy"]
    if not isinstance(approval, str) or approval not in ("never", "on-request", "on-failure", "untrusted"):
        refuse("unsupported Codex approval_policy")
    cwd = context["cwd"]
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        refuse("Codex context cwd must be absolute")
    cwd = directory(cwd)
    runtime_cwd = directory(runtime_cwd or cwd)
    policy = context["sandbox_policy"]
    if not isinstance(policy, dict):
        refuse("unsupported Codex sandbox_policy")
    kind = policy.get("type")
    overrides = ['approval_policy="never"']
    if kind in ("danger-full-access", "read-only"):
        if set(policy) != {"type"}:
            refuse("unsupported Codex sandbox_policy fields")
    elif kind == "workspace-write":
        fields = {"type", "writable_roots", "network_access", "exclude_tmpdir_env_var", "exclude_slash_tmp"}
        if set(policy) != fields:
            refuse("unsupported/incomplete Codex workspace-write policy")
        roots = policy["writable_roots"]
        if not isinstance(roots, list) or any(not isinstance(r, str) or not os.path.isabs(r) for r in roots):
            refuse("Codex writable_roots must be absolute paths")
        roots = [directory(r) for r in roots]
        scope = [cwd, *roots]
        if not any(os.path.commonpath([runtime_cwd, root]) == root for root in scope):
            refuse("Codex runtime cwd differs from original context cwd and is outside original writable scope")
        # Codex also grants its cwd implicitly; preserve that original root on cwd changes.
        if runtime_cwd != cwd and cwd not in roots:
            roots.append(cwd)
        for key in ("network_access", "exclude_tmpdir_env_var", "exclude_slash_tmp"):
            if type(policy[key]) is not bool:
                refuse("Codex " + key + " must be boolean")
            overrides.append("sandbox_workspace_write." + key + "=" + json.dumps(policy[key]))
        overrides.append("sandbox_workspace_write.writable_roots=" + json.dumps(roots))
    else:
        refuse("unsupported Codex sandbox policy: " + str(kind))
    overrides.append("sandbox_mode=" + json.dumps(kind))
    return {"cwd": cwd, "approval_policy": approval, "sandbox_policy": policy, "overrides": overrides}


def claude_mode(config, native):
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    mode = ""
    if native:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sid):
            refuse("cannot determine the conductor's permission mode: native Claude session id missing/invalid")
        paths = glob.glob(str(Path(config) / "projects" / "*" / (sid + ".jsonl")))
        if len(paths) != 1:
            refuse(
                "cannot determine the conductor's permission mode: native transcript missing/ambiguous under "
                + config
                + " (for a lane on another account, keep CLAUDE_CONFIG_DIR and set DS_LANE_CLAUDE_CONFIG_DIR)"
            )
        events = list(records(paths[0]))
        modes = [e.get("permissionMode") for e in events if e.get("type") == "permission-mode"]
        if not modes:
            modes = [e.get("permissionMode") for e in events if e.get("type") == "user" and e.get("permissionMode")]
        mode = modes[-1] if modes else ""
        explicit = os.environ.get("DS_LANE_PERMISSION_MODE")
        if explicit and explicit != mode:
            refuse("DS_LANE_PERMISSION_MODE conflicts with native Claude permission mode")
    else:
        mode = os.environ.get("DS_LANE_PERMISSION_MODE", "")
    if mode not in ("default", "acceptEdits", "plan", "dontAsk", "bypassPermissions", "auto"):
        refuse(
            "cannot determine the conductor's permission mode; set DS_LANE_PERMISSION_MODE for an explicitly bound marker-less caller"
        )
    return mode


def resolve():
    harness, native = selection()
    env = os.environ
    if not hasattr(os, "setsid"):
        refuse("POSIX setsid unavailable; native Windows lane detachment is unsupported")
    config_env = env.get("CODEX_HOME" if harness == "codex" else "CLAUDE_CONFIG_DIR", "")
    config = directory(config_env or str(Path.home() / (".codex" if harness == "codex" else ".claude")))
    # The conductor's transcript stays under its own inherited config dir; only the lane moves.
    conductor_config = config
    lane_config_env = env.get("DS_LANE_CLAUDE_CONFIG_DIR", "") if harness == "claude" else ""
    if lane_config_env:
        config_env, config = lane_config_env, directory(lane_config_env)
    override = env.get("DS_LANE_" + harness.upper() + "_BIN")
    if harness == "claude" and not override:
        override = shutil.which("claude") or env.get("CLAUDE_CODE_EXECPATH")
    result = {
        "harness": harness,
        "executable": executable(override, harness),
        "config_dir": config,
        # Claude Code on macOS picks its keychain entry by whether CLAUDE_CONFIG_DIR is set, not by
        # its path, so the lane gets the caller's variable as given, or none, never config_dir.
        "config_env_set": "1" if config_env else "0",
        "config_env": config_env,
        "runtime_cwd": directory(os.getcwd()),
    }
    if harness == "claude":
        result.update(
            permission_mode=claude_mode(conductor_config, native), bg_ceiling=env.get("DS_LANE_BG_CEILING_MS", "0")
        )
        if result["bg_ceiling"] != "default" and not re.fullmatch(r"[0-9]+", result["bg_ceiling"]):
            refuse("invalid DS_LANE_BG_CEILING_MS")
    else:
        if native:
            sid = env["CODEX_THREAD_ID"]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", sid):
                refuse("invalid native Codex thread id")
            matches = []
            for base in ("sessions", "archived_sessions"):
                matches.extend(Path(config, base).rglob("*" + sid + ".jsonl"))
            if len(matches) != 1:
                refuse("native Codex rollout missing/ambiguous for exact thread " + sid)
            events = list(records(matches[0], strict=True))
            ids = [
                e.get("payload", {}).get("id")
                for e in events
                if e.get("type") == "session_meta" and isinstance(e.get("payload"), dict)
            ]
            if ids != [sid]:
                refuse("native Codex rollout session identity mismatch")
            contexts = [e.get("payload") for e in events if e.get("type") == "turn_context"]
            if not contexts or not isinstance(contexts[-1], dict):
                refuse("native Codex latest turn_context missing/malformed")
            context = {k: contexts[-1].get(k) for k in ("cwd", "approval_policy", "sandbox_policy")}
        else:
            path = env.get("DS_LANE_CODEX_CONTEXT_FILE", "")
            if not os.path.isabs(path):
                refuse("marker-less Codex requires absolute DS_LANE_CODEX_CONTEXT_FILE")
            with open(path, encoding="utf-8") as stream:
                context = json.load(stream)
        policy = codex_policy(context, result["runtime_cwd"])
        result["codex_context"] = json.dumps(policy, separators=(",", ":"))
    return result


def metadata(path):
    result = {}
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            key, sep, value = line.rstrip("\n").partition("=")
            if sep:
                result[key] = value
    return result


def harness_of(meta):
    harness = meta.get("harness")
    if not harness and meta.get("claude_bin") and not meta.get("codex_context"):
        if meta.get("executable") and meta["executable"] != meta["claude_bin"]:
            refuse("contradictory legacy executable metadata")
        return "claude"
    if (
        harness not in ("codex", "claude")
        or (harness == "codex" and meta.get("claude_bin"))
        or (harness == "claude" and meta.get("codex_context"))
    ):
        refuse("unknown/contradictory lane harness metadata")
    if (
        harness == "claude"
        and meta.get("executable")
        and meta.get("claude_bin")
        and meta["executable"] != meta["claude_bin"]
    ):
        refuse("contradictory Claude executable metadata")
    return harness


def saved(path):
    meta = metadata(path)
    harness = harness_of(meta)
    result = {
        k: meta.get(k, "")
        for k in (
            "harness",
            "executable",
            "config_dir",
            "runtime_cwd",
            "permission_mode",
            "bg_ceiling",
            "codex_context",
        )
    }
    result["harness"] = harness
    if "config_env_set" in meta:
        result["config_env_set"] = meta["config_env_set"]
        result["config_env"] = meta.get("config_env", "")
    if not meta.get("harness"):
        result["executable"] = meta["claude_bin"]
        config = os.environ.get("DS_LANE_LEGACY_CLAUDE_CONFIG_DIR")
        if not config or not os.path.isabs(config):
            refuse("legacy Claude resume requires DS_LANE_LEGACY_CLAUDE_CONFIG_DIR and captured init permissionMode")
        result["config_dir"] = config
        inits = [
            e
            for e in records(str(Path(path).with_suffix(".jsonl")))
            if e.get("type") == "system" and e.get("subtype") == "init" and e.get("parent_tool_use_id") is None
        ]
        init = inits[-1] if inits else {}
        sid = init.get("session_id")
        if (
            not isinstance(sid, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", sid)
            or (meta.get("session_id") and meta["session_id"] != sid)
            or not init.get("permissionMode")
            or not init.get("cwd")
        ):
            refuse("legacy Claude recovery requires coherent top-level init session/mode/cwd")
        result["permission_mode"] = init["permissionMode"]
        result["runtime_cwd"] = init["cwd"]
        result["bg_ceiling"] = "0"
    if not result["executable"] or not os.path.isabs(result["executable"]):
        refuse("saved executable is missing/not absolute")
    resolved = executable(result["executable"], harness)
    if meta.get("harness") and resolved != result["executable"]:
        refuse("saved executable path no longer resolves to original runtime")
    result["executable"] = resolved
    if not result["config_dir"] or not result["runtime_cwd"]:
        refuse("saved original config/cwd missing")
    result["config_dir"] = directory(result["config_dir"])
    result["runtime_cwd"] = directory(result["runtime_cwd"])
    if "config_env_set" not in result:
        # Recorded before the caller's variable was saved: those lanes were launched with it set.
        result["config_env_set"], result["config_env"] = "1", result["config_dir"]
    elif result["config_env_set"] not in ("0", "1") or (result["config_env_set"] == "1") != bool(result["config_env"]):
        refuse("saved config environment missing/inconsistent")
    if harness == "claude":
        if result["permission_mode"] not in ("default", "acceptEdits", "plan", "dontAsk", "bypassPermissions", "auto"):
            refuse("saved Claude permission mode missing/unsupported")
        if result["bg_ceiling"] != "default" and not re.fullmatch(r"[0-9]+", result["bg_ceiling"]):
            refuse("saved Claude background ceiling missing/invalid")
    else:
        context = json.loads(result["codex_context"])
        policy = codex_policy(
            {k: context.get(k) for k in ("cwd", "approval_policy", "sandbox_policy")}, result["runtime_cwd"]
        )
        if context != policy:
            refuse("saved Codex context/overrides inconsistent")
    return result


class Lane:
    """One lane's meta and log; the log is read once, and only by answers that need it."""

    def __init__(self, path, meta=None):
        self.meta = metadata(path) if meta is None else meta
        self.harness = harness_of(self.meta)
        self.log = Path(path).with_suffix(".jsonl")
        self.offset = int(self.meta.get("marker_offset", "0"))
        self._values = None
        self._current = None
        # Set when an answer turned on the grace period not having passed yet.
        self.volatile = False

    def _read(self):
        parsed = []
        if self.log.exists():
            with open(self.log, encoding="utf-8") as stream:
                for line in stream:
                    try:
                        value = json.loads(line)
                    except json.JSONDecodeError:
                        value = None
                    parsed.append(value if isinstance(value, dict) else None)
        self._values = [v for v in parsed if v is not None]
        self._current = [v for v in parsed[self.offset :] if v is not None]

    @property
    def values(self):
        if self._values is None:
            self._read()
        return self._values

    @property
    def current(self):
        if self._current is None:
            self._read()
        return self._current

    def text(self, e):
        if self.harness == "codex":
            item = e.get("item", {})
            if not isinstance(item, dict) or not isinstance(item.get("text", ""), str):
                return ""
            return (
                item.get("text", "")
                if e.get("type") == "item.completed" and item.get("type") == "agent_message"
                else ""
            )
        if e.get("type") == "assistant" and e.get("parent_tool_use_id") is None:
            message = e.get("message", {})
            content = message.get("content", []) if isinstance(message, dict) else []
            if not isinstance(content, list):
                return ""
            return "\n".join(
                c["text"]
                for c in content
                if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str)
            )
        return ""

    def is_fatal(self, e):
        return (
            (e.get("type") in ("turn.failed", "error"))
            if self.harness == "codex"
            else (
                e.get("type") == "result"
                and e.get("parent_tool_use_id") is None
                and (e.get("is_error") is True or str(e.get("subtype", "")).startswith("error"))
            )
        )

    @staticmethod
    def top_result(e):
        return e.get("type") == "result" and e.get("parent_tool_use_id") is None

    def stdin_result(self, e):
        # Notification and peer turns' results carry `origin`; only stdin answers lack it.
        return self.top_result(e) and e.get("origin") is None

    def needed(self):
        return max(1, int(self.meta.get("results_needed") or "1"))

    @staticmethod
    def top(e):
        return e.get("parent_tool_use_id") is None

    def init(self, e):
        return self.top(e) and e.get("type") == "system" and e.get("subtype") == "init"

    def activity(self, e):
        return self.init(e) or (self.top(e) and e.get("type") in ("assistant", "user"))

    def turn_start(self, end):
        # One turn can end in several consecutive results; they share it.
        current = self.current
        i = end - 1
        while i >= 0 and not self.activity(current[i]):
            i -= 1
        while i >= 0 and not (self.init(current[i]) or self.top_result(current[i])):
            i -= 1
        return i

    @staticmethod
    def stamp(e):
        value = e.get("timestamp")
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() if isinstance(value, str) else None
        except ValueError:
            return None

    def quiet_after_result(self, events):
        # Idle this long after a result means queued input ran or merged; a merge leaves no trace.
        # Events between turns neither start one nor reset the clock (turn timestamp, else mtime).
        ends = [i for i, e in enumerate(events) if self.top_result(e)]
        if not ends:
            return False
        after = events[ends[-1] + 1 :]
        if any(self.activity(e) for e in after):
            return False
        stamps = [t for t in (self.stamp(e) for e in events[: ends[-1]] if self.top(e)) if t is not None]
        ended_at = max(stamps) if stamps else self.log.stat().st_mtime
        grace = float(os.environ.get("DS_LANE_MIDTURN_GRACE_S") or "300")
        quiet = time.time() - ended_at >= grace
        self.volatile = self.volatile or not quiet
        return quiet

    def limit_text(self, e):
        if self.harness == "codex":
            if e.get("type") == "error":
                return e.get("message") if isinstance(e.get("message"), str) else ""
            error = e.get("error")
            if e.get("type") == "turn.failed" and isinstance(error, dict) and isinstance(error.get("message"), str):
                return error["message"]
            return self.text(e)
        if self.top_result(e):
            return e.get("result") if isinstance(e.get("result"), str) else ""
        return self.text(e)

    def resumed(self, e):
        if self.harness == "codex":
            return e.get("type") in ("thread.started", "turn.started") or str(e.get("type", "")).startswith("item.")
        return self.activity(e)

    def turn_ended(self, i):
        # A limit counts only once its turn is over, so mid-turn text that reads like one does not.
        current = self.current
        if self.harness == "codex":
            return current[i].get("type") in ("error", "turn.failed") or any(
                e.get("type") in ("turn.completed", "turn.failed") for e in current[i + 1 :]
            )
        return any(self.top_result(e) for e in current[i:])

    def api_error(self, e):
        kind = e.get("error") if self.harness == "claude" and e.get("type") == "assistant" and self.top(e) else None
        return kind if isinstance(kind, str) else ""

    def rate_limit_reset(self, e):
        # The message's own rate_limit_info, else the run's latest rate_limit_event if it is a rejection.
        params = e.get("api_error_params")
        info = params.get("rate_limit_info") if isinstance(params, dict) else None
        if not isinstance(info, dict):
            infos = [x.get("rate_limit_info") for x in self.current if x.get("type") == "rate_limit_event"]
            infos = [x for x in infos if isinstance(x, dict) and x.get("status")]
            info = infos[-1] if infos else None
        if isinstance(info, dict) and info.get("status") == "rejected" and isinstance(info.get("resetsAt"), (int, float)):
            return local_time(info["resetsAt"])
        return ""

    def api_limit(self, i, message):
        # Only an error that ended the run counts: its own error result follows it directly.
        current = self.current
        after = current[i + 1] if i + 1 < len(current) else {}
        if not (self.top_result(after) and after.get("is_error") is True):
            return ""
        e, kind, message = current[i], self.api_error(current[i]), message.strip()
        when = ""
        if kind in LIMIT_KINDS:
            reason = LIMIT_KINDS[kind]
            if kind == "rate_limit":
                when = self.rate_limit_reset(e) or reset_text(message)
        elif kind == "authentication_failed" and LOGIN_EXPIRED.match(message):
            reason = "login expired"
        elif kind == "unknown" and e.get("api_error_status") == 400 and SPEND_LIMIT.match(message):
            reason = "API spend limit"
            regain = REGAIN.search(message)
            when = regain.group("at") if regain else ""
        else:
            return ""
        label = "usage-limit" + (" " + reason if reason else "")
        return label + " resets " + when if when else label

    def limited(self):
        # The run's last message decides; any later turn activity means the lane is running again.
        current = self.current
        for i in range(len(current) - 1, -1, -1):
            if self.top_result(current[i]) and i > 0 and self.api_error(current[i - 1]):
                continue  # the result repeats the API-error message just before it
            kind = self.api_error(current[i])
            message = self.limit_text(current[i])
            if kind or message:
                found = self.api_limit(i, message) if kind else usage_limit(message)
                ok = found and self.turn_ended(i) and not any(self.resumed(e) for e in current[i + 1 :])
                return found if ok else ""
        return ""

    def budget(self):
        # The CLI's --max-budget-usd ends a turn with this result and answers later input the same way.
        current = self.current
        ends = [i for i, e in enumerate(current) if self.top_result(e)]
        if not ends or current[ends[-1]].get("subtype") != "error_max_budget_usd":
            return ""
        if any(self.resumed(e) for e in current[ends[-1] + 1 :]):
            return ""
        return "budget " + dollars(current[ends[-1]].get("total_cost_usd")) + "/" + dollars(self.meta.get("max_budget_usd"))

    def stopped(self):
        return self.limited() or self.budget()

    def spent(self):
        # total_cost_usd is the session's running total, carried across resume.
        costs = [e.get("total_cost_usd") for e in self.values if self.top_result(e)]
        costs = [c for c in costs if isinstance(c, (int, float))]
        return costs[-1] if costs else None

    def fatal(self):
        return any(self.is_fatal(e) for e in self.current)

    def pending(self):
        # Both counts come from one read.
        data = self.log.read_bytes() if self.log.exists() else b""
        complete = data.split(b"\n")[:-1]
        events_since = []
        for line in complete[self.offset :]:
            try:
                value = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if isinstance(value, dict):
                events_since.append(value)
        answered = sum(1 for e in events_since if self.stdin_result(e))
        needed = self.needed()
        pending = 0 if answered >= needed or self.quiet_after_result(events_since) else needed - answered
        return pending, len(complete)

    def marker(self):
        current = self.current
        explicit_end = self.meta.get("status") in ("stopped", "closed")
        if not explicit_end and self.stopped():
            return "blocked"
        if self.fatal():
            return ""
        marker, marker_at = "", -1
        for index, e in enumerate(current):
            for line in self.text(e).splitlines():
                line = line.lstrip(" \t*#>`")
                if line.startswith("LANE-DONE"):
                    marker, marker_at = "done", index
                elif line.startswith("LANE-BLOCKED"):
                    marker, marker_at = "blocked", index
        if marker and self.harness == "claude":
            ended = any(self.top_result(e) for e in current[marker_at + 1 :])
            answers = [i for i, e in enumerate(current) if self.stdin_result(e)]
            if len(answers) >= self.needed():
                anchor = answers[self.needed() - 1]
                settled = ended and marker_at > self.turn_start(anchor)
            else:
                settled = ended and self.quiet_after_result(current)
            if not settled:
                marker = ""
        return marker

    def session(self):
        harness = self.harness
        sessions = [
            e.get("thread_id") if harness == "codex" else e.get("session_id")
            for e in self.values
            if (
                e.get("type") == "thread.started"
                if harness == "codex"
                else e.get("type") == "system" and e.get("subtype") == "init" and e.get("parent_tool_use_id") is None
            )
        ]
        return sessions[-1] if sessions and isinstance(sessions[-1], str) else ""

    def texts(self):
        return [t for t in (self.text(e) for e in self.values) if t]

    def result(self):
        harness = self.harness
        terminal = [
            e
            for e in self.values
            if e.get("type") in (("turn.completed", "turn.failed", "error") if harness == "codex" else ("result",))
            and (harness == "codex" or e.get("parent_tool_use_id") is None)
        ]
        return terminal[-1] if terminal else None


def events(path, mode):
    if mode in CACHED_EVENTS:
        row = cached_summary(Path(path), summary_key(Path(path))[0])
        if row is not None:
            value = row[CACHED_EVENTS[mode]]
            if value or mode == "fatal":
                print(value)
            return
    lane = Lane(path)
    if mode == "fatal":
        print("1" if lane.fatal() else "0")
    elif mode == "pending":
        print(*lane.pending())
    elif mode == "limit":
        found = lane.stopped()
        if found:
            print(found)
    elif mode == "marker":
        marker = lane.marker()
        if marker:
            print(marker)
    elif mode == "session":
        session = lane.session()
        if session:
            print(session)
    elif mode == "texts":
        for text in lane.texts():
            print(json.dumps(text))
    elif mode == "result":
        result = lane.result()
        if result is not None:
            print(json.dumps(result))
    elif mode == "harness":
        print(lane.harness)


# Bump when a row's fields or their meaning change, so rows cached by an older version miss.
SUMMARY_VERSION = 2
SUMMARY_META = ("pid", "status", "start_epoch", "end_epoch", "session_id")
# The events modes a cached row answers, and the row field holding each.
CACHED_EVENTS = {"fatal": "fatal", "marker": "marker", "limit": "limit", "session": "session_id"}


def summary_key(meta_path):
    # Keyed on meta values rather than the meta file's mtime, so a rewrite that changes nothing (the
    # exited write list repeats on a dead fatal lane) still hits.
    try:
        # Stat before reading, so a row is never stored under a key newer than the data it read.
        stat = meta_path.with_suffix(".jsonl").stat()
        log_key = [stat.st_size, stat.st_mtime_ns]
    except FileNotFoundError:
        log_key = None
    meta = metadata(meta_path)
    key = [SUMMARY_VERSION, log_key, sorted(meta.items()), os.environ.get("DS_LANE_MIDTURN_GRACE_S") or ""]
    return json.loads(json.dumps(key)), meta


def cached_summary(meta_path, key):
    # Only a lane with no .pid file uses the cache.
    if meta_path.with_suffix(".pid").exists():
        return None
    try:
        cached = json.loads(meta_path.with_suffix(".summary").read_text(encoding="utf-8"))
        return cached["row"] if cached.get("key") == key else None
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None


def summary(run_dir, name):
    meta_path = Path(run_dir) / (name + ".meta")
    cacheable = not meta_path.with_suffix(".pid").exists()
    key, meta = summary_key(meta_path)
    row = cached_summary(meta_path, key)
    if row is not None:
        return row
    lane = Lane(meta_path, meta)
    texts = lane.texts()
    session = lane.session()
    if "\n" in session or "\r" in session:
        refuse("metadata value contains a newline")
    row = {
        "name": name,
        "harness": lane.harness,
        "session_id": session,
        "fatal": "1" if lane.fatal() else "0",
        "marker": lane.marker(),
        "limit": lane.stopped(),
        "last_text": re.sub(r"[\r\n]+", " ", texts[-1])[:150] if texts else "",
    }
    row.update({"meta_" + k: meta.get(k, "") for k in SUMMARY_META})
    # A marker still inside its grace period can change with no write to either file.
    if cacheable and not lane.volatile:
        cache = meta_path.with_suffix(".summary")
        tmp = cache.with_name(cache.name + "." + str(os.getpid()))
        try:
            tmp.write_text(json.dumps({"key": key, "row": row}), encoding="utf-8")
            os.replace(tmp, cache)
        except OSError:
            pass
    return row


def summaries(run_dir, *names):
    for name in names:
        try:
            row = summary(run_dir, name)
        except (ValueError, OSError, TypeError, KeyError) as error:
            row = {"name": name, "error": str(error).replace("\n", " ").replace("\r", " ")}
        print(json.dumps(row))


def budget_left(path, ceiling):
    # The CLI's --max-budget-usd counts only the spend since its own process started, so the lane
    # passes what is left of its ceiling after every earlier run.
    spent = Lane(path).spent() or 0
    print(format(max(float(ceiling) - spent, 0), ".6f"))


def over_budget(path, ceiling):
    spent = Lane(path).spent()
    if spent is not None and float(ceiling) - spent < 0.000001:
        print("budget " + dollars(spent) + "/" + dollars(ceiling))


# The pre-check reads at most this much of each log, newest first, and at most this many logs.
# Sized from a busy run dir, where most logs hold an event within 8 MB of the end; a log whose newest
# event lies deeper is skipped and an older log decides, so "newest" is approximate.
RATE_LIMIT_WINDOW = 8 << 20
RATE_LIMIT_LOGS = 8
# Windows that bind every model on the account; any other rejected window (e.g. the model-scoped
# seven_day_overage_included) leaves other models usable, so it does not refuse a launch.
ACCOUNT_WINDOWS = ("five_hour", "seven_day")


def last_rate_limit(log):
    with open(log, "rb") as stream:
        end = stream.seek(0, os.SEEK_END)
        floor = max(0, end - RATE_LIMIT_WINDOW)
        carry = b""
        while end > floor:
            start = max(floor, end - (1 << 20))
            stream.seek(start)
            lines = (stream.read(end - start) + carry).split(b"\n")
            carry = lines.pop(0) if start > 0 else b""  # a line cut by the window is dropped
            for line in reversed(lines):
                if b"rate_limit_event" not in line:
                    continue
                try:
                    e = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                info = e.get("rate_limit_info") if isinstance(e, dict) and e.get("type") == "rate_limit_event" else None
                if isinstance(info, dict) and info.get("status"):
                    return info
            end = start
    return None


def rate_limited(run_dir, config):
    # The newest rate_limit_event among this config dir's lane logs, newest log first.
    logs = []
    for meta in Path(run_dir).glob("*.meta"):
        try:
            if metadata(meta).get("config_dir") == config:
                log = meta.with_suffix(".jsonl")
                logs.append((log.stat().st_mtime, str(log)))
        except (OSError, UnicodeDecodeError):
            continue
    for _, log in sorted(logs, reverse=True)[:RATE_LIMIT_LOGS]:
        info = last_rate_limit(log)
        if info is None:
            continue
        windows = info.get("unifiedWindows")
        if isinstance(windows, dict):
            candidates = [(w, windows[w]) for w in ACCOUNT_WINDOWS if isinstance(windows.get(w), dict)]
        else:
            candidates = [(info.get("rateLimitType"), info)] if info.get("rateLimitType") in ACCOUNT_WINDOWS else []
        rejected = [
            (window["resetsAt"], name) for name, window in candidates
            if window.get("status") == "rejected" and isinstance(window.get("resetsAt"), (int, float)) and window["resetsAt"] > time.time()
        ]
        if rejected:
            reset, name = max(rejected)
            print(local_time(reset) + " (" + name + ")")
        return


def owns(path, pid):
    meta = metadata(path)
    harness = harness_of(meta)
    binary = meta.get("executable") or meta.get("claude_bin")
    if not binary or not pid.isdigit() or meta.get("pid") != pid or not meta.get("pid_start"):
        return False
    try:
        os.kill(int(pid), 0)
        start = subprocess.check_output(["ps", "-p", pid, "-o", "lstart="], text=True)
        if re.sub(" +", " ", start).rstrip("\n") != meta["pid_start"]:
            return False
        args = subprocess.check_output(["ps", "-p", pid, "-o", "args="], text=True).strip()
        suffix = " exec" if harness == "codex" else " -p"
        shape = binary + suffix
        if args.startswith(shape + " ") or args == shape:
            return True
        with open(binary, "rb") as stream:
            shebang = stream.readline(4096).decode().strip()
        if not shebang.startswith("#!"):
            return False
        interpreter = shlex.split(shebang[2:])
        if not interpreter:
            return False
        if Path(interpreter[0]).name == "env":
            interpreter = interpreter[1:]
        if not interpreter or interpreter[0].startswith("-"):
            return False
        resolved = shutil.which(interpreter[0]) or interpreter[0]
        prefixes = {interpreter[0], resolved, str(Path(resolved).resolve()), Path(interpreter[0]).name}
        # Framework Python re-execs its app binary on macOS.
        physical = Path(resolved).resolve()
        app = physical.parent.parent / "Resources/Python.app/Contents/MacOS/Python"
        if physical.name.startswith("python") and "Python.framework" in physical.parts and app.is_file():
            prefixes.add(str(app.resolve()))
        extra = " ".join(interpreter[1:])
        return any(args.startswith(p + (" " + extra if extra else "") + " " + shape + " ") for p in prefixes)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return False


def main():
    command, *args = sys.argv[1:]
    if command == "identity":
        print(selection()[0])
    elif command in ("resolve", "saved"):
        result = resolve() if command == "resolve" else saved(args[0])
        if any("\n" in str(v) or "\r" in str(v) for v in result.values()):
            refuse("runtime metadata contains a newline")
        print(json.dumps(result, separators=(",", ":")))
    elif command == "events":
        events(*args)
    elif command == "summaries":
        summaries(*args)
    elif command == "over-budget":
        over_budget(*args)
    elif command == "budget-left":
        budget_left(*args)
    elif command == "rate-limited":
        rate_limited(*args)
    elif command == "owns":
        sys.exit(0 if owns(*args) else 1)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, TypeError, KeyError) as error:
        print("ds-lane: " + str(error), file=sys.stderr)
        sys.exit(1)
