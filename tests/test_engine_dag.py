"""Tests for orchestrator/engine.py - sequential DAG execution."""

from pathlib import Path
from typing import Any

import pytest

from orchestrator.engine import Engine
from orchestrator.models import NodeResult, NodeSpec, Status


class TestEngineDAG:
    """Tests for sequential DAG execution in Engine."""

    @pytest.fixture
    def workdir(self, tmp_path: Path) -> Path:
        """Create a temporary work directory."""
        return tmp_path

    @pytest.fixture
    def linear_specs(self) -> list[NodeSpec]:
        """Create a 4-node linear pipeline: a -> b -> c -> d."""
        return [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[]),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[]),
            NodeSpec(id="c", depends_on=["b"], entry_gates=[], exit_gates=[]),
            NodeSpec(id="d", depends_on=["c"], entry_gates=[], exit_gates=[]),
        ]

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
    async def test_linear_dag_runs_all_nodes_in_order(
        self, workdir: Path, linear_specs: list[NodeSpec]
    ):
        """4-node linear run executes all DONE in order."""
        execution_order: list[str] = []
        handlers = self._make_handlers(execution_order)

        engine = Engine(
            specs=linear_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # All nodes should be DONE
        for node_id in ["a", "b", "c", "d"]:
            assert final_state.nodes[node_id].status == Status.DONE

        # Execution order should be a, b, c, d
        assert execution_order == ["a", "b", "c", "d"]

    @pytest.mark.asyncio
    async def test_diamond_dag_respects_dependencies(
        self, workdir: Path, diamond_specs: list[NodeSpec]
    ):
        """Diamond graph: a runs first, then b and c (either order), then d."""
        execution_order: list[str] = []
        handlers = self._make_handlers(execution_order)

        engine = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # All nodes should be DONE
        for node_id in ["a", "b", "c", "d"]:
            assert final_state.nodes[node_id].status == Status.DONE

        # a must be first
        assert execution_order[0] == "a"

        # b and c must be before d
        assert execution_order.index("b") < execution_order.index("d")
        assert execution_order.index("c") < execution_order.index("d")

        # d must be last
        assert execution_order[-1] == "d"

        # b and c can be in either order
        assert set(execution_order) == {"a", "b", "c", "d"}

    @pytest.mark.asyncio
    async def test_failure_in_middle_stops_downstream(
        self, workdir: Path, linear_specs: list[NodeSpec]
    ):
        """Failure in node b leaves d PENDING."""
        execution_order: list[str] = []

        def failing_handler(node_id: str):
            async def handler(ctx):
                execution_order.append(node_id)
                if node_id == "b":
                    raise ValueError("Intentional failure in b")
                artifact = ctx.workspace.write(f"{node_id}_output.txt", f"content from {node_id}")
                return NodeResult(
                    artifacts=[artifact],
                    tokens=10,
                    cost_usd=0.001,
                    summary=f"Executed {node_id}",
                )

            return handler

        # Use specs with max_retries=0 for immediate failure (no retries)
        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[], max_retries=0),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=0),
            NodeSpec(id="c", depends_on=["b"], entry_gates=[], exit_gates=[], max_retries=0),
            NodeSpec(id="d", depends_on=["c"], entry_gates=[], exit_gates=[], max_retries=0),
        ]

        handlers = {node_id: failing_handler(node_id) for node_id in ["a", "b", "c", "d"]}

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # a should be DONE
        assert final_state.nodes["a"].status == Status.DONE
        # b should be FAILED
        assert final_state.nodes["b"].status == Status.FAILED
        # c and d should remain PENDING (never executed)
        assert final_state.nodes["c"].status == Status.PENDING
        assert final_state.nodes["d"].status == Status.PENDING

        # Execution order should only have a, b (b fails immediately)
        assert execution_order == ["a", "b"]

    @pytest.mark.asyncio
    async def test_diamond_failure_in_b_leaves_d_pending(
        self, workdir: Path, diamond_specs: list[NodeSpec]
    ):
        """In diamond, failure in b triggers safe-stop, leaving c and d PENDING.

        Note: With parallel execution, both b and c are in the same layer (both depend on a),
        so they run concurrently. Both handlers execute before the failure is detected.
        c's handler runs but its result is rolled back when b fails.
        """
        execution_order: list[str] = []

        def handler_factory(node_id: str):
            async def handler(ctx):
                execution_order.append(node_id)
                if node_id == "b":
                    raise ValueError("Intentional failure in b")
                artifact = ctx.workspace.write(f"{node_id}_output.txt", f"content from {node_id}")
                return NodeResult(
                    artifacts=[artifact],
                    tokens=10,
                    cost_usd=0.001,
                    summary=f"Executed {node_id}",
                )

            return handler

        # Use specs with max_retries=0 for immediate failure (no retries)
        specs = [
            NodeSpec(id="a", depends_on=[], entry_gates=[], exit_gates=[], max_retries=0),
            NodeSpec(id="b", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=0),
            NodeSpec(id="c", depends_on=["a"], entry_gates=[], exit_gates=[], max_retries=0),
            NodeSpec(id="d", depends_on=["b", "c"], entry_gates=[], exit_gates=[], max_retries=0),
        ]

        handlers = {node_id: handler_factory(node_id) for node_id in ["a", "b", "c", "d"]}

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        # a should be DONE
        assert final_state.nodes["a"].status == Status.DONE
        # b should be FAILED (safe_stop triggered)
        assert final_state.nodes["b"].status == Status.FAILED
        # c is rolled back to PENDING (its handler ran but result was rolled back)
        assert final_state.nodes["c"].status == Status.PENDING
        # d never runs (depends on b and c, but b failed and c rolled back)
        assert final_state.nodes["d"].status == Status.PENDING

        # Safe stop should be triggered
        assert final_state.safe_stop is not None
        assert "retries exhausted" in final_state.safe_stop
        assert "b" in final_state.safe_stop

        # Order: a first, then b and c run concurrently (order may vary)
        assert execution_order[0] == "a"
        assert "b" in execution_order
        assert "c" in execution_order  # c runs in parallel with b before failure detected
        assert "d" not in execution_order

        # b and c run after a (both are in the same layer)
        assert execution_order.index("a") < execution_order.index("b")
        assert execution_order.index("a") < execution_order.index("c")

    @pytest.mark.asyncio
    async def test_empty_graph_returns_state(self, workdir: Path):
        """Empty graph returns state with no nodes run."""
        specs: list[NodeSpec] = []
        handlers: dict = {}

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        assert final_state.run_id == "run-1"
        assert len(final_state.nodes) == 0

    @pytest.mark.asyncio
    async def test_single_node_graph(self, workdir: Path):
        """Single node graph runs successfully."""
        specs = [NodeSpec(id="only", depends_on=[], entry_gates=[], exit_gates=[])]
        execution_order: list[str] = []

        async def handler(ctx):
            execution_order.append("only")
            artifact = ctx.workspace.write("only_output.txt", "content")
            return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001)

        engine = Engine(
            specs=specs,
            handlers={"only": handler},
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        final_state = await engine.run()

        assert final_state.nodes["only"].status == Status.DONE
        assert execution_order == ["only"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
