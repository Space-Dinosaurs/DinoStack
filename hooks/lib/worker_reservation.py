"""
Purpose: Reserve one prepared Git worktree, or named documents in the project
         folder, for one approved worker, and answer which caller may write
         where. Holds the per-user reservation store, its states and rules,
         and the evidence, base and checkout checks shared with
         bin/ds-codex-dispatch. Adapters only translate their events.
         Retire it when harnesses provide cross-repository isolated launches
         with write limits.

Public API: prepare, claim, bind, release, worker_checkout, worker_documents,
            check_worker_targets, check_documents and reserved_by_other.
            Refusals raise Refused; a store that cannot be trusted or read
            raises Unreadable, and a reservation that does not exist raises
            Unknown.
            Supporting: launcher, claude_caller, codex_caller and guard_caller
            build identities, check_message matches a launch message to its
            reservation, check_claimed matches a launch result to its claim,
            conductor_hint names the release command, any_reserved tells
            whether there is anything to protect, set_deadline bounds one hook
            run, and time_limit refuses a call whose check outlasts it.
            resolve_project and resolve_base_branch also serve
            bin/ds-codex-dispatch.

Upstream deps: Python 3.9+ stdlib, git, ps on OpenCode, and the DinoStack checkout's
               bin/ds-status. A hooks snapshot finds that checkout through
               .snapshot-meta.json. base_branch_declaration.py beside this file.
               ~/.agentic/workers/reservations.sqlite3 (directory 0700, file 0600).

Downstream consumers: bin/ds-worker, bin/ds-codex-dispatch,
                      hooks/enforce-worktree-isolation-spawn.py,
                      hooks/enforce-worktree-write.py,
                      hooks/enforce-worktree-read.py,
                      hooks/worker-guard.py,
                      .codex/hooks/write_guard.py.

Failure modes: messages never carry a dispatch ID, except prepare's
               already-reserved refusal and conductor_hint, which only the
               conductor sees. An unknown store version is refused, never
               recreated. Any process of the same user can edit the store.

Performance: one SQLite read per lookup; a worker's own write adds five Git calls.
"""

from __future__ import annotations

import errno
import hashlib
import importlib.util
import json
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import threading
import time
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Callable, NamedTuple, Optional

SCHEMA = 1
GUARDED = {"claude", "codex"}
# These harnesses have no installed-hook check: prepare asks for proof that this chat loaded its guard.
LIVE_GUARDED = {"opencode"}
DOCUMENT_SUFFIXES = {".md", ".markdown", ".txt", ".rst", ".adoc", ".org", ".tex", ".csv"}
# The first part of the name, so AGENTS.override.md and CLAUDE.local.md count. Plugins load the folders at their root.
INSTRUCTION_NAMES = {"agents", "claude", "gemini", "memory", "skill"}
INSTRUCTION_FOLDERS = {"agents", "commands", "output-styles", "prompts", "skills"}
CROSS_REPO_ROLE = "cross-repo-engineer"
HARNESSES = ("claude", "codex", "gemini", "cursor", "kimi", "opencode", "copilot", "pi", "omp", "hermes", "openclaw")
SESSION_VARIABLES = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID",
                     "opencode": "DINOSTACK_OPENCODE_SESSION"}
GIT_OVERRIDES = ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
TIME_LIMIT = "the worker check reached its time limit"
UNCHECKABLE = "A file path in this call cannot be checked while a worktree is reserved"
MAX_LINKS = 40  # Linux follows 40 links in one path, macOS 32
# Leaves a margin inside the deadline of one hook run: 3 seconds on Claude Code, 15 on Codex and OpenCode.
CLAIM_RECHECK_SECONDS = {"claude": 2, "codex": 10, "opencode": 10}

_deadline: Optional[float] = None


class Refused(ValueError):
    pass


class Unreadable(Refused):
    pass


class Unknown(Refused):
    pass


class Caller(NamedTuple):
    harness: str
    session: Optional[str]
    profile: Optional[str]
    agent: Optional[str]  # None means the conductor
    role: Optional[str]
    cwd: Optional[str]


def set_deadline(at: float) -> None:
    """Bound every later lock wait, Git call and helper by one time.monotonic() value."""
    global _deadline
    _deadline = at


@contextmanager
def time_limit(refuse: Callable[[], None], seconds: float = float("inf")):
    """Call refuse if the block outlasts seconds or the deadline, because a harness may allow a call once it kills its hook.

    refuse must print the refusal and end the process. It runs in a thread, which also covers a file call that
    blocks, where a signal handler would never run."""
    if _deadline is None:
        yield
        return
    # The extra second lets a lock wait or Git call that ends at the deadline report its own result.
    timer = threading.Timer(min(seconds, _deadline + 1 - time.monotonic()), refuse)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


def _remaining() -> Optional[float]:
    if _deadline is None:
        return None
    left = _deadline - time.monotonic()
    if left <= 0:
        raise Refused(TIME_LIMIT)
    return left


def _run(command: list, cwd: Optional[Path] = None, drop: tuple = ()) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key not in GIT_OVERRIDES + drop}
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0")
    try:
        return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=_remaining())
    except subprocess.TimeoutExpired:
        raise Refused(TIME_LIMIT) from None


# Evidence, base and checkout checks


def git_output(project: Path, *arguments: str) -> subprocess.CompletedProcess:
    return _run(["git", "-C", str(project), *arguments])


def git(path: Path, *args: str) -> str:
    result = git_output(path, *args)
    if result.returncode:
        raise Refused(result.stderr.strip() or f"git {args[0]} failed in {path}")
    return result.stdout.rstrip("\n")


