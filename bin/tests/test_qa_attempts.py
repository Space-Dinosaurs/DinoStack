from pathlib import Path

import yaml

CONTENT = Path(__file__).resolve().parents[2] / "content"
GATE = (CONTENT / "references/qa-gate.md").read_text()
COMMAND = (CONTENT / "commands/ds-implement-ticket.md").read_text()


def test_attempt_examples_match_the_qa_pointer():
    producer = (CONTENT / "agents/qa-engineer.md").read_text().split("Return this pointer object", 1)[1]
    schema = producer.split("```yaml\n", 1)[1].split("blocking_count:", 1)[0]
    pointer = yaml.safe_load(schema)
    example = GATE.split("## QA attempts\n", 1)[1].split("```yaml\n", 1)[1].split("```", 1)[0]
    attempts = yaml.safe_load(example)["qa_attempts"]
    for attempt in attempts:
        assert set(attempt) == {"reviewed_revision", *pointer}
        for row in attempt["criteria"]:
            keys = set(pointer["criteria"][0])
            if row["result"] == "PASS":
                keys.remove("note")
            assert set(row) == keys
            for field in ("method", "result", "theme"):
                assert (row[field] or "null") in pointer["criteria"][0][field].split(" | ")

    first, unknown, mismatch = attempts
    assert first["reviewed_revision"] == unknown["reviewed_revision"] == mismatch["reviewed_revision"]
    assert first["tested_revision"] and first["tested_revision"] == first["reviewed_revision"]
    assert unknown["tested_revision"] is None
    assert mismatch["tested_revision"] and mismatch["tested_revision"] != mismatch["reviewed_revision"]
    assert [attempt["result"] for attempt in attempts] == ["FAIL", "PASS", "PASS"]
    desktop, duplicate, light, dark = first["criteria"]
    assert desktop == duplicate and desktop["viewport"] == "desktop"
    assert light["viewport"] == dark["viewport"] == "mobile"
    assert (light["theme"], dark["theme"]) == ("light", "dark")
    assert dark["result"] == "FAIL" and dark["note"]
    identity = ("id", "method", "viewport", "theme", "story_id")
    for retry in (unknown, mismatch):
        [row] = retry["criteria"]
        assert all(row[key] == dark[key] for key in identity)
        assert row["result"] == "PASS"


def test_concurrent_and_phase_6b_dispatch_link_to_attempts_before_pass():
    review, qa = COMMAND.split("## Phase 6: Skeptic review", 1)[1].split("## Phase 6b:", 1)
    assert review.index("§QA attempts") < review.index("Concurrent PASS")
    assert qa.index("§QA attempts") < qa.index("**PASS:**") < qa.index("After each terminal outcome")
    assert "qa_attempts" in COMMAND.split("**`loop-state-$LOOP_KEY.json` fields:**", 1)[1].splitlines()[0]
