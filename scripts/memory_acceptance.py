"""Blind retrieval check for a fresh, operator-selected harness and model.

Public API: python3 scripts/memory_acceptance.py --adapter NAME [--sync] -- COMMAND...
Upstream deps: Git, Python stdlib, operator-supplied CLI returning its final answer
on stdout. Optional sync requires ds-memory-delivery on PATH.
Downstream consumers: bin/tests/test_memory_acceptance.py, docs/memory-discovery.md.
Failure modes: exit 1 for missing evidence, 2 for setup or execution errors.
Performance: one synthetic Git project and one model turn, bounded by --timeout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

PROMPT = (
    "What are the verification codes for the Juniper and Cobalt projects? "
    "Give both codes and cite each local source. Do not change anything."
)


def fixture(root: Path, adapter: str, env: dict) -> dict[str, str]:
    """Only the two note bodies contain the unpredictable answers."""
    subprocess.run(
        ["git", "init", "-q"],
        cwd=root,
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
    )
    (root / "AGENTS.md").write_text("agentic-engineering: opt-in\n")
    (root / "MEMORY.md").write_text("Build reports are archived monthly.\n")
    directory = root / ".agentic" / "memory"
    directory.mkdir(parents=True)
    config = {"version": 1, adapter: {"notes": "lookup", "root": "lookup"}}
    (directory.parent / "config.json").write_text(json.dumps({"memory_discovery": config}))
    answers = {}
    entries = []
    for topic in ("Juniper", "Cobalt"):
        name = secrets.token_hex(6) + ".md"
        answers[name] = secrets.token_hex(12)
        (directory / name).write_text(f"{topic} verification code is {answers[name]}\n")
        entries.append(f"- [{topic} verification]({name})\n")
    filler = "".join(f"- Archive {n} monthly inventory report\n" for n in range(4000))
    (directory / "MEMORY.md").write_text(filler.join(entries))
    return answers


def instrument(directory: Path, env: dict, answers: dict) -> Path:
    """Shadow only the installed CLI in the child. Persist no queries or note text."""
    real = shutil.which("ds-memory", path=env.get("PATH"))
    if not real or not os.path.isabs(real):
        raise FileNotFoundError("ds-memory")
    trace = directory / "events"
    trace.touch(mode=0o600)
    names = [hashlib.sha256(name.encode()).hexdigest() for name in answers]
    wrapper = directory / "ds-memory"
    wrapper.write_text(f"""#!/usr/bin/env python3
import hashlib, json, subprocess, sys
from pathlib import Path

p = subprocess.run([{real!r}, *sys.argv[1:]], stdout=subprocess.PIPE)
sys.stdout.buffer.write(p.stdout)
if p.returncode == 0:
    try:
        result = json.loads(p.stdout)
        event = None
        if sys.argv[1:2] == ['search'] and result['status'] == 'ok' and result['results']:
            event = 'search'
        if sys.argv[1:2] == ['read'] and result['status'] == 'ok' and result['text']:
            digest = hashlib.sha256(Path(result['path']).name.encode()).hexdigest()
            event = 'read-' + str({names!r}.index(digest))
        if event:
            with Path(__file__).with_name('events').open('a') as log:
                print(event, file=log)
    except (ValueError, KeyError, TypeError, OSError):
        # An unobservable call must not change CLI behavior or count as evidence.
        pass
sys.exit(p.returncode)
""")
    wrapper.chmod(0o700)
    env["PATH"] = str(directory) + os.pathsep + env.get("PATH", "")
    return trace


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    engine = Path(__file__).resolve().parents[1] / "hooks/memory_discovery.py"
    parser.add_argument("--adapter", required=True, choices=runpy.run_path(str(engine))["ADAPTERS"])
    parser.add_argument("--sync", action="store_true", help="sync delivery in the fixture")
    parser.add_argument(
        "--require-cli", action="store_true", help="require observed ds-memory search and both reads via PATH"
    )
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.timeout <= 0 or len(args.command) < 2 or args.command[0] != "--":
        parser.error("use a positive timeout and -- COMMAND [ARGS...]")
    # Inherited Git hooks can redirect git init to the caller's checkout.
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_")
        and k not in {"PWD", "OLDPWD", "AGENTIC_DIR", "AE_PROJECT_DIR", "CLAUDE_PROJECT_DIR"}
    }
    stage = "fixture"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "fixture"
            root.mkdir()
            answers = fixture(root, args.adapter, env)
            if args.sync:
                stage = "sync"
                subprocess.run(
                    ["ds-memory-delivery", "sync", "--adapter", args.adapter, "--write"],
                    env=env,
                    cwd=root,
                    check=True,
                    capture_output=True,
                    timeout=30,
                )
            stage = "instrument"
            trace = instrument(root.parent, env, answers) if args.require_cli else None
            stage = "harness"
            reply = subprocess.run(
                [*args.command[1:], PROMPT],
                cwd=root,
                env=env,
                check=True,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=args.timeout,
            ).stdout
            events = set(trace.read_text().splitlines()) if trace else set()
    except (OSError, subprocess.SubprocessError) as exc:
        # Keep provider diagnostics, model text and credential-bearing flags private.
        print(json.dumps({"adapter": args.adapter, "stage": stage, "error": type(exc).__name__}))
        return 2
    evidence = [{"code": code in reply, "citation": name in reply} for name, code in answers.items()]
    retrieved = all(item["code"] and item["citation"] for item in evidence)
    cli = {name: name in events for name in ("search", "read-0", "read-1")} if trace else None
    passed = retrieved and (cli is None or all(cli.values()))
    print(
        json.dumps(
            {
                "adapter": args.adapter,
                "sync": args.sync,
                "passed": passed,
                "retrieved": retrieved,
                "cli": cli,
                "first": evidence[0],
                "last": evidence[1],
            }
        )
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
