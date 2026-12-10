"""Base agent class for the orchestrator."""

import hashlib
from abc import ABC, abstractmethod
from importlib.resources import files
from typing import TypeVar

from pydantic import BaseModel

from orchestrator.context import RunContext
from orchestrator.llm.base import LLMClient
from orchestrator.llm.structured import StructuredOutputError, complete_structured
from orchestrator.models import Artifact, NodeResult
from orchestrator.workspace import PolicyError

T = TypeVar("T", bound=BaseModel)


class AgentError(Exception):
    """Base exception for agent errors that carries tokens and cost from LLM call.

    This allows the engine to account for the cost of failed LLM calls
    even when the agent fails during artifact writing.
    """

    def __init__(self, message: str, tokens: int = 0, cost_usd: float = 0.0) -> None:
        super().__init__(message)
        self.tokens = tokens
        self.cost_usd = cost_usd


def _load_prompt(prompt_file: str) -> str:
    """Load a prompt from the prompts package data."""
    return files("orchestrator").joinpath("prompts", prompt_file).read_text(encoding="utf-8")


class Agent(ABC):
    """Base class for all agents.

    Attributes:
        name: Unique identifier for the agent.
        prompt_file: Name of the prompt file in prompts/ directory (e.g., "requirements.v1.md").
        output_model: Pydantic model class for structured output validation.
        model: LLM model name to use (e.g., "claude-haiku-5-5").
    """

    name: str
    prompt_file: str
    output_model: type[T]
    model: str

    def __init__(self, llm: LLMClient | None = None):
        """Initialize the agent with an optional LLM client.

        Args:
            llm: LLM client to use. If None, a default will be provided by the engine.
        """
        self._llm = llm

    @property
    def llm(self) -> LLMClient:
        if self._llm is None:
            raise RuntimeError("LLM client not set. Provide one at init or via engine.")
        return self._llm

    @llm.setter
    def llm(self, value: LLMClient) -> None:
        self._llm = value

    def _get_system_prompt(self) -> str:
        """Load and return the system prompt from the prompt file."""
        return _load_prompt(self.prompt_file)

    @abstractmethod
    def build_user_prompt(self, ctx: RunContext) -> str:
        """Build the user prompt for this agent.

        Args:
            ctx: The run context containing workspace, state, and other runtime info.

        Returns:
            The user prompt string to send to the LLM.
        """
        pass

    @abstractmethod
    async def write_outputs(self, ctx: RunContext, parsed: T) -> list[Artifact]:
        """Write the parsed output as artifacts to the workspace.

        Args:
            ctx: The run context.
            parsed: The validated output model instance.

        Returns:
            List of Artifacts that were written.
        """
        pass

    def _compute_input_hash(self, system: str, user: str) -> str:
        """Compute SHA256 hash of the combined system and user prompts."""
        combined = system + user
        return hashlib.sha256(combined.encode("utf-8")).hexdigest()

    def _compute_output_hash(self, text: str) -> str:
        """Compute SHA256 hash of the output text."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    async def run(self, ctx: RunContext) -> NodeResult:
        """Run the agent: build prompt, call LLM, validate, write artifacts, audit.

        Args:
            ctx: The run context.

        Returns:
            NodeResult with artifacts, tokens, cost, and summary.
        """
        system_prompt = self._get_system_prompt()
        user_prompt = self.build_user_prompt(ctx)

        input_hash = self._compute_input_hash(system_prompt, user_prompt)

        # Call LLM with structured output
        parsed, total_tokens, total_cost = await complete_structured(
            client=self.llm,
            model_cls=self.output_model,
            system=system_prompt,
            user=user_prompt,
            model=self.model,
        )

        output_text = parsed.model_dump_json()
        output_hash = self._compute_output_hash(output_text)

        # Write artifacts - wrap any exception with tokens/cost from LLM call
        try:
            artifacts = await self.write_outputs(ctx, parsed)
        except Exception as e:
            # Wrap exception with tokens/cost so engine can account for failed LLM call
            # Don't wrap PolicyError (engine handles it specially for immediate safe-stop)
            # Don't wrap StructuredOutputError or AgentError (already carry tokens/cost)
            if isinstance(e, (AgentError, StructuredOutputError, PolicyError)):
                raise
            raise AgentError(str(e), tokens=total_tokens, cost_usd=total_cost) from e

        # Audit record
        ctx.audit.append(
            run_id=ctx.run_id,
            node=ctx.spec.id,
            decision="done",
            agent=self.name,
            model=self.model,
            input_hash=input_hash,
            output_hash=output_hash,
            tokens=total_tokens,
            cost_usd=total_cost,
            detail=f"Agent {self.name} completed successfully",
        )

        return NodeResult(
            artifacts=artifacts,
            tokens=total_tokens,
            cost_usd=total_cost,
            summary=f"Agent {self.name} produced {len(artifacts)} artifact(s)",
        )
