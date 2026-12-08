"""Core data models for the orchestrator."""

from enum import Enum

from pydantic import BaseModel, Field


class Status(str, Enum):
    """Node execution status."""

    PENDING = "PENDING"
    READY = "READY"
    RUNNING = "RUNNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    DONE = "DONE"
    FAILED = "FAILED"
    STALE = "STALE"


class NodeSpec(BaseModel):
    """Specification for a pipeline node."""

    id: str
    depends_on: list[str] = Field(default_factory=list)
    max_retries: int = 2
    requires_approval: bool = False
    mutates: bool = False
    entry_gates: list[str] = Field(default_factory=list)
    exit_gates: list[str] = Field(default_factory=list)


class Artifact(BaseModel):
    """An artifact produced by a node."""

    path: str
    sha256: str
    produced_by: str


class GateResult(BaseModel):
    """Result of a gate check."""

    ok: bool
    reason: str = ""
    pause: bool = False


class NodeResult(BaseModel):
    """Result of a node execution."""

    artifacts: list[Artifact] = Field(default_factory=list)
    tokens: int = 0
    cost_usd: float = 0.0
    summary: str = ""
