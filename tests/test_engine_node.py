"""Tests for orchestrator/engine.py - single node execution."""

from pathlib import Path

import pytest

from orchestrator.audit import AuditLog
from orchestrator.engine import Engine
from orchestrator.models import NodeResult, NodeSpec, Status
from orchestrator.state import RunState


class TestEngineSingleNode:
    """Tests for single node execution in Engine."""

    @pytest.fixture
    def workdir(self, tmp_path: Path) -> Path:
        """Create a temporary work directory."""
        return tmp_path

    @pytest.fixture
    def specs(self) -> list[NodeSpec]:
        """Create a simple node spec."""
        return [
            NodeSpec(
                id="test_node",
                depends_on=[],
                max_retries=0,  # No retries for immediate failure testing
                requires_approval=False,
                mutates=False,
                entry_gates=[],
                exit_gates=[],
            )
        ]

    @pytest.fixture
    def handlers(self) -> dict:
        """Create a dummy handler that writes a file."""

        async def dummy_handler(ctx):
            # Write an artifact via workspace
            artifact = ctx.workspace.write("output.txt", "hello world")
            return NodeResult(
                artifacts=[artifact],
                tokens=10,
                cost_usd=0.001,
                summary="Wrote output.txt",
            )

        return {"test_node": dummy_handler}

    @pytest.mark.asyncio
    async def test_success_path_marks_done_with_artifact_and_lineage(
        self, workdir: Path, specs: list[NodeSpec], handlers: dict
    ):
        """Successful node execution marks DONE with artifact and lineage."""
        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,  # AutoApprove is default
        )

        result = await engine.run_node("test_node")

        assert result is True

        # Check state file
        state = RunState.load(workdir / "state.json")
        assert state.nodes["test_node"].status == Status.DONE
        assert state.nodes["test_node"].attempts == 0

        # Check artifact recorded
        assert "output.txt" in state.artifacts
        artifact = state.artifacts["output.txt"]
        assert artifact.path == "output.txt"
        assert artifact.produced_by == "test_node"

        # Check lineage entry
        assert len(state.lineage) == 1
        lineage_entry = state.lineage[0]
        assert lineage_entry["node"] == "test_node"
        assert lineage_entry["produced"] == ["output.txt"]
        assert lineage_entry["consumed"] == {}

        # Check cost accumulated
        assert state.cost_usd == 0.001

        # Check audit chain verifies
        audit = AuditLog(workdir / "audit.jsonl")
        assert audit.verify() is True

        # Check audit records: started -> passed
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "started" in decisions
        assert "passed" in decisions

    @pytest.mark.asyncio
    async def test_failing_entry_gate_marks_failed_handler_never_called(
        self, workdir: Path, specs: list[NodeSpec]
    ):
        """Failing entry gate marks FAILED and handler is never called."""
        handler_called = False

        async def dummy_handler(ctx):
            nonlocal handler_called
            handler_called = True
            return NodeResult()

        handlers = {"test_node": dummy_handler}

        # Spec with failing entry gate (artifact doesn't exist)
        specs_with_gate = [
            NodeSpec(
                id="test_node",
                depends_on=[],
                entry_gates=["artifact_exists:missing.txt"],
                exit_gates=[],
            )
        ]

        engine = Engine(
            specs=specs_with_gate,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        result = await engine.run_node("test_node")

        assert result is False
        assert handler_called is False

        # Check state
        state = RunState.load(workdir / "state.json")
        assert state.nodes["test_node"].status == Status.FAILED

        # Check audit: started -> gate_failed
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "started" in decisions
        assert "gate_failed" in decisions
        assert "passed" not in decisions

    @pytest.mark.asyncio
    async def test_failing_exit_gate_marks_failed(
        self, workdir: Path, specs: list[NodeSpec], handlers: dict
    ):
        """Failing exit gate marks FAILED."""
        # Spec with failing exit gate (tests_passed on missing file)
        specs_with_gate = [
            NodeSpec(
                id="test_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=["tests_passed:test_report.json"],
            )
        ]

        engine = Engine(
            specs=specs_with_gate,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        result = await engine.run_node("test_node")

        assert result is False

        # Check state
        state = RunState.load(workdir / "state.json")
        assert state.nodes["test_node"].status == Status.FAILED

        # Check audit: started -> gate_failed
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "started" in decisions
        assert "gate_failed" in decisions
        assert "passed" not in decisions

    @pytest.mark.asyncio
    async def test_audit_chain_verifies(self, workdir: Path, specs: list[NodeSpec], handlers: dict):
        """Audit chain verifies after successful run."""
        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine.run_node("test_node")

        audit = AuditLog(workdir / "audit.jsonl")
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_node_state_inputs_populated_from_dependencies(
        self, workdir: Path, specs: list[NodeSpec], handlers: dict
    ):
        """NodeState.inputs populated with artifacts from dependency nodes."""
        # Create specs with dependency
        specs_with_dep = [
            NodeSpec(id="dep", depends_on=[], entry_gates=[], exit_gates=[]),
            NodeSpec(id="test_node", depends_on=["dep"], entry_gates=[], exit_gates=[]),
        ]

        # Handler for dependency writes a file
        async def dep_handler(ctx):
            artifact = ctx.workspace.write("dep_output.txt", "dep content")
            return NodeResult(artifacts=[artifact], tokens=5, cost_usd=0.0005)

        async def test_handler(ctx):
            artifact = ctx.workspace.write("output.txt", "hello")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001)

        handlers_with_dep = {
            "dep": dep_handler,
            "test_node": test_handler,
        }

        engine = Engine(
            specs=specs_with_dep,
            handlers=handlers_with_dep,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        # Run dependency first
        await engine.run_node("dep")
        # Run test node
        await engine.run_node("test_node")

        state = RunState.load(workdir / "state.json")

        # Check inputs of test_node include dep's artifact
        test_node_state = state.nodes["test_node"]
        assert "dep_output.txt" in test_node_state.inputs
        assert test_node_state.inputs["dep_output.txt"] == state.artifacts["dep_output.txt"].sha256

    @pytest.mark.asyncio
    async def test_state_saved_after_every_transition(
        self, workdir: Path, specs: list[NodeSpec], handlers: dict
    ):
        """State is saved to workdir/state.json after every transition."""
        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        # Run node
        await engine.run_node("test_node")

        # State file should exist
        state_path = workdir / "state.json"
        assert state_path.exists()

        # Load and verify
        state = RunState.load(state_path)
        assert state.nodes["test_node"].status == Status.DONE

    @pytest.mark.asyncio
    async def test_handler_exception_marks_failed(self, workdir: Path, specs: list[NodeSpec]):
        """Handler exception marks node as FAILED."""

        async def failing_handler(ctx):
            raise ValueError("Handler failed")

        handlers = {"test_node": failing_handler}

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        result = await engine.run_node("test_node")

        assert result is False

        state = RunState.load(workdir / "state.json")
        assert state.nodes["test_node"].status == Status.FAILED

        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "started" in decisions
        # With max_retries=0, handler exception triggers safe_stop immediately
        assert "safe_stop" in decisions


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
