"""Execution engine for the orchestrator pipeline."""

import asyncio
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
from orchestrator.models import GateResult, NodeResult, NodeSpec, Status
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

        # Lock to protect state/audit writes during parallel execution
        self._lock = asyncio.Lock()

        # Save initial state
        self._state.save(self._workdir / "state.json")

    async def _save_state(self) -> None:
        """Save state to workdir/state.json."""
        async with self._lock:
            self._state.save(self._workdir / "state.json")

    async def _audit_append(self, **kwargs) -> None:
        """Thread-safe audit append."""
        async with self._lock:
            self._audit.append(**kwargs)

    def _get_spec(self, node_id: str) -> NodeSpec:
        """Get spec for a node."""
        return self._graph._specs[node_id]

    def _get_statuses(self) -> dict[str, Status]:
        """Get current statuses for all nodes."""
        return {node_id: node_state.status for node_id, node_state in self._state.nodes.items()}

    async def _detect_stale(self) -> set[str]:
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
            await self._audit_append(
                run_id=self._run_id,
                node="engine",
                decision="replan",
                detail="; ".join(detail_parts),
            )
            await self._save_state()

        return all_stale

    async def _trigger_safe_stop(
        self, reason: str, node_id: str, tokens: int = 0, cost_usd: float = 0.0
    ) -> None:
        """Trigger safe-stop: write safe_stop.json, audit, and mark state."""
        self._state.safe_stop = reason
        # Write safe_stop.json
        safe_stop_data = {
            "reason": reason,
            "node": node_id,
            "ts": datetime.now(UTC).isoformat(),
            "tokens": tokens,
            "cost_usd": cost_usd,
        }
        (self._workdir / "safe_stop.json").write_text(json.dumps(safe_stop_data, indent=2))
        # Audit safe_stop
        await self._audit_append(
            run_id=self._run_id,
            node=node_id,
            decision="safe_stop",
            detail=reason,
            tokens=tokens,
            cost_usd=cost_usd,
        )
        await self._save_state()

    async def _run_gates(
        self, ctx: RunContext, gate_specs: list[str]
    ) -> tuple[bool, bool, GateResult | None]:
        """Run gates and return (all_passed, paused, failed_gate_result).

        Returns:
            (True, False, None) if all gates pass
            (False, True, pause_result) if a gate has pause=True
            (False, False, failed_result) if a gate fails (ok=False)
        """
        if not gate_specs:
            return True, False, None

        results = run_gates(ctx, gate_specs)
        for result in results:
            if result.pause:
                # Pause case - audit and return (False, True)
                # Must check pause BEFORE ok check, because pause implies ok=False
                await self._audit_append(
                    run_id=self._run_id,
                    node=ctx.spec.id,
                    decision="paused",
                    detail=result.reason,
                )
                self._state.paused = result.reason
                await self._save_state()
                return False, True, result
            if not result.ok:
                # Audit gate failure
                await self._audit_append(
                    run_id=self._run_id,
                    node=ctx.spec.id,
                    decision="gate_failed",
                    detail=result.reason,
                )
                await self._save_state()
                return False, False, result
        return True, False, None

    async def _run_handler_with_retry(
        self, node_id: str, spec: NodeSpec, ctx: RunContext, is_mutating: bool
    ) -> bool:
        """Run handler with retry logic (stateful version for sequential execution).

        Returns:
            True if handler completed successfully, False if retries
            exhausted or policy error.
        """
        # Delegate to stateless version with state commit
        success, result, pause_reason = await self._execute_handler_with_retry(
            node_id, spec, ctx, is_mutating, commit_state=True
        )
        return success

    async def _execute_handler_with_retry(
        self,
        node_id: str,
        spec: NodeSpec,
        ctx: RunContext,
        is_mutating: bool,
        commit_state: bool = True,
    ) -> tuple[bool, NodeResult | None, str | None]:
        """Run handler with retry logic.

        Args:
            node_id: Node identifier
            spec: Node specification
            ctx: Run context
            is_mutating: Whether node mutates workspace
            commit_state: If True, commit state changes (sequential mode).
                         If False, return result without committing (parallel mode).

        Returns:
            Tuple of (success, NodeResult or None, pause_reason or None).
        """
        node_state = self._state.nodes[node_id]
        handler = self._handlers.get(node_id)
        if handler is None:
            return False, None, None

        local_attempts = node_state.attempts

        while True:
            # Create checkpoint for mutating nodes before each handler attempt
            checkpoint_sha: str | None = None
            if is_mutating:
                attempt_num = local_attempts + 1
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
                    if commit_state:
                        await self._audit_append(
                            run_id=self._run_id,
                            node=node_id,
                            decision="rollback",
                            detail="Policy violation triggered rollback",
                        )
                if commit_state:
                    await self._audit_append(
                        run_id=self._run_id,
                        node=node_id,
                        decision="safe_stop",
                        detail=f"Policy violation: {e.violation.detail}",
                    )
                    msg = f"Policy violation: {e.violation.detail}"
                    await self._trigger_safe_stop(msg, node_id)
                    node_state.status = Status.FAILED
                    await self._save_state()
                return False, None, None
            except Exception as e:
                # Handler exception - rollback if we have a checkpoint before retry/fail
                if checkpoint_sha is not None:
                    self._workspace.rollback(checkpoint_sha)
                    if commit_state:
                        await self._audit_append(
                            run_id=self._run_id,
                            node=node_id,
                            decision="rollback",
                            detail=f"Handler exception: {e}",
                        )

                # Check if exception carries cost info (e.g., StructuredOutputError
                # from failed LLM calls)
                exception_tokens = getattr(e, "tokens", 0)
                exception_cost = getattr(e, "cost_usd", 0.0)

                # Add cost to state so cost cap sees failed LLM calls too
                if exception_cost > 0:
                    self._state.cost_usd += exception_cost

                # Check if exception is non-retryable (retryable == False)
                if getattr(e, "retryable", True) is False:
                    # Non-retryable error - trigger safe_stop immediately, no retry
                    if commit_state:
                        await self._trigger_safe_stop(
                            f"non-retryable error: {e}",
                            node_id,
                            tokens=exception_tokens,
                            cost_usd=exception_cost,
                        )
                        node_state.status = Status.FAILED
                        await self._save_state()
                    return False, None, None

                # Check if we can retry
                if local_attempts < spec.max_retries:
                    local_attempts += 1
                    if commit_state:
                        node_state.attempts = local_attempts
                        await self._audit_append(
                            run_id=self._run_id,
                            node=node_id,
                            decision="retry",
                            detail=(
                                f"Handler exception "
                                f"(attempt {local_attempts}/{spec.max_retries}): {e}"
                            ),
                            tokens=exception_tokens,
                            cost_usd=exception_cost,
                        )
                        await self._save_state()
                    # Retry - continue loop
                    continue
                else:
                    # Retries exhausted - trigger safe_stop with cost info
                    if commit_state:
                        await self._trigger_safe_stop(
                            f"retries exhausted: {node_id}",
                            node_id,
                            tokens=exception_tokens,
                            cost_usd=exception_cost,
                        )
                        node_state.status = Status.FAILED
                        await self._save_state()
                    return False, None, None

            # Handler succeeded - run exit gates
            gates_passed, gates_paused, failed_gate = await self._run_gates(ctx, spec.exit_gates)
            if not gates_passed:
                if gates_paused:
                    if commit_state:
                        node_state.status = Status.AWAITING_APPROVAL
                        await self._save_state()
                    return False, None, "paused"
                # Exit gate failed - the handler's LLM call already happened, so we must
                # account for its tokens/cost. Add to state and include in retry/safe_stop.
                gate_reason = failed_gate.reason if failed_gate else "Unknown gate failure"
                # Add handler's cost to state so cost cap sees it
                self._state.cost_usd += result.cost_usd
                if checkpoint_sha is not None:
                    self._workspace.rollback(checkpoint_sha)
                    if commit_state:
                        await self._audit_append(
                            run_id=self._run_id,
                            node=node_id,
                            decision="rollback",
                            detail=f"Exit gate failed: {gate_reason}, rolled back to checkpoint",
                        )
                # Check if we can retry
                if local_attempts < spec.max_retries:
                    local_attempts += 1
                    if commit_state:
                        node_state.attempts = local_attempts
                        await self._audit_append(
                            run_id=self._run_id,
                            node=node_id,
                            decision="retry",
                            detail=(
                                f"Exit gate failed (attempt {local_attempts}/{spec.max_retries}): "
                                f"{gate_reason}"
                            ),
                            tokens=result.tokens,
                            cost_usd=result.cost_usd,
                        )
                        await self._save_state()
                    # Retry - continue loop
                    continue
                else:
                    # Retries exhausted - safe_stop with handler's tokens/cost
                    if commit_state:
                        await self._trigger_safe_stop(
                            f"retries exhausted: {node_id} (exit gate: {gate_reason})",
                            node_id,
                            tokens=result.tokens,
                            cost_usd=result.cost_usd,
                        )
                        node_state.status = Status.FAILED
                        await self._save_state()
                    return False, None, None

            # Handle approval checkpoint if required
            if spec.requires_approval:
                if commit_state:
                    # Audit approval requested
                    await self._audit_append(
                        run_id=self._run_id,
                        node=node_id,
                        decision="approval_requested",
                        detail=result.summary,
                    )
                    node_state.status = Status.AWAITING_APPROVAL
                    await self._save_state()

                # Request approval
                approved = self._approvals.request(node_id, result.summary)

                if approved:
                    if commit_state:
                        # Audit approved
                        await self._audit_append(
                            run_id=self._run_id,
                            node=node_id,
                            decision="approved",
                            detail=result.summary,
                        )
                    # Continue to success handling
                else:
                    if commit_state:
                        # Audit rejected
                        await self._audit_append(
                            run_id=self._run_id,
                            node=node_id,
                            decision="rejected",
                            detail=result.summary,
                        )
                        node_state.status = Status.FAILED
                        await self._save_state()
                    return False, None, None

            # Success - if commit_state, record artifacts, lineage, cost
            if commit_state:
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
                        await self._audit_append(
                            run_id=self._run_id,
                            node=node_id,
                            decision="rollback",
                            detail="Cost cap exceeded, rolled back to checkpoint",
                        )
                    await self._trigger_safe_stop(
                        cost_violation.detail,
                        node_id,
                        tokens=result.tokens,
                        cost_usd=result.cost_usd,
                    )
                    node_state.status = Status.FAILED
                    await self._save_state()
                    return False, None, None

                # Success
                node_state.status = Status.DONE
                await self._audit_append(
                    run_id=self._run_id,
                    node=node_id,
                    decision="passed",
                    detail=result.summary,
                    tokens=result.tokens,
                    cost_usd=result.cost_usd,
                )
                await self._save_state()
            return True, result, None

    async def _execute_node(self, node_id: str) -> tuple[bool, NodeResult | None, str | None]:
        """Execute a single node's handler and gates without committing state.

        Returns:
            Tuple of (success, NodeResult or None, pause_reason or None).
            If success=True, NodeResult contains the result.
            If success=False and pause_reason is set, node should be paused.
            If success=False and pause_reason is None, node failed.
        """
        spec = self._get_spec(node_id)

        # Check cost cap before starting
        cost_violation = check_cost(self._state.cost_usd, self._cost_cap_usd)
        if cost_violation:
            return False, None, None  # Will trigger safe-stop in caller

        # Create run context (without modifying state)
        ctx = RunContext(
            run_id=self._run_id,
            workdir=self._workdir,
            state=self._state,
            spec=spec,
            audit=self._audit,
            workspace=self._workspace,
        )

        # Run entry gates
        gates_passed, gates_paused, failed_gate = await self._run_gates(ctx, spec.entry_gates)
        if not gates_passed:
            if gates_paused:
                return False, None, "paused"
            else:
                return False, None, None

        # Run handler with retry logic (without committing state)
        success, result, pause_reason = await self._execute_handler_with_retry(
            node_id, spec, ctx, spec.mutates, commit_state=False
        )
        if not success:
            return False, None, pause_reason

        return True, result, None

    async def _commit_node_result(
        self, node_id: str, spec: NodeSpec, result: NodeResult, is_mutating: bool
    ) -> None:
        """Commit a successful node result to state and audit."""
        node_state = self._state.nodes[node_id]

        # Set RUNNING
        node_state.status = Status.RUNNING
        await self._save_state()

        # Audit started
        await self._audit_append(
            run_id=self._run_id,
            node=node_id,
            decision="started",
        )
        await self._save_state()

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
            await self._trigger_safe_stop(cost_violation.detail, node_id)
            node_state.status = Status.FAILED
            await self._save_state()
            return

        # Success
        node_state.status = Status.DONE
        await self._audit_append(
            run_id=self._run_id,
            node=node_id,
            decision="passed",
            detail=result.summary,
            tokens=result.tokens,
            cost_usd=result.cost_usd,
        )
        await self._save_state()

    async def _fail_node(self, node_id: str, reason: str, pause: bool = False) -> None:
        """Mark a node as failed or paused."""
        node_state = self._state.nodes[node_id]
        if pause:
            node_state.status = Status.AWAITING_APPROVAL
            self._state.paused = reason
            await self._audit_append(
                run_id=self._run_id,
                node=node_id,
                decision="paused",
                detail=reason,
            )
        else:
            node_state.status = Status.FAILED
            await self._audit_append(
                run_id=self._run_id,
                node=node_id,
                decision="gate_failed",
                detail=reason,
            )
        await self._save_state()

    async def _rollback_node_state(self, node_id: str) -> None:
        """Rollback a node's state changes (used when a sibling in the same layer fails).

        Resets status to PENDING, removes artifacts, lineage, cost, inputs.
        Note: Audit entries are append-only and remain.
        """
        node_state = self._state.nodes[node_id]

        # Remove artifacts produced by this node from state.artifacts
        # Find artifacts where produced_by == node_id
        artifacts_to_remove = [
            path
            for path, artifact in self._state.artifacts.items()
            if artifact.produced_by == node_id
        ]
        for path in artifacts_to_remove:
            del self._state.artifacts[path]

        # Remove lineage entry for this node
        self._state.lineage = [
            entry for entry in self._state.lineage if entry.get("node") != node_id
        ]

        # Subtract cost (we don't track per-node cost, so we can't easily subtract)
        # For simplicity, we'll leave cost as-is (it's a minor inaccuracy)

        # Reset inputs
        node_state.inputs = {}

        # Reset status to PENDING
        node_state.status = Status.PENDING

        # Reset attempts
        node_state.attempts = 0

        await self._save_state()

    async def run_node(self, node_id: str, layer_failed: asyncio.Event | None = None) -> bool:
        """Execute a single node with retries and safe-stop (sequential version).

        Args:
            node_id: Node identifier
            layer_failed: Optional event that signals layer failure.
                         If set, node will exit early without running handler.

        Returns:
            True if node completed successfully (DONE), False otherwise.
        """
        # For backward compatibility with tests that call run_node directly
        spec = self._get_spec(node_id)
        node_state = self._state.nodes[node_id]

        # Check cost cap before starting
        cost_violation = check_cost(self._state.cost_usd, self._cost_cap_usd)
        if cost_violation:
            await self._trigger_safe_stop(cost_violation.detail, node_id)
            node_state.status = Status.FAILED
            await self._save_state()
            return False

        # Check if layer has failed (for parallel execution)
        if layer_failed is not None and layer_failed.is_set():
            node_state.status = Status.PENDING
            await self._save_state()
            return False

        # Set RUNNING
        node_state.status = Status.RUNNING
        await self._save_state()

        # Audit started
        await self._audit_append(
            run_id=self._run_id,
            node=node_id,
            decision="started",
        )
        await self._save_state()

        # Check again after audit (another task might have failed)
        if layer_failed is not None and layer_failed.is_set():
            node_state.status = Status.PENDING
            await self._save_state()
            return False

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
        gates_passed, gates_paused, failed_gate = await self._run_gates(ctx, spec.entry_gates)
        if not gates_passed:
            if gates_paused:
                node_state.status = Status.AWAITING_APPROVAL
                await self._save_state()
                return False
            else:
                node_state.status = Status.FAILED
                await self._save_state()
                return False

        # Check again before handler
        if layer_failed is not None and layer_failed.is_set():
            node_state.status = Status.PENDING
            await self._save_state()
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
        await self._detect_stale()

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

            # Clear pause state before re-running paused nodes
            if self._state.paused:
                for node_id in ready:
                    node_state = self._state.nodes[node_id]
                    if node_state.status == Status.AWAITING_APPROVAL:
                        self._state.paused = None
                        await self._save_state()
                        break  # Only clear once per iteration

            # Run all ready nodes in parallel using run_node, but cancel on first failure
            # Use a shared event to signal layer failure so other tasks can exit early
            layer_failed = asyncio.Event()

            def make_task(node_id: str, event: asyncio.Event = layer_failed) -> asyncio.Task[bool]:
                return asyncio.create_task(self.run_node(node_id, event))

            pending_tasks: dict[asyncio.Task[bool], str] = {
                make_task(node_id): node_id for node_id in ready
            }
            failed_node_id: str | None = None
            paused = False
            completed_nodes: list[str] = []

            while pending_tasks:
                done, pending = await asyncio.wait(
                    pending_tasks.keys(), return_when=asyncio.FIRST_COMPLETED
                )

                # Process all done tasks - check for exceptions first
                exception_node_id: str | None = None
                for task in done:
                    node_id = pending_tasks.pop(task)
                    try:
                        task.result()
                        # Success - add to completed
                        completed_nodes.append(node_id)
                    except Exception:
                        # Exception - mark as failed and stop
                        exception_node_id = node_id
                        failed_node_id = node_id
                        layer_failed.set()
                        break

                if exception_node_id:
                    # Add the failed node to completed for rollback tracking
                    completed_nodes.append(exception_node_id)
                    # Cancel all pending tasks
                    for task in pending:
                        task.cancel()
                    if pending:
                        await asyncio.wait(pending)
                    break

                # Check completed tasks for failures (non-exception failures)
                for node_id in completed_nodes[-len(done) :]:  # Only check newly completed
                    node_state = self._state.nodes[node_id]
                    if node_state.status != Status.DONE:
                        # Node failed or paused
                        if node_state.status == Status.AWAITING_APPROVAL and self._state.paused:
                            paused = True
                            layer_failed.set()
                        elif node_state.status == Status.FAILED:
                            failed_node_id = node_id
                            layer_failed.set()
                        break

                if failed_node_id or paused:
                    # Cancel all pending tasks
                    for task in pending:
                        task.cancel()
                    if pending:
                        await asyncio.wait(pending)
                    break

            # If any node failed, rollback successful nodes in this layer
            if failed_node_id:
                # Rollback all other nodes in this layer that completed
                for node_id in completed_nodes:
                    if node_id != failed_node_id:
                        node_state = self._state.nodes[node_id]
                        if node_state.status == Status.DONE:
                            await self._rollback_node_state(node_id)
                # Safe-stop was already triggered by run_node, just return
                return self._state

            if paused:
                # Rollback all other nodes in this layer that completed
                for node_id in completed_nodes:
                    node_state = self._state.nodes[node_id]
                    if node_state.status == Status.DONE:
                        await self._rollback_node_state(node_id)
                return self._state

            # All nodes succeeded - continue to next iteration

        return self._state
