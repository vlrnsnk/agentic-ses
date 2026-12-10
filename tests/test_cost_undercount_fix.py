"""Tests for cost undercount fix - verifies that tokens and cost are properly counted
for failed attempts, exit-gate failures, and safe-stop records."""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.engine import Engine
from orchestrator.llm.structured import StructuredOutputError
from orchestrator.metrics import compute_metrics
from orchestrator.models import NodeResult, NodeSpec, Status


class TestCostUndercountFix:
    """Tests for the cost undercount fix."""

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

    @pytest.mark.asyncio
    async def test_three_failed_attempts_then_success_metrics(self, workdir: Path):
        """Three failed attempts (500 tokens, $0.01 each) followed by one success
        should give total_tokens=2000 and total_cost=0.04 in compute_metrics.

        Each failed attempt raises StructuredOutputError with tokens=500, cost_usd=0.01.
        The 4th attempt succeeds with tokens=500, cost_usd=0.01.
        Total: 4 * 500 = 2000 tokens, 4 * 0.01 = 0.04 cost.
        """
        call_count = {"count": 0}

        async def failing_then_success_handler(ctx):
            call_count["count"] += 1
            attempt = call_count["count"]
            if attempt <= 3:
                # Fail with StructuredOutputError carrying usage
                raise StructuredOutputError(
                    f"Failed on attempt {attempt}",
                    tokens=500,
                    cost_usd=0.01,
                )
            # Success on 4th attempt
            artifact = ctx.workspace.write("output.txt", "success")
            return NodeResult(
                artifacts=[artifact],
                tokens=500,
                cost_usd=0.01,
                summary="Success on attempt 4",
            )

        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[], max_retries=3),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=3),
        ]

        handlers = {
            "a": self._make_simple_handler("a"),
            "b": failing_then_success_handler,
        }

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
            cost_cap_usd=10.0,
        )

        final_state = await engine.run()

        # Node b should be DONE
        assert final_state.nodes["b"].status == Status.DONE
        # 3 retries (attempts = 3)
        assert final_state.nodes["b"].attempts == 3
        # Handler called 4 times
        assert call_count["count"] == 4

        # Read audit log
        audit_path = workdir / "audit.jsonl"
        audit_lines = audit_path.read_text().strip().split("\n")
        audit_records = [json.loads(line) for line in audit_lines]

        # Should have 3 retry records for node b (each with tokens=500, cost_usd=0.01)
        retry_records = [r for r in audit_records if r["decision"] == "retry" and r["node"] == "b"]
        assert len(retry_records) == 3
        for retry_record in retry_records:
            assert retry_record.get("tokens") == 500
            assert retry_record.get("cost_usd") == 0.01

        # Should have 1 passed record for node b (with tokens=500, cost_usd=0.01)
        passed_records = [
            r for r in audit_records if r["decision"] == "passed" and r["node"] == "b"
        ]
        assert len(passed_records) == 1
        assert passed_records[0].get("tokens") == 500
        assert passed_records[0].get("cost_usd") == 0.01

        # Compute metrics
        metrics = compute_metrics(audit_path)

        # Total: node a (10 tokens, 0.001 cost) + node b
        # (4 * 500 = 2000 tokens, 4 * 0.01 = 0.04 cost)
        # = 2010 tokens, 0.041 cost
        assert metrics["total_tokens"] == 2010, (
            f"Expected 2010 tokens, got {metrics['total_tokens']}"
        )
        assert metrics["total_cost_usd"] == 0.041, (
            f"Expected 0.041 cost, got {metrics['total_cost_usd']}"
        )

    @pytest.mark.asyncio
    async def test_successful_handler_then_exit_gate_failure_then_success(self, workdir: Path):
        """A successful handler with an exit-gate failure then a successful retry
        should count both calls once (total 2 calls worth of tokens/cost).

        First attempt: handler succeeds (10 tokens, $0.001), but exit gate fails
        Second attempt: handler succeeds (10 tokens, $0.001), exit gate passes
        Total: 20 tokens, $0.002
        """
        call_count = {"count": 0}

        specs = [
            NodeSpec(
                id="a",
                depends_on=[],
                entry_gates=[],
                exit_gates=["artifact_exists:output.txt"],
                max_retries=2,
            ),
        ]

        async def handler(ctx):
            call_count["count"] += 1
            attempt = call_count["count"]
            if attempt == 1:
                # First attempt - handler succeeds but doesn't write output.txt
                # so exit gate will fail
                return NodeResult(
                    artifacts=[], tokens=10, cost_usd=0.001, summary="Handler OK, no output"
                )
            # Second attempt - write the file so exit gate passes
            artifact = ctx.workspace.write("output.txt", "content")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Handler OK, wrote output"
            )

        engine = Engine(
            specs=specs,
            handlers={"a": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine.run()

        # Read audit log
        audit_path = workdir / "audit.jsonl"
        audit_lines = audit_path.read_text().strip().split("\n")
        audit_records = [json.loads(line) for line in audit_lines]

        # Should have gate_failed record (0 tokens, 0 cost)
        gate_failed_records = [
            r for r in audit_records if r["decision"] == "gate_failed" and r["node"] == "a"
        ]
        assert len(gate_failed_records) == 1
        assert gate_failed_records[0].get("tokens") == 0
        assert gate_failed_records[0].get("cost_usd") == 0.0

        # Should have 1 retry record with the FIRST handler's tokens/cost (10, 0.001)
        retry_records = [r for r in audit_records if r["decision"] == "retry" and r["node"] == "a"]
        assert len(retry_records) == 1
        assert retry_records[0].get("tokens") == 10
        assert retry_records[0].get("cost_usd") == 0.001

        # Should have 1 passed record with the SECOND handler's tokens/cost (10, 0.001)
        passed_records = [
            r for r in audit_records if r["decision"] == "passed" and r["node"] == "a"
        ]
        assert len(passed_records) == 1
        assert passed_records[0].get("tokens") == 10
        assert passed_records[0].get("cost_usd") == 0.001

        # Compute metrics - should sum both calls (20 tokens, 0.002 cost)
        metrics = compute_metrics(audit_path)
        assert metrics["total_tokens"] == 20, f"Expected 20 tokens, got {metrics['total_tokens']}"
        assert metrics["total_cost_usd"] == 0.002, (
            f"Expected 0.002 cost, got {metrics['total_cost_usd']}"
        )

    @pytest.mark.asyncio
    async def test_safe_stop_carries_final_failed_attempt_usage(self, workdir: Path):
        """The safe_stop record should carry the usage of the final failed attempt.

        Handler fails 3 times (max_retries=2) with StructuredOutputError carrying
        tokens=500, cost_usd=0.01 each time.
        The safe_stop record should have tokens=500, cost_usd=0.01 (from the 3rd attempt).
        """
        call_count = {"count": 0}

        async def failing_handler(ctx):
            call_count["count"] += 1
            # Always fail with StructuredOutputError carrying usage
            raise StructuredOutputError(
                f"Failed on attempt {call_count['count']}",
                tokens=500,
                cost_usd=0.01,
            )

        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[], max_retries=2),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=2),
        ]

        handlers = {
            "a": self._make_simple_handler("a"),
            "b": failing_handler,
        }

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
            cost_cap_usd=10.0,
        )

        final_state = await engine.run()

        # Node b should be FAILED
        assert final_state.nodes["b"].status == Status.FAILED
        # 2 retries exhausted (attempts = 2)
        assert final_state.nodes["b"].attempts == 2
        # Handler called 3 times (initial + 2 retries)
        assert call_count["count"] == 3

        # Read audit log
        audit_path = workdir / "audit.jsonl"
        audit_lines = audit_path.read_text().strip().split("\n")
        audit_records = [json.loads(line) for line in audit_lines]

        # Should have 2 retry records for node b (each with tokens=500, cost_usd=0.01)
        retry_records = [r for r in audit_records if r["decision"] == "retry" and r["node"] == "b"]
        assert len(retry_records) == 2
        for retry_record in retry_records:
            assert retry_record.get("tokens") == 500
            assert retry_record.get("cost_usd") == 0.01

        # Should have safe_stop record with tokens=500, cost_usd=0.01 (from final attempt)
        safe_stop_records = [
            r for r in audit_records if r["decision"] == "safe_stop" and r["node"] == "b"
        ]
        assert len(safe_stop_records) == 1
        safe_stop_record = safe_stop_records[0]
        assert safe_stop_record.get("tokens") == 500
        assert safe_stop_record.get("cost_usd") == 0.01

        # Compute metrics - should sum all 3 attempts (1500 tokens, 0.03 cost)
        # plus node a (10 tokens, 0.001 cost) = 1510 tokens, 0.031 cost
        metrics = compute_metrics(audit_path)
        assert metrics["total_tokens"] == 1510, (
            f"Expected 1510 tokens, got {metrics['total_tokens']}"
        )
        assert metrics["total_cost_usd"] == 0.031, (
            f"Expected 0.031 cost, got {metrics['total_cost_usd']}"
        )

    @pytest.mark.asyncio
    async def test_no_double_counting_across_record_types(self, workdir: Path):
        """Verify that no record type double counts - each LLM call appears exactly once
        across passed/retry/safe_stop records.

        This test runs a scenario with multiple failure types and verifies the total
        tokens/cost matches the actual number of LLM calls made.
        """
        call_counts = {"handler1": 0, "handler2": 0, "handler3": 0}

        async def make_failing_handler(name: str, fail_count: int, tokens: int, cost: float):
            async def handler(ctx):
                call_counts[name] += 1
                if call_counts[name] <= fail_count:
                    raise StructuredOutputError(
                        f"{name} failed",
                        tokens=tokens,
                        cost_usd=cost,
                    )
                artifact = ctx.workspace.write(f"{name}_output.txt", "success")
                return NodeResult(
                    artifacts=[artifact],
                    tokens=tokens,
                    cost_usd=cost,
                    summary=f"{name} success",
                )

            return handler

        async def make_exit_gate_failing_handler(name: str, tokens: int, cost: float):
            async def handler(ctx):
                call_counts[name] += 1
                attempt = call_counts[name]
                if attempt == 1:
                    # First attempt succeeds but exit gate will fail
                    return NodeResult(
                        artifacts=[], tokens=tokens, cost_usd=cost, summary="Handler OK"
                    )
                # Second attempt succeeds and writes file
                artifact = ctx.workspace.write(f"{name}_output.txt", "content")
                return NodeResult(
                    artifacts=[artifact], tokens=tokens, cost_usd=cost, summary="Handler OK"
                )

            return handler

        specs = [
            NodeSpec(
                id="handler1", depends_on=[], entry_gates=[], exit_gates=[], max_retries=2
            ),  # 2 fails then success = 3 calls
            NodeSpec(
                id="handler2", depends_on=[], entry_gates=[], exit_gates=[], max_retries=1
            ),  # 1 fail then success = 2 calls
            NodeSpec(
                id="handler3",
                depends_on=[],
                entry_gates=[],
                exit_gates=["artifact_exists:handler3_output.txt"],
                max_retries=1,
            ),  # 1 exit gate fail then success = 2 calls
        ]

        handlers = {
            "handler1": await make_failing_handler(
                "handler1", 2, 100, 0.005
            ),  # 3 calls * 100 = 300 tokens
            "handler2": await make_failing_handler(
                "handler2", 1, 200, 0.01
            ),  # 2 calls * 200 = 400 tokens
            "handler3": await make_exit_gate_failing_handler(
                "handler3", 50, 0.002
            ),  # 2 calls * 50 = 100 tokens
        }

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
            cost_cap_usd=10.0,
        )

        await engine.run()

        # Verify call counts
        assert call_counts["handler1"] == 3  # 2 fails + 1 success
        assert call_counts["handler2"] == 2  # 1 fail + 1 success
        assert call_counts["handler3"] == 2  # 1 exit gate fail + 1 success

        # Expected totals:
        # handler1: 3 calls * 100 tokens = 300 tokens, 3 * 0.005 = 0.015 cost
        # handler2: 2 calls * 200 tokens = 400 tokens, 2 * 0.01 = 0.02 cost
        # handler3: 2 calls * 50 tokens = 100 tokens, 2 * 0.002 = 0.004 cost
        # Total: 800 tokens, 0.039 cost
        expected_tokens = 800
        expected_cost = 0.039

        # Read audit log and verify no double counting
        audit_path = workdir / "audit.jsonl"
        audit_lines = audit_path.read_text().strip().split("\n")
        audit_records = [json.loads(line) for line in audit_lines]

        # Sum tokens/cost from all records that should carry usage (passed, retry, safe_stop)
        total_tokens_from_audit = 0
        total_cost_from_audit = 0.0
        for record in audit_records:
            decision = record.get("decision", "")
            if decision in ("passed", "retry", "safe_stop"):
                total_tokens_from_audit += record.get("tokens", 0)
                total_cost_from_audit += record.get("cost_usd", 0.0)

        # The audit records should sum to expected totals (no double counting)
        assert total_tokens_from_audit == expected_tokens, (
            f"Audit tokens {total_tokens_from_audit} != expected {expected_tokens}"
        )
        assert abs(total_cost_from_audit - expected_cost) < 0.0001, (
            f"Audit cost {total_cost_from_audit} != expected {expected_cost}"
        )

        # Compute metrics should match
        metrics = compute_metrics(audit_path)
        assert metrics["total_tokens"] == expected_tokens
        assert abs(metrics["total_cost_usd"] - expected_cost) < 0.0001

    @pytest.mark.asyncio
    async def test_metrics_compute_only_from_passed_retry_safe_stop(self, workdir: Path):
        """Test that compute_metrics only sums from passed, retry, safe_stop records,
        NOT from started, gate_failed, rollback, approval_*, replan records."""
        # Create a fixture with various record types
        fixture = [
            # Node a: clean pass
            {
                "ts": "2024-01-01T10:00:00Z",
                "run_id": "test",
                "node": "a",
                "decision": "started",
                "cost_usd": 0.01,
                "tokens": 100,
                "prev_hash": "GENESIS",
                "hash": "h1",
            },
            {
                "ts": "2024-01-01T10:00:01Z",
                "run_id": "test",
                "node": "a",
                "decision": "passed",
                "cost_usd": 0.01,
                "tokens": 100,
                "prev_hash": "h1",
                "hash": "h2",
            },
            # Node b: gate_failed (0 tokens/cost), retry (has tokens/cost), passed (has tokens/cost)
            {
                "ts": "2024-01-01T10:00:02Z",
                "run_id": "test",
                "node": "b",
                "decision": "started",
                "cost_usd": 0.02,
                "tokens": 200,
                "prev_hash": "h2",
                "hash": "h3",
            },
            {
                "ts": "2024-01-01T10:00:03Z",
                "run_id": "test",
                "node": "b",
                "decision": "gate_failed",
                "cost_usd": 0.0,
                "tokens": 0,
                "detail": "gate failed",
                "prev_hash": "h3",
                "hash": "h4",
            },
            {
                "ts": "2024-01-01T10:00:04Z",
                "run_id": "test",
                "node": "b",
                "decision": "retry",
                "cost_usd": 0.02,
                "tokens": 200,
                "detail": "retry 1",
                "prev_hash": "h4",
                "hash": "h5",
            },
            {
                "ts": "2024-01-01T10:00:05Z",
                "run_id": "test",
                "node": "b",
                "decision": "started",
                "cost_usd": 0.02,
                "tokens": 200,
                "prev_hash": "h5",
                "hash": "h6",
            },
            {
                "ts": "2024-01-01T10:00:06Z",
                "run_id": "test",
                "node": "b",
                "decision": "passed",
                "cost_usd": 0.02,
                "tokens": 200,
                "prev_hash": "h6",
                "hash": "h7",
            },
            # Node c: rollback (0 tokens/cost), safe_stop (has tokens/cost from final attempt)
            {
                "ts": "2024-01-01T10:00:07Z",
                "run_id": "test",
                "node": "c",
                "decision": "started",
                "cost_usd": 0.03,
                "tokens": 300,
                "prev_hash": "h7",
                "hash": "h8",
            },
            {
                "ts": "2024-01-01T10:00:08Z",
                "run_id": "test",
                "node": "c",
                "decision": "rollback",
                "cost_usd": 0.0,
                "tokens": 0,
                "detail": "rolled back",
                "prev_hash": "h8",
                "hash": "h9",
            },
            {
                "ts": "2024-01-01T10:00:09Z",
                "run_id": "test",
                "node": "c",
                "decision": "safe_stop",
                "cost_usd": 0.03,
                "tokens": 300,
                "detail": "retries exhausted",
                "prev_hash": "h9",
                "hash": "h10",
            },
            # Node d: approval_requested (0), approved (0), passed (has tokens/cost)
            {
                "ts": "2024-01-01T10:00:10Z",
                "run_id": "test",
                "node": "d",
                "decision": "started",
                "cost_usd": 0.04,
                "tokens": 400,
                "prev_hash": "h10",
                "hash": "h11",
            },
            {
                "ts": "2024-01-01T10:00:11Z",
                "run_id": "test",
                "node": "d",
                "decision": "approval_requested",
                "cost_usd": 0.0,
                "tokens": 0,
                "detail": "",
                "prev_hash": "h11",
                "hash": "h12",
            },
            {
                "ts": "2024-01-01T10:00:12Z",
                "run_id": "test",
                "node": "d",
                "decision": "approved",
                "cost_usd": 0.0,
                "tokens": 0,
                "detail": "",
                "prev_hash": "h12",
                "hash": "h13",
            },
            {
                "ts": "2024-01-01T10:00:13Z",
                "run_id": "test",
                "node": "d",
                "decision": "passed",
                "cost_usd": 0.04,
                "tokens": 400,
                "prev_hash": "h13",
                "hash": "h14",
            },
            # Node e: replan (0 tokens/cost)
            {
                "ts": "2024-01-01T10:00:14Z",
                "run_id": "test",
                "node": "engine",
                "decision": "replan",
                "cost_usd": 0.0,
                "tokens": 0,
                "detail": "stale: ...",
                "prev_hash": "h14",
                "hash": "h15",
            },
        ]

        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
            for record in fixture:
                f.write(json.dumps(record) + "\n")
            audit_path = Path(f.name)

        try:
            metrics = compute_metrics(audit_path)

            # Expected: only sum from passed, retry, safe_stop
            # Node a: passed = 100 tokens, 0.01 cost
            # Node b: retry = 200 tokens, 0.02 cost + passed = 200 tokens,
            # 0.02 cost = 400 tokens, 0.04 cost
            # Node c: safe_stop = 300 tokens, 0.03 cost
            # Node d: passed = 400 tokens, 0.04 cost
            # Total: 100 + 400 + 300 + 400 = 1200 tokens,
            # 0.01 + 0.04 + 0.03 + 0.04 = 0.12 cost
            assert metrics["total_tokens"] == 1200, (
                f"Expected 1200 tokens, got {metrics['total_tokens']}"
            )
            assert metrics["total_cost_usd"] == 0.12, (
                f"Expected 0.12 cost, got {metrics['total_cost_usd']}"
            )
        finally:
            audit_path.unlink()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