def resolve_project(value: str) -> Path:
    supplied = Path(value)
    if not supplied.is_absolute():
        raise Refused("project root must be an absolute path")
    try:
        project = supplied.resolve(strict=True)
    except OSError as exc:
        raise Refused(f"cannot resolve project root {value!r}: {exc}") from None
    if not project.is_dir():
        raise Refused(f"project root is not a directory: {project}")
    top = git_output(project, "rev-parse", "--show-toplevel")
    if top.returncode or Path(top.stdout.strip()).resolve(strict=True) != project:
        raise Refused(f"project root is not a repository top level: {project}")
    return project


def valid_branch(project: Path, branch: str) -> str:
    if git_output(project, "check-ref-format", "--branch", branch).returncode:
        raise Refused(f"invalid BASE_BRANCH declaration {branch!r}")
    return branch


MISSING_ORIGIN = "missing origin; use an approved clone with an origin remote"
# Pruning first matters: set-head fails while the new default branch has never been fetched.
REFRESH_ORIGIN = "run `git fetch --prune origin`, then `git remote set-head origin --auto`"


def _missing_base(branch: str) -> Refused:
    return Refused(f"missing remote base origin/{branch}; correct a BASE_BRANCH line that names it, or "
                   f"{REFRESH_ORIGIN}, and resolve the base again. In a single-branch clone, fetch the new base "
                   "by name and add a line BASE_BRANCH: <branch> to AGENTS.md instead")


