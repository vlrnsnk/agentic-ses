"""Run context and handler types."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from orchestrator.audit import AuditLog
from orchestrator.llm.base import LLMClient
from orchestrator.models import NodeResult, NodeSpec
from orchestrator.state import RunState
from orchestrator.workspace import Workspace


@dataclass
class RunContext:
    """Context passed to node handlers and gates."""

    run_id: str
    workdir: Path
    state: RunState
    spec: NodeSpec
    audit: AuditLog
    workspace: Workspace
    llm: LLMClient | None = None


Handler = Callable[[RunContext], Awaitable[NodeResult]]
