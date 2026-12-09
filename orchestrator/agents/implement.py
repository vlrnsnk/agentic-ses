"""Implement agent for the orchestrator."""

import json
import shutil
import subprocess
from typing import TypeVar

from pydantic import BaseModel

from orchestrator.agents.base import Agent
from orchestrator.context import RunContext
from orchestrator.llm.base import LLMClient
from orchestrator.models import Artifact, NodeResult
from orchestrator.policy import check_command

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

    def __init__(self, llm: LLMClient | None = None, skip_build: bool = False):
        super().__init__(llm)
        self.skip_build = skip_build
        self._last_compile_error: str | None = None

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

        # Append previous compile error on retry
        if self._last_compile_error:
            parts.append("")
            parts.append(
                "Your previous attempt failed to compile with this output. "
                "Fix it and return the complete corrected file set:"
            )
            parts.append("")
            parts.append(self._last_compile_error)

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

        # Run compile check unless skip_build is set
        if not self.skip_build:
            await self._run_compile_check(ctx.workdir, ctx.audit)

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

    async def _run_compile_check(self, workdir, audit) -> None:
        """Run mvn compile to verify the generated code compiles."""
        # Check if mvn is available
        mvn_path = shutil.which("mvn")
        if not mvn_path:
            # Record skipped compile in audit detail
            audit.append(
                run_id="",
                node="implement",
                decision="retry",  # using retry as a generic decision for recording
                detail="compile_skipped: mvn not installed",
            )
            return

        # Verify command is allowed
        cmd = ["mvn", "-q", "compile"]
        cmd_str = " ".join(cmd)
        violation = check_command(cmd_str)
        if violation:
            raise RuntimeError(f"Compile command blocked by policy: {violation.detail}")

        # Run mvn compile
        try:
            result = subprocess.run(
                cmd,
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=300,
            )

            if result.returncode != 0:
                # Capture first 3000 chars of compiler output
                error_output = result.stdout + result.stderr
                truncated_error = error_output[:3000]
                self._last_compile_error = truncated_error
                raise RuntimeError(f"Compilation failed:\n{truncated_error}") from None

        except subprocess.TimeoutExpired:
            self._last_compile_error = "Compilation timed out after 300 seconds"
            raise RuntimeError(self._last_compile_error) from None
        except Exception as e:
            self._last_compile_error = str(e)
            raise RuntimeError(f"Compile check failed: {e}") from None


async def run_implement_agent(ctx: RunContext) -> NodeResult:
    """Handler function for the implement node."""
    # Get skip_build from context if available
    skip_build = getattr(ctx, "skip_build", False)
    agent = ImplementAgent(ctx.llm, skip_build=skip_build)
    return await agent.run(ctx)