def _declared_branch(text: str) -> Optional[str]:
    path = Path(__file__).resolve().parent / "base_branch_declaration.py"
    spec = importlib.util.spec_from_file_location("base_branch_declaration", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._parse_base_branch_declaration(text)


def _is_local(project: Path) -> bool:
    """With no remotes at all, the project's own branches are the base. Another remote name is not that case."""
    return not git(project, "remote")


def _primary_checkout(project: Path) -> Path:
    """Git lists a bare repository or a submodule's Git folder first, and neither is a checkout."""
    main = _worktrees(project)[0][0]
    if (main / ".git").exists():
        return main
    root, marker, _ = str(project).rpartition("/.agentic/worktrees/")
    return Path(root) if marker else project


def resolve_base_branch(project: Path) -> str:
    local = _is_local(project)
    if local:
        project = _primary_checkout(project)
    remote = "refs/remotes/origin/"

    def exists(ref: str) -> bool:
        return git_output(project, "show-ref", "--verify", "--quiet", ref).returncode == 0

    agents = project / "AGENTS.md"
    if os.path.lexists(agents):
        try:
            target = agents.resolve(strict=True)
            if not target.is_file() or not target.is_relative_to(project.resolve()):
                raise Refused("project AGENTS.md is not a regular file inside the project; replace it with one")
            text = target.read_text(encoding="utf-8")
        # Python before 3.13 reports a symlink loop as RuntimeError.
        except (OSError, RuntimeError, UnicodeError) as exc:
            raise Refused(f"cannot read project AGENTS.md: {exc}") from None
        declared = _declared_branch(text)
        if declared:
            valid_branch(project, declared)
            if local:
                if exists(f"refs/heads/{declared}"):
                    return declared
                raise Refused(f"missing local base {declared}; the BASE_BRANCH line in AGENTS.md names it")
            if not exists(remote + declared):
                # The clone may only lack the ref, so origin decides. If it cannot answer, prepare reports why.
                listed = git_output(project, "ls-remote", "--heads", "origin", f"refs/heads/{declared}")
                if listed.returncode == 0 and not listed.stdout:
                    raise _missing_base(declared)
            return declared

    if local:
        current = git_output(project, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
        if current and exists(f"refs/heads/{current}"):
            return current
        raise Refused("no local base; isolated work needs a checked-out branch with a commit")
    default = git_output(project, "symbolic-ref", "--quiet", f"{remote}HEAD").stdout.strip()
    candidates = [default[len(remote):]] if default.startswith(remote) else []
    candidates += [name for name in ("develop", "development") if exists(f"refs/heads/{name}")]
    for branch in [*candidates, "main", "master"]:
        if exists(f"{remote}{branch}"):
            return branch
    if "origin" not in git(project, "remote").splitlines():
        raise Refused(MISSING_ORIGIN)
    raise Refused(f"no base branch found on origin; {REFRESH_ORIGIN}, "
                  "or add a line BASE_BRANCH: <branch> to the project's AGENTS.md")


def _source_root() -> Path:
    root = Path(__file__).resolve().parents[2]
    metadata = root / ".snapshot-meta.json"
    return Path(json.loads(metadata.read_bytes())["source_repo_dir"]) if metadata.is_file() else root


def _status(project: Path, harness: str) -> dict:
    codex = harness == "codex"
    result = _run([str(_source_root() / "bin/ds-status"), *(["--codex"] if codex else []), "--json"],
                  cwd=project, drop=() if codex else ("CODEX_HOME", "AGENTIC_CONFIG_DIR"))
    if result.returncode:
        raise Refused(f"cannot read the DinoStack status of {project}: "
                      f"{result.stderr.strip() or f'ds-status exited {result.returncode}'}")
    return json.loads(result.stdout)


def check_scope(scope: dict) -> None:
    if not isinstance(scope, dict):
        raise Refused("missing review scope; record the accepted work before dispatch")
    source = scope.get("source_ref")
    if not isinstance(source, str) or not re.fullmatch(r"(?:operator|ticket|decision):\S+", source):
        raise Refused("review scope requires source_ref identifying an operator, ticket or decision reference")
    if not isinstance(scope.get("outcome"), str) or not scope["outcome"].strip():
        raise Refused("review scope requires a nonempty outcome")
    criteria = scope.get("acceptance")
    if not isinstance(criteria, list) or not criteria or not all(isinstance(c, str) and c.strip() for c in criteria):
        raise Refused("review scope requires acceptance as a nonempty list of nonempty strings")
    if scope.get("correction_check") not in ("none-applicable", "memory-verified", "inbox-verified"):
        raise Refused("review scope requires correction_check after verifying applicable corrections")
    if scope.get("architecture") == "approved-change":
        approval = scope.get("approval_ref")
        if not isinstance(approval, str) or not re.fullmatch(r"operator:\S+", approval):
            raise Refused("architecture change requires scope.approval_ref pointing to an explicit operator:<decision>")
    elif scope.get("architecture") != "preserved":
        raise Refused("review scope requires architecture preserved or approved-change")


def check_evidence(project: Path, args: dict, harness: str) -> Optional[dict]:
    if args["single_review"]:
        if args["review"] or args["plan"]:
            raise Refused("single review cannot replace a supplied plan or review; use full Elevated dispatch")
        if args["risk"] != "Elevated" or args["role"] not in ("engineer", CROSS_REPO_ROLE):
            raise Refused("single review is only available for an eligible Elevated engineer")
        if _status(project, harness)["profile"] not in ("default", "relaxed"):
            raise Refused("single review requires a validated default or relaxed profile")
        return None
    if args["risk"] != "Elevated":
        return None
    if not args["plan"] or not Path(args["plan"]).is_file():
        raise Refused("Elevated dispatch requires an Architect plan (--plan FILE)")
    plan = Path(args["plan"]).read_bytes()
    if not plan.strip():
        raise Refused("Architect plan is empty")
    if not args["review"] or not Path(args["review"]).is_file():
        raise Refused("Elevated dispatch requires Skeptic sign-off (--review FILE)")
    review = json.loads(Path(args["review"]).read_text())
    if (not isinstance(review, dict) or review.get("reviewer") != "skeptic"
            or review.get("verdict") != "approved" or review.get("open_questions") != []
            or review.get("task") != args["task"]
            or review.get("plan_sha256") != hashlib.sha256(plan).hexdigest()
            or not review.get("base_commit")):
        raise Refused("missing or stale Skeptic approval for this task and plan; obtain a fresh review")
    check_scope(review.get("scope"))
    # Recheck the signed-off content at claim without persisting private review text in Git.
    encoded = json.dumps(review, sort_keys=True, separators=(",", ":")).encode()
    return {"base_commit": review["base_commit"], "review_sha256": hashlib.sha256(encoded).hexdigest()}


def _common_dir(path: Path) -> Path:
    return Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir"))


def _worktrees(path: Path) -> tuple:
    fields = git(path, "worktree", "list", "--porcelain", "-z").split("\0")
    return [Path(line[9:]).resolve() for line in fields if line.startswith("worktree ")], fields


def verify_worker(project: Path, args: dict, harness: str, fetch: bool) -> dict:
    approval = check_evidence(project, args, harness)
    if git_output(project, "rev-parse", "--verify", "HEAD^{commit}").returncode:
        raise Refused("unborn or invalid HEAD; establish an approved initial commit before dispatch")
    local = _is_local(project)
    if not local and "origin" not in git(project, "remote").splitlines():
        raise Refused(MISSING_ORIGIN)
    base = resolve_base_branch(project)
    ticket = args["ticket_branch"]
    if ticket is not None:
        valid_branch(project, ticket)
        if ticket == base or args["single_review"]:
            raise Refused("use a distinct ticket branch and the applicable full review for Elevated rework")
    target = ticket or base
    branches = [base, ticket] if ticket else [base]
    where, tracking = ("", "refs/heads/") if local else ("origin/", "refs/remotes/origin/")
    advertised = {}
    if fetch and not local:
        refs = [f"refs/heads/{name}" for name in branches]
        result = git_output(project, "ls-remote", "--heads", "origin", *refs)
        if result.returncode:
            raise Refused(f"fetch failed during origin lookup; check access and connectivity: {result.stderr.strip()}")
        advertised = {ref: sha for sha, ref in (line.split() for line in result.stdout.splitlines())}
        for ref in refs:
            if ref not in advertised:
                if ref == refs[0]:
                    raise _missing_base(base)
                raise Refused(f"missing remote ticket branch origin/{ticket}; verify the ticket's branch name")
        expected = advertised[refs[-1]]
        if approval is not None and approval["base_commit"] != expected:
            raise Refused(f"stale review for origin/{target}; review the plan at {expected}")
        # Pin each fetch to the inspected object so a concurrent push cannot install an unreviewed tip.
        specs = [f"{advertised[ref]}:refs/remotes/origin/{name}" for ref, name in zip(refs, branches)]
        result = git_output(project, "fetch", "--atomic", "--refmap=", "--no-tags", "--no-write-fetch-head",
                            "origin", *specs)
        if result.returncode:
            raise Refused(f"fetch failed for origin/{target}; check access and connectivity: {result.stderr.strip()}")
    revisions = {name: git(project, "rev-parse", "--verify", f"{tracking}{name}^{{commit}}")
                 for name in branches}
    revision = revisions[target]
    if fetch and local and approval is not None and approval["base_commit"] != revision:
        raise Refused(f"stale review for {target}; review the plan at {revision}")
    if advertised and any(advertised[f"refs/heads/{name}"] != sha for name, sha in revisions.items()):
        raise Refused("origin tracking ref changed during preparation; retry after verifying the remote tips")
    if ticket and git_output(project, "merge-base", "--is-ancestor", revisions[base], revision).returncode:
        raise Refused(f"{where}{ticket} must descend from {where}{base}; check the ticket branch and base")
    checkout = resolve_project(args["checkout"])
    trees, fields = _worktrees(project)
    if (checkout in (project, trees[0]) or checkout not in trees[1:]
            or project / ".agentic/worktrees" not in checkout.parents):
        raise Refused("use a distinct registered linked checkout under .agentic/worktrees")
    if _common_dir(checkout) != _common_dir(project):
        raise Refused("worker checkout belongs to another repository")
    branch = git_output(checkout, "symbolic-ref", "--quiet", "HEAD").stdout.rstrip()
    if ticket and branch != f"refs/heads/{ticket}":
        raise Refused(f"worker branch must match the approved ticket branch {ticket}")
    if (not branch or fields.count(f"branch {branch}") != 1
            or branch == f"refs/heads/{base}" or git(checkout, "rev-parse", "HEAD") != revision
            # These flags turn off its fsmonitor and hooks. Clean filters stay on: Git needs them to judge cleanliness.
            or git(checkout, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                   "status", "--porcelain", "--untracked-files=normal")):
        raise Refused(f"use a clean dedicated worker branch at {where}{target}")
    return dict(checkout=str(checkout), branch=branch, revisions=revisions, base=base, approval=approval,
                gitdir=git(checkout, "rev-parse", "--absolute-git-dir"))


def _name_key(name: str) -> str:
    """Fold case, accents and invisible characters, because some file systems treat such names as one file."""
    plain = "".join(char for char in unicodedata.normalize("NFD", name) if unicodedata.category(char) != "Cf")
    return unicodedata.normalize("NFD", plain.casefold())


def _same_document(one: str, other: str) -> bool:
    """Compare without needing the files to exist. A folder reached by two paths counts as one folder."""
    first, second = Path(one), Path(other)
    for left, right in zip([first, *first.parents], [second, *second.parents]):
        try:
            if left.samefile(right):
                return True
        except OSError:
            pass
        if _name_key(left.name) != _name_key(right.name):
            return False
    return False


def check_documents(project: Path, targets, allowed: Optional[list] = None) -> list:
    """Return plain absolute document paths inside project, or refuse. With allowed, refuse any other file."""
    names = [str(project / name) for name in targets]
    check_worker_targets(project, names)
    for name in names:
        path = Path(name)
        # Exact on purpose: where case counts, another spelling is another file.
        if allowed is not None and name not in allowed:
            raise Refused(f"this worker may only write: {', '.join(allowed)}")
        parts = [_name_key(part) for part in path.relative_to(project).parts]
        if (path.suffix.lower() not in DOCUMENT_SUFFIXES or parts[-1].split(".")[0] in INSTRUCTION_NAMES
                or any(part.startswith(".") or part in INSTRUCTION_FOLDERS for part in parts)):
            raise Refused(f"{name} is not a document; use an isolated worktree for it")
    return names


def recheck_worker(project: Path, record: dict, harness: str) -> None:
    if record.get("documents"):
        check_documents(project, record["documents"])
        return
    current = verify_worker(project, record, harness, fetch=False)
    if current["approval"] != record["approval"]:
        raise Refused("review evidence changed after preparation; verify scope and prepare a new dispatch")
    if any(record[key] != value for key, value in current.items()):
        raise Refused("worker checkout changed after preparation; prepare a new dispatch")


def _check_claim_speed(project: Path, record: dict, harness: str) -> None:
    global _deadline
    limit = CLAIM_RECHECK_SECONDS[harness]
    outer, _deadline = _deadline, time.monotonic() + limit
    try:
        recheck_worker(project, record, harness)
    except Refused as exc:
        if str(exc) != TIME_LIMIT:
            raise
        raise Refused(f"this repository is too slow to launch into: the check repeated at launch took more than "
                      f"{limit} seconds; to find the cause, run in the checkout: git -c core.fsmonitor=false "
                      "-c core.hooksPath=/dev/null status --porcelain --untracked-files=normal") from None
    finally:
        _deadline = outer


def prefix(record: dict, token: str) -> str:
    place = (f"Write only these files: {', '.join(record['documents'])}" if record.get("documents")
             else f"Work only in the pre-created worktree {record['checkout']}")
    return (f"{place}\n"
            f"DinoStack dispatch {token} task {record['task']} risk {record['risk']}")


# Store


def _owned(path: Path, kind: int, forbidden: int) -> None:
    info = os.lstat(path)
    if stat.S_IFMT(info.st_mode) != kind or info.st_uid != os.geteuid() or info.st_mode & forbidden:
        raise Unreadable(f"unsafe type, owner or permissions on {path}")


def _store_path(create: bool) -> Optional[Path]:
    folder = Path.home() / ".agentic/workers"
    path = folder / "reservations.sqlite3"
    if not create and not os.path.lexists(folder):
        return None
    try:
        for parent, forbidden in ((folder.parent, 0o022), (folder, 0o077)):
            if create:
                parent.mkdir(mode=0o700, exist_ok=True)
            _owned(parent, stat.S_IFDIR, forbidden)
        if create:
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                pass
        _owned(path, stat.S_IFREG, 0o077)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise Unreadable(f"cannot open the worker store: {exc.strerror}") from None
    return path


@contextmanager
def _open(write: bool = False, create: bool = False):
    """Yield the store, or None if it was never initialized. A write commits unless the body raises."""
    path = _store_path(create)
    if path is None:
        yield None
        return
    try:
        left = _remaining()
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None,
                                     timeout=5 if left is None else left)) as db:
            if write:
                db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0 and not db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                if not create:
                    yield None
                    return
                db.execute("CREATE TABLE reservations (token TEXT PRIMARY KEY, checkout TEXT UNIQUE NOT NULL,"
                           " gitdir TEXT UNIQUE NOT NULL, state TEXT NOT NULL, agent TEXT UNIQUE, record TEXT NOT NULL)")
                db.execute(f"PRAGMA user_version={SCHEMA}")
            elif version != SCHEMA:
                raise Unreadable("the worker store has another version; update DinoStack in every profile")
            yield db
            if write:
                left = _remaining()
                if left is not None:
                    db.execute(f"PRAGMA busy_timeout={int(left * 1000)}")
                db.execute("COMMIT")
    except sqlite3.Error as exc:
        raise Unreadable(f"the worker store is locked or damaged ({type(exc).__name__})") from None


