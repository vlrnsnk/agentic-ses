"""Implement agent for the orchestrator."""

import json
from typing import TypeVar

from pydantic import BaseModel

from orchestrator.agents.base import Agent
from orchestrator.context import RunContext
from orchestrator.llm.base import LLMClient
from orchestrator.models import Artifact, NodeResult

T = TypeVar("T", bound=BaseModel)


class FileOutput(BaseModel):
    """Single file output from the implement agent."""

    path: str
    content: str


class ImplementOutput(BaseModel):
    """Structured output for the implement agent."""

    files: list[FileOutput] = []


class ImplementAgent(Agent):
    """Agent that produces implementation files from design."""

    name = "implement"
    prompt_file = "implement.v1.md"
    output_model = ImplementOutput
    model = "claude-haiku-5-5"

    def __init__(self, llm: LLMClient | None = None):
        super().__init__(llm)

    def build_user_prompt(self, ctx: RunContext) -> str:
        """Build user prompt with design and OpenAPI spec."""
        workdir = ctx.workdir

        # Read design.json
        design_path = workdir / "design.json"
        if not design_path.exists():
            raise FileNotFoundError(f"Design file not found: {design_path}")
        design_text = design_path.read_text(encoding="utf-8")
        try:
            design = json.loads(design_text)
            design_text = json.dumps(design, indent=2)
        except json.JSONDecodeError:
            pass  # Use raw text if invalid JSON

        # Read OpenAPI spec
        openapi_path = workdir / "design" / "openapi.yaml"
        openapi_text = ""
        if openapi_path.exists():
            openapi_text = openapi_path.read_text(encoding="utf-8")

        # Build the user prompt
        parts = [
            "## Design Tasks",
            "",
            design_text.strip(),
            "",
            "## OpenAPI Specification",
            "",
            openapi_text.strip() if openapi_text else "(not found)",
            "",
            "Produce the structured implementation output as specified.",
        ]

        return "\n".join(parts)

    async def write_outputs(self, ctx: RunContext, parsed: ImplementOutput) -> list[Artifact]:
        """Write the parsed implementation files as artifacts."""
        artifacts = []

        for file_output in parsed.files:
            # workspace.write handles policy checks (path traversal, secrets, network)
            artifact = ctx.workspace.write(file_output.path, file_output.content)
            artifacts.append(artifact)

        # Validate completeness of the Spring Boot application
        self._validate_completeness(artifacts, ctx.workdir)

        return artifacts

    def _validate_completeness(self, artifacts: list[Artifact], workdir) -> None:
        """Validate that the generated Spring Boot app has all required components."""
        # Check pom.xml exists
        has_pom = any(a.path.endswith("pom.xml") for a in artifacts)
        if not has_pom:
            raise ValueError("Missing required file: pom.xml")

        # Check for @SpringBootApplication class
        has_spring_boot_app = False
        has_rest_controller = False

        for artifact in artifacts:
            if artifact.path.endswith(".java"):
                content = (workdir / artifact.path).read_text(encoding="utf-8")
                if "@SpringBootApplication" in content:
                    has_spring_boot_app = True
                if "@RestController" in content:
                    has_rest_controller = True

        if not has_spring_boot_app:
            raise ValueError("Missing required component: @SpringBootApplication class")

        if not has_rest_controller:
            raise ValueError("Missing required component: @RestController class")


async def run_implement_agent(ctx: RunContext) -> NodeResult:
    """Handler function for the implement node."""
    agent = ImplementAgent(ctx.llm)
    return await agent.run(ctx)
