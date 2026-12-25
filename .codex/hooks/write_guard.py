"""Limit native Codex patches to conductor exemptions or a bound worker's checkout or documents."""

import importlib.util
import os
import re
import runpy
from contextlib import nullcontext
from pathlib import Path

# A literal, so this worker stays refused when the shared library cannot load.
CROSS_REPO_ROLE = "cross-repo-engineer"
CAPTURE_PATHS = {
    "learning-extractor": {".agentic/learnings.md"},
    "learnings-agent": {".agentic/learnings.md", "MEMORY.md", ".agentic/memory-capture-inbox.md"},
    "wrap-ticket": {"MEMORY.md", ".agentic/memory-capture-inbox.md", ".agentic/_wrap.md"},
}


def is_cross_repo_role(value):
    return isinstance(value, str) and re.sub(r"[\W_]", "", value).casefold() == CROSS_REPO_ROLE.replace("-", "")


def patch_names(event):
    command = event["tool_input"]["command"]
    if not isinstance(command, str) or event.get("tool_target_is_remote"):
        raise ValueError("expected a local apply_patch command")
    lines = command.replace("\r\n", "\n").strip("\n").split("\n")
    if lines[:1] != ["*** Begin Patch"] or lines[-1:] != ["*** End Patch"]:
        raise ValueError("malformed patch envelope")
    names = []
    previous = None
    for line in lines[1:-1]:
        header = re.fullmatch(r"\*\*\* (Add File|Delete File|Update File|Move to): ([^\x00-\x1f\x7f]+)", line)
        if header:
            action, name = header.groups()
            if action == "Move to" and previous != "Update File":
                raise ValueError("move without source")
            names.append(name)
            previous = action
        elif not names or (line.lstrip().startswith("***") and line != "*** End of File"):
            raise ValueError("unrecognized patch header")
        else:
            previous = None
    if not names:
        raise ValueError("patch has no file targets")
    return names


def loose_names(event):
    """Read file names as leniently as Codex. Patch text that only looks like a header adds a check, not a refusal."""
    headers = (re.match(r"\s*\*\*\* (?:Add File|Delete File|Update File|Move to): (.*)", line, re.S)
               for line in event["tool_input"]["command"].split("\n"))
    # Codex keeps spaces before a name and drops white space after it.
    names = [header[1].rstrip(" \t\v\f\r") for header in headers if header]
    if any(re.search(r"[\x00-\x1f\x7f]", name) for name in names):
        raise ValueError("Codex drops some control characters from a name")
    return [name.rstrip() for name in names]


def targets(event):
    paths = set()
    for name in patch_names(event):
        path = Path(event["cwd"]) / name
        if name.strip() != name or ".." in path.parts or not path.is_absolute():
            raise ValueError("ambiguous patch path")
        # Checking only the resolved name misses a delete or move of the symlink itself.
        if path.resolve() != path or (path.is_file() and path.stat().st_nlink > 1):
            raise ValueError(f"ambiguous patch alias {path}")
        paths.add(path)
    return paths