def _load(row: Optional[tuple]) -> tuple:
    if row is None:
        raise Unknown("unknown worker reservation; run ds-worker prepare")
    state, checkout, gitdir, text = row
    try:
        return state, dict(json.loads(text), checkout=checkout, gitdir=gitdir)
    except (ValueError, TypeError):
        raise Unreadable("the worker store holds a damaged reservation") from None


def _by_token(db: Optional[sqlite3.Connection], token: str) -> tuple:
    return _load(db and db.execute("SELECT state, checkout, gitdir, record FROM reservations WHERE token=?",
                                   (token,)).fetchone())


def _resolve(target: str) -> str:
    """Follow links like the kernel, but raise where os.path.realpath guesses: on any error except a missing file."""
    if "/.vol/" in target:
        raise OSError(errno.EINVAL, "macOS opens this path by file number, so its folder is unknown", target)
    rest = (target if os.path.isabs(target) else f"{os.getcwd()}/{target}").split("/")[::-1]
    path, links = "", 0
    while rest:
        name = rest.pop()
        if name in ("", "."):
            continue
        if name == "..":
            path = path.rpartition("/")[0]
            continue
        step = f"{path}/{name}"
        try:
            is_link = stat.S_ISLNK(os.lstat(step).st_mode)
        except (FileNotFoundError, NotADirectoryError):
            is_link = False
        if not is_link:
            path = step
            continue
        links += 1
        if links > MAX_LINKS:
            raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), target)
        link = os.readlink(step)
        if link.startswith("/"):
            path = ""
        rest += link.split("/")[::-1]
    return path or "/"


