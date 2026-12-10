"""Tests for metrics computation."""

import json
import tempfile
from pathlib import Path

from orchestrator.metrics import compute_metrics, render_table


def test_compute_metrics():
    """Test metrics computation from a hand-written audit fixture."""
    # Create a fixture audit log
    fixture = [
        {
            "ts": "2024-01-01T10:00:00Z",
            "run_id": "test-run",
            "node": "requirements",
            "agent": "req-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "",
            "output_hash": "abc123",
            "tokens": 100,
            "cost_usd": 0.01,
            "decision": "started",
            "detail": "",
            "prev_hash": "GENESIS",
            "hash": "hash1",
        },
        {
            "ts": "2024-01-01T10:00:05Z",
            "run_id": "test-run",
            "node": "requirements",
            "agent": "req-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "",
            "output_hash": "abc123",
            "tokens": 100,
            "cost_usd": 0.01,
            "decision": "passed",
            "detail": "Requirements generated",
            "prev_hash": "hash1",
            "hash": "hash2",
        },
        {
            "ts": "2024-01-01T10:00:10Z",
            "run_id": "test-run",
            "node": "design",
            "agent": "design-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "abc123",
            "output_hash": "def456",
            "tokens": 200,
            "cost_usd": 0.02,
            "decision": "started",
            "detail": "",
            "prev_hash": "hash2",
            "hash": "hash3",
        },
        {
            "ts": "2024-01-01T10:00:15Z",
            "run_id": "test-run",
            "node": "design",
            "agent": "design-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "abc123",
            "output_hash": "def456",
            "tokens": 0,
            "cost_usd": 0.0,
            "decision": "gate_failed",
            "detail": "Gate failed: missing openapi.yaml",
            "prev_hash": "hash3",
            "hash": "hash4",
        },
        {
            "ts": "2024-01-01T10:00:20Z",
            "run_id": "test-run",
            "node": "design",
            "agent": "design-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "abc123",
            "output_hash": "def456",
            "tokens": 200,
            "cost_usd": 0.02,
            "decision": "retry",
            "detail": "Retrying after gate failure",
            "prev_hash": "hash4",
            "hash": "hash5",
        },
        {
            "ts": "2024-01-01T10:00:25Z",
            "run_id": "test-run",
            "node": "design",
            "agent": "design-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "abc123",
            "output_hash": "def456",
            "tokens": 200,
            "cost_usd": 0.02,
            "decision": "started",
            "detail": "",
            "prev_hash": "hash5",
            "hash": "hash6",
        },
        {
            "ts": "2024-01-01T10:00:30Z",
            "run_id": "test-run",
            "node": "design",
            "agent": "design-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "abc123",
            "output_hash": "def456",
            "tokens": 200,
            "cost_usd": 0.02,
            "decision": "passed",
            "detail": "Design generated",
            "prev_hash": "hash6",
            "hash": "hash7",
        },
        {
            "ts": "2024-01-01T10:00:35Z",
            "run_id": "test-run",
            "node": "implement",
            "agent": "impl-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "def456",
            "output_hash": "ghi789",
            "tokens": 300,
            "cost_usd": 0.03,
            "decision": "started",
            "detail": "",
            "prev_hash": "hash7",
            "hash": "hash8",
        },
        {
            "ts": "2024-01-01T10:00:40Z",
            "run_id": "test-run",
            "node": "implement",
            "agent": "impl-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "def456",
            "output_hash": "ghi789",
            "tokens": 0,
            "cost_usd": 0.0,
            "decision": "rollback",
            "detail": "Exit gate failed, rolled back",
            "prev_hash": "hash8",
            "hash": "hash9",
        },
        {
            "ts": "2024-01-01T10:00:45Z",
            "run_id": "test-run",
            "node": "implement",
            "agent": "impl-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "def456",
            "output_hash": "ghi789",
            "tokens": 300,
            "cost_usd": 0.03,
            "decision": "retry",
            "detail": "Retry after rollback",
            "prev_hash": "hash9",
            "hash": "hash10",
        },
        {
            "ts": "2024-01-01T10:00:50Z",
            "run_id": "test-run",
            "node": "implement",
            "agent": "impl-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "def456",
            "output_hash": "ghi789",
            "tokens": 300,
            "cost_usd": 0.03,
            "decision": "started",
            "detail": "",
            "prev_hash": "hash10",
            "hash": "hash11",
        },
        {
            "ts": "2024-01-01T10:00:55Z",
            "run_id": "test-run",
            "node": "implement",
            "agent": "impl-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "def456",
            "output_hash": "ghi789",
            "tokens": 300,
            "cost_usd": 0.03,
            "decision": "passed",
            "detail": "Implementation complete",
            "prev_hash": "hash11",
            "hash": "hash12",
        },
        {
            "ts": "2024-01-01T10:01:00Z",
            "run_id": "test-run",
            "node": "security",
            "agent": "sec-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "ghi789",
            "output_hash": "jkl012",
            "tokens": 150,
            "cost_usd": 0.015,
            "decision": "started",
            "detail": "",
            "prev_hash": "hash12",
            "hash": "hash13",
        },
        {
            "ts": "2024-01-01T10:01:05Z",
            "run_id": "test-run",
            "node": "security",
            "agent": "sec-agent",
            "model": "claude-haiku-5-5",
            "input_hash": "ghi789",
            "output_hash": "jkl012",
            "tokens": 150,
            "cost_usd": 0.015,
            "decision": "safe_stop",
            "detail": "Cost cap exceeded",
            "prev_hash": "hash13",
            "hash": "hash14",
        },
    ]

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        for record in fixture:
            f.write(json.dumps(record) + "\n")
        audit_path = Path(f.name)

    try:
        metrics = compute_metrics(audit_path)

        # Check all expected fields
        assert "success_rate" in metrics
        assert "retries" in metrics
        assert "rollbacks" in metrics
        assert "safe_stops" in metrics
        assert "mttr_seconds" in metrics
        assert "e2e_seconds" in metrics
        assert "total_cost_usd" in metrics
        assert "total_tokens" in metrics

        # success_rate: nodes with "passed" / distinct nodes started
        # Started nodes: requirements, design, implement, security = 4
        # Passed nodes: requirements, design, implement = 3
        # success_rate = 3/4 = 0.75
        assert metrics["success_rate"] == 0.75

        # retries: count of "retry" decisions = 2 (design once, implement once)
        assert metrics["retries"] == 2

        # rollbacks: count of "rollback" decisions = 1 (implement once)
        assert metrics["rollbacks"] == 1

        # safe_stops: count of "safe_stop" decisions = 1 (security)
        assert metrics["safe_stops"] == 1

        # mttr_seconds: avg time from first gate_failed/retry to next passed
        # design: gate_failed at 10:00:15 -> passed at 10:00:30 = 15s
        # implement: rollback at 10:00:40 -> passed at 10:00:55 = 15s
        # average = (15 + 15) / 2 = 15
        assert metrics["mttr_seconds"] == 15.0

        # e2e_seconds: last ts - first ts = 10:01:05 - 10:00:00 = 65s
        assert metrics["e2e_seconds"] == 65.0

        # total_cost_usd: sum from passed, retry, safe_stop records
        # requirements: passed = 0.01
        # design: retry (0.02) + passed (0.02) = 0.04
        # implement: retry (0.03) + passed (0.03) = 0.06
        # security: safe_stop (0.015) = 0.015
        # Total = 0.01 + 0.04 + 0.06 + 0.015 = 0.125
        assert metrics["total_cost_usd"] == 0.125

        # total_tokens: sum from passed, retry, safe_stop records
        # requirements: passed = 100
        # design: retry (200) + passed (200) = 400
        # implement: retry (300) + passed (300) = 600
        # security: safe_stop (150) = 150
        # Total = 100 + 400 + 600 + 150 = 1250
        assert metrics["total_tokens"] == 1250

    finally:
        audit_path.unlink()


