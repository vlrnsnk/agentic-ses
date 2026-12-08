"""Requirements agent for the orchestrator."""

import json
from typing import TypeVar

from pydantic import BaseModel

from orchestrator.agents.base import Agent
from orchestrator.context import RunContext
from orchestrator.llm.base import LLMClient
from orchestrator.models import Artifact, NodeResult

T = TypeVar("T", bound=BaseModel)


class RequirementsOutput(BaseModel):
    """Structured output for the requirements agent."""

    problem: str
    assumptions: list[str] = []
    open_questions: list[str] = []
    risks: list[str] = []


class RequirementsAgent(Agent):
    """Agent that analyzes requirements and produces structured specification."""

    name = "requirements"
    prompt_file = "requirements.v1.md"
    output_model = RequirementsOutput
    model = "claude-haiku-5-5"

    def __init__(self, llm: LLMClient | None = None):
        super().__init__(llm)

    def build_user_prompt(self, ctx: RunContext) -> str:
        """Build user prompt with requirement text and optional clarifications."""
        workdir = ctx.workdir

        # Read requirement.md
        req_path = workdir / "requirement.md"
        if not req_path.exists():
            raise FileNotFoundError(f"Requirement file not found: {req_path}")
        requirement_text = req_path.read_text(encoding="utf-8")

        # Read clarifications.json if present
        clarifications_path = workdir / "clarifications.json"
        clarifications_text = ""
        if clarifications_path.exists():
            clarifications_text = clarifications_path.read_text(encoding="utf-8")
            try:
                clarifications = json.loads(clarifications_text)
                clarifications_text = json.dumps(clarifications, indent=2)
            except json.JSONDecodeError:
                pass  # Use raw text if invalid JSON

        # Build the user prompt
        parts = [
            "## Raw Requirement",
            "",
            requirement_text.strip(),
            "",
        ]

        if clarifications_text:
            parts.extend(
                [
                    "## Clarifications",
                    "",
                    clarifications_text.strip(),
                    "",
                ]
            )

        parts.append("Produce the structured requirements output as specified.")

        return "\n".join(parts)

    async def write_outputs(self, ctx: RunContext, parsed: RequirementsOutput) -> list[Artifact]:
        """Write the parsed requirements to requirements.json."""
        output_data = parsed.model_dump()
        content = json.dumps(output_data, indent=2)
        artifact = ctx.workspace.write("requirements.json", content)
        return [artifact]


async def run_requirements_agent(ctx: RunContext) -> NodeResult:
    """Handler function for the requirements node."""
    agent = RequirementsAgent(ctx.llm)
    return await agent.run(ctx)