def load_reservations(deadline):
    path = Path(__file__).resolve().parents[2] / "hooks/lib/worker_reservation.py"
    spec = importlib.util.spec_from_file_location("worker_reservation", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if deadline is not None:
        module.set_deadline(deadline)
    return module


def refuse_late():
    os.write(2, b"DinoStack tool check failed: checking this patch took too long. Use fewer files or shorter paths.\n")
    os._exit(2)


def check_cross_repo(event, deadline=None):
    try:
        shared = load_reservations(deadline)
        with shared.time_limit(refuse_late):
            checkout = shared.worker_checkout(shared.codex_caller(event, CROSS_REPO_ROLE))
            shared.check_worker_targets(checkout, map(str, targets(event)))
    except Exception as exc:
        detail = str(exc) if isinstance(exc, ValueError) else f"the reservation check failed ({type(exc).__name__})"
        raise ValueError(f"{CROSS_REPO_ROLE} patch refused: {detail}. Report to the conductor.") from None


def load_if_reserved(deadline):
    """Return the shared library while any worktree is reserved. An unusable library or store counts as none."""
    try:
        shared = load_reservations(deadline)
    except Exception:
        return None
    try:
        return shared if shared.any_reserved() else None
    except shared.Unreadable:
        return None


def check_reservations(shared, event, child):
    """Return whether the patch stays in this child's own checkout or documents. Raise if a reservation forbids it."""
    caller = shared.codex_caller(event)
    if child:
        try:
            documents = shared.worker_documents(caller)
            checkout = None if documents else shared.worker_checkout(caller)
        except (shared.Unknown, shared.Unreadable):
            pass
        else:
            if documents:
                shared.check_documents(documents[0], map(str, targets(event)), documents[1])
                return True
            shared.check_worker_targets(checkout, map(str, targets(event)))
            return True
    if event.get("tool_target_is_remote"):  # It cannot reach a worktree on this machine.
        return False
    try:
        joined = [os.path.join(event["cwd"], name) for name in loose_names(event)]
        # Codex may collapse ".." before following links, so check both readings.
        paths = joined + [os.path.normpath(path) for path in joined]
        if not shared.reserved_by_other(caller, paths):
            return False
    except Exception:
        raise ValueError(shared.UNCHECKABLE) from None
    reason = "this checkout is reserved for another worker"
    if child:
        reason += "; report to the conductor"
    else:
        try:
            reason += "\n" + shared.conductor_hint(paths)
        except Exception:
            pass
    raise ValueError(reason)


def decision_path(project, relative):
    instructions = project / "AGENTS.md"
    if instructions.is_file():
        declared = re.search(
            r"(?im)^\s*(?:[-*+] +)?(?:decisions are (?:recorded|logged|stored) in|decision[-_ ]log(?: path)?:)"
            r"\s+[`]?([.\w/-]+\.md)\b", instructions.read_text()
        )
        if declared:
            candidate = Path(declared[1])
            if (candidate.is_absolute() or ".." in candidate.parts or candidate.name.casefold() == "agents.md"
                    or candidate.parts[0].casefold() in {".git", ".claude", ".agentic"}):
                raise ValueError("invalid project decision log")
            return relative == candidate.as_posix()
    for candidate in ("decisions.md", "docs/decisions.md"):
        if (project / candidate).is_file():
            return relative == candidate
    adr = project / "docs/adr"
    if adr.is_dir():
        numbers = [int(m[1]) for p in adr.iterdir() if (m := re.match(r"(\d+)-.*\.md$", p.name))]
        prefix = f"docs/adr/{max(numbers, default=0) + 1:03d}-"
        return bool(re.fullmatch(prefix + r"[a-z0-9]+(?:-[a-z0-9]+)*\.md", relative))
    return relative == "decisions.md"


def check(event, status, read_only, project_capture, deadline=None):
    child = "agent_id" in event or "agent_type" in event
    shared = load_if_reserved(deadline)
    with shared.time_limit(refuse_late) if shared else nullcontext():
        linked = bool(shared) and check_reservations(shared, event, child)
        if status["active"]:
            check_project(event, status, read_only, project_capture, child, linked)


def check_project(event, status, read_only, project_capture, child, linked):
    role = event.get("agent_type")
    paths = targets(event)
    project = Path(status["project_dir"]).resolve(strict=True)
    if child:
        if not event.get("agent_id") or not role or role in read_only or role == "qa-engineer":
            raise ValueError("read-only or unidentified agent cannot patch files")
        if role in project_capture:
            extra = {path.relative_to(project).as_posix() for path in paths} - CAPTURE_PATHS[role]
            if extra and not (role == "wrap-ticket" and len(extra) == 1 and decision_path(project, extra.pop())):
                raise ValueError(f"{role} cannot edit the requested project files")
            return
        if not linked:
            raise ValueError("no active reservation bound to this Codex worker")
        return

    classifier = runpy.run_path(str(Path(__file__).resolve().parents[2] / "hooks/enforce-shippable-edit.py"))
    for path in paths:
        if project not in path.parents:
            # A case-insensitive root alias can also hide a target that does not exist yet.
            if len(path.parts) > len(project.parts):
                prefix = Path(*path.parts[:len(project.parts)])
                if prefix.exists() and prefix.samefile(project):
                    raise ValueError("ambiguous project root alias")
            continue
        parts = path.relative_to(project).parts
        if tuple(p.casefold() for p in parts[:2]) in {(".agentic", "worktrees"), (".claude", "worktrees")}:
            raise ValueError("conductor cannot patch a worker checkout")
        if (parts[0] == ".agentic" or parts[:2] == ("docs", "planning")
                or path.name in classifier["INSTRUCTION_LAYER_BASENAMES"]
                or classifier["_is_ignored_untracked"](str(path), str(project))):
            continue
        raise ValueError(f"delegate shippable edit {path} to an isolated engineer; "
                         "for document work, reserve a worker with prepare-worker --document")
