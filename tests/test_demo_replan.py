"""Tests for orchestrator/engine.py - replan demonstration with diamond pipeline."""

from pathlib import Path
from typing import Any

import pytest

from orchestrator.audit import AuditLog
from orchestrator.engine import Engine
from orchestrator.metrics import compute_metrics
from orchestrator.models import NodeResult, NodeSpec, Status

ALL_NODES = [
    "requirements",
    "design",
    "implement",
    "test_plan",
    "docs",
    "tests",
    "security",
]

DOWNSTREAM_OF_DESIGN = [
    "implement",
    "test_plan",
    "docs",
    "tests",
    "security",
]


class TestDemoReplan:
    """Tests for the replan demonstration with a diamond-shaped pipeline."""

    @pytest.fixture
    def workdir(self, tmp_path: Path) -> Path:
        """Create a temporary work directory."""
        return tmp_path

    def _make_diamond_specs(self) -> list[NodeSpec]:
        """Create a diamond graph."""
        return [
            NodeSpec(id="requirements", depends_on=[], entry_gates=[], exit_gates=[]),
            NodeSpec(id="design", depends_on=["requirements"], entry_gates=[], exit_gates=[]),
            NodeSpec(id="implement", depends_on=["design"], entry_gates=[], exit_gates=[]),
            NodeSpec(id="test_plan", depends_on=["design"], entry_gates=[], exit_gates=[]),
            NodeSpec(id="docs", depends_on=["design"], entry_gates=[], exit_gates=[]),
            NodeSpec(
                id="tests",
                depends_on=["implement", "test_plan"],
                entry_gates=[],
                exit_gates=[],
            ),
            NodeSpec(
                id="security",
                depends_on=["implement", "tests", "docs"],
                entry_gates=[],
                exit_gates=[],
            ),
        ]

    def _make_handlers(self, call_counts: dict[str, int]) -> dict[str, Any]:
        """Create dummy handlers that write small files and track call counts."""

        def make_handler(node_id: str, content: str):
            async def handler(ctx):
                call_counts[node_id] = call_counts.get(node_id, 0) + 1
                artifact = ctx.workspace.write(f"{node_id}_output.txt", content)
                return NodeResult(
                    artifacts=[artifact],
                    tokens=10,
                    cost_usd=0.001,
                    summary=f"Executed {node_id}",
                )

            return handler

        handlers = {}
        node_contents = {
            "requirements": "requirements content",
            "design": "openapi.yaml content",
            "implement": "implement content",
            "test_plan": "test plan content",
            "docs": "docs content",
            "tests": "tests content",
            "security": "security content",
        }
        for node_id, content in node_contents.items():
            handlers[node_id] = make_handler(node_id, content)
        return handlers

    @pytest.mark.asyncio
    async def test_demo_replan_complete_run_then_modify_design_reruns_downstream(
        self, workdir: Path
    ):
        """Complete a run, modify design output, run again -> only downstream nodes re-run."""
        specs = self._make_diamond_specs()

        # Track call counts for each node
        call_counts: dict[str, int] = {}

        # First run - complete the pipeline
        handlers1 = self._make_handlers(call_counts)
        engine1 = Engine(
            specs=specs,
            handlers=handlers1,
            workdir=workdir,
            run_id="demo-replan",
            approvals=None,
        )

        final_state1 = await engine1.run()

        # All nodes should be DONE
        for node_id in ALL_NODES:
            assert final_state1.nodes[node_id].status == Status.DONE

        # First run should have called each handler once
        for node_id in ALL_NODES:
            assert call_counts[node_id] == 1, (
                f"{node_id} should be called once, got {call_counts[node_id]}"
            )

        # Record call counts after first run
        first_run_counts = dict(call_counts)

        # Modify design/openapi.yaml (the file produced by design node)
        design_output = workdir / "design_output.txt"
        design_output.write_text("MODIFIED openapi.yaml content")

        # Second run - should only re-run design and its downstream nodes
        handlers2 = self._make_handlers(call_counts)
        engine2 = Engine(
            specs=specs,
            handlers=handlers2,
            workdir=workdir,
            run_id="demo-replan",  # Same run_id to load existing state
            approvals=None,
        )

        final_state2 = await engine2.run()

        # Check final states - all should be DONE
        for node_id in ALL_NODES:
            assert final_state2.nodes[node_id].status == Status.DONE

        # Requirements should NOT have been called again
        assert call_counts["requirements"] == first_run_counts["requirements"], (
            "requirements should not re-run"
        )

        # Design should NOT re-run (its own output changed, but it's not
        # downstream of itself)
        assert call_counts["design"] == first_run_counts["design"], "design should not re-run"

        # Design's downstream nodes should have been called once more
        assert call_counts["implement"] == first_run_counts["implement"] + 1, (
            "implement should re-run"
        )
        assert call_counts["test_plan"] == first_run_counts["test_plan"] + 1, (
            "test_plan should re-run"
        )
        assert call_counts["docs"] == first_run_counts["docs"] + 1, "docs should re-run"
        assert call_counts["tests"] == first_run_counts["tests"] + 1, "tests should re-run"
        assert call_counts["security"] == first_run_counts["security"] + 1, "security should re-run"

        # Audit log should have a "replan" record listing stale nodes
        audit_path = workdir / "audit.jsonl"
        assert audit_path.exists()

        audit_log = AuditLog(audit_path)
        audit_records = audit_log.read_all()

        # Find replan entries
        replan_entries = [r for r in audit_records if r.get("decision") == "replan"]
        assert len(replan_entries) == 1, "Should have exactly one replan entry"
        replan_detail = replan_entries[0]["detail"]
        # The stale nodes are design's downstream: implement, test_plan, docs, tests, security
        # The source is design (its output changed)
        assert "design" in replan_detail, "replan detail should mention design as stale source"
        assert "implement" in replan_detail, "replan detail should mention implement as stale"
        assert "test_plan" in replan_detail, "replan detail should mention test_plan as stale"
        assert "docs" in replan_detail, "replan detail should mention docs as stale"
        assert "tests" in replan_detail, "replan detail should mention tests as stale"
        assert "security" in replan_detail, "replan detail should mention security as stale"

        # Audit chain should still verify
        assert audit_log.verify(), "Audit chain should verify after replan"

        # Compute metrics
        metrics = compute_metrics(audit_path)
        assert metrics["success_rate"] == 1.0, "All nodes should have passed"

    @pytest.mark.asyncio
    async def test_demo_replan_no_changes_zero_reruns(self, workdir: Path):
        """No file changes -> zero re-runs."""
        specs = self._make_diamond_specs()

        call_counts: dict[str, int] = {}
        handlers1 = self._make_handlers(call_counts)
        engine1 = Engine(
            specs=specs,
            handlers=handlers1,
            workdir=workdir,
            run_id="demo-replan-nochange",
            approvals=None,
        )

        await engine1.run()
        first_run_counts = dict(call_counts)

        # Second run WITHOUT any changes
        handlers2 = self._make_handlers(call_counts)
        engine2 = Engine(
            specs=specs,
            handlers=handlers2,
            workdir=workdir,
            run_id="demo-replan-nochange",
            approvals=None,
        )

        await engine2.run()

        # Zero additional handler calls
        for node_id in first_run_counts:
            assert call_counts[node_id] == first_run_counts[node_id], (
                f"{node_id} should not re-run without changes"
            )

    @pytest.mark.asyncio
    async def test_demo_replan_audit_chain_integrity(self, workdir: Path):
        """Audit chain should verify after multiple runs with replan."""
        specs = self._make_diamond_specs()

        call_counts: dict[str, int] = {}
        handlers1 = self._make_handlers(call_counts)
        engine1 = Engine(
            specs=specs,
            handlers=handlers1,
            workdir=workdir,
            run_id="demo-replan-integrity",
            approvals=None,
        )

        await engine1.run()

        # Modify design output
        design_output = workdir / "design_output.txt"
        design_output.write_text("MODIFIED content")

        # Second run
        handlers2 = self._make_handlers(call_counts)
        engine2 = Engine(
            specs=specs,
            handlers=handlers2,
            workdir=workdir,
            run_id="demo-replan-integrity",
            approvals=None,
        )

        await engine2.run()

        # Verify audit chain
        audit_log = AuditLog(workdir / "audit.jsonl")
        assert audit_log.verify(), "Audit chain should verify after replan"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
