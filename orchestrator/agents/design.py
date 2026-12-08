"""Design agent for the orchestrator."""

import json
from typing import TypeVar

from pydantic import BaseModel

from orchestrator.agents.base import Agent
from orchestrator.context import RunContext
from orchestrator.llm.base import LLMClient
from orchestrator.models import Artifact, NodeResult

T = TypeVar("T", bound=BaseModel)


class Task(BaseModel):
    """Implementation task."""

    id: str
    title: str
    depends_on: list[str] = []


class DesignOutput(BaseModel):
    """Structured output for the design agent."""

    openapi_yaml: str
    data_model: str
    tasks: list[Task] = []


class DesignAgent(Agent):
    """Agent that produces design artifacts from requirements."""

    name = "design"
    prompt_file = "design.v1.md"
    output_model = DesignOutput
    model = "claude-haiku-5-5"

    def __init__(self, llm: LLMClient | None = None):
        super().__init__(llm)

    def build_user_prompt(self, ctx: RunContext) -> str:
        """Build user prompt with requirements and optional analysis."""
        workdir = ctx.workdir

        # Read requirements.json
        req_path = workdir / "requirements.json"
        if not req_path.exists():
            raise FileNotFoundError(f"Requirements file not found: {req_path}")
        requirements_text = req_path.read_text(encoding="utf-8")
        try:
            requirements = json.loads(requirements_text)
            requirements_text = json.dumps(requirements, indent=2)
        except json.JSONDecodeError:
            pass  # Use raw text if invalid JSON

        # Read analysis.json if present
        analysis_path = workdir / "analysis.json"
        analysis_text = ""
        if analysis_path.exists():
            analysis_text = analysis_path.read_text(encoding="utf-8")
            try:
                analysis = json.loads(analysis_text)
                analysis_text = json.dumps(analysis, indent=2)
            except json.JSONDecodeError:
                pass  # Use raw text if invalid JSON

        # Build the user prompt
        parts = [
            "## Requirements",
            "",
            requirements_text.strip(),
            "",
        ]

        if analysis_text:
            parts.extend(
                [
                    "## Codebase Analysis",
                    "",
                    analysis_text.strip(),
                    "",
                ]
            )

        parts.append("Produce the structured design output as specified.")

        return "\n".join(parts)

    async def write_outputs(self, ctx: RunContext, parsed: DesignOutput) -> list[Artifact]:
        """Write the parsed design to artifacts."""
        artifacts = []

        # Write design/openapi.yaml
        openapi_artifact = ctx.workspace.write("design/openapi.yaml", parsed.openapi_yaml)
        artifacts.append(openapi_artifact)

        # Write design/data-model.md
        data_model_artifact = ctx.workspace.write("design/data-model.md", parsed.data_model)
        artifacts.append(data_model_artifact)

        # Write design.json (tasks)
        tasks_data = {"tasks": [task.model_dump() for task in parsed.tasks]}
        tasks_content = json.dumps(tasks_data, indent=2)
        tasks_artifact = ctx.workspace.write("design.json", tasks_content)
        artifacts.append(tasks_artifact)

        return artifacts


async def run_design_agent(ctx: RunContext) -> NodeResult:
    """Handler function for the design node."""
    agent = DesignAgent(ctx.llm)
    return await agent.run(ctx)
