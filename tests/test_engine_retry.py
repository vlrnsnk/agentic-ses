"""Tests for orchestrator/engine.py - retries and safe-stop."""

import json
from pathlib import Path

import pytest

from orchestrator.engine import Engine
from orchestrator.llm.structured import StructuredOutputError
from orchestrator.models import NodeResult, NodeSpec, Status


class TestEngineRetry:
    """Tests for retry logic and safe-stop in Engine."""

    @pytest.fixture
    def workdir(self, tmp_path: Path) -> Path:
        """Create a temporary work directory."""
        return tmp_path

    @pytest.fixture
    def simple_specs(self) -> list[NodeSpec]:
        """Create a simple 2-node pipeline: a -> b."""
        return [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[]),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[]),
        ]

    def _make_handler(self, should_fail: bool = False, fail_until_attempt: int = 0):
        """Create a handler that fails or succeeds based on attempt count.

        Args:
            should_fail: If True, always fail.
            fail_until_attempt: Fail until this attempt number (1-indexed), then succeed.
        """
        call_count = {"count": 0}

        async def handler(ctx):
            call_count["count"] += 1
            attempt = call_count["count"]

            if should_fail or (fail_until_attempt > 0 and attempt <= fail_until_attempt):
                raise ValueError(f"Intentional failure on attempt {attempt}")

            path = f"output_{attempt}.txt"
            content = f"content from attempt {attempt}"
            artifact = ctx.workspace.write(path, content)
            return NodeResult(
                artifacts=[artifact],
                tokens=10,
                cost_usd=0.001,
                summary=f"Executed on attempt {attempt}",
            )

        return handler, call_count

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
    async def test_handler_fails_once_then_passes(
        self, workdir: Path, simple_specs: list[NodeSpec]
    ):
        """Handler fails once then passes -> DONE with attempts==1."""
        # Fail on first attempt (attempt 1), succeed on second
        handler, call_count = self._make_handler(fail_until_attempt=1)
        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[], max_retries=2),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=2),
        ]

        handlers = {
            "a": self._make_simple_handler("a"),
            "b": handler,
        }

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node b should be DONE
        assert final_state.nodes["b"].status == Status.DONE
        # attempts should be 1 (one retry)
        assert final_state.nodes["b"].attempts == 1
        # Handler should have been called twice
        assert call_count["count"] == 2

    @pytest.mark.asyncio
    async def test_handler_always_fails_triggers_safe_stop(
        self, workdir: Path, simple_specs: list[NodeSpec]
    ):
        """Handler always fails -> safe_stop.json exists, reason mentions node."""
        handler, call_count = self._make_handler(should_fail=True)
        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[], max_retries=2),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=2),
        ]

        handlers = {
            "a": self._make_simple_handler("a"),
            "b": handler,
        }

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node b should be FAILED
        assert final_state.nodes["b"].status == Status.FAILED
        # attempts should equal max_retries (2)
        assert final_state.nodes["b"].attempts == 2
        # Handler should have been called 3 times (initial + 2 retries)
        assert call_count["count"] == 3

        # safe_stop.json should exist
        safe_stop_path = workdir / "safe_stop.json"
        assert safe_stop_path.exists()

        safe_stop_data = json.loads(safe_stop_path.read_text())
        assert safe_stop_data["node"] == "b"
        assert "retries exhausted" in safe_stop_data["reason"]
        assert "ts" in safe_stop_data

        # state.safe_stop should be set
        assert final_state.safe_stop is not None
        assert "retries exhausted" in final_state.safe_stop
        assert "b" in final_state.safe_stop

    @pytest.mark.asyncio
    async def test_cost_over_cap_triggers_safe_stop(
        self, workdir: Path, simple_specs: list[NodeSpec]
    ):
        """Cost over cap -> safe-stop."""
        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[], max_retries=2),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=2),
        ]

        # Handler that returns high cost
        async def expensive_handler(ctx):
            artifact = ctx.workspace.write("expensive.txt", "content")
            return NodeResult(
                artifacts=[artifact],
                tokens=100,
                cost_usd=2.0,  # This will push total over cap
                summary="Expensive operation",
            )

        async def handler_a(ctx):
            artifact = ctx.workspace.write("a.txt", "a")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.5, summary="a")

        handlers = {
            "a": handler_a,
            "b": expensive_handler,
        }

        # Set cost cap low
        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
            cost_cap_usd=1.0,  # a costs 0.5, b costs 2.0 -> total 2.5 > 1.0
        )

        final_state = await engine.run()

        # safe_stop should be triggered
        assert final_state.safe_stop is not None
        assert "Cost cap exceeded" in final_state.safe_stop

        # safe_stop.json should exist
        safe_stop_path = workdir / "safe_stop.json"
        assert safe_stop_path.exists()

        safe_stop_data = json.loads(safe_stop_path.read_text())
        assert "Cost cap exceeded" in safe_stop_data["reason"]

    @pytest.mark.asyncio
    async def test_policy_error_triggers_immediate_safe_stop_no_retry(self, workdir: Path):
        """PolicyError -> immediate safe-stop (no retry)."""
        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[], max_retries=2),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=2),
        ]

        call_count = {"count": 0}

        async def policy_violating_handler(ctx):
            call_count["count"] += 1
            # This will raise PolicyError due to secret in content
            artifact = ctx.workspace.write("secret.txt", "password = 'abc123'")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001)

        async def handler_a(ctx):
            artifact = ctx.workspace.write("a.txt", "a")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001, summary="a")

        handlers = {
            "a": handler_a,
            "b": policy_violating_handler,
        }

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node b should be FAILED
        assert final_state.nodes["b"].status == Status.FAILED
        # Handler should only be called once (no retry on PolicyError)
        assert call_count["count"] == 1

        # safe_stop should be triggered immediately
        assert final_state.safe_stop is not None
        assert "Policy violation" in final_state.safe_stop

        # safe_stop.json should exist
        safe_stop_path = workdir / "safe_stop.json"
        assert safe_stop_path.exists()

        safe_stop_data = json.loads(safe_stop_path.read_text())
        assert safe_stop_data["node"] == "b"
        assert "Policy violation" in safe_stop_data["reason"]

    @pytest.mark.asyncio
    async def test_exit_gate_failure_triggers_retry(self, workdir: Path):
        """Exit gate failure triggers retry logic."""
        call_count = {"count": 0}

        specs = [
            NodeSpec(
                id="a",
                depends_on=[],
                entry_gates=[],
                exit_gates=["artifact_exists:output.txt"],  # Will fail first time
                max_retries=2,
            ),
        ]

        async def handler(ctx):
            call_count["count"] += 1
            if call_count["count"] == 1:
                # First attempt - don't write the file, so exit gate fails
                return NodeResult(artifacts=[], tokens=10, cost_usd=0.001, summary="No output")
            # Second attempt - write the file
            artifact = ctx.workspace.write("output.txt", "content")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Success")

        engine = Engine(
            specs=specs,
            handlers={"a": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be DONE after retry
        assert final_state.nodes["a"].status == Status.DONE
        # One retry
        assert final_state.nodes["a"].attempts == 1
        # Handler called twice
        assert call_count["count"] == 2

    @pytest.mark.asyncio
    async def test_exit_gate_failure_exhausts_retries(self, workdir: Path):
        """Exit gate failure exhausts retries -> safe-stop."""
        call_count = {"count": 0}

        specs = [
            NodeSpec(
                id="a",
                depends_on=[],
                entry_gates=[],
                exit_gates=["artifact_exists:output.txt"],  # Will always fail
                max_retries=2,
            ),
        ]

        async def handler(ctx):
            call_count["count"] += 1
            # Never write output.txt
            return NodeResult(artifacts=[], tokens=10, cost_usd=0.001, summary="No output")

        engine = Engine(
            specs=specs,
            handlers={"a": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be FAILED
        assert final_state.nodes["a"].status == Status.FAILED
        # Attempts should equal max_retries
        assert final_state.nodes["a"].attempts == 2
        # Handler called 3 times (initial + 2 retries)
        assert call_count["count"] == 3

        # safe_stop should be triggered
        assert final_state.safe_stop is not None
        assert "retries exhausted" in final_state.safe_stop

    @pytest.mark.asyncio
    async def test_audit_contains_retry_records(self, workdir: Path):
        """Audit log should contain retry records."""
        handler, _ = self._make_handler(fail_until_attempt=1)
        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[], max_retries=2),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=2),
        ]

        handlers = {
            "a": self._make_simple_handler("a"),
            "b": handler,
        }

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine.run()

        # Read audit log
        audit_path = workdir / "audit.jsonl"
        audit_lines = audit_path.read_text().strip().split("\n")
        audit_records = [json.loads(line) for line in audit_lines]

        # Should have retry record for node b
        retry_records = [r for r in audit_records if r["decision"] == "retry" and r["node"] == "b"]
        assert len(retry_records) == 1
        assert "attempt 1" in retry_records[0]["detail"]

        # Should have passed record for node b
        passed_records = [
            r for r in audit_records if r["decision"] == "passed" and r["node"] == "b"
        ]
        assert len(passed_records) == 1

    @pytest.mark.asyncio
    async def test_audit_contains_safe_stop_record(self, workdir: Path):
        """Audit log should contain safe_stop record."""
        handler, _ = self._make_handler(should_fail=True)
        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[], max_retries=1),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=1),
        ]

        handlers = {
            "a": self._make_simple_handler("a"),
            "b": handler,
        }

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine.run()

        # Read audit log
        audit_path = workdir / "audit.jsonl"
        audit_lines = audit_path.read_text().strip().split("\n")
        audit_records = [json.loads(line) for line in audit_lines]

        # Should have safe_stop record
        safe_stop_records = [
            r for r in audit_records if r["decision"] == "safe_stop" and r["node"] == "b"
        ]
        assert len(safe_stop_records) == 1
        assert "retries exhausted" in safe_stop_records[0]["detail"]

    @pytest.mark.asyncio
    async def test_structured_output_error_cost_accounted_in_state_and_audit(self, workdir: Path):
        """Handler raising StructuredOutputError with tokens/cost_usd increments state.cost_usd
        and audit retry/safe_stop records show tokens and cost_usd."""
        call_count = {"count": 0}

        async def failing_handler(ctx):
            call_count["count"] += 1
            # Raise StructuredOutputError with tokens and cost_usd
            raise StructuredOutputError(
                "Failed to get valid JSON",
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
            cost_cap_usd=10.0,  # High cap so we don't hit it
        )

        final_state = await engine.run()

        # Node b should be FAILED after retries exhausted
        assert final_state.nodes["b"].status == Status.FAILED
        # Handler should be called 3 times (initial + 2 retries)
        assert call_count["count"] == 3
        # attempts should equal max_retries (2)
        assert final_state.nodes["b"].attempts == 2

        # state.cost_usd should include cost from all 3 failed attempts (0.01 * 3 = 0.03)
        # plus node a's cost (0.001) = 0.031
        assert final_state.cost_usd == 0.031

        # Read audit log
        audit_path = workdir / "audit.jsonl"
        audit_lines = audit_path.read_text().strip().split("\n")
        audit_records = [json.loads(line) for line in audit_lines]

        # Should have 2 retry records for node b (attempt 1 and attempt 2)
        retry_records = [r for r in audit_records if r["decision"] == "retry" and r["node"] == "b"]
        assert len(retry_records) == 2
        # Each retry record should show tokens=500 and cost_usd=0.01
        for retry_record in retry_records:
            assert retry_record.get("tokens") == 500
            assert retry_record.get("cost_usd") == 0.01

        # Should have safe_stop record with tokens and cost_usd
        safe_stop_records = [
            r for r in audit_records if r["decision"] == "safe_stop" and r["node"] == "b"
        ]
        assert len(safe_stop_records) == 1
        safe_stop_record = safe_stop_records[0]
        # The safe_stop is triggered after the third exception (retry exhausted)
        # The exception tokens=500, cost_usd=0.01 are passed to _trigger_safe_stop
        assert safe_stop_record.get("tokens") == 500
        assert safe_stop_record.get("cost_usd") == 0.01

    @pytest.mark.asyncio
    async def test_exit_gate_failure_retry_includes_gate_reason(self, workdir: Path):
        """Exit gate failure retry audit record should include the gate failure reason."""
        call_count = {"count": 0}

        specs = [
            NodeSpec(
                id="a",
                depends_on=[],
                entry_gates=[],
                exit_gates=["artifact_exists:output.txt"],  # Will fail first time
                max_retries=2,
            ),
        ]

        async def handler(ctx):
            call_count["count"] += 1
            if call_count["count"] == 1:
                # First attempt - don't write the file, so exit gate fails
                return NodeResult(artifacts=[], tokens=10, cost_usd=0.001, summary="No output")
            # Second attempt - write the file
            artifact = ctx.workspace.write("output.txt", "content")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Success")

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

        # Should have gate_failed record with reason
        gate_failed_records = [
            r for r in audit_records if r["decision"] == "gate_failed" and r["node"] == "a"
        ]
        assert len(gate_failed_records) == 1
        gate_reason = gate_failed_records[0]["detail"]
        assert "Artifact not found: output.txt" in gate_reason

        # Should have retry record that includes the gate reason
        retry_records = [r for r in audit_records if r["decision"] == "retry" and r["node"] == "a"]
        assert len(retry_records) == 1
        retry_detail = retry_records[0]["detail"]
        assert "Exit gate failed (attempt 1/2)" in retry_detail
        assert gate_reason in retry_detail, f"Gate reason not in retry detail: {retry_detail}"

    @pytest.mark.asyncio
    async def test_exit_gate_failure_safe_stop_includes_gate_reason(self, workdir: Path):
        """Exit gate failure exhausting retries should include gate reason in safe_stop."""
        call_count = {"count": 0}

        specs = [
            NodeSpec(
                id="a",
                depends_on=[],
                entry_gates=[],
                exit_gates=["artifact_exists:output.txt"],  # Will always fail
                max_retries=1,  # Only 1 retry
            ),
        ]

        async def handler(ctx):
            call_count["count"] += 1
            # Never write output.txt
            return NodeResult(artifacts=[], tokens=10, cost_usd=0.001, summary="No output")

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

        # Should have gate_failed records with reason (one per attempt)
        gate_failed_records = [
            r for r in audit_records if r["decision"] == "gate_failed" and r["node"] == "a"
        ]
        assert len(gate_failed_records) == 2  # Initial attempt + 1 retry
        gate_reason = gate_failed_records[0]["detail"]
        assert "Artifact not found: output.txt" in gate_reason
        # Both should have the same reason
        assert gate_failed_records[1]["detail"] == gate_reason

        # Should have retry record that includes the gate reason
        retry_records = [r for r in audit_records if r["decision"] == "retry" and r["node"] == "a"]
        assert len(retry_records) == 1
        retry_detail = retry_records[0]["detail"]
        assert "Exit gate failed (attempt 1/1)" in retry_detail
        assert gate_reason in retry_detail

        # Should have safe_stop record that includes the gate reason
        safe_stop_records = [
            r for r in audit_records if r["decision"] == "safe_stop" and r["node"] == "a"
        ]
        assert len(safe_stop_records) == 1
        safe_stop_detail = safe_stop_records[0]["detail"]
        assert "retries exhausted: a" in safe_stop_detail
        msg = f"Gate reason not in safe_stop detail: {safe_stop_detail}"
        assert gate_reason in safe_stop_detail, msg

    @pytest.mark.asyncio
    async def test_entry_gate_failure_includes_reason_in_gate_failed(self, workdir: Path):
        """Entry gate failure should include reason in gate_failed audit record."""
        specs = [
            NodeSpec(
                id="a",
                depends_on=[],
                entry_gates=["artifact_exists:missing.txt"],  # Will fail
                exit_gates=[],
                max_retries=0,
            ),
        ]

        async def handler(ctx):
            artifact = ctx.workspace.write("output.txt", "content")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Success")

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

        # Should have gate_failed record with reason
        gate_failed_records = [
            r for r in audit_records if r["decision"] == "gate_failed" and r["node"] == "a"
        ]
        assert len(gate_failed_records) == 1
        gate_reason = gate_failed_records[0]["detail"]
        assert "Artifact not found: missing.txt" in gate_reason


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
