"""Tests for failure injection demonstration (Step 5.5)."""

import json
from pathlib import Path

import pytest

from orchestrator.audit import AuditLog
from orchestrator.engine import Engine
from orchestrator.models import NodeResult, NodeSpec, Status


class TestFailureInjection:
    """Tests for the three failure injection cases."""

    @pytest.fixture
    def workdir(self, tmp_path: Path) -> Path:
        """Create a temporary work directory."""
        return tmp_path

    def _make_simple_handler(self, node_id: str):
        """Create a simple async handler that writes an artifact."""

        async def handler(ctx):
            artifact = ctx.workspace.write(f"{node_id}.txt", node_id)
            return NodeResult(
                artifacts=[artifact],
                tokens=10,
                cost_usd=0.001,
                summary=f"Executed {node_id}",
            )

        return handler

    # ============================================================
    # CASE 1: Mutating node with handler that always fails
    # ============================================================

    @pytest.mark.asyncio
    async def test_case1_mutating_node_always_fails(self, workdir: Path):
        """Case 1: Mutating node writes bad file and fails every attempt.

        Assert: retries happen twice (max_retries=2), each failure triggers
        rollback (bad file gone), then safe_stop.json exists with reason,
        audit log contains retry, rollback, safe_stop decisions in order,
        with valid hash chain.
        """
        call_count = {"count": 0}

        specs = [
            NodeSpec(
                id="mutating_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=2,
                mutates=True,
            ),
        ]

        async def failing_handler(ctx):
            call_count["count"] += 1
            # Write a bad file that should be rolled back
            ctx.workspace.write("bad_output.txt", f"bad content attempt {call_count['count']}")
            # Then raise an exception to simulate failure
            raise ValueError(f"Intentional failure on attempt {call_count['count']}")

        handlers = {"mutating_node": failing_handler}

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="failure-injection-case1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be FAILED after exhausting retries
        assert final_state.nodes["mutating_node"].status == Status.FAILED
        # Should have attempted 2 retries (max_retries=2)
        assert final_state.nodes["mutating_node"].attempts == 2
        # Handler called 3 times (initial + 2 retries)
        assert call_count["count"] == 3

        # bad_output.txt should be GONE (rolled back after each failure)
        bad_file = workdir / "bad_output.txt"
        assert not bad_file.exists(), "bad_output.txt should have been rolled back"

        # safe_stop.json should exist
        safe_stop_path = workdir / "safe_stop.json"
        assert safe_stop_path.exists(), "safe_stop.json should exist"
        safe_stop_data = json.loads(safe_stop_path.read_text())
        assert safe_stop_data["node"] == "mutating_node"
        assert "retries exhausted" in safe_stop_data["reason"]

        # Audit log should contain retry, rollback, and safe_stop decisions in order
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        [r["decision"] for r in records if r["node"] == "mutating_node"]

        # Should have: started (3 times), rollback (2 times), retry (2 times), safe_stop (1 time)
        # Order of failure-related decisions: rollback -> retry -> rollback -> retry -> safe_stop
        [r["decision"] for r in records if r["node"] == "mutating_node"]

        # Verify retry records exist (2 retries)
        retry_records = [
            r for r in records if r["decision"] == "retry" and r["node"] == "mutating_node"
        ]
        assert len(retry_records) == 2, f"Expected 2 retry records, got {len(retry_records)}"

        # Verify rollback records exist (3 rollbacks - one after each of 3 failed attempts)
        rollback_records = [
            r for r in records if r["decision"] == "rollback" and r["node"] == "mutating_node"
        ]
        assert len(rollback_records) == 3, (
            f"Expected 3 rollback records, got {len(rollback_records)}"
        )

        # Verify safe_stop record exists
        safe_stop_records = [
            r for r in records if r["decision"] == "safe_stop" and r["node"] == "mutating_node"
        ]
        assert len(safe_stop_records) == 1, (
            f"Expected 1 safe_stop record, got {len(safe_stop_records)}"
        )

        # Verify order: rollback -> retry -> rollback -> retry -> rollback -> safe_stop
        # (3 attempts, 2 retries; 3rd attempt fails -> rollback -> retries exhausted
        # -> safe_stop, no retry)
        failure_sequence = []
        for r in records:
            if r["node"] == "mutating_node" and r["decision"] in ("rollback", "retry", "safe_stop"):
                failure_sequence.append(r["decision"])

        expected_sequence = [
            "rollback",
            "retry",
            "rollback",
            "retry",
            "rollback",
            "safe_stop",
        ]
        assert failure_sequence == expected_sequence, (
            f"Expected decision sequence {expected_sequence}, got {failure_sequence}"
        )

        # Verify audit hash chain is valid
        assert audit.verify() is True, "Audit chain should verify"

    # ============================================================
    # CASE 2: Policy violation triggers immediate safe-stop
    # ============================================================

    @pytest.mark.asyncio
    async def test_case2_policy_violation_secret(self, workdir: Path):
        """Case 2a: Policy violation (AWS secret in file) triggers
        immediate safe-stop with NO retry."""
        specs = [
            NodeSpec(
                id="policy_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=2,
                mutates=True,
            ),
        ]

        call_count = {"count": 0}

        async def secret_handler(ctx):
            call_count["count"] += 1
            # Write file with AWS access key - this will raise PolicyError
            artifact = ctx.workspace.write("secret.txt", "AKIAIOSFODNN7EXAMPLE")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001)

        handlers = {"policy_node": secret_handler}

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="failure-injection-case2a",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be FAILED
        assert final_state.nodes["policy_node"].status == Status.FAILED
        # Handler should only be called ONCE (no retry on PolicyError)
        assert call_count["count"] == 1

        # secret.txt should be GONE (rolled back)
        secret_file = workdir / "secret.txt"
        assert not secret_file.exists(), "secret.txt should have been rolled back"

        # safe_stop.json should exist
        safe_stop_path = workdir / "safe_stop.json"
        assert safe_stop_path.exists()
        safe_stop_data = json.loads(safe_stop_path.read_text())
        assert safe_stop_data["node"] == "policy_node"
        assert "Policy violation" in safe_stop_data["reason"]

        # Audit should have rollback and safe_stop, but NO retry
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()

        retry_records = [
            r for r in records if r["decision"] == "retry" and r["node"] == "policy_node"
        ]
        assert len(retry_records) == 0, "Should NOT have retry records for PolicyError"

        rollback_records = [
            r for r in records if r["decision"] == "rollback" and r["node"] == "policy_node"
        ]
        assert len(rollback_records) == 1, "Should have 1 rollback record"

        safe_stop_records = [
            r for r in records if r["decision"] == "safe_stop" and r["node"] == "policy_node"
        ]
        # PolicyError triggers safe_stop twice in current engine (direct audit + _trigger_safe_stop)
        assert len(safe_stop_records) == 2, (
            f"Should have 2 safe_stop records for PolicyError, got {len(safe_stop_records)}"
        )

        # Order: rollback -> safe_stop -> safe_stop (no retry in between)
        failure_sequence = []
        for r in records:
            if r["node"] == "policy_node" and r["decision"] in ("rollback", "retry", "safe_stop"):
                failure_sequence.append(r["decision"])

        expected_sequence = ["rollback", "safe_stop", "safe_stop"]
        assert failure_sequence == expected_sequence, (
            f"Expected {expected_sequence}, got {failure_sequence}"
        )

        # Audit chain should verify
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_case2_policy_violation_path_traversal(self, workdir: Path):
        """Case 2b: Policy violation (path traversal ..) triggers
        immediate safe-stop with NO retry."""
        specs = [
            NodeSpec(
                id="policy_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=2,
                mutates=True,
            ),
        ]

        call_count = {"count": 0}

        async def path_traversal_handler(ctx):
            call_count["count"] += 1
            # Try to write to a path with directory traversal - will raise PolicyError
            # The check_path function blocks paths with ".."
            artifact = ctx.workspace.write("../evil.txt", "malicious content")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001)

        handlers = {"policy_node": path_traversal_handler}

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="failure-injection-case2b",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be FAILED
        assert final_state.nodes["policy_node"].status == Status.FAILED
        # Handler should only be called ONCE
        assert call_count["count"] == 1

        # safe_stop should be triggered
        assert final_state.safe_stop is not None
        assert "Policy violation" in final_state.safe_stop

        # Audit: no retry, just rollback -> safe_stop (twice for PolicyError)
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()

        retry_records = [
            r for r in records if r["decision"] == "retry" and r["node"] == "policy_node"
        ]
        assert len(retry_records) == 0

        rollback_records = [
            r for r in records if r["decision"] == "rollback" and r["node"] == "policy_node"
        ]
        assert len(rollback_records) == 1

        safe_stop_records = [
            r for r in records if r["decision"] == "safe_stop" and r["node"] == "policy_node"
        ]
        # PolicyError triggers safe_stop twice in current engine (direct audit + _trigger_safe_stop)
        assert len(safe_stop_records) == 2

        assert audit.verify() is True

    # ============================================================
    # CASE 3: Cost cap triggers safe-stop
    # ============================================================

    @pytest.mark.asyncio
    async def test_case3_cost_cap_safe_stop(self, workdir: Path):
        """Case 3: Cost cap trips safe-stop."""
        specs = [
            NodeSpec(
                id="expensive_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=2,
                mutates=False,
            ),
        ]

        async def expensive_handler(ctx):
            artifact = ctx.workspace.write("expensive.txt", "content")
            # Return high cost that exceeds cap
            return NodeResult(
                artifacts=[artifact],
                tokens=100,
                cost_usd=2.0,  # Exceeds cap of 1.0
                summary="Expensive operation",
            )

        handlers = {"expensive_node": expensive_handler}

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="failure-injection-case3",
            approvals=None,
            cost_cap_usd=1.0,  # Low cap
        )

        final_state = await engine.run()

        # Node should be FAILED (or DONE but safe_stop triggered after)
        # Actually the cost check happens after the node passes, so node is DONE
        # but safe_stop is triggered
        assert final_state.safe_stop is not None
        assert "Cost cap exceeded" in final_state.safe_stop

        # safe_stop.json should exist
        safe_stop_path = workdir / "safe_stop.json"
        assert safe_stop_path.exists()
        safe_stop_data = json.loads(safe_stop_path.read_text())
        assert safe_stop_data["node"] == "expensive_node"
        assert "Cost cap exceeded" in safe_stop_data["reason"]

        # Audit should have safe_stop record
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()

        safe_stop_records = [
            r for r in records if r["decision"] == "safe_stop" and r["node"] == "expensive_node"
        ]
        assert len(safe_stop_records) == 1

        # No retry or rollback for this case (node passed, then cost check failed)
        retry_records = [
            r for r in records if r["decision"] == "retry" and r["node"] == "expensive_node"
        ]
        assert len(retry_records) == 0

        rollback_records = [
            r for r in records if r["decision"] == "rollback" and r["node"] == "expensive_node"
        ]
        assert len(rollback_records) == 0

        assert audit.verify() is True

    # ============================================================
    # CASE 4: Non-retryable LLM API error triggers immediate safe-stop
    # ============================================================

    @pytest.mark.asyncio
    async def test_case4_non_retryable_llm_error(self, workdir: Path):
        """Case 4: Non-retryable LLM API error (4xx except 429) triggers
        immediate safe-stop with NO retry."""
        from orchestrator.llm.anthropic_client import NonRetryableLLMError

        specs = [
            NodeSpec(
                id="llm_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=2,
                mutates=True,
            ),
        ]

        call_count = {"count": 0}

        async def non_retryable_handler(ctx):
            call_count["count"] += 1
            # Write a file that should be rolled back
            ctx.workspace.write("output.txt", f"content attempt {call_count['count']}")
            # Raise a non-retryable error (simulating 404 Not Found)
            raise NonRetryableLLMError("Invalid request: model not found", 404)

        handlers = {"llm_node": non_retryable_handler}

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="failure-injection-case4",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be FAILED
        assert final_state.nodes["llm_node"].status == Status.FAILED
        # Handler should only be called ONCE (no retry on NonRetryableLLMError)
        assert call_count["count"] == 1

        # output.txt should be GONE (rolled back)
        output_file = workdir / "output.txt"
        assert not output_file.exists(), "output.txt should have been rolled back"

        # safe_stop.json should exist
        safe_stop_path = workdir / "safe_stop.json"
        assert safe_stop_path.exists()
        safe_stop_data = json.loads(safe_stop_path.read_text())
        assert safe_stop_data["node"] == "llm_node"
        assert "non-retryable error" in safe_stop_data["reason"]

        # Audit should have rollback and safe_stop, but NO retry
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()

        retry_records = [r for r in records if r["decision"] == "retry" and r["node"] == "llm_node"]
        assert len(retry_records) == 0, "Should NOT have retry records for NonRetryableLLMError"

        rollback_records = [
            r for r in records if r["decision"] == "rollback" and r["node"] == "llm_node"
        ]
        assert len(rollback_records) == 1, "Should have 1 rollback record"

        safe_stop_records = [
            r for r in records if r["decision"] == "safe_stop" and r["node"] == "llm_node"
        ]
        assert len(safe_stop_records) == 1, (
            f"Should have 1 safe_stop record, got {len(safe_stop_records)}"
        )

        # Verify safe_stop detail contains "non-retryable error"
        safe_stop_detail = safe_stop_records[0].get("detail", "")
        assert "non-retryable error" in safe_stop_detail, (
            f"safe_stop detail should mention non-retryable error: {safe_stop_detail}"
        )

        # Order: rollback -> safe_stop (no retry in between)
        failure_sequence = []
        for r in records:
            if r["node"] == "llm_node" and r["decision"] in ("rollback", "retry", "safe_stop"):
                failure_sequence.append(r["decision"])

        expected_sequence = ["rollback", "safe_stop"]
        assert failure_sequence == expected_sequence, (
            f"Expected {expected_sequence}, got {failure_sequence}"
        )

        # Audit chain should verify
        assert audit.verify() is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
