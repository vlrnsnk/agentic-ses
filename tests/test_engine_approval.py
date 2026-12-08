"""Tests for orchestrator/engine.py - approvals and pause."""

import json
from pathlib import Path

import pytest

from orchestrator.approvals import FileApproval, ReplayApproval
from orchestrator.audit import AuditLog
from orchestrator.engine import Engine
from orchestrator.models import NodeResult, NodeSpec, Status


class TestEngineApproval:
    """Tests for approval checkpoint functionality in Engine."""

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
    async def test_approval_auto_approve_marks_done(self, workdir: Path):
        """AutoApprove (default) should approve and mark node DONE."""
        specs = [
            NodeSpec(
                id="approval_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=0,
                requires_approval=True,
            ),
        ]

        async def handler(ctx):
            artifact = ctx.workspace.write("output.txt", "content")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Executed approval_node"
            )

        engine = Engine(
            specs=specs,
            handlers={"approval_node": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,  # Uses AutoApprove by default
        )

        final_state = await engine.run()

        # Node should be DONE (auto-approved)
        assert final_state.nodes["approval_node"].status == Status.DONE

        # Check audit has approval_requested and approved
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "approval_requested" in decisions
        assert "approved" in decisions
        assert "rejected" not in decisions

        # Audit chain should verify
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_approval_rejection_ends_run(self, workdir: Path):
        """Rejection should mark node FAILED and end run."""
        specs = [
            NodeSpec(
                id="approval_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=0,
                requires_approval=True,
            ),
            NodeSpec(
                id="next_node",
                depends_on=["approval_node"],
                entry_gates=[],
                exit_gates=[],
                max_retries=0,
            ),
        ]

        async def handler(ctx):
            artifact = ctx.workspace.write("output.txt", "content")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Executed approval_node"
            )

        async def next_handler(ctx):
            artifact = ctx.workspace.write("next.txt", "content")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Executed next_node"
            )

        # ReplayApproval with rejection
        approvals = ReplayApproval({"approval_node": False})

        engine = Engine(
            specs=specs,
            handlers={"approval_node": handler, "next_node": next_handler},
            workdir=workdir,
            run_id="run-1",
            approvals=approvals,
        )

        final_state = await engine.run()

        # approval_node should be FAILED (rejected)
        assert final_state.nodes["approval_node"].status == Status.FAILED

        # next_node should still be PENDING (run ended)
        assert final_state.nodes["next_node"].status == Status.PENDING

        # Check audit has approval_requested and rejected
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "approval_requested" in decisions
        assert "rejected" in decisions
        assert "approved" not in decisions

        # Audit chain should verify
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_file_approval_missing_file_rejects(self, workdir: Path):
        """FileApproval with missing approval file should reject."""
        approvals_dir = workdir / "approvals"
        approvals_dir.mkdir()

        specs = [
            NodeSpec(
                id="approval_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=0,
                requires_approval=True,
            ),
        ]

        async def handler(ctx):
            artifact = ctx.workspace.write("output.txt", "content")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Executed approval_node"
            )

        approvals = FileApproval(approvals_dir)

        engine = Engine(
            specs=specs,
            handlers={"approval_node": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=approvals,
        )

        final_state = await engine.run()

        # Node should be FAILED (missing approval file = rejection)
        assert final_state.nodes["approval_node"].status == Status.FAILED

        # Check audit has rejected
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "rejected" in decisions

        assert audit.verify() is True


class TestEnginePause:
    """Tests for pause functionality in Engine."""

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
    async def test_gate_pause_returns_paused_state(self, workdir: Path):
        """Gate with pause=True should return state with paused set."""
        specs = [
            NodeSpec(
                id="paused_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=["no_open_questions:requirements.json"],
                max_retries=0,
            ),
        ]

        async def handler(ctx):
            artifact = ctx.workspace.write("output.txt", "content")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Executed paused_node"
            )

        # Create requirements.json with open_questions to trigger pause
        requirements_file = workdir / "requirements.json"
        requirements_file.write_text(json.dumps({"open_questions": ["Question 1?"]}))

        engine = Engine(
            specs=specs,
            handlers={"paused_node": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # Node should be AWAITING_APPROVAL (paused)
        assert final_state.nodes["paused_node"].status == Status.AWAITING_APPROVAL

        # state.paused should be set
        assert final_state.paused is not None
        assert "open questions" in final_state.paused.lower()

        # Check audit has paused
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "paused" in decisions

        # Audit chain should verify
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_pause_resume_completes_after_fix(self, workdir: Path):
        """After fixing the pause condition, run() again should complete."""
        specs = [
            NodeSpec(
                id="paused_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=["no_open_questions:requirements.json"],
                max_retries=0,
            ),
        ]

        async def handler(ctx):
            artifact = ctx.workspace.write("output.txt", "content")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Executed paused_node"
            )

        # Create requirements.json with open_questions to trigger pause
        requirements_file = workdir / "requirements.json"
        requirements_file.write_text(json.dumps({"open_questions": ["Question 1?"]}))

        engine = Engine(
            specs=specs,
            handlers={"paused_node": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        # First run - should pause
        final_state = await engine.run()
        assert final_state.nodes["paused_node"].status == Status.AWAITING_APPROVAL
        assert final_state.paused is not None

        # Fix the requirements.json (empty open_questions)
        requirements_file.write_text(json.dumps({"open_questions": []}))

        # Second run - should complete
        final_state2 = await engine.run()
        assert final_state2.nodes["paused_node"].status == Status.DONE
        assert final_state2.paused is None

        # Check audit has paused then passed
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()
        decisions = [r["decision"] for r in records]
        assert "paused" in decisions
        assert "passed" in decisions

        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_pause_with_dependencies_resumes_correctly(self, workdir: Path):
        """Paused node with dependencies should resume correctly."""
        specs = [
            NodeSpec(id="dep", depends_on=[], entry_gates=[], exit_gates=[]),
            NodeSpec(
                id="paused_node",
                depends_on=["dep"],
                entry_gates=[],
                exit_gates=["no_open_questions:requirements.json"],
                max_retries=0,
            ),
        ]

        async def dep_handler(ctx):
            artifact = ctx.workspace.write("dep.txt", "dep")
            return NodeResult(artifacts=[artifact], tokens=5, cost_usd=0.0005)

        async def paused_handler(ctx):
            artifact = ctx.workspace.write("paused.txt", "paused")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Executed paused_node"
            )

        # Create requirements.json with open_questions
        requirements_file = workdir / "requirements.json"
        requirements_file.write_text(json.dumps({"open_questions": ["Question 1?"]}))

        engine = Engine(
            specs=specs,
            handlers={"dep": dep_handler, "paused_node": paused_handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        # First run - dep runs, paused_node pauses
        final_state = await engine.run()
        assert final_state.nodes["dep"].status == Status.DONE
        assert final_state.nodes["paused_node"].status == Status.AWAITING_APPROVAL
        assert final_state.paused is not None

        # Fix requirements
        requirements_file.write_text(json.dumps({"open_questions": []}))

        # Second run - paused_node should complete
        final_state2 = await engine.run()
        assert final_state2.nodes["dep"].status == Status.DONE
        assert final_state2.nodes["paused_node"].status == Status.DONE

        # Check audit
        audit = AuditLog(workdir / "audit.jsonl")
        assert audit.verify() is True


class TestEngineApprovalAndPauseCombined:
    """Tests for combined approval and pause scenarios."""

    @pytest.fixture
    def workdir(self, tmp_path: Path) -> Path:
        """Create a temporary work directory."""
        return tmp_path

    @pytest.mark.asyncio
    async def test_approval_then_pause_in_sequence(self, workdir: Path):
        """Node with approval followed by node with pause."""
        specs = [
            NodeSpec(
                id="approval_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=[],
                max_retries=0,
                requires_approval=True,
            ),
            NodeSpec(
                id="paused_node",
                depends_on=["approval_node"],
                entry_gates=[],
                exit_gates=["no_open_questions:requirements.json"],
                max_retries=0,
            ),
        ]

        async def approval_handler(ctx):
            artifact = ctx.workspace.write("approval.txt", "approved")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Approval node done"
            )

        async def paused_handler(ctx):
            artifact = ctx.workspace.write("paused.txt", "paused")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Paused node done"
            )

        # Create requirements.json with open_questions
        requirements_file = workdir / "requirements.json"
        requirements_file.write_text(json.dumps({"open_questions": ["Question 1?"]}))

        # Auto-approve for first node
        engine = Engine(
            specs=specs,
            handlers={"approval_node": approval_handler, "paused_node": paused_handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,  # AutoApprove
        )

        # First run - approval_node passes, paused_node pauses
        final_state = await engine.run()
        assert final_state.nodes["approval_node"].status == Status.DONE
        assert final_state.nodes["paused_node"].status == Status.AWAITING_APPROVAL
        assert final_state.paused is not None

        # Fix requirements
        requirements_file.write_text(json.dumps({"open_questions": []}))

        # Second run - paused_node completes
        final_state2 = await engine.run()
        assert final_state2.nodes["approval_node"].status == Status.DONE
        assert final_state2.nodes["paused_node"].status == Status.DONE

        # Check audit chain
        audit = AuditLog(workdir / "audit.jsonl")
        assert audit.verify() is True

    @pytest.mark.asyncio
    async def test_pause_then_approval_in_sequence(self, workdir: Path):
        """Node with pause followed by node with approval."""
        specs = [
            NodeSpec(
                id="paused_node",
                depends_on=[],
                entry_gates=[],
                exit_gates=["no_open_questions:requirements.json"],
                max_retries=0,
            ),
            NodeSpec(
                id="approval_node",
                depends_on=["paused_node"],
                entry_gates=[],
                exit_gates=[],
                max_retries=0,
                requires_approval=True,
            ),
        ]

        async def paused_handler(ctx):
            artifact = ctx.workspace.write("paused.txt", "paused")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Paused node done"
            )

        async def approval_handler(ctx):
            artifact = ctx.workspace.write("approval.txt", "approved")
            return NodeResult(
                artifacts=[artifact], tokens=10, cost_usd=0.001, summary="Approval node done"
            )

        # Create requirements.json with open_questions
        requirements_file = workdir / "requirements.json"
        requirements_file.write_text(json.dumps({"open_questions": ["Question 1?"]}))

        engine = Engine(
            specs=specs,
            handlers={"paused_node": paused_handler, "approval_node": approval_handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,  # AutoApprove
        )

        # First run - paused_node pauses, approval_node not run
        final_state = await engine.run()
        assert final_state.nodes["paused_node"].status == Status.AWAITING_APPROVAL
        assert final_state.nodes["approval_node"].status == Status.PENDING
        assert final_state.paused is not None

        # Fix requirements
        requirements_file.write_text(json.dumps({"open_questions": []}))

        # Second run - paused_node completes, then approval_node passes (auto-approved)
        final_state2 = await engine.run()
        assert final_state2.nodes["paused_node"].status == Status.DONE
        assert final_state2.nodes["approval_node"].status == Status.DONE

        # Check audit chain
        audit = AuditLog(workdir / "audit.jsonl")
        assert audit.verify() is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
