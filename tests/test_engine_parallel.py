"""Tests for orchestrator/engine.py - parallel layer execution."""

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest

from orchestrator.engine import Engine
from orchestrator.models import NodeResult, NodeSpec, Status


class TestEngineParallel:
    """Tests for parallel layer execution in Engine."""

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

    def _make_slow_handlers(
        self, execution_times: dict[str, list[float]], delay: float = 0.5
    ) -> dict[str, Any]:
        """Create handlers that sleep for a specified delay and record execution timing."""

        def make_handler(node_id: str):
            async def handler(ctx):
                start = time.monotonic()
                execution_times[node_id].append(start)
                await asyncio.sleep(delay)
                end = time.monotonic()
                execution_times[node_id].append(end)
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
    async def test_parallel_layers_run_concurrently(
        self, workdir: Path, diamond_specs: list[NodeSpec]
    ):
        """Two handlers each await asyncio.sleep(0.5) finish in < 0.8s."""
        execution_times: dict[str, list[float]] = {"a": [], "b": [], "c": [], "d": []}
        delay = 0.5
        handlers = self._make_slow_handlers(execution_times, delay)

        engine = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        start = time.monotonic()
        final_state = await engine.run()
        time.monotonic() - start

        # All nodes should be DONE
        for node_id in ["a", "b", "c", "d"]:
            assert final_state.nodes[node_id].status == Status.DONE

        # Total time should be < 0.8s for parallel nodes (b and c)
        # Sequential: a(0.5s) + b(0.5s) + c(0.5s) + d(0.5s) = 2.0s
        # Parallel: a(0.5s) + max(b,c)(0.5s) + d(0.5s) = 1.5s
        # The test requires b and c together finish in < 0.8s
        # Let me check the timing of b and c specifically
        b_start = execution_times["b"][0]
        c_start = execution_times["c"][0]
        b_end = execution_times["b"][1]
        c_end = execution_times["c"][1]

        # b and c should start at roughly the same time (after a completes)
        # and finish in parallel (each takes 0.5s, so max should be ~0.5s)
        # The difference between start and max end should be ~0.5s (< 0.8s)
        parallel_duration = max(b_end, c_end) - min(b_start, c_start)
        assert parallel_duration < 0.8, (
            f"Parallel nodes took {parallel_duration:.2f}s, expected < 0.8s"
        )

    @pytest.mark.asyncio
    async def test_join_node_starts_after_parallel_complete(
        self, workdir: Path, diamond_specs: list[NodeSpec]
    ):
        """The join node (d) starts only after both parallel nodes (b, c) complete."""
        execution_times: dict[str, list[float]] = {"a": [], "b": [], "c": [], "d": []}
        delay = 0.5
        handlers = self._make_slow_handlers(execution_times, delay)

        engine = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine.run()

        # d should start after both b and c have finished
        b_end = execution_times["b"][1]
        c_end = execution_times["c"][1]
        d_start = execution_times["d"][0]

        # d_start should be >= max(b_end, c_end) (allowing small epsilon for async scheduling)
        max_parallel_end = max(b_end, c_end)
        assert d_start >= max_parallel_end - 0.05, (
            f"d started at {d_start:.3f} but parallel nodes ended at {max_parallel_end:.3f}"
        )

    @pytest.mark.asyncio
    async def test_audit_chain_still_verifies(self, workdir: Path, diamond_specs: list[NodeSpec]):
        """Audit chain still verifies after parallel execution."""
        execution_times: dict[str, list[float]] = {"a": [], "b": [], "c": [], "d": []}
        delay = 0.1
        handlers = self._make_slow_handlers(execution_times, delay)

        engine = Engine(
            specs=diamond_specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine.run()

        # Verify audit chain
        audit_path = workdir / "audit.jsonl"
        from orchestrator.audit import AuditLog

        audit = AuditLog(audit_path)
        assert audit.verify() is True, "Audit chain should verify after parallel execution"

        # Check that all nodes have 'passed' decisions
        records = audit.read_all()
        passed_nodes = {r["node"] for r in records if r["decision"] == "passed"}
        assert passed_nodes == {"a", "b", "c", "d"}

    @pytest.mark.asyncio
    async def test_parallel_linear_no_concurrent_conflicts(self, workdir: Path):
        """Linear graph still runs sequentially (no false parallelism)."""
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

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="run-1",
            approvals=None,
        )

        await engine.run()

        # Linear graph should still execute in order
        assert execution_order == ["a", "b", "c"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
