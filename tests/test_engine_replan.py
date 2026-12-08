"""Tests for orchestrator/engine.py - dynamic re-planning."""

from pathlib import Path
from typing import Any

import pytest

from orchestrator.engine import Engine
from orchestrator.models import NodeResult, NodeSpec, Status


class TestEngineReplan:
    """Tests for dynamic re-planning (stale detection) in Engine."""

    @pytest.fixture
    def workdir(self, tmp_path: Path) -> Path:
        """Create a temporary work directory."""
        return tmp_path

    @pytest.fixture
    def diamond_specs(self) -> list[NodeSpec]:
        """Create a diamond graph: a -> b, a -> c, b -> d, c -> d."""
        return [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[]),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[]),
            NodeSpec(id="c", depends_on=["a"], entry_gates=[], exit_gates=[]),
            NodeSpec(id="d", depends_on=["b", "c"], entry_gates=[], exit_gates=[]),
        ]

    def _make_handlers(self, execution_order: list[str]) -> dict[str, Any]:
        """Create handlers that record execution order and write artifacts."""

        def make_handler(node_id: str):
            async def handler(ctx):
                execution_order.append(node_id)
                artifact = ctx.workspace.write(f"{node_id}_output.txt", f"content from {node_id}")
                return NodeResult(
                    artifacts=[artifact],
                    tokens=10,
                    cost_usd=0.001,
                    summary=f"Executed {node_id}",
                )

            return handler

        handlers = {}
        for node_id in ["a", "b", "c", "d"]:
            handlers[node_id] = make_handler(node_id)
        return handlers

    @pytest.mark.asyncio
    async def test_replan_detects_stale_and_reruns_downstream(
        self, workdir: Path, diamond_specs: list[NodeSpec]
    ):
        """Modify file from node b, run again -> only d re-runs."""
        execution_order: list[str] = []
        handlers = self._make_handlers(execution_order)

        # First run - complete the diamond
        engine1 = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state1 = await engine1.run()

        # All nodes should be DONE
        for node_id in ["a", "b", "c", "d"]:
            assert final_state1.nodes[node_id].status == Status.DONE

        # Initial execution order: a, b, c, d (or a, c, b, d)
        assert len(execution_order) == 4
        assert execution_order[0] == "a"
        assert execution_order[-1] == "d"
        assert set(execution_order) == {"a", "b", "c", "d"}

        # Now modify the file produced by node b (b_output.txt)
        # This should make b's output stale, which makes d stale (depends on b)
        b_output = workdir / "b_output.txt"
        b_output.write_text("MODIFIED content from b")

        # Second run - should only re-run d
        execution_order.clear()
        engine2 = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",  # Same run_id to load existing state
            approvals=None,
        )

        final_state2 = await engine2.run()

        # Check that only d re-ran
        # a, b, c should still be DONE (not re-run)
        assert final_state2.nodes["a"].status == Status.DONE
        assert final_state2.nodes["b"].status == Status.DONE
        assert final_state2.nodes["c"].status == Status.DONE
        assert final_state2.nodes["d"].status == Status.DONE

        # execution_order should only contain "d" (the re-run)
        assert execution_order == ["d"]

        # Audit should have a "replan" entry
        import json

        audit_path = workdir / "audit.jsonl"
        audit_lines = audit_path.read_text().strip().split("\n")
        replan_entries = [
            json.loads(line) for line in audit_lines if json.loads(line).get("decision") == "replan"
        ]
        assert len(replan_entries) == 1
        replan_detail = replan_entries[0]["detail"]
        assert "d" in replan_detail  # d should be listed as stale
        assert "b" in replan_detail  # b should be listed as stale (the source)

    @pytest.mark.asyncio
    async def test_replan_no_change_zero_reruns(self, workdir: Path, diamond_specs: list[NodeSpec]):
        """No file changes -> zero re-runs."""
        execution_order: list[str] = []
        handlers = self._make_handlers(execution_order)

        # First run - complete the diamond
        engine1 = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine1.run()

        # Record initial handler call counts
        first_run_count = len(execution_order)
        assert first_run_count == 4

        # Second run WITHOUT any changes
        execution_order.clear()
        engine2 = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",  # Same run_id to load existing state
            approvals=None,
        )

        await engine2.run()

        # Zero additional handler calls
        assert len(execution_order) == 0

        # Audit should have no new "replan" entries (or if it does, it should be empty)
        import json

        audit_path = workdir / "audit.jsonl"
        audit_lines = audit_path.read_text().strip().split("\n")
        _ = [
            json.loads(line) for line in audit_lines if json.loads(line).get("decision") == "replan"
        ]
        # There might be a replan entry but with empty detail, or no replan entry
        # The key test is zero handler calls

    @pytest.mark.asyncio
    async def test_replan_modifying_a_reruns_all_downstream(
        self, workdir: Path, diamond_specs: list[NodeSpec]
    ):
        """Modify file from node a (root), run again -> b, c, d all re-run."""
        execution_order: list[str] = []
        handlers = self._make_handlers(execution_order)

        # First run
        engine1 = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine1.run()
        execution_order.clear()

        # Modify file from node a
        a_output = workdir / "a_output.txt"
        a_output.write_text("MODIFIED content from a")

        # Second run - should re-run b, c, d (all depend on a)
        engine2 = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine2.run()

        # b, c, d should have re-run (order: b and c in either order, then d)
        assert len(execution_order) == 3
        assert set(execution_order) == {"b", "c", "d"}
        # d must be last
        assert execution_order[-1] == "d"
        # a should NOT have re-run
        assert "a" not in execution_order

    @pytest.mark.asyncio
    async def test_replan_linear_chain(self, workdir: Path):
        """Test replan on a linear chain a -> b -> c."""
        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[]),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[]),
            NodeSpec(id="c", depends_on=["b"], entry_gates=[], exit_gates=[]),
        ]

        execution_order: list[str] = []

        def make_handler(node_id: str):
            async def handler(ctx):
                execution_order.append(node_id)
                artifact = ctx.workspace.write(f"{node_id}_output.txt", f"content from {node_id}")
                return NodeResult(
                    artifacts=[artifact],
                    tokens=10,
                    cost_usd=0.001,
                    summary=f"Executed {node_id}",
                )

            return handler

        handlers = {node_id: make_handler(node_id) for node_id in ["a", "b", "c"]}

        # First run
        engine1 = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine1.run()
        execution_order.clear()

        # Modify b's output
        b_output = workdir / "b_output.txt"
        b_output.write_text("MODIFIED content from b")

        # Second run - should only re-run c
        engine2 = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine2.run()

        # Only c should re-run
        assert execution_order == ["c"]

    @pytest.mark.asyncio
    async def test_replan_audit_contains_replan_decision(
        self, workdir: Path, diamond_specs: list[NodeSpec]
    ):
        """Audit log should contain 'replan' decision with detail."""
        execution_order: list[str] = []
        handlers = self._make_handlers(execution_order)

        # First run
        engine1 = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine1.run()

        # Modify b's output
        b_output = workdir / "b_output.txt"
        b_output.write_text("MODIFIED content from b")

        # Second run
        execution_order.clear()
        engine2 = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine2.run()

        # Check audit log
        import json

        audit_path = workdir / "audit.jsonl"
        audit_lines = audit_path.read_text().strip().split("\n")
        replan_entries = [
            json.loads(line) for line in audit_lines if json.loads(line).get("decision") == "replan"
        ]
        assert len(replan_entries) == 1
        entry = replan_entries[0]
        assert entry["decision"] == "replan"
        assert "detail" in entry
        assert entry["node"] == "engine"  # or some identifier
        # Detail should list the stale nodes
        assert "b" in entry["detail"]  # source of staleness
        assert "d" in entry["detail"]  # downstream affected


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
