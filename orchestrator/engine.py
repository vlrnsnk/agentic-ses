"""Execution engine for the orchestrator pipeline."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from orchestrator.audit import AuditLog
from orchestrator.context import Handler, RunContext
from orchestrator.gates import run_gates
from orchestrator.graph import Graph
from orchestrator.models import NodeResult, NodeSpec, Status
from orchestrator.policy import check_cost
from orchestrator.state import NodeState, RunState
from orchestrator.workspace import PolicyError, Workspace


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

    def _trigger_safe_stop(self, reason: str, node_id: str) -> None:
        """Trigger safe-stop: write safe_stop.json, audit, and mark state."""
        self._state.safe_stop = reason
        # Write safe_stop.json
        safe_stop_data = {
            "reason": reason,
            "node": node_id,
            "ts": datetime.now(UTC).isoformat(),
        }
        (self._workdir / "safe_stop.json").write_text(json.dumps(safe_stop_data, indent=2))
        # Audit safe_stop
        self._audit.append(
            run_id=self._run_id,
            node=node_id,
            decision="safe_stop",
            detail=reason,
        )
        self._save_state()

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

    async def _run_handler_with_retry(
        self, node_id: str, spec: NodeSpec, ctx: RunContext, is_mutating: bool
    ) -> bool:
        """Run handler with retry logic.

        Returns:
            True if handler completed successfully, False if retries
            exhausted or policy error.
        """
        node_state = self._state.nodes[node_id]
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

        while True:
            # Create checkpoint for mutating nodes before each handler attempt
            checkpoint_sha: str | None = None
            if is_mutating:
                attempt_num = node_state.attempts + 1
                checkpoint_sha = self._workspace.checkpoint(
                    f"before {node_id} attempt {attempt_num}"
                )

            try:
                result: NodeResult = await handler(ctx)
            except PolicyError as e:
                # PolicyError triggers immediate safe-stop, no retry
                # Rollback if we have a checkpoint for a mutating node
                if checkpoint_sha is not None:
                    self._workspace.rollback(checkpoint_sha)
                    self._audit.append(
                        run_id=self._run_id,
                        node=node_id,
                        decision="rollback",
                        detail="Policy violation triggered rollback",
                    )
                self._audit.append(
                    run_id=self._run_id,
                    node=node_id,
                    decision="safe_stop",
                    detail=f"Policy violation: {e.violation.detail}",
                )
                self._trigger_safe_stop(f"Policy violation: {e.violation.detail}", node_id)
                node_state.status = Status.FAILED
                self._save_state()
                return False
            except Exception as e:
                # Handler exception - rollback if we have a checkpoint before retry/fail
                if checkpoint_sha is not None:
                    self._workspace.rollback(checkpoint_sha)
                    self._audit.append(
                        run_id=self._run_id,
                        node=node_id,
                        decision="rollback",
                        detail=f"Handler exception: {e}",
                    )
                # Check if we can retry
                if node_state.attempts < spec.max_retries:
                    node_state.attempts += 1
                    self._audit.append(
                        run_id=self._run_id,
                        node=node_id,
                        decision="retry",
                        detail=(
                            f"Handler exception "
                            f"(attempt {node_state.attempts}/{spec.max_retries}): {e}"
                        ),
                    )
                    self._save_state()
                    # Retry - continue loop
                    continue
                else:
                    # Retries exhausted
                    self._trigger_safe_stop(f"retries exhausted: {node_id}", node_id)
                    node_state.status = Status.FAILED
                    self._save_state()
                    return False

            # Handler succeeded - run exit gates
            if not await self._run_gates(ctx, spec.exit_gates):
                # Exit gate failed - rollback if we have a checkpoint before retry/fail
                if checkpoint_sha is not None:
                    self._workspace.rollback(checkpoint_sha)
                    self._audit.append(
                        run_id=self._run_id,
                        node=node_id,
                        decision="rollback",
                        detail="Exit gate failed, rolled back to checkpoint",
                    )
                # Check if we can retry
                if node_state.attempts < spec.max_retries:
                    node_state.attempts += 1
                    self._audit.append(
                        run_id=self._run_id,
                        node=node_id,
                        decision="retry",
                        detail=(
                            f"Exit gate failed (attempt {node_state.attempts}/{spec.max_retries})"
                        ),
                    )
                    self._save_state()
                    # Retry - continue loop
                    continue
                else:
                    # Retries exhausted
                    self._trigger_safe_stop(f"retries exhausted: {node_id}", node_id)
                    node_state.status = Status.FAILED
                    self._save_state()
                    return False

            # Check for pause from exit gates
            if self._state.paused:
                node_state.status = Status.AWAITING_APPROVAL
                self._save_state()
                return False

            # Success - record artifacts, lineage, cost
            for artifact in result.artifacts:
                artifact.produced_by = node_id
                self._state.artifacts[artifact.path] = artifact

            # Build inputs: artifacts produced by dependency nodes -> sha
            inputs: dict[str, str] = {}
            for dep in spec.depends_on:
                dep_state = self._state.nodes.get(dep)
                if dep_state:
                    for entry in self._state.lineage:
                        if entry["node"] == dep:
                            for produced_path in entry.get("produced", []):
                                if produced_path in self._state.artifacts:
                                    artifact = self._state.artifacts[produced_path]
                                    inputs[produced_path] = artifact.sha256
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

            # Check cost cap after adding cost
            cost_violation = check_cost(self._state.cost_usd, self._cost_cap_usd)
            if cost_violation:
                # Cost cap exceeded - rollback if we have a checkpoint
                if checkpoint_sha is not None:
                    self._workspace.rollback(checkpoint_sha)
                    self._audit.append(
                        run_id=self._run_id,
                        node=node_id,
                        decision="rollback",
                        detail="Cost cap exceeded, rolled back to checkpoint",
                    )
                self._trigger_safe_stop(cost_violation.detail, node_id)
                node_state.status = Status.FAILED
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

    async def run_node(self, node_id: str) -> bool:
        """Execute a single node with retries and safe-stop.

        Returns:
            True if node completed successfully (DONE), False otherwise.
        """
        spec = self._get_spec(node_id)
        node_state = self._state.nodes[node_id]

        # Check cost cap before starting
        cost_violation = check_cost(self._state.cost_usd, self._cost_cap_usd)
        if cost_violation:
            self._trigger_safe_stop(cost_violation.detail, node_id)
            node_state.status = Status.FAILED
            self._save_state()
            return False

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

        # Run handler with retry logic (checkpoint created inside for mutating nodes)
        success = await self._run_handler_with_retry(node_id, spec, ctx, spec.mutates)
        return success

    async def run(self) -> RunState:
        """Run the pipeline until done, paused, or safe-stopped.

        Returns:
            Final RunState.
        """
        while True:
            # Check if safe-stop was triggered
            if self._state.safe_stop:
                return self._state

            # Get ready nodes (PENDING/STALE with all deps DONE)
            statuses = self._get_statuses()
            ready = self._graph.ready_nodes(statuses)

            if not ready:
                # No more nodes to run
                break

            # Run ready nodes sequentially
            for node_id in ready:
                success = await self.run_node(node_id)

                # Check if safe-stop was triggered
                if self._state.safe_stop:
                    return self._state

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