def _ancestors(target: str) -> list:
    path = Path(os.path.realpath(target))
    return [path, *path.parents]


def _inside(target: str, root: str) -> bool:
    """Compare by device and inode too, so a case alias cannot hide the root."""
    ancestors = _ancestors(target)
    if Path(root) in ancestors:
        return True
    try:
        identity = os.stat(root)
    except OSError:
        return False
    for path in ancestors:
        try:
            if os.path.samestat(os.stat(path), identity):
                return True
        except OSError:
            continue
    return False


def _covering(targets) -> list:
    with _open() as db:
        rows = db.execute("SELECT token, checkout, agent FROM reservations").fetchall() if db else []
    # The folder counts too: deleting a link in a reserved checkout changes that checkout, wherever the link leads.
    paths = {_resolve(path) for target in targets for path in (target, os.path.dirname(target))} if rows else ()
    return [(token, agent) for token, checkout, agent in rows if any(_inside(path, checkout) for path in paths)]


# Identity


def profile_dir(harness: str) -> str:
    if harness == "claude":
        chosen = os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"
    elif harness == "opencode":
        chosen = os.path.join(os.environ.get("XDG_CONFIG_HOME") or "~/.config", "opencode")
    else:
        chosen = os.environ.get("AGENTIC_CONFIG_DIR") or os.environ.get("CODEX_HOME") or "~/.codex"
    return os.path.realpath(os.path.expanduser(chosen))


def launcher(harness: Optional[str]) -> dict:
    if harness is None:
        present = [name for name, variable in SESSION_VARIABLES.items()
                   if name in GUARDED and os.environ.get(variable)]
        if len(present) != 1:
            raise Refused("cannot tell which harness is launching; pass --harness NAME")
        harness = present[0]
    if harness not in HARNESSES:
        raise Refused(f"unknown harness; use one of {', '.join(HARNESSES)}")
    if harness not in SESSION_VARIABLES:
        return dict(harness=harness)
    session = os.environ.get(SESSION_VARIABLES[harness])
    if not session:
        if harness in LIVE_GUARDED:
            raise Refused(_not_live(harness))
        raise Refused(f"{SESSION_VARIABLES[harness]} is not set; prepare from the {harness} chat that will launch")
    return dict(harness=harness, session=session, profile=profile_dir(harness))


def _caller(harness: str, event: dict, role: Optional[str]) -> Caller:
    return Caller(harness, event.get("session_id"), profile_dir(harness), event.get("agent_id"),
                  role or event.get("agent_type"), event.get("cwd"))


def claude_caller(event: dict, role: Optional[str] = None) -> Caller:
    return _caller("claude", event, role)


def codex_caller(event: dict, role: Optional[str] = None) -> Caller:
    return _caller("codex", event, role)


def guard_caller(harness: str, event: dict) -> Caller:
    """Build the caller of one hooks/worker-guard.py event. A link event is judged as its launching chat."""
    return Caller(harness, event["session"], profile_dir(harness), None if event["phase"] == "link" else event["agent"],
                  CROSS_REPO_ROLE if event["worker"] else None, event["cwd"])


def _match(record: dict, caller: Caller) -> None:
    if record.get("launcher") != dict(harness=caller.harness, session=caller.session, profile=caller.profile):
        raise Refused("the reservation belongs to another harness, session or profile")
    if record.get("role") != caller.role:
        raise Refused("the worker role does not match the reservation")


# Prepare


