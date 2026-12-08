"""Tests for orchestrator/engine.py - rollback on failure."""

from pathlib import Path

import pytest

from orchestrator.audit import AuditLog
from orchestrator.engine import Engine
from orchestrator.models import NodeResult, NodeSpec, Status


class TestEngineRollback:
    """Tests for rollback functionality in Engine."""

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
    async def test_mutating_node_exit_gate_fails_rollback(self, workdir: Path):
        """Handler writes bad.txt then exit gate fails -> bad.txt gone, audit has rollback."""
        call_count = {"count": 0}

        specs = [
            NodeSpec(
                id="mutating_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=["artifact_exists:output.txt"],  # Will fail - file not created
                max_retries=0,
                mutates=True,
            ),
        ]

        async def handler(ctx):
            call_count["count"] += 1
            # Write bad.txt (the "mutating" change)
            artifact = ctx.workspace.write("bad.txt", "this should be rolled back")
            # Don't write output.txt, so exit gate fails
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Wrote bad.txt"
            )

        engine = Engine(
            specs=specs,
            handlers={"mutating_node": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be FAILED
        assert final_state.nodes["mutating_node"].status == Status.FAILED

        # bad.txt should be gone (rolled back)
        bad_file = workdir / "bad.txt"
        assert not bad_file.exists(), "bad.txt should have been rolled back"

        # Check audit has rollback record
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "rollback" in decisions, f"Expected rollback in audit decisions: {decisions}"

        # Find the rollback record
        rollback_records = [
            r for r in records if r["decision"] == "rollback" and r["node"] == "mutating_node"
        ]
        assert len(rollback_records) == 1
        assert "rolled back" in rollback_records[0]["detail"].lower()

        # Audit chain should still verify
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_successful_mutating_node_keeps_files(self, workdir: Path):
        """A successful mutating node keeps its files."""
        specs = [
            NodeSpec(
                id="mutating_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=0,
                mutates=True,
            ),
        ]

        async def handler(ctx):
            # Write a file
            artifact = ctx.workspace.write("good.txt", "this should stay")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Wrote good.txt"
            )

        engine = Engine(
            specs=specs,
            handlers={"mutating_node": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be DONE
        assert final_state.nodes["mutating_node"].status == Status.DONE

        # good.txt should exist
        good_file = workdir / "good.txt"
        assert good_file.exists(), "good.txt should exist after successful mutating node"
        assert good_file.read_text() == "this should stay"

        # Check audit - should NOT have rollback record
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "rollback" not in decisions, (
            f"Should not have rollback for successful node: {decisions}"
        )

        # Should have passed
        assert "passed" in decisions

        # Audit chain should verify
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_mutating_node_handler_exception_rollback(self, workdir: Path):
        """Handler exception on mutating node -> rollback."""
        specs = [
            NodeSpec(
                id="mutating_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=0,  # No retries
                mutates=True,
            ),
        ]

        async def failing_handler(ctx):
            # Write a file first
            ctx.workspace.write("should_be_rolled_back.txt", "content")
            # Then raise exception
            raise ValueError("Handler failed intentionally")

        engine = Engine(
            specs=specs,
            handlers={"mutating_node": failing_handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be FAILED
        assert final_state.nodes["mutating_node"].status == Status.FAILED

        # File should be gone (rolled back)
        rolled_back_file = workdir / "should_be_rolled_back.txt"
        assert not rolled_back_file.exists(), "File should have been rolled back"

        # Check audit has rollback record
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "rollback" in decisions, f"Expected rollback in audit decisions: {decisions}"

        # Audit chain should still verify
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_mutating_node_policy_error_rollback(self, workdir: Path):
        """PolicyError on mutating node -> immediate rollback (no retry)."""
        specs = [
            NodeSpec(
                id="mutating_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=2,  # Has retries but PolicyError shouldn't retry
                mutates=True,
            ),
        ]

        async def policy_violating_handler(ctx):
            # This will raise PolicyError due to secret in content
            artifact = ctx.workspace.write("secret.txt", "password = 'abc123'")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001)

        engine = Engine(
            specs=specs,
            handlers={"mutating_node": policy_violating_handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be FAILED
        assert final_state.nodes["mutating_node"].status == Status.FAILED

        # File should be gone (rolled back)
        secret_file = workdir / "secret.txt"
        assert not secret_file.exists(), "File should have been rolled back"

        # Check audit has rollback record
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "rollback" in decisions, f"Expected rollback in audit decisions: {decisions}"

        # Should also have safe_stop
        assert "safe_stop" in decisions

        # Audit chain should still verify
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_non_mutating_node_no_rollback_on_failure(self, workdir: Path):
        """Non-mutating node failure does not trigger rollback (no checkpoint created)."""
        specs = [
            NodeSpec(
                id="non_mutating_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=["artifact_exists:output.txt"],  # Will fail
                max_retries=0,
                mutates=False,  # Not mutating
            ),
        ]

        async def handler(ctx):
            # Write a file (but node is not marked as mutates)
            artifact = ctx.workspace.write("some_file.txt", "content")
            # Don't write output.txt, so exit gate fails
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Wrote some_file.txt"
            )

        engine = Engine(
            specs=specs,
            handlers={"non_mutating_node": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be FAILED
        assert final_state.nodes["non_mutating_node"].status == Status.FAILED

        # File should still exist (no rollback because not mutates)
        some_file = workdir / "some_file.txt"
        assert some_file.exists(), "File should exist for non-mutating node"

        # Check audit - should NOT have rollback record
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "rollback" not in decisions, (
            f"Should not have rollback for non-mutating node: {decisions}"
        )

        # Audit chain should verify
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_mutating_node_retry_then_succeeds_no_rollback(self, workdir: Path):
        """Mutating node fails once then succeeds -> no rollback, file kept."""
        call_count = {"count": 0}

        specs = [
            NodeSpec(
                id="mutating_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=["artifact_exists:output.txt"],
                max_retries=2,
                mutates=True,
            ),
        ]

        async def handler(ctx):
            call_count["count"] += 1
            if call_count["count"] == 1:
                # First attempt - write bad.txt but not output.txt (exit gate will fail)
                ctx.workspace.write("bad.txt", "first attempt")
                return NodeResult(
                    artifacts=[], tokens=10, cost_usd=0.001, summary="First attempt failed"
                )
            # Second attempt - write output.txt (exit gate will pass)
            artifact = ctx.workspace.write("output.txt", "success")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Second attempt succeeded"
            )

        engine = Engine(
            specs=specs,
            handlers={"mutating_node": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be DONE (succeeded on retry)
        assert final_state.nodes["mutating_node"].status == Status.DONE
        assert final_state.nodes["mutating_node"].attempts == 1

        # output.txt should exist
        output_file = workdir / "output.txt"
        assert output_file.exists(), "output.txt should exist after successful retry"
        assert output_file.read_text() == "success"

        # bad.txt from first attempt should be gone (rolled back before retry)
        bad_file = workdir / "bad.txt"
        assert not bad_file.exists(), "bad.txt from failed attempt should be rolled back"

        # Check audit has rollback for the failed attempt
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "rollback" in decisions, f"Expected rollback for failed attempt: {decisions}"

        # Should also have passed for the successful attempt
        assert "passed" in decisions

        # Audit chain should verify
        assert audit.verify() is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
