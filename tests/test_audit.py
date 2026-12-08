"""Tests for the audit log."""

import json
import tempfile
from pathlib import Path

from orchestrator.audit import AuditLog
from orchestrator.hashing import sha256_text


def test_append_three_and_verify():
    """Three appends should verify as a valid chain."""
    with tempfile.TemporaryDirectory() as tmpdir:
        audit_path = Path(tmpdir) / "audit.jsonl"
        audit = AuditLog(audit_path)

        # Append three records
        audit.append(
            run_id="run-1",
            node="requirements",
            decision="started",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=100,
            cost_usd=0.01,
            detail="Starting requirements",
        )
        audit.append(
            run_id="run-1",
            node="requirements",
            decision="passed",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=200,
            cost_usd=0.02,
            detail="Requirements passed",
        )
        audit.append(
            run_id="run-1",
            node="design",
            decision="started",
            agent="design-agent",
            model="claude-haiku-5-5",
            input_hash="def456",
            output_hash="ghi789",
            tokens=50,
            cost_usd=0.005,
            detail="Starting design",
        )

        # Verify the chain
        assert audit.verify() is True


def test_edit_middle_line_breaks_verification():
    """Editing a middle line's cost_usd should break verification."""
    with tempfile.TemporaryDirectory() as tmpdir:
        audit_path = Path(tmpdir) / "audit.jsonl"
        audit = AuditLog(audit_path)

        audit.append(
            run_id="run-1",
            node="requirements",
            decision="started",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=100,
            cost_usd=0.01,
            detail="Starting requirements",
        )
        audit.append(
            run_id="run-1",
            node="requirements",
            decision="passed",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=200,
            cost_usd=0.02,
            detail="Requirements passed",
        )
        audit.append(
            run_id="run-1",
            node="design",
            decision="started",
            agent="design-agent",
            model="claude-haiku-5-5",
            input_hash="def456",
            output_hash="ghi789",
            tokens=50,
            cost_usd=0.005,
            detail="Starting design",
        )

        # Edit the middle line's cost_usd directly in the file
        lines = audit_path.read_text().strip().split("\n")
        middle = json.loads(lines[1])
        middle["cost_usd"] = 999.0
        lines[1] = json.dumps(middle, sort_keys=True)
        audit_path.write_text("\n".join(lines) + "\n")

        # Verification should fail
        assert audit.verify() is False


def test_delete_line_breaks_verification():
    """Deleting a line should break verification."""
    with tempfile.TemporaryDirectory() as tmpdir:
        audit_path = Path(tmpdir) / "audit.jsonl"
        audit = AuditLog(audit_path)

        audit.append(
            run_id="run-1",
            node="requirements",
            decision="started",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=100,
            cost_usd=0.01,
            detail="Starting requirements",
        )
        audit.append(
            run_id="run-1",
            node="requirements",
            decision="passed",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=200,
            cost_usd=0.02,
            detail="Requirements passed",
        )
        audit.append(
            run_id="run-1",
            node="design",
            decision="started",
            agent="design-agent",
            model="claude-haiku-5-5",
            input_hash="def456",
            output_hash="ghi789",
            tokens=50,
            cost_usd=0.005,
            detail="Starting design",
        )

        # Delete the middle line
        lines = audit_path.read_text().strip().split("\n")
        lines.pop(1)  # Remove middle line
        audit_path.write_text("\n".join(lines) + "\n")

        # Verification should fail
        assert audit.verify() is False


def test_read_all_returns_dicts_in_order():
    """read_all should return dicts in the order they were appended."""
    with tempfile.TemporaryDirectory() as tmpdir:
        audit_path = Path(tmpdir) / "audit.jsonl"
        audit = AuditLog(audit_path)

        audit.append(
            run_id="run-1",
            node="requirements",
            decision="started",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=100,
            cost_usd=0.01,
            detail="First",
        )
        audit.append(
            run_id="run-1",
            node="design",
            decision="started",
            agent="design-agent",
            model="claude-haiku-5-5",
            input_hash="def456",
            output_hash="ghi789",
            tokens=50,
            cost_usd=0.005,
            detail="Second",
        )
        audit.append(
            run_id="run-1",
            node="implement",
            decision="started",
            agent="implement-agent",
            model="claude-haiku-5-5",
            input_hash="ghi789",
            output_hash="jkl012",
            tokens=200,
            cost_usd=0.02,
            detail="Third",
        )

        records = audit.read_all()

        assert len(records) == 3
        assert records[0]["detail"] == "First"
        assert records[1]["detail"] == "Second"
        assert records[2]["detail"] == "Third"
        assert records[0]["node"] == "requirements"
        assert records[1]["node"] == "design"
        assert records[2]["node"] == "implement"


def test_first_record_prev_hash_is_genesis():
    """The first record should have prev_hash = 'GENESIS'."""
    with tempfile.TemporaryDirectory() as tmpdir:
        audit_path = Path(tmpdir) / "audit.jsonl"
        audit = AuditLog(audit_path)

        audit.append(
            run_id="run-1",
            node="requirements",
            decision="started",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=100,
            cost_usd=0.01,
            detail="First",
        )

        records = audit.read_all()
        assert records[0]["prev_hash"] == "GENESIS"


def test_hash_chain_is_correct():
    """Each record's hash should be sha256 of the record JSON
    (sorted keys) without the hash field."""
    with tempfile.TemporaryDirectory() as tmpdir:
        audit_path = Path(tmpdir) / "audit.jsonl"
        audit = AuditLog(audit_path)

        audit.append(
            run_id="run-1",
            node="requirements",
            decision="started",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=100,
            cost_usd=0.01,
            detail="First",
        )

        records = audit.read_all()
        record = records[0]

        # Compute expected hash: record without 'hash' field, sorted keys
        record_for_hash = {k: v for k, v in record.items() if k != "hash"}
        expected_hash = sha256_text(json.dumps(record_for_hash, sort_keys=True))
        assert record["hash"] == expected_hash


def test_subsequent_prev_hash_matches_previous_hash():
    """Each record's prev_hash should match the previous record's hash."""
    with tempfile.TemporaryDirectory() as tmpdir:
        audit_path = Path(tmpdir) / "audit.jsonl"
        audit = AuditLog(audit_path)

        audit.append(
            run_id="run-1",
            node="requirements",
            decision="started",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=100,
            cost_usd=0.01,
            detail="First",
        )
        audit.append(
            run_id="run-1",
            node="design",
            decision="started",
            agent="design-agent",
            model="claude-haiku-5-5",
            input_hash="def456",
            output_hash="ghi789",
            tokens=50,
            cost_usd=0.005,
            detail="Second",
        )

        records = audit.read_all()
        assert records[1]["prev_hash"] == records[0]["hash"]


def test_ts_is_iso_utc():
    """The ts field should be an ISO format UTC timestamp."""
    with tempfile.TemporaryDirectory() as tmpdir:
        audit_path = Path(tmpdir) / "audit.jsonl"
        audit = AuditLog(audit_path)

        audit.append(
            run_id="run-1",
            node="requirements",
            decision="started",
            agent="requirements-agent",
            model="claude-haiku-5-5",
            input_hash="abc123",
            output_hash="def456",
            tokens=100,
            cost_usd=0.01,
            detail="First",
        )

        records = audit.read_all()
        ts = records[0]["ts"]
        # Should be parseable as ISO format and end with Z or +00:00
        assert "T" in ts
        assert ts.endswith("Z") or ts.endswith("+00:00")
