"""Implement agent for the orchestrator."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from orchestrator.agents.base import Agent
from orchestrator.context import RunContext
from orchestrator.llm.base import LLMClient
from orchestrator.llm.structured import StructuredOutputError, complete_structured
from orchestrator.models import Artifact, NodeResult
from orchestrator.policy import check_command
from orchestrator.workspace import PolicyError

T = TypeVar("T", bound=BaseModel)


class FileOutput(BaseModel):
    """Single file output from the implement agent."""

    path: str
    content: str


class ImplementOutput(BaseModel):
    """Structured output for the implement agent."""

    files: list[FileOutput] = []


class ImplementAgentError(Exception):
    """Error raised by the implement agent that carries tokens and cost."""

    def __init__(
        self,
        message: str,
        tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        super().__init__(message)
        self.tokens = tokens
        self.cost_usd = cost_usd


class ImplementAgent(Agent):
    """Agent that produces implementation files from design."""

    name = "implement"
    prompt_file = "implement.v1.md"
    output_model = ImplementOutput
    model = "claude-sonnet-5-5"

    def __init__(self, llm: LLMClient | None = None, skip_build: bool = False):
        super().__init__(llm)
        self.skip_build = skip_build
        self._last_rejection_error: str | None = None
        self._last_file_paths: list[str] = []
        self._brownfield: bool | None = None  # Cached brownfield detection

    def _is_brownfield(self, workdir: Path) -> bool:
        """Detect if this is a brownfield project (has analysis.json or existing src/main).

        Result is cached on first call to avoid false positives after agent writes files.
        """
        if self._brownfield is None:
            self._brownfield = (workdir / "analysis.json").exists() or (
                workdir / "src" / "main" / "java"
            ).exists()
        return self._brownfield

    def _extract_surefire_failures(self, output: str) -> str:
        """Extract surefire test failure lines from Maven output.

        Prefers them over Spring startup logs.
        """
        # Look for typical surefire failure patterns
        lines = output.splitlines()
        failure_lines = []

        pattern_list = [
            "FAILURE!",
            "Tests run:",
            "Failures:",
            "Errors:",
            "Skipped:",
            "<<< FAILURE!",
            "<<< ERROR!",
            "FAILED",
            "test.*FAILED",
            "AssertionError",
            "assertion failed",
            "Expected:",
            "Actual:",
            "org.junit",
            "org.assertj",
            "org.opentest4j",
        ]
        re_class_method = re.compile(r"[A-Z][a-zA-Z]*Test[a-zA-Z]*\.[a-zA-Z]*\(.*\)")
        re_method_failed = re.compile(r"test[A-Z][a-zA-Z]*\s+(FAILED|ERROR)")

        for line in lines:
            if (
                any(p in line for p in pattern_list)
                or re_class_method.search(line)
                or re_method_failed.search(line)
            ):
                failure_lines.append(line)

        if failure_lines:
            return "\n".join(failure_lines[:50])  # Limit to first 50 failure lines

        # Fallback: return first 3000 chars of full output
        return output[:3000]

    def _read_existing_src_files(self, workdir: Path) -> str:
        """Read all existing Java files under src/main/java for brownfield context."""
        src_main = workdir / "src" / "main" / "java"
        if not src_main.exists():
            return "(no existing src/main/java directory)"

        java_files = list(src_main.rglob("*.java"))
        if not java_files:
            return "(src/main/java exists but contains no .java files)"

        parts = ["## Existing Source Files (src/main/java)", ""]
        for java_file in sorted(java_files):
            try:
                rel_path = java_file.relative_to(workdir)
                content = java_file.read_text(encoding="utf-8")
                parts.append(f"### {rel_path}")
                parts.append("")
                parts.append("```java")
                parts.append(content)
                parts.append("```")
                parts.append("")
            except Exception as e:
                parts.append(f"### {java_file} (error reading: {e})")
                parts.append("")
        return "\n".join(parts)

    def _read_analysis(self, workdir: Path) -> str:
        """Read analysis.json if present."""
        analysis_path = workdir / "analysis.json"
        if not analysis_path.exists():
            return "(no analysis.json found)"
        try:
            content = analysis_path.read_text(encoding="utf-8")
            return f"## Codebase Analysis (analysis.json)\n\n{content}\n"
        except Exception:
            return "(error reading analysis.json)"

    def build_user_prompt(self, ctx: RunContext) -> str:
        """Build user prompt with design, OpenAPI spec, and brownfield context."""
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

        # Detect brownfield mode
        is_brownfield = self._is_brownfield(workdir)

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
        ]

        if is_brownfield:
            parts.extend(
                [
                    "## Brownfield Mode: Enhance Existing Codebase",
                    "",
                    "This is a brownfield project. You must enhance the existing codebase, "
                    "not rewrite it.",
                    "Return ONLY new or changed files with complete content.",
                    "Do NOT rewrite untouched files. Do NOT break existing endpoints.",
                    "The template pom.xml is already provided and will be kept unchanged.",
                    "",
                    (
                        "Existing tests share one client IP. Rate limiting and expiry "
                        "must not break them; follow the clarification about configurable "
                        "limits and a test application.properties."
                    ),
                    "",
                    self._read_analysis(workdir),
                    "",
                    self._read_existing_src_files(workdir),
                    "",
                ]
            )
        else:
            parts.append("## Greenfield Mode: Create New Application")
            parts.append("")

        parts.append("Produce the structured implementation output as specified.")

        # Append previous rejection feedback on retry
        if self._last_rejection_error:
            parts.append("")
            if "Compilation failed" in self._last_rejection_error:
                # Keep compiler-output variant for compile errors
                parts.append(
                    "Your previous attempt failed to compile with this output. "
                    "Fix it and return the complete corrected file set:"
                )
                parts.append("")
                parts.append(self._last_rejection_error)
            elif "Tests failed" in self._last_rejection_error:
                # Test failure variant for brownfield
                parts.append(
                    "Your change broke existing tests: "
                    f"{self._last_rejection_error}. "
                    "Fix the main code. Do not edit or delete existing tests "
                    "unless the requirement explicitly changes that behavior."
                )
                parts.append("")
            else:
                # Generalized rejection feedback for all other errors
                file_paths_str = (
                    ", ".join(self._last_file_paths) if self._last_file_paths else "none"
                )
                parts.append(
                    f"Your previous attempt was rejected: {self._last_rejection_error}. "
                    f"The file paths you returned were: {file_paths_str}. "
                    "Return the complete corrected file set."
                )

        return "\n".join(parts)

    async def write_outputs(self, ctx: RunContext, parsed: ImplementOutput) -> list[Artifact]:
        """Write the parsed implementation files as artifacts."""
        artifacts = []

        # First, write the template pom.xml to the workspace root
        template_pom_path = Path(__file__).parent.parent / "templates" / "pom.xml"
        template_pom_content = template_pom_path.read_text(encoding="utf-8")
        pom_artifact = ctx.workspace.write("pom.xml", template_pom_content)
        artifacts.append(pom_artifact)

        # Track if LLM provided a pom.xml to log in audit
        llm_provided_pom = False
        llm_pom_path = None

        # Write LLM-provided files, skipping any pom.xml
        for file_output in parsed.files:
            if file_output.path.endswith("pom.xml"):
                llm_provided_pom = True
                llm_pom_path = file_output.path
                continue
            # workspace.write handles policy checks (path traversal, secrets, network)
            artifact = ctx.workspace.write(file_output.path, file_output.content)
            artifacts.append(artifact)

        # Log if LLM provided pom.xml (it was ignored)
        if llm_provided_pom:
            ctx.audit.append(
                run_id=ctx.run_id,
                node=ctx.spec.id,
                decision="retry",  # using retry as a generic decision for recording
                agent=self.name,
                model=self.model,
                detail=f"llm pom.xml ignored: {llm_pom_path}",
            )

        # Validate completeness of the Spring Boot application
        self._validate_completeness(artifacts, ctx.workdir)

        # Run build check unless skip_build is set
        if not self.skip_build:
            is_brownfield = self._is_brownfield(ctx.workdir)
            if is_brownfield:
                await self._run_test_check(ctx.workdir, ctx.audit)
            else:
                await self._run_compile_check(ctx.workdir, ctx.audit)

        return artifacts

    def _validate_completeness(self, artifacts: list[Artifact], workdir) -> None:
        """Validate that the Spring Boot app has all required components.

        In brownfield mode, scans the entire workspace src/main/java (not just new artifacts).
        In greenfield mode, scans only the newly written artifacts.
        """
        # pom.xml is always written from template
        has_spring_boot_app = False
        has_rest_controller = False

        # Determine which files to scan
        has_analysis = (workdir / "analysis.json").exists()
        has_src = (workdir / "src" / "main" / "java").exists()
        is_brownfield = has_analysis or has_src

        if is_brownfield:
            # Scan ALL Java files in src/main/java
            src_main = workdir / "src" / "main" / "java"
            if src_main.exists():
                java_files = list(src_main.rglob("*.java"))
                for java_file in java_files:
                    try:
                        content = java_file.read_text(encoding="utf-8")
                        if "@SpringBootApplication" in content:
                            has_spring_boot_app = True
                        if "@RestController" in content:
                            has_rest_controller = True
                    except Exception:
                        pass  # Skip unreadable files
        else:
            # Greenfield: scan only newly written artifacts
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

    async def _run_test_check(self, workdir, audit) -> None:
        """Run mvn test to verify existing tests pass (brownfield mode)."""
        # Check if mvn is available
        mvn_path = shutil.which("mvn")
        if not mvn_path:
            # Record skipped test in audit detail
            audit.append(
                run_id="",
                node="implement",
                decision="retry",  # using retry as a generic decision for recording
                detail="test_skipped: mvn not installed",
            )
            return

        # Verify command is allowed
        cmd = ["mvn", "-q", "test"]
        cmd_str = " ".join(cmd)
        violation = check_command(cmd_str)
        if violation:
            raise RuntimeError(f"Test command blocked by policy: {violation.detail}")

        # Run mvn test
        try:
            result = subprocess.run(
                cmd,
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=300,
            )

            if result.returncode != 0:
                # Capture output, preferring surefire failure lines
                error_output = result.stdout + result.stderr
                failure_excerpt = self._extract_surefire_failures(error_output)
                self._last_test_error = failure_excerpt
                raise RuntimeError(f"Tests failed:\n{failure_excerpt}") from None

        except subprocess.TimeoutExpired:
            self._last_test_error = "Tests timed out after 300 seconds"
            raise RuntimeError(self._last_test_error) from None
        except Exception as e:
            self._last_test_error = str(e)
            raise RuntimeError(f"Test check failed: {e}") from None

    async def run(self, ctx: RunContext) -> NodeResult:
        """Run the agent: build prompt, call LLM, validate, write artifacts, audit.

        Overrides base to capture tokens/cost on any error from write_outputs.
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

        # Store file paths for potential retry feedback
        self._last_file_paths = [f.path for f in parsed.files]

        try:
            # Write artifacts
            artifacts = await self.write_outputs(ctx, parsed)
        except Exception as e:
            # Store rejection error for retry feedback (keep _last_file_paths for retry prompt)
            error_msg = str(e)
            is_known_error = (
                "Compilation failed" in error_msg
                or "Missing required" in error_msg
                or "Tests failed" in error_msg
            )
            if is_known_error:
                self._last_rejection_error = error_msg
            elif isinstance(e, PolicyError):
                self._last_rejection_error = f"Policy violation: {error_msg}"
            else:
                policy_keywords = (
                    "directory_traversal",
                    "aws_access_key",
                    "anthropic_api_key",
                    "password_assignment",
                    "env_file",
                    "git_directory",
                    "absolute_path",
                    "network_usage",
                    "rm_rf",
                    "git_push_force",
                    "curl_pipe_shell",
                    "sudo",
                    "cost_cap_exceeded",
                )
                if any(kw in error_msg for kw in policy_keywords):
                    self._last_rejection_error = f"Policy violation: {error_msg}"
                elif "validation" in error_msg.lower() or "ValidationError" in type(e).__name__:
                    self._last_rejection_error = f"Schema validation error: {error_msg}"
                else:
                    self._last_rejection_error = error_msg

            # Wrap with tokens/cost if not already a StructuredOutputError or ImplementAgentError
            if isinstance(e, (StructuredOutputError, ImplementAgentError)):
                raise
            raise ImplementAgentError(error_msg, tokens=total_tokens, cost_usd=total_cost) from e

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

        # Clear rejection error on success
        self._last_rejection_error = None
        self._last_file_paths = []

        return NodeResult(
            artifacts=artifacts,
            tokens=total_tokens,
            cost_usd=total_cost,
            summary=f"Agent {self.name} produced {len(artifacts)} artifact(s)",
        )


async def run_implement_agent(ctx: RunContext) -> NodeResult:
    """Handler function for the implement node."""
    # Get skip_build from context if available
    skip_build = getattr(ctx, "skip_build", False)
    agent = ImplementAgent(ctx.llm, skip_build=skip_build)
    return await agent.run(ctx)
