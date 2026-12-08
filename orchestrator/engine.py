"""Execution engine for the orchestrator pipeline."""

from pathlib import Path
from typing import Any

from orchestrator.audit import AuditLog
from orchestrator.context import Handler, RunContext
from orchestrator.gates import run_gates
from orchestrator.graph import Graph
from orchestrator.models import NodeResult, NodeSpec, Status
from orchestrator.state import NodeState, RunState
from orchestrator.workspace import Workspace


class Engine:
    """Orchestrator engine that executes pipeline nodes."""

    def __init__(
        self,
        specs: list[NodeSpec],
        handlers: dict[str, Handler],
        workdir: Path,
        run_id: str,
        approvals: Any = None,
        llm: Any = None,
        cost_cap_usd: float = 3.0,
    ) -> None:
        """Initialize the engine.

        Args:
            specs: List of node specifications.
            handlers: Mapping of node_id to handler coroutine.
            workdir: Working directory for this run.
            run_id: Unique run identifier.
            approvals: Approval provider (defaults to AutoApprove).
            llm: LLM client (optional).
            cost_cap_usd: Maximum allowed cost in USD.
        """
        self._graph = Graph(specs)
        self._handlers = handlers
        self._workdir = workdir
        self._run_id = run_id
        self._approvals = approvals
        self._llm = llm
        self._cost_cap_usd = cost_cap_usd

        # Initialize workspace
        self._workspace = Workspace(workdir)
        self._workspace.init()

        # Initialize audit log
        self._audit = AuditLog(workdir / "audit.jsonl")

        # Initialize run state with all nodes PENDING
        self._state = RunState(run_id=run_id)
        for spec in specs:
            self._state.nodes[spec.id] = NodeState(status=Status.PENDING)

        # Save initial state
        self._save_state()

    def _save_state(self) -> None:
        """Save state to workdir/state.json."""
        self._state.save(self._workdir / "state.json")

    def _get_spec(self, node_id: str) -> NodeSpec:
        """Get spec for a node."""
        return self._graph._specs[node_id]

    def _get_statuses(self) -> dict[str, Status]:
        """Get current statuses for all nodes."""
        return {node_id: node_state.status for node_id, node_state in self._state.nodes.items()}

    async def _run_gates(self, ctx: RunContext, gate_specs: list[str]) -> bool:
        """Run gates and return True if all pass, False otherwise."""
        if not gate_specs:
            return True

        results = run_gates(ctx, gate_specs)
        for result in results:
            if not result.ok:
                # Audit gate failure
                self._audit.append(
                    run_id=self._run_id,
                    node=ctx.spec.id,
                    decision="gate_failed",
                    detail=result.reason,
                )
                self._save_state()
                return False
            if result.pause:
                # Pause case - audit and return False (handled by caller)
                self._audit.append(
                    run_id=self._run_id,
                    node=ctx.spec.id,
                    decision="paused",
                    detail=result.reason,
                )
                self._state.paused = result.reason
                self._save_state()
                return False
        return True

    async def run_node(self, node_id: str) -> bool:
        """Execute a single node.

        Returns:
            True if node completed successfully (DONE), False otherwise.
        """
        spec = self._get_spec(node_id)
        node_state = self._state.nodes[node_id]

        # Set RUNNING
        node_state.status = Status.RUNNING
        self._save_state()

        # Audit started
        self._audit.append(
            run_id=self._run_id,
            node=node_id,
            decision="started",
        )
        self._save_state()

        # Create run context
        ctx = RunContext(
            run_id=self._run_id,
            workdir=self._workdir,
            state=self._state,
            spec=spec,
            audit=self._audit,
            workspace=self._workspace,
        )

        # Run entry gates
        if not await self._run_gates(ctx, spec.entry_gates):
            node_state.status = Status.FAILED
            self._save_state()
            return False

        # Check for pause from entry gates
        if self._state.paused:
            node_state.status = Status.AWAITING_APPROVAL
            self._save_state()
            return False

        # Run handler
        handler = self._handlers.get(node_id)
        if handler is None:
            # No handler - treat as failure
            self._audit.append(
                run_id=self._run_id,
                node=node_id,
                decision="gate_failed",
                detail="No handler registered for node",
            )
            node_state.status = Status.FAILED
            self._save_state()
            return False

        try:
            result: NodeResult = await handler(ctx)
        except Exception as e:
            # Handler exception
            self._audit.append(
                run_id=self._run_id,
                node=node_id,
                decision="gate_failed",
                detail=f"Handler exception: {e}",
            )
            node_state.status = Status.FAILED
            self._save_state()
            return False

        # Record artifacts in state (set produced_by to this node)
        for artifact in result.artifacts:
            artifact.produced_by = node_id
            self._state.artifacts[artifact.path] = artifact

        # Build inputs: artifacts produced by dependency nodes -> sha
        inputs: dict[str, str] = {}
        for dep in spec.depends_on:
            dep_state = self._state.nodes.get(dep)
            if dep_state:
                # Find artifacts produced by this dependency
                for entry in self._state.lineage:
                    if entry["node"] == dep:
                        for produced_path in entry.get("produced", []):
                            if produced_path in self._state.artifacts:
                                inputs[produced_path] = self._state.artifacts[produced_path].sha256
        node_state.inputs = inputs

        # Append lineage entry
        produced_paths = [a.path for a in result.artifacts]
        consumed = dict(inputs.items())
        self._state.lineage.append(
            {
                "node": node_id,
                "produced": produced_paths,
                "consumed": consumed,
            }
        )

        # Add cost
        self._state.cost_usd += result.cost_usd
        # attempts tracks retry count (0 = first run, 1 = first retry, etc.)
        # Don't increment on first successful run

        # Run exit gates
        if not await self._run_gates(ctx, spec.exit_gates):
            node_state.status = Status.FAILED
            self._save_state()
            return False

        # Check for pause from exit gates
        if self._state.paused:
            node_state.status = Status.AWAITING_APPROVAL
            self._save_state()
            return False

        # Success
        node_state.status = Status.DONE
        self._audit.append(
            run_id=self._run_id,
            node=node_id,
            decision="passed",
            detail=result.summary,
            tokens=result.tokens,
            cost_usd=result.cost_usd,
        )
        self._save_state()
        return True

    async def run(self) -> RunState:
        """Run the pipeline until done, paused, or safe-stopped.

        Returns:
            Final RunState.
        """
        while True:
            # Get ready nodes (PENDING/STALE with all deps DONE)
            statuses = self._get_statuses()
            ready = self._graph.ready_nodes(statuses)

            if not ready:
                # No more nodes to run
                break

            # Run ready nodes sequentially
            for node_id in ready:
                success = await self.run_node(node_id)

                # If node failed, stop running more nodes in this iteration
                if not success:
                    node_state = self._state.nodes[node_id]
                    if node_state.status == Status.FAILED:
                        break

                # Check if run was paused
                if self._state.paused:
                    return self._state

            # Continue to next iteration - will naturally stop when no ready nodes remain
            # (e.g., when remaining nodes have failed dependencies)

        return self._state