def test_compute_metrics_empty():
    """Test metrics with empty audit log."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        audit_path = Path(f.name)

    try:
        metrics = compute_metrics(audit_path)
        assert metrics["success_rate"] == 0.0
        assert metrics["retries"] == 0
        assert metrics["rollbacks"] == 0
        assert metrics["safe_stops"] == 0
        assert metrics["mttr_seconds"] == 0.0
        assert metrics["e2e_seconds"] == 0.0
        assert metrics["total_cost_usd"] == 0.0
        assert metrics["total_tokens"] == 0
    finally:
        audit_path.unlink()


def test_compute_metrics_no_failures():
    """Test metrics with a clean run (no retries, rollbacks, safe_stops)."""
    fixture = [
        {
            "ts": "2024-01-01T10:00:00Z",
            "run_id": "test-run",
            "node": "requirements",
            "decision": "started",
            "cost_usd": 0.01,
            "tokens": 100,
            "prev_hash": "GENESIS",
            "hash": "hash1",
        },
        {
            "ts": "2024-01-01T10:00:05Z",
            "run_id": "test-run",
            "node": "requirements",
            "decision": "passed",
            "cost_usd": 0.01,
            "tokens": 100,
            "prev_hash": "hash1",
            "hash": "hash2",
        },
        {
            "ts": "2024-01-01T10:00:10Z",
            "run_id": "test-run",
            "node": "design",
            "decision": "started",
            "cost_usd": 0.02,
            "tokens": 200,
            "prev_hash": "hash2",
            "hash": "hash3",
        },
        {
            "ts": "2024-01-01T10:00:15Z",
            "run_id": "test-run",
            "node": "design",
            "decision": "passed",
            "cost_usd": 0.02,
            "tokens": 200,
            "prev_hash": "hash3",
            "hash": "hash4",
        },
    ]

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        for record in fixture:
            f.write(json.dumps(record) + "\n")
        audit_path = Path(f.name)

    try:
        metrics = compute_metrics(audit_path)

        assert metrics["success_rate"] == 1.0  # 2 passed / 2 started
        assert metrics["retries"] == 0
        assert metrics["rollbacks"] == 0
        assert metrics["safe_stops"] == 0
        assert metrics["mttr_seconds"] == 0.0
        assert metrics["e2e_seconds"] == 15.0
        assert metrics["total_cost_usd"] == 0.03
        assert metrics["total_tokens"] == 300
    finally:
        audit_path.unlink()


def test_render_table():
    """Test rendering metrics as markdown table."""
    metrics = {
        "success_rate": 0.75,
        "retries": 2,
        "rollbacks": 1,
        "safe_stops": 1,
        "mttr_seconds": 15.0,
        "e2e_seconds": 65.0,
        "total_cost_usd": 0.06,
        "total_tokens": 600,
    }

    table = render_table(metrics)

    # Check it's a markdown table
    assert "| Metric | Value |" in table
    assert "|---|---|" in table
    assert "Success Rate" in table
    assert "75.0%" in table
    assert "Retries" in table
    assert "2" in table
    assert "Rollbacks" in table
    assert "1" in table
    assert "Safe Stops" in table
    assert "MTTR (s)" in table
    assert "15.0" in table
    assert "E2E (s)" in table
    assert "65.0" in table
    assert "Total Cost (USD)" in table
    # Cost should be formatted with 4 decimals
    assert "0.0600" in table
    assert "Total Tokens" in table
    assert "600" in table


def test_render_table_four_decimals():
    """Test that render_table shows cost with 4 decimals."""
    metrics = {
        "success_rate": 1.0,
        "retries": 0,
        "rollbacks": 0,
        "safe_stops": 0,
        "mttr_seconds": 0.0,
        "e2e_seconds": 10.0,
        "total_cost_usd": 0.0013,
        "total_tokens": 100,
    }

    table = render_table(metrics)
    assert "$0.0013" in table
    # Should NOT show only 2 decimals (0.00)
    assert "$0.00 |" not in table  # This would be the 2-decimal version
