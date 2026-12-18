"""Share the validated Codex decision between prompt guidance, launches and patches."""

import json
import os
import select
import subprocess
import sys
from pathlib import Path

READ_ONLY = {
    "adr-drift-detector", "architect", "debugger", "dependency-auditor",
    "goal-condition-evaluator", "investigator", "orchestration-planner",
    "perf-analyst", "security-auditor", "skeptic",
}
PROJECT_CAPTURE = {"learnings-agent", "learning-extractor", "wrap-ticket"}


def installation():
    profile = Path(os.getenv("AGENTIC_CONFIG_DIR") or os.getenv("CODEX_HOME") or Path.home() / ".codex")
    agents = (profile / "agents").resolve(strict=True)
    source = agents.parents[1]
    snapshot = Path(__file__).resolve().parents[2]
    if snapshot != source:
        metadata = json.loads((snapshot / ".snapshot-meta.json").read_bytes())
        if metadata["source_repo_dir"] != str(source):
            raise ValueError("hook snapshot belongs to a different installation")
    if agents != source / ".codex/agents" or not (source / "content/SKILL.md").is_file():
        raise ValueError("cannot locate the installed DinoStack repository")
    return source / "bin"


def guidance(status, raw, cwd):
    print(f"DinoStack config={status['config_path']} mode={status['mode']} marker={status['marker']} "
          f"active=yes profile={status['profile']}", flush=True)
    print("""BEFORE ANY ACTION: classify risk first.
- Examples and questions do not authorize changes. Preserve architecture unless the operator approves a change.
- Verify applicable durable corrections before briefing an isolated engineer. Elevated work requires independent Skeptic review.
- The conductor handles required planning, review and prepare-worker. Stop on failure. Never share a writer checkout.
- A worker spawn message must begin with prepare-worker's two-line message_prefix, unchanged.
- Delegate shippable edits. Use apply_patch inside the assigned checkout. Reserve the shell for builds, tests and inspection.
- Keep the agreed goal through side tasks. Respect pauses. Report evidence or a specific blocker for each outcome.
- Low-risk reads, diagnostics and synthesis may proceed directly. When in doubt, classify Elevated.""", flush=True)
    if status["skill_auto_load"]:
        script = Path(__file__).with_name("skill-auto-load-check.sh")
        if script.resolve(strict=True) not in {script, script.parents[2] / "hooks/skill-auto-load-check.sh"}:
            raise ValueError("invalid snapshot skill hook")
        subprocess.run(["bash", script], cwd=cwd, input=raw, check=True,
                       env=dict(os.environ, AE_ADAPTER="codex"))


def check_tool(event, raw, status, helpers):
    # Isolated Python excludes the script directory. Load only this snapshot's sibling hooks.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    name = event["tool_name"]
    phase = event["hook_event_name"]
    if name == "apply_patch" and phase == "PreToolUse":
        import write_guard
        write_guard.check(event, status, helpers, READ_ONLY, PROJECT_CAPTURE)
        return
    if name not in ("spawn_agent", "collaborationspawn_agent", "Agent"):
        raise ValueError("unsupported worker tool")
    if phase == "PreToolUse":
        import spawn_guard
        spawn_guard.check(event, status, helpers)
        operation = "claim-worker"
    elif phase == "PostToolUse":
        operation = "bind-worker"
    else:
        raise ValueError("unsupported worker event")
    role = event["tool_input"].get("agent_type")
    if role not in READ_ONLY and role not in PROJECT_CAPTURE:
        try:
            result = subprocess.run([helpers / "ds-codex-dispatch", operation], cwd=event["cwd"], input=raw,
                                    stdout=subprocess.DEVNULL, timeout=10)
        except subprocess.TimeoutExpired:
            raise ValueError(f"ds-codex-dispatch {operation} timed out") from None
        if result.returncode:
            raise ValueError(f"ds-codex-dispatch {operation} returned exit status {result.returncode}")


def main():
    tool = sys.argv[1] == "tool"
    if tool:
        raw = sys.stdin.buffer.read()
        event = json.loads(raw)
        cwd = event["cwd"]
    else:
        # Keep the shared prompt filter's bounded, unknown-prompt behavior.
        raw = os.read(0, 65536) if select.select([sys.stdin], [], [], 1)[0] else b""
        try:
            event = json.loads(raw)
        except (ValueError, UnicodeError):
            event = {}
        cwd = event.get("cwd", os.getcwd()) if isinstance(event, dict) else os.getcwd()
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        raise ValueError("expected an absolute hook cwd")
    helpers = installation()
    result = subprocess.run([helpers / "ds-status", "--codex", "--json"], cwd=cwd,
                            stdout=subprocess.PIPE, check=True, timeout=5)
    status = json.loads(result.stdout)
    if status["active"] is False:
        return
    if status["active"] is not True:
        raise ValueError("unresolved activation")
    if tool:
        check_tool(event, raw, status, helpers)
    else:
        guidance(status, raw, cwd)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        print(f"DinoStack {sys.argv[1]} check failed: {exc}", file=sys.stderr)
        sys.exit(2 if sys.argv[1] == "tool" else 0)
