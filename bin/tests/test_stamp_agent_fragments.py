#!/usr/bin/env python3
"""
Regression spec for scripts/lib/stamp_agent_fragments.py's marker-integrity
guards (unbalanced/nested `<!-- shared: -->` markers, and a fragment body
that itself contains a marker-like string).

Puts the invariant "a `<!-- shared: -->` span in content/agents/*.md is
byte-identical to its `<!-- FRAGMENT: -->` source" on the already-required
`bin-tests` CI check, and proves the two failure-mode guards actually fire
rather than silently no-op'ing on a corrupted span. Also pins the exact
consumer sets of the untrusted-content-is-data (UNTRUSTED_CONTENT_FILES,
DS-238), shell-portability (SHELL_PORTABILITY_FILES), worker-shell
(WORKER_SHELL_FILES), and resource-teardown (RESOURCE_TEARDOWN_FILES) spans,
mirroring LEARNINGS_RETRIEVAL_FILES.
"""

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent.parent
MODULE_PATH = REPO_DIR / "scripts" / "lib" / "stamp_agent_fragments.py"

_spec = importlib.util.spec_from_file_location("stamp_agent_fragments", MODULE_PATH)
stamp_agent_fragments = importlib.util.module_from_spec(_spec)
sys.modules["stamp_agent_fragments"] = stamp_agent_fragments
_spec.loader.exec_module(stamp_agent_fragments)


class TestMarkerBalanceGuard(unittest.TestCase):
    """check_marker_balance() must fail loud on an unbalanced or nested
    `<!-- shared: -->`/`<!-- /shared -->` pair, and pass on a well-formed
    span."""

    def test_balanced_span_does_not_exit(self):
        # Should not raise/exit.
        stamp_agent_fragments.check_marker_balance(
            MODULE_PATH, "<!-- shared:a -->x<!-- /shared -->"
        )

    def test_missing_closer_exits_nonzero(self):
        with self.assertRaises(SystemExit) as ctx:
            stamp_agent_fragments.check_marker_balance(MODULE_PATH, "<!-- shared:a -->x")
        self.assertNotEqual(ctx.exception.code, 0)

    def test_missing_opener_exits_nonzero(self):
        with self.assertRaises(SystemExit) as ctx:
            stamp_agent_fragments.check_marker_balance(MODULE_PATH, "x<!-- /shared -->")
        self.assertNotEqual(ctx.exception.code, 0)

    def test_nested_opener_exits_nonzero(self):
        with self.assertRaises(SystemExit) as ctx:
            stamp_agent_fragments.check_marker_balance(
                MODULE_PATH,
                "<!-- shared:a --><!-- shared:b -->x<!-- /shared --><!-- /shared -->",
            )
        self.assertNotEqual(ctx.exception.code, 0)

    def test_two_sibling_spans_do_not_exit(self):
        # Balanced, non-nested, two separate spans - must NOT be flagged.
        stamp_agent_fragments.check_marker_balance(
            MODULE_PATH,
            "<!-- shared:a -->x<!-- /shared --> <!-- shared:b -->y<!-- /shared -->",
        )


class TestFragmentBodyRejectsMarkerLikeStrings(unittest.TestCase):
    """A fragment body containing a literal `<!-- /shared -->` (or
    `<!-- shared: -->`) makes stamping non-convergent - both agent files
    would grow on every run. load_fragments() must reject this."""

    def test_fragment_body_with_closer_marker_is_rejected(self):
        text = (
            "<!-- FRAGMENT:bad -->\n"
            "some text <!-- /shared --> more text\n"
            "<!-- /FRAGMENT -->\n"
        )
        with self.assertRaises(SystemExit) as ctx:
            stamp_agent_fragments.parse_fragments(text)
        self.assertNotEqual(ctx.exception.code, 0)

    def test_fragment_body_with_opener_marker_is_rejected(self):
        text = (
            "<!-- FRAGMENT:bad -->\n"
            "some text <!-- shared:other --> more text\n"
            "<!-- /FRAGMENT -->\n"
        )
        with self.assertRaises(SystemExit) as ctx:
            stamp_agent_fragments.parse_fragments(text)
        self.assertNotEqual(ctx.exception.code, 0)

    def test_normal_fragment_body_is_accepted(self):
        text = "<!-- FRAGMENT:ok -->\nsome plain text\n<!-- /FRAGMENT -->\n"
        fragments = stamp_agent_fragments.parse_fragments(text)
        self.assertEqual(fragments["ok"], "some plain text")


