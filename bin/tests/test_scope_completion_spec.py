"""Exercise the shared conductor and agent contracts loaded across methodology corpora."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return " ".join((ROOT / "content" / path).read_text().split())


@pytest.mark.parametrize("corpus", ["minimal", "medium", "full"])
def test_conductor_contract_survives_assembly(corpus: str) -> None:
    body = subprocess.check_output(
        ["bash", "scripts/build-methodology.sh", "--corpus", corpus], cwd=ROOT, text=True
    )
    text = " ".join(body.split())
    scope, autonomy = text.split("**Proactive autonomy.**", 1)
    assert "illustrative examples alone authorize no implementation" in scope
    assert "new subsystem, obtain explicit operator approval unless already granted" in scope
    assert "verify capture per `content/references/conductor-operating-rules.md` §Durable corrections" in scope
    assert "independent plan review before implementation" in scope
    assert "If tracking is unavailable, carry them in context" in autonomy
    assert "Retract an unauthorized promise" in autonomy
    assert "reconcile each outcome with verification evidence" in autonomy
    assert "specific blocker for each unfinished outcome" in autonomy


def test_writer_and_conductor_share_the_correction_contract() -> None:
    conductor = read("references/conductor-operating-rules.md").split("### Durable corrections")[1]
    writer = read("agents/learnings-agent.md")
    for text in (conductor, writer):
        assert "standing-correction" in text
        assert ".agentic/memory-capture-inbox.md" in text
        assert "supersed" in text
    assert "Read back the effective rule" in conductor
    assert "report the gap and retain the correction in context" in conductor
    assert "Check both memory and any pending inbox entry for duplicates" in writer


@pytest.mark.parametrize("role", ["engineer", "skeptic", "qa-engineer"])
def test_roles_verify_both_sides_of_acceptance(role: str) -> None:
    text = read(f"agents/{role}.md")
    assert "accepted source" in text
    assert "missing outcomes" in text
    assert "unrequested behavior" in text
    if role == "skeptic":
        assert "Withhold sign-off for omitted required planning, prior review or correction capture" in text
