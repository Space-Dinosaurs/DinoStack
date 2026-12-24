#!/usr/bin/env python3
"""Verbatim copy of bin/ds-tracker main()'s argparse construction before
Fibery support, with no-op handlers. test_agentic_tracker.py runs it and the
live binary in the same interpreter and compares stdout, stderr and exit, so
the Jira/Linear parser output stays byte-identical.
"""

from __future__ import annotations

import argparse
import sys


def _noop(_args: argparse.Namespace) -> int:
    return 0


cmd_init = cmd_show = cmd_set = cmd_resolve = cmd_path = _noop


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        prog="ds-tracker",
        description="Manage the project-local .agentic/tracker.yml overlay.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Create the overlay file")
    p_init.add_argument("--tracker", choices=["jira", "linear"], required=True)
    p_init.add_argument("--prefix", required=True)
    p_init.add_argument("--base-url", default=None)
    p_init.add_argument("--workspace", default=None)
    p_init.add_argument("--qa-assignee", default=None)
    p_init.add_argument("--force", action="store_true")
    p_init.add_argument("--force-unignored", action="store_true")
    p_init.set_defaults(func=cmd_init)

    p_show = sub.add_parser("show", help="Print overlay or effective (resolved) config")
    p_show.add_argument("--scope", choices=["project", "effective"], default="project")
    p_show.set_defaults(func=cmd_show)

    p_set = sub.add_parser("set", help="Set a single allowlisted key")
    p_set.add_argument("key")
    p_set.add_argument("value")
    p_set.add_argument("--force-unignored", action="store_true")
    p_set.set_defaults(func=cmd_set)

    p_resolve = sub.add_parser("resolve", help="Resolve TRACKER via the merge chain")
    p_resolve.add_argument("--json", action="store_true")
    p_resolve.add_argument("--project-root", default=None)
    p_resolve.set_defaults(func=cmd_resolve)

    p_path = sub.add_parser("path", help="Print the overlay path for cwd")
    p_path.set_defaults(func=cmd_path)

    args = p.parse_args(argv[1:])
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