# Expected `<!-- shared:<id> -->` span-id set per agent file. Pinned here
# (not derived by iterating the live files) so that deleting a span's
# markers entirely - or replacing a whole span with plain prose - reds this
# test instead of silently vanishing from every iteration-based assertion
# below. Without this, a removed span makes SHARED_RE.finditer() yield
# nothing to check, so every other assertion in this class passes vacuously
# ("green means the check did not run"). Derived by reading the live tree;
# update this map in the same commit as any deliberate span addition or
# removal.
EXPECTED_SPAN_IDS = {
    "architect.md": frozenset(
        {"learnings-retrieval", "resource-teardown", "shell-portability"}
    ),
    "debugger.md": frozenset(
        {"learnings-retrieval", "resource-teardown", "untrusted-content-is-data"}
    ),
    "engineer.md": frozenset(
        {
            "async-primitive-list",
            "identifier-rename-trigger",
            "identifier-type-list",
            "learnings-retrieval",
            "rename-exemption-clause",
            "resource-teardown",
            "shell-portability",
            "test-file-glob-list",
            "worker-shell",
        }
    ),
    "investigator.md": frozenset(
        {
            "learnings-retrieval",
            "resource-teardown",
            "shell-portability",
            "untrusted-content-is-data",
        }
    ),
    "qa-engineer.md": frozenset(
        {
            "resource-teardown",
            "shell-portability",
            "untrusted-content-is-data",
            "worker-shell",
        }
    ),
    # skeptic.md deliberately carries NO learnings-retrieval span: wiring
    # retrieval into the Skeptic was cut on independence grounds (DS-223
    # hard constraint 2). This absence is load-bearing, not an oversight.
    "skeptic.md": frozenset(
        {
            "async-primitive-list",
            "identifier-rename-trigger",
            "identifier-type-list",
            "rename-exemption-clause",
            "resource-teardown",
            "shell-portability",
            "test-file-glob-list",
        }
    ),
}

# The exact set of agent files that must carry a learnings-retrieval span.
# Pinned separately from EXPECTED_SPAN_IDS because that dict is iterated by
# KEY - a span leaking into an agent file absent from the dict is invisible
# to every assertion driven off it.
LEARNINGS_RETRIEVAL_FILES = frozenset(
    {"architect.md", "debugger.md", "engineer.md", "investigator.md"}
)

# The exact set of agent files that must carry the untrusted-content-is-data
# span (DS-238). Pinned separately from EXPECTED_SPAN_IDS for the same
# leak-visibility reason as LEARNINGS_RETRIEVAL_FILES above.
UNTRUSTED_CONTENT_FILES = frozenset(
    {"debugger.md", "investigator.md", "qa-engineer.md"}
)

# The exact sets of agent files that must carry the shell-portability,
# worker-shell, and resource-teardown spans. Pinned separately from EXPECTED_SPAN_IDS for the same
# leak-visibility reason as LEARNINGS_RETRIEVAL_FILES above.
SHELL_PORTABILITY_FILES = frozenset(
    {"architect.md", "engineer.md", "investigator.md", "qa-engineer.md", "skeptic.md"}
)
WORKER_SHELL_FILES = frozenset({"engineer.md", "qa-engineer.md"})
RESOURCE_TEARDOWN_FILES = frozenset(
    {
        "architect.md",
        "debugger.md",
        "engineer.md",
        "investigator.md",
        "qa-engineer.md",
        "skeptic.md",
    }
)


