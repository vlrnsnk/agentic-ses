"""Execution engine for the orchestrator pipeline."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from orchestrator.approvals import ApprovalProvider, AutoApprove
from orchestrator.audit import AuditLog
from orchestrator.context import Handler, RunContext
from orchestrator.gates import run_gates
from orchestrator.graph import Graph
from orchestrator.hashing import sha256_file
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
        approvals: ApprovalProvider | None = None,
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
        self._approvals = approvals or AutoApprove()
        self._llm = llm
        self._cost_cap_usd = cost_cap_usd

        # Initialize workspace
        self._workspace = Workspace(workdir)
        self._workspace.init()

        # Initialize audit log
        self._audit = AuditLog(workdir / "audit.jsonl")

        # Load existing state or initialize new
        state_path = workdir / "state.json"
        if state_path.exists():
            self._state = RunState.load(state_path)
            # Ensure all specs have a node state (for new nodes added to pipeline)
            for spec in specs:
                if spec.id not in self._state.nodes:
                    self._state.nodes[spec.id] = NodeState(status=Status.PENDING)
        else:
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

    def _detect_stale(self) -> set[str]:
        """Detect stale nodes by comparing input hashes with current file hashes.

        For each DONE node, compare each NodeState.inputs path/sha with the
        current sha256_file. On mismatch, mark that node and all downstream
        nodes STALE, audit "replan" with detail listing the nodes.

        Returns:
            Set of node ids that were marked STALE.
        """
        stale_nodes: set[str] = set()
        stale_sources: dict[str, list[str]] = {}  # node_id -> list of changed input paths

        for node_id, node_state in self._state.nodes.items():
            if node_state.status != Status.DONE:
                continue

            # Check each input artifact path/sha
            for path, expected_sha in node_state.inputs.items():
                full_path = self._workdir / path
                if not full_path.exists():
                    # File deleted - mark as stale
                    stale_nodes.add(node_id)
                    stale_sources.setdefault(node_id, []).append(f"{path} (deleted)")
                    break

                try:
                    current_sha = sha256_file(full_path)
                except Exception:
                    # Error reading file - mark as stale
                    stale_nodes.add(node_id)
                    stale_sources.setdefault(node_id, []).append(f"{path} (read error)")
                    break

                if current_sha != expected_sha:
                    # Hash mismatch - mark as stale
                    stale_nodes.add(node_id)
                    stale_sources.setdefault(node_id, []).append(f"{path} (hash changed)")
                    break

        # Also mark all downstream nodes of stale nodes as stale
        all_stale: set[str] = set(stale_nodes)
        for node_id in stale_nodes:
            all_stale.update(self._graph.downstream(node_id))

        # Update statuses to STALE
        for node_id in all_stale:
            if node_id in self._state.nodes:
                self._state.nodes[node_id].status = Status.STALE

        # Audit the replan if any nodes are stale
        if all_stale:
            detail_parts = []
            if stale_sources:
                sources_str = ", ".join(f"{n}: {', '.join(p)}" for n, p in stale_sources.items())
                detail_parts.append(f"sources: {sources_str}")
            detail_parts.append(f"stale: {sorted(all_stale)}")
            self._audit.append(
                run_id=self._run_id,
                node="engine",
                decision="replan",
                detail="; ".join(detail_parts),
            )
            self._save_state()

        return all_stale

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

    async def _run_gates(self, ctx: RunContext, gate_specs: list[str]) -> tuple[bool, bool]:
        """Run gates and return (all_passed, paused).

        Returns:
            (True, False) if all gates pass
            (False, True) if a gate has pause=True
            (False, False) if a gate fails (ok=False)
        """
        if not gate_specs:
            return True, False

        results = run_gates(ctx, gate_specs)
        for result in results:
            if result.pause:
                # Pause case - audit and return (False, True)
                # Must check pause BEFORE ok check, because pause implies ok=False
                self._audit.append(
                    run_id=self._run_id,
                    node=ctx.spec.id,
                    decision="paused",
                    detail=result.reason,
                )
                self._state.paused = result.reason
                self._save_state()
                return False, True
            if not result.ok:
                # Audit gate failure
                self._audit.append(
                    run_id=self._run_id,
                    node=ctx.spec.id,
                    decision="gate_failed",
                    detail=result.reason,
                )
                self._save_state()
                return False, False
        return True, False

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
            gates_passed, gates_paused = await self._run_gates(ctx, spec.exit_gates)
            if not gates_passed:
                if gates_paused:
                    node_state.status = Status.AWAITING_APPROVAL
                    self._save_state()
                    return False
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

            # Handle approval checkpoint if required
            if spec.requires_approval:
                # Audit approval requested
                self._audit.append(
                    run_id=self._run_id,
                    node=node_id,
                    decision="approval_requested",
                    detail=result.summary,
                )
                node_state.status = Status.AWAITING_APPROVAL
                self._save_state()

                # Request approval
                approved = self._approvals.request(node_id, result.summary)

                if approved:
                    # Audit approved
                    self._audit.append(
                        run_id=self._run_id,
                        node=node_id,
                        decision="approved",
                        detail=result.summary,
                    )
                    # Continue to success handling
                else:
                    # Audit rejected
                    self._audit.append(
                        run_id=self._run_id,
                        node=node_id,
                        decision="rejected",
                        detail=result.summary,
                    )
                    node_state.status = Status.FAILED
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
        gates_passed, gates_paused = await self._run_gates(ctx, spec.entry_gates)
        if not gates_passed:
            if gates_paused:
                node_state.status = Status.AWAITING_APPROVAL
                self._save_state()
                return False
            else:
                node_state.status = Status.FAILED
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
        # Detect stale nodes at the start of each run
        self._detect_stale()

        while True:
            # Check if safe-stop was triggered
            if self._state.safe_stop:
                return self._state

            # Get ready nodes (PENDING/STALE with all deps DONE)
            statuses = self._get_statuses()
            ready = self._graph.ready_nodes(statuses)

            # Also include paused nodes (AWAITING_APPROVAL with pause reason) for re-run
            if self._state.paused:
                for node_id, node_state in self._state.nodes.items():
                    if node_state.status == Status.AWAITING_APPROVAL:
                        spec = self._graph._specs[node_id]
                        if all(statuses.get(dep) == Status.DONE for dep in spec.depends_on):
                            ready.append(node_id)

            if not ready:
                # No more nodes to run
                break

            # Run ready nodes sequentially
            for node_id in ready:
                # Clear pause state before re-running a paused node
                node_state = self._state.nodes[node_id]
                if self._state.paused and node_state.status == Status.AWAITING_APPROVAL:
                    self._state.paused = None
                    self._save_state()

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