def _settings(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        settings = None
    if not isinstance(settings, dict):
        raise Refused(f"cannot read Claude settings at {path}")
    return settings


def _library_guards(root: Path, harness: str) -> bool:
    import ast

    found = {}
    try:
        tree = ast.parse((root / "hooks/lib/worker_reservation.py").read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                if node.targets[0].id in ("SCHEMA", "GUARDED"):
                    found[node.targets[0].id] = ast.literal_eval(node.value)
    except (OSError, ValueError, SyntaxError):
        return False
    return found.get("SCHEMA") == SCHEMA and harness in found.get("GUARDED", ())


def _check_claude_install(profile: Path) -> None:
    installer = f"run {_source_root() / '.claude/install.sh'} for {profile}"
    for name in ("AE_WORKTREE_ISOLATION_GUARD_DISABLE", "AE_WORKTREE_WRITE_GUARD_DISABLE"):
        if os.environ.get(name):
            raise Refused(f"unset {name}; it turns off the worker limits")
    folders = [Path.cwd()]
    top = git_output(Path.cwd(), "rev-parse", "--show-toplevel")
    if not top.returncode:
        folders.append(Path(top.stdout.rstrip("\n")))
    if os.environ.get("CLAUDE_PROJECT_DIR"):
        folders.append(Path(os.environ["CLAUDE_PROJECT_DIR"]))
    for folder in [profile, *(folder / ".claude" for folder in folders)]:
        for name in ("settings.json", "settings.local.json"):
            if _settings(folder / name).get("disableAllHooks"):
                raise Refused(f"disableAllHooks is on in {folder / name}")

    hooks = _settings(profile / "settings.json").get("hooks") or {}
    isolation, write = "enforce-worktree-isolation-spawn.py", "enforce-worktree-write.py"
    for event, tool, script in (("PreToolUse", "Agent", isolation), ("PostToolUse", "Agent", isolation),
                                ("PreToolUse", "Write", write), ("PreToolUse", "Edit", write),
                                ("PreToolUse", "MultiEdit", write)):
        commands = [hook.get("command", "") for group in hooks.get(event, [])
                    if group.get("matcher", "*") in ("", "*") or re.fullmatch(group["matcher"], tool)
                    for hook in group.get("hooks", [])]
        roots = [match[1] for command in commands
                 if (match := re.search(rf"(?:^|\s)(/[^&|;]*?)/hooks/{re.escape(script)}", command))]
        if not roots:
            raise Refused(f"this Claude profile does not register {script} for {event}({tool}); {installer}")
        for root in map(Path, roots):
            if not (root / "hooks" / script).is_file() or not _library_guards(root, "claude"):
                raise Refused(f"the installed DinoStack hooks do not enforce worker reservations; {installer}")


def _check_codex_install(profile: Path) -> None:
    source = (profile / "hooks.json").resolve()
    root = source.parent.parent.parent
    if source != root / ".codex/config/hooks.json" or not _library_guards(root, "codex"):
        raise Refused("the installed DinoStack hooks do not enforce cross-repository workers; "
                      f"run {_source_root() / '.codex/install.sh'} for {profile}")


def _not_live(harness: str) -> str:
    return ("the DinoStack worker guard is not loaded in this chat; "
            f"run {_source_root() / f'.{harness}/install.sh'}, then restart {harness}")


def _process(pid: int) -> tuple:
    """Return the parent process ID and the executable name."""
    result = subprocess.run(["ps", "-o", "ppid=", "-o", "comm=", "-p", str(pid)], env={**os.environ, "LC_ALL": "C"},
                            capture_output=True, text=True, timeout=5)
    parent, name = result.stdout.split(None, 1)
    return int(parent), os.path.basename(name.strip())


def _check_live_guard(harness: str, session: str, lookup=_process) -> None:
    """Accept only a marker written by the nearest harness process, because a nested one inherits the outer marker.

    A build can run as opencode.exe or .opencode. Skipping it would accept the outer marker inside it."""
    pid = os.getppid()
    try:
        while pid:
            parent, name = lookup(pid)
            if name.lstrip(".").casefold().startswith(harness):
                break
            pid = parent
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Refused(f"cannot find this chat's {harness} process ({type(exc).__name__})") from None
    if not pid:
        raise Refused(f"no process named {harness} is running this command; prepare from the chat that will launch")
    if os.environ.get("DINOSTACK_OPENCODE_GUARD") != f"{SCHEMA}:{session}:{pid}":
        raise Refused(_not_live(harness))


def _check_claude_layout(project: Path) -> None:
    """Claude Code's own isolation check blocks a worker's edits anywhere else inside the launching repository."""
    for folder in filter(None, (os.getcwd(), os.environ.get("CLAUDE_PROJECT_DIR"))):
        if git_output(Path(folder), "rev-parse", "--git-dir").returncode:
            continue
        main = _worktrees(Path(folder))[0][0]
        if not _inside(str(main), str(project)) and _inside(str(project), str(main)):
            raise Refused(f"{project} is inside the repository this chat runs in ({main}); Claude Code blocks a worker's "
                          "edits there. Launch from a chat in another folder, or move the target repository")


def _codex_reserved(common: Path, checkout: str) -> bool:
    """Whether a row that predates the per-user store holds an overlapping checkout."""
    path = common / "dinostack-workers.sqlite3"
    if not os.path.lexists(path):
        return False
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workers'").fetchone():
                return False
            return any(_overlap(row[0], checkout) for row in db.execute("SELECT checkout FROM workers"))
    except sqlite3.Error as exc:
        raise Unreadable(f"the target repository's Codex worker store is locked or damaged "
                         f"({type(exc).__name__})") from None


def _overlap(one: str, other: str) -> bool:
    return _inside(one, other) or _inside(other, one)


def _overlapping(db: Optional[sqlite3.Connection], checkout: str) -> Optional[str]:
    rows = db.execute("SELECT token, checkout FROM reservations") if db else ()
    return next((token for token, reserved in rows if _overlap(reserved, checkout)), None)


def _main_worktree(checkout: str) -> Path:
    folder = Path(checkout)
    while not folder.is_dir():
        folder = folder.parent
    return resolve_project(str(_worktrees(folder)[0][0]))


def _own_project(checkout: str) -> Path:
    """A submodule, a linked worktree or a bare repository's worktree can be a project, but Git lists another path first."""
    root, marker, _ = os.path.realpath(checkout).rpartition("/.agentic/worktrees/")
    return resolve_project(root) if marker else _main_worktree(checkout)


def _known_role(role: str) -> bool:
    return role in ("worker", "default") or bool(
        re.fullmatch(r"[a-z0-9_-]+", role) and (_source_root() / "content/agents" / f"{role}.md").is_file())


def _own_folder(folder: Path) -> Path:
    top = git_output(folder, "rev-parse", "--show-toplevel")
    return folder if top.returncode else Path(top.stdout.rstrip("\n"))


def _prepare_documents(args: dict, launcher: dict) -> dict:
    """Reserve named documents in the project folder itself, which needs no commit, remote or Git."""
    if launcher["harness"] != "codex" or args["role"] != "worker":
        raise Refused("documents are reserved on codex, for the worker role")
    if any(args.get(key) for key in ("plan", "review", "single_review", "ticket_branch")):
        raise Refused("a document worker takes no plan, review or ticket branch; review the finished files")
    project = Path(args["checkout"]).resolve(strict=True)
    if not project.is_dir() or _own_folder(project) != project:
        raise Refused(f"use the project root for --checkout: {_own_folder(project)}")
    documents = check_documents(project, args["documents"])
    token = secrets.token_hex(16)
    # No file lives at this path, so the row never reserves a folder against anyone else.
    checkout = str(project / ".agentic/documents" / token)
    record = dict(args, launcher=launcher, target_repo=str(project), checkout=checkout, approval=None,
                  documents=documents)
    with _open(write=True, create=True) as db:
        taken = next((held for held, text in db.execute("SELECT token, record FROM reservations")
                      if any(_same_document(name, other) for name in json.loads(text).get("documents") or ()
                             for other in documents)),
                     _overlapping(db, checkout))
        if taken:
            raise Refused(f"another worker holds these files or this checkout; release dispatch {taken} first")
        db.execute("INSERT INTO reservations(token, checkout, gitdir, state, record) VALUES (?,?,?,'prepared',?)",
                   (token, checkout, checkout, json.dumps(record)))
    return dict(dispatch_id=token, documents=documents, message_prefix=prefix(record, token),
                task_name="ds_" + token, enforced=True)


def prepare(args: dict, launcher: dict) -> dict:
    if not args["task"].strip() or args["task"].splitlines() != [args["task"]]:
        raise Refused("use a single nonempty task identifier")
    if args.get("documents"):
        return _prepare_documents(args, launcher)
    harness = launcher["harness"]
    cross_repo = args["role"] == CROSS_REPO_ROLE
    if not cross_repo and harness != "codex":
        raise Refused(f"only the {CROSS_REPO_ROLE} role can be prepared on {harness}")
    if not _known_role(args["role"]):
        raise Refused("unknown worker role")
    if cross_repo:
        if not args["target_repo"]:
            raise Refused("pass --target-repo with the repository path the operator approved")
        if not re.fullmatch(r"operator:\S+", args["target_approval"] or ""):
            raise Refused("pass --target-approval operator:REF for the operator message that approved this repository")
        if harness in GUARDED:
            install_check = {"claude": _check_claude_install, "codex": _check_codex_install}[harness]
            install_check(Path(launcher["profile"]))
        elif harness in LIVE_GUARDED:
            _check_live_guard(harness, launcher["session"])
    project = (_main_worktree if cross_repo else _own_project)(args["checkout"])
    if cross_repo:
        if Path(args["target_repo"]).resolve() != project:
            raise Refused("--target-repo is not the main worktree of the checkout's repository")
        if harness == "claude":
            _check_claude_layout(project)
        if _status(project, harness)["active"] is not True:
            raise Refused(f"DinoStack is not active in {project}")
    record = dict(args, launcher=launcher, target_repo=str(project))
    record.update(verify_worker(project, record, harness, fetch=True))
    enforced = harness in GUARDED | LIVE_GUARDED
    if enforced:
        _check_claim_speed(project, record, harness)
    if _codex_reserved(_common_dir(project), record["checkout"]):
        raise Refused("an earlier Codex worker reservation holds this checkout; release it with "
                      "ds-codex-dispatch release-worker from that repository")

    token = secrets.token_hex(16)
    with _open(write=True, create=True) as db:
        holder = _overlapping(db, record["checkout"])
        if holder:
            raise Refused(f"checkout already reserved by dispatch {holder}; use another worktree, or stop that "
                          f"worker and run ds-worker release {holder}")
        try:
            db.execute("INSERT INTO reservations(token, checkout, gitdir, state, record) VALUES (?,?,?,'prepared',?)",
                       (token, record["checkout"], record["gitdir"], json.dumps(record)))
        except sqlite3.IntegrityError:
            raise Refused("this worktree is already reserved under another path") from None
    return dict(dispatch_id=token, checkout=record["checkout"], message_prefix=prefix(record, token),
                task_name="ds_" + token, enforced=enforced)


# Claim, bind and release


def check_message(token: str, message: str) -> None:
    with _open() as db:
        _, record = _by_token(db, token)
    if not message.startswith(prefix(record, token) + "\n"):
        raise Refused("the launch message prefix does not match the reservation; start with the prepared message_prefix")


def claim(token: str, caller: Caller, call: str) -> None:
    if caller.agent or not call:
        raise Refused("only the conductor can launch a reserved worker")
    with _open() as db:
        state, record = _by_token(db, token)
    _match(record, caller)
    if state != "prepared":
        raise Refused("the reservation was already claimed by a launch; release it and prepare again")
    if record.get("documents"):
        if not caller.cwd or not _own_folder(Path(caller.cwd)).samefile(record["target_repo"]):
            raise Refused("launch a document worker from the project given as --checkout")
    elif record["role"] != CROSS_REPO_ROLE:
        try:
            own = _common_dir(Path(record["checkout"])).samefile(_common_dir(Path(str(caller.cwd))))
        except (OSError, Refused):
            own = False
        if not own:
            raise Refused(f"this role works only in the repository it is launched from; for another repository, "
                          f"prepare a {CROSS_REPO_ROLE}")
    recheck_worker(Path(record["target_repo"]), record, caller.harness)
    with _open(write=True) as db:
        if not db or not db.execute(
                "UPDATE reservations SET state='claimed', record=? WHERE token=? AND state='prepared'",
                (json.dumps(dict(record, call=call)), token)).rowcount:
            raise Refused("the reservation was used or released by another launch")


def _claimed(db: Optional[sqlite3.Connection], token: str, caller: Caller, call: str) -> None:
    state, record = _by_token(db, token)
    _match(record, caller)
    if state == "prepared":
        raise Refused("the reservation has not been claimed by a launch")
    if state != "claimed" or record.get("call") != call:
        raise Refused("unexpected or repeated binding; the reservation was not claimed by this launch")


def check_claimed(token: str, caller: Caller, call: str) -> None:
    with _open() as db:
        _claimed(db, token, caller, call)


def bind(token: str, caller: Caller, call: str, agent: str) -> None:
    if caller.agent or not isinstance(agent, str) or not agent.strip():
        raise Refused("the launch result names no worker")
    with _open(write=True) as db:
        _claimed(db, token, caller, call)
        try:
            db.execute("UPDATE reservations SET state='bound', agent=? WHERE token=?", (agent, token))
        except sqlite3.IntegrityError:
            raise Refused("this worker already holds another reservation") from None


def release(token: str, session: Optional[str], force: bool) -> None:
    with _open(write=True) as db:
        if not force:
            state, record = _by_token(db, token)
            if state != "prepared" and record["launcher"].get("session") != session:
                raise Refused("another session launched this worker; stop it, then release with --force")
        if not db or not db.execute("DELETE FROM reservations WHERE token=?", (token,)).rowcount:
            raise Unknown("unknown worker reservation")


# Write rules


def _bound(caller: Caller) -> dict:
    if not isinstance(caller.agent, str) or not caller.agent.strip():
        raise Unknown("no live reservation is linked to this worker")
    with _open() as db:
        row = db and db.execute("SELECT state, checkout, gitdir, record FROM reservations"
                                " WHERE agent=? AND state='bound'", (caller.agent,)).fetchone()
    if not row:
        raise Unknown("no live reservation is linked to this worker")
    _, record = _load(row)
    _match(record, caller)
    return record


def worker_documents(caller: Caller) -> Optional[tuple]:
    """Return the project and files of a document worker, or None for a worker with a checkout."""
    record = _bound(caller)
    return (Path(record["target_repo"]), record["documents"]) if record.get("documents") else None


def worker_checkout(caller: Caller) -> Path:
    record = _bound(caller)
    checkout = resolve_project(record["checkout"])
    trees, fields = _worktrees(checkout)
    if (str(checkout) != record["checkout"] or checkout not in trees[1:]
            or (record["role"] == CROSS_REPO_ROLE and str(trees[0]) != record["target_repo"])
            or Path(record["target_repo"]) / ".agentic/worktrees" not in checkout.parents
            or git(checkout, "rev-parse", "--absolute-git-dir") != record["gitdir"]
            or git_output(checkout, "symbolic-ref", "--quiet", "HEAD").stdout.rstrip() != record["branch"]
            or fields.count("branch " + record["branch"]) != 1):
        raise Refused("the reserved checkout or its branch changed")
    return checkout


def check_worker_targets(checkout: Path, targets) -> None:
    for name in targets:
        path = Path(name)
        if name.strip() != name or ".." in path.parts or not path.is_absolute():
            raise Refused("use a plain absolute path inside the reserved checkout")
        # Checking only the resolved name would miss a write through the link itself.
        if path.resolve() != path or (path.is_file() and path.stat().st_nlink > 1):
            raise Refused("the path is a symlink, hardlink or other alias")
        if checkout not in path.parents:
            raise Refused(f"this worker may only write files in {checkout}")
        # HFS+ ignores some invisible characters, so compare files as well as names.
        if (any(part.casefold() == ".git" for part in path.relative_to(checkout).parts)
                or _inside(name, str(checkout / ".git"))):
            raise Refused("Git metadata is not writable")
        if any(checkout in parent.parents and os.path.lexists(parent / ".git") for parent in path.parents):
            raise Refused("the path is inside another repository or worktree")


def any_reserved() -> bool:
    with _open() as db:
        return bool(db and db.execute("SELECT 1 FROM reservations LIMIT 1").fetchone())


def reserved_by_other(caller: Caller, targets) -> bool:
    return any(not caller.agent or agent != caller.agent for _, agent in _covering(targets))


def conductor_hint(targets) -> str:
    return "\n".join(f"Dispatch {token}. After stopping its worker, release it with: "
                     f"{_source_root() / 'bin/ds-worker'} release {token}" for token, _ in _covering(targets))