class TestLiveTreeIsStamped(unittest.TestCase):
    """The committed content/agents/*.md tree must already reflect
    content/fragments/pre-submit-check-kernels.md - re-derives expected
    span content from the fragments file (no shelling out to the stamp
    script) and compares against the live files."""

    def setUp(self):
        kernels_text = stamp_agent_fragments.KERNELS_FILE.read_text(encoding="utf-8")
        self.fragments = stamp_agent_fragments.parse_fragments(kernels_text)

    def test_expected_span_ids_are_present(self):
        """Guard against a span's markers being deleted entirely (or a span
        being replaced with plain prose) - that state is invisible to every
        SHARED_RE.finditer()-based assertion below because there is nothing
        left to iterate."""
        for filename, expected_ids in EXPECTED_SPAN_IDS.items():
            path = stamp_agent_fragments.AGENTS_DIR / filename
            with self.subTest(path=filename):
                text = path.read_text(encoding="utf-8")
                found_ids = {
                    match.group("id")
                    for match in stamp_agent_fragments.SHARED_RE.finditer(text)
                }
                self.assertEqual(
                    found_ids,
                    expected_ids,
                    f"{filename}'s set of '<!-- shared:<id> -->' spans "
                    f"({sorted(found_ids)}) does not match the expected set "
                    f"({sorted(expected_ids)}) - a span's markers may have "
                    "been deleted or a span replaced with unmarked prose. "
                    "If this is a deliberate span addition/removal, update "
                    "EXPECTED_SPAN_IDS in this file in the same commit.",
                )

    def test_every_shared_span_matches_its_fragment_source(self):
        for path in sorted(stamp_agent_fragments.AGENTS_DIR.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            for match in stamp_agent_fragments.SHARED_RE.finditer(text):
                frag_id = match.group("id")
                with self.subTest(path=path.name, frag_id=frag_id):
                    self.assertIn(
                        frag_id,
                        self.fragments,
                        f"{path.name} has a shared:{frag_id} span with no matching "
                        "FRAGMENT definition in the kernels file.",
                    )
                    expected = (
                        f"<!-- shared:{frag_id} -->{self.fragments[frag_id]}"
                        "<!-- /shared -->"
                    )
                    self.assertEqual(
                        match.group(0),
                        expected,
                        f"{path.name}'s shared:{frag_id} span is out of sync with "
                        "content/fragments/pre-submit-check-kernels.md - run "
                        "'bash scripts/stamp-agent-fragments.sh' and commit the result.",
                    )

    def test_shared_span_ids_that_recur_are_byte_identical_across_files(self):
        seen = {}
        for path in sorted(stamp_agent_fragments.AGENTS_DIR.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            for match in stamp_agent_fragments.SHARED_RE.finditer(text):
                frag_id = match.group("id")
                body = match.group(0)
                interior = body[len(f"<!-- shared:{frag_id} -->") : -len("<!-- /shared -->")]
                if frag_id in seen:
                    prev_path, prev_interior = seen[frag_id]
                    self.assertEqual(
                        interior,
                        prev_interior,
                        f"shared:{frag_id} differs between {prev_path.name} and "
                        f"{path.name} - stamping should make every occurrence of "
                        "the same fragment id byte-identical.",
                    )
                else:
                    seen[frag_id] = (path, interior)

    def _assert_span_file_set(self, span_id, expected_files, detail=""):
        """Globs ALL of content/agents/*.md rather than iterating
        EXPECTED_SPAN_IDS's keys, so a span stamped into an agent file that
        is absent from that dict still reds a test. Both sibling glob-based
        assertions above pass on a correctly stamped leak, and
        test_expected_span_ids_are_present never opens the file."""
        found = set()
        for path in sorted(stamp_agent_fragments.AGENTS_DIR.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            for match in stamp_agent_fragments.SHARED_RE.finditer(text):
                if match.group("id") == span_id:
                    found.add(path.name)
        self.assertEqual(
            found,
            set(expected_files),
            f"the set of content/agents/*.md files carrying a {span_id} "
            f"span must be exactly {sorted(expected_files)}."
            + (f" {detail}" if detail else "")
            + " If this is a deliberate change, update the corresponding "
            "*_FILES constant and EXPECTED_SPAN_IDS in the same commit.",
        )

    def test_learnings_retrieval_span_file_set_over_full_glob(self):
        self._assert_span_file_set(
            "learnings-retrieval",
            LEARNINGS_RETRIEVAL_FILES,
            detail="skeptic.md in particular must never carry one "
            "(DS-223 hard constraint 2).",
        )

    def test_untrusted_content_span_file_set_over_full_glob(self):
        self._assert_span_file_set("untrusted-content-is-data", UNTRUSTED_CONTENT_FILES)

    def test_shell_portability_span_file_set_over_full_glob(self):
        self._assert_span_file_set("shell-portability", SHELL_PORTABILITY_FILES)

    def test_worker_shell_span_file_set_over_full_glob(self):
        self._assert_span_file_set("worker-shell", WORKER_SHELL_FILES)

    def test_resource_teardown_span_file_set_over_full_glob(self):
        self._assert_span_file_set("resource-teardown", RESOURCE_TEARDOWN_FILES)

    def test_scratch_disposal_in_agents_and_claude_skill(self):
        skill = REPO_DIR / ".claude/skills/dinostack/SKILL.md"
        policy = skill.read_text().split("**Temp-file ownership.**", 1)[1].split("\n\n**", 1)[0]
        for text in (policy, self.fragments["resource-teardown"]):
            for rule in ("private", "mktemp -d", "outside Git working trees", "last use",
                         "after successful submission", "separate command", "hidden entries",
                         "Stop on sharing, links, Git metadata, unexpected entries",
                         "`unlink` per regular file", "`rmdir` on empty directories",
                         "by literal absolute path: no variables", "Never use Trash"):
                self.assertIn(rule, text)
            self.assertNotIn("-delete", text)

    def test_learnings_retrieval_fragment_preserves_silent_degradation(self):
        """The retrieval instruction must stay a silent no-op when there is
        nothing to retrieve. Every worktree-isolated engineer in this repo
        hits the absent-file case on every run (.gitignore's /.agentic/*), so
        a clause that turns the empty case into a reported gap would produce
        operator-visible noise on literally every run."""
        body = self.fragments["learnings-retrieval"]
        self.assertIn("silent no-ops", body)
        self.assertIn("no reported gap", body)


class TestPrivateDraft(unittest.TestCase):
    def submit(self, root, setup=""):
        command = REPO_DIR / ".claude/commands/ds-implement-ticket.md"
        phase = command.read_text().split("## Phase 9: Open the PR", 1)[1]
        script = phase.split("```bash\n", 1)[1].split("\n```", 1)[0]
        stub = """
        export TMPDIR="$PWD"
        ds-identity() { return 1; }
        gh() { printf '%s\\n' "${!#}"; return "$result"; }
        result=0
        UNIT_IS_BEHAVIOR_VISIBLE=true
        QA_EVIDENCE_URLS=('{"criterion_id":"A","result":"PASS","url":"example"}')
        """
        return subprocess.run(["bash", "-c", stub + setup + "\n" + script], cwd=root,
                              capture_output=True, text=True, timeout=10)

    def test_submission_preserves_draft_for_checked_cleanup_or_retry(self):
        with tempfile.TemporaryDirectory(prefix="pr draft ") as tmp:
            root = Path(tmp).resolve()
            failure = self.submit(root, "result=17; UNIT_IS_BEHAVIOR_VISIBLE=false")
            self.assertEqual(failure.returncode, 17, failure.stderr)
            pending = Path(failure.stdout.strip())
            self.assertEqual(pending.parent.parent, root)
            self.assertIn(str(pending), failure.stderr)
            self.assertGreater(pending.read_text().index("## QA Evidence"), 0)
            success = self.submit(root)
            self.assertEqual(success.returncode, 0, success.stderr)
            draft = Path(success.stdout.strip())
            self.assertEqual(draft.parent.parent, root)
            self.assertNotEqual(draft.parent, pending.parent)
            self.assertEqual(draft.parent.stat().st_mode & 0o077, 0)
            self.assertTrue(draft.read_text().startswith("## QA Evidence\n\n- **A** PASS"))
            self.assertEqual(list(draft.parent.iterdir()), [draft])
            subprocess.run(["unlink", draft], check=True)
            late = draft.parent / ".late"
            late.symlink_to(pending)
            self.assertNotEqual(subprocess.run(["rmdir", draft.parent], capture_output=True).returncode, 0)
            self.assertTrue(late.is_symlink())
            self.assertTrue(pending.is_file())
            late.unlink()
            subprocess.run(["rmdir", draft.parent], check=True)
            self.assertFalse(draft.parent.exists())

    def test_failed_private_directory_creation_stops_submission(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.submit(tmp, "mktemp() { return 1; }")
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(run.stdout, "")
            self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
