"""Test cost wiring: cost cap triggers safe-stop after second node."""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.engine import Engine
from orchestrator.models import NodeResult, NodeSpec, Status


@pytest.mark.asyncio
async def test_cost_cap_safe_stop_after_second_node() -> None:
    """A handler returning NodeResult(cost_usd=1.5) twice with cost_cap_usd=2.0
    triggers safe-stop after the second node."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        run_id = "test-cost-cap"

        # Two nodes in sequence: node1 -> node2
        specs = [
            NodeSpec(id="node1", depends_on=[], max_retries=0),
            NodeSpec(id="node2", depends_on=["node1"], max_retries=0),
        ]

        # Handler that returns cost_usd=1.5 each time
        async def handler1(ctx) -> NodeResult:
            return NodeResult(cost_usd=1.5, summary="node1 done")

        async def handler2(ctx) -> NodeResult:
            return NodeResult(cost_usd=1.5, summary="node2 done")

        handlers = {
            "node1": handler1,
            "node2": handler2,
        }

        # Create engine with cost_cap_usd=2.0
        # First node adds 1.5 (under cap), second adds 1.5 -> total 3.0 (exceeds 2.0)
        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id=run_id,
            cost_cap_usd=2.0,
        )

        # Run the engine
        final_state = await engine.run()

        # Verify safe-stop was triggered
        assert final_state.safe_stop is not None
        assert "Cost cap exceeded" in final_state.safe_stop

        # Verify safe_stop.json was written
        safe_stop_path = workdir / "safe_stop.json"
        assert safe_stop_path.exists()

        safe_stop_data = json.loads(safe_stop_path.read_text())
        assert safe_stop_data["node"] == "node2"
        assert "Cost cap exceeded" in safe_stop_data["reason"]

        # Verify node1 is DONE, node2 is FAILED
        assert final_state.nodes["node1"].status == Status.DONE
        assert final_state.nodes["node2"].status == Status.FAILED

        # Verify total cost is 3.0 (1.5 + 1.5)
        assert final_state.cost_usd == 3.0

        # Verify audit chain has safe_stop entry
        audit_records = engine._audit.read_all()
        safe_stop_records = [r for r in audit_records if r.get("decision") == "safe_stop"]
        assert len(safe_stop_records) == 1
        assert safe_stop_records[0]["node"] == "node2"


@pytest.mark.asyncio
async def test_cost_cap_not_exceeded_when_under_limit() -> None:
    """Two nodes with cost_usd=0.5 each and cost_cap_usd=2.0 should complete successfully."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        run_id = "test-cost-cap-ok"

        specs = [
            NodeSpec(id="node1", depends_on=[], max_retries=0),
            NodeSpec(id="node2", depends_on=["node1"], max_retries=0),
        ]

        async def handler1(ctx) -> NodeResult:
            return NodeResult(cost_usd=0.5, summary="node1 done")

        async def handler2(ctx) -> NodeResult:
            return NodeResult(cost_usd=0.5, summary="node2 done")

        handlers = {
            "node1": handler1,
            "node2": handler2,
        }

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id=run_id,
            cost_cap_usd=2.0,
        )

        final_state = await engine.run()

        # No safe-stop should be triggered
        assert final_state.safe_stop is None
        assert not (workdir / "safe_stop.json").exists()

        # Both nodes should be DONE
        assert final_state.nodes["node1"].status == Status.DONE
        assert final_state.nodes["node2"].status == Status.DONE

        # Total cost should be 1.0
        assert final_state.cost_usd == 1.0


@pytest.mark.asyncio
async def test_cost_cap_exceeded_on_first_node() -> None:
    """A single node with cost_usd=3.0 and cost_cap_usd=2.0 triggers safe-stop on first node."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        run_id = "test-cost-cap-first"

        specs = [
            NodeSpec(id="node1", depends_on=[], max_retries=0),
        ]

        async def handler1(ctx) -> NodeResult:
            return NodeResult(cost_usd=3.0, summary="node1 done")

        handlers = {
            "node1": handler1,
        }

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id=run_id,
            cost_cap_usd=2.0,
        )

        final_state = await engine.run()

        # Safe-stop should be triggered
        assert final_state.safe_stop is not None
        assert "Cost cap exceeded" in final_state.safe_stop

        # Node should be FAILED
        assert final_state.nodes["node1"].status == Status.FAILED

        # Total cost should be 3.0
        assert final_state.cost_usd == 3.0

        # safe_stop.json should exist
        safe_stop_path = workdir / "safe_stop.json"
        assert safe_stop_path.exists()
        safe_stop_data = json.loads(safe_stop_path.read_text())
        assert safe_stop_data["node"] == "node1"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
