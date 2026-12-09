"""Generic file output agent for the orchestrator."""

import json
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from orchestrator.agents.base import Agent
from orchestrator.context import RunContext
from orchestrator.llm.base import LLMClient
from orchestrator.models import Artifact, NodeResult

T = TypeVar("T", bound=BaseModel)


class FileOutput(BaseModel):
    """Single file output from a file output agent."""

    path: str
    content: str


class FileOutputModel(BaseModel):
    """Structured output for file output agents."""

    files: list[FileOutput] = []


class FileOutputAgent(Agent):
    """Generic agent that reads named input artifacts and writes output files.

    This agent can be used for test-plan, tests, docs, and similar agents that
    produce multiple files from structured input artifacts.
    """

    name: str
    prompt_file: str
    output_model = FileOutputModel
    model = "claude-haiku-5-5"

    def __init__(
        self,
        name: str,
        prompt_file: str,
        inputs: list[str],
        output_dir: str,
        llm: LLMClient | None = None,
    ):
        """Initialize the generic file output agent.

        Args:
            name: Unique identifier for the agent.
            prompt_file: Name of the prompt file in prompts/ directory.
            inputs: List of input artifact names (without extension) to read from workdir.
            output_dir: Output directory prefix for written files.
            llm: LLM client to use.
        """
        super().__init__(llm)
        self.name = name
        self.prompt_file = prompt_file
        self._inputs = inputs
        self._output_dir = output_dir

    def _is_brownfield(self, workdir: Path) -> bool:
        """Detect if this is a brownfield project."""
        return (workdir / "analysis.json").exists()

    def _read_existing_test_files(self, workdir: Path) -> str:
        """Read all existing test files under src/test/java for brownfield context."""
        test_dir = workdir / "src" / "test" / "java"
        if not test_dir.exists():
            return "(no existing src/test/java directory)"

        java_files = list(test_dir.rglob("*.java"))
        if not java_files:
            return "(src/test/java exists but contains no .java files)"

        parts = ["## Existing Test Files (src/test/java)", ""]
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

    def build_user_prompt(self, ctx: RunContext) -> str:
        """Build user prompt by reading all input artifacts."""
        workdir = ctx.workdir
        parts = []

        for input_name in self._inputs:
            # First try file inputs with common extensions
            input_path = None
            for ext in [".json", ".yaml", ".yml", ".md", ".txt"]:
                candidate = workdir / f"{input_name}{ext}"
                if candidate.exists():
                    input_path = candidate
                    break

            if input_path is None:
                # Also check in design/ subdirectory
                for ext in [".json", ".yaml", ".yml", ".md", ".txt"]:
                    candidate = workdir / "design" / f"{input_name}{ext}"
                    if candidate.exists():
                        input_path = candidate
                        break

            if input_path is not None:
                # Found as a file
                content = input_path.read_text(encoding="utf-8")
                try:
                    # Pretty-print JSON/YAML if possible
                    if input_path.suffix in [".json"]:
                        parsed = json.loads(content)
                        content = json.dumps(parsed, indent=2)
                except json.JSONDecodeError:
                    pass  # Use raw text
            else:
                # Check if it's a directory input (e.g., src/main/java)
                dir_path = workdir / input_name
                if dir_path.exists() and dir_path.is_dir():
                    # Read all Java files in the directory
                    java_files = list(dir_path.rglob("*.java"))
                    if not java_files:
                        content = f"(Directory {input_name} exists but contains no .java files)"
                    else:
                        file_contents = []
                        for java_file in sorted(java_files):
                            rel_path = java_file.relative_to(workdir)
                            file_content = java_file.read_text(encoding="utf-8")
                            file_contents.append(f"### {rel_path}\n\n```java\n{file_content}\n```")
                        content = "\n\n".join(file_contents)
                else:
                    raise FileNotFoundError(f"Input artifact not found: {input_name}")

            parts.extend(
                [
                    f"## {input_name.replace('_', ' ').title()}",
                    "",
                    content.strip(),
                    "",
                ]
            )

        # Add brownfield context for tests agent
        if self.name == "tests" and self._is_brownfield(workdir):
            parts.extend(
                [
                    "## Brownfield Mode: Add Tests for New Behavior Only",
                    "",
                    "This is a brownfield project. Existing tests must continue to pass.",
                    "Generate tests ONLY for the new behavior (expiry, rate limiting).",
                    "Create NEW test files — do NOT overwrite or modify existing test files.",
                    "Follow the existing test patterns and conventions.",
                    "",
                    self._read_existing_test_files(workdir),
                    "",
                ]
            )

        parts.append("Produce the structured output as specified.")
        return "\n".join(parts)

    async def write_outputs(self, ctx: RunContext, parsed: FileOutputModel) -> list[Artifact]:
        """Write the parsed output files as artifacts."""
        artifacts = []

        for file_output in parsed.files:
            # Prepend output_dir if the path doesn't already start with it
            path = file_output.path
            should_prepend = (
                self._output_dir
                and self._output_dir != "."
                and not path.startswith(self._output_dir + "/")
            )
            if should_prepend:
                path = f"{self._output_dir}/{path}"

            # workspace.write handles policy checks (path traversal, secrets, network)
            artifact = ctx.workspace.write(path, file_output.content)
            artifacts.append(artifact)

        return artifacts


def create_file_output_agent(
    name: str,
    prompt_file: str,
    inputs: list[str],
    output_dir: str,
    llm: LLMClient | None = None,
) -> FileOutputAgent:
    """Factory function to create a FileOutputAgent instance.

    Args:
        name: Unique identifier for the agent.
        prompt_file: Name of the prompt file in prompts/ directory.
        inputs: List of input artifact names to read from workdir.
        output_dir: Output directory prefix for written files.
        llm: LLM client to use.

    Returns:
        Configured FileOutputAgent instance.
    """
    return FileOutputAgent(name, prompt_file, inputs, output_dir, llm)


# Pre-configured agents for the pipeline


def TestPlanAgent(llm=None):  # noqa: N802
    """Create a test_plan agent."""
    return create_file_output_agent(
        name="test_plan",
        prompt_file="test_plan.v1.md",
        inputs=["design", "openapi"],
        output_dir=".",
        llm=llm,
    )


def TestsAgent(llm=None):  # noqa: N802
    """Create a tests agent."""
    agent = create_file_output_agent(
        name="tests",
        prompt_file="tests.v1.md",
        inputs=["design", "openapi", "test-plan", "src/main/java"],
        output_dir="src/test/java",
        llm=llm,
    )
    agent.model = "claude-sonnet-5-5"
    return agent


def DocsAgent(llm=None):  # noqa: N802
    """Create a docs agent."""
    return create_file_output_agent(
        name="docs",
        prompt_file="docs.v1.md",
        inputs=["design", "openapi"],
        output_dir="docs",
        llm=llm,
    )


async def run_test_plan_agent(ctx: RunContext) -> NodeResult:
    """Handler function for the test_plan node."""
    agent = TestPlanAgent(ctx.llm)
    return await agent.run(ctx)


async def run_tests_agent(ctx: RunContext) -> NodeResult:
    """Handler function for the tests node."""
    agent = TestsAgent(ctx.llm)
    return await agent.run(ctx)


async def run_docs_agent(ctx: RunContext) -> NodeResult:
    """Handler function for the docs node."""
    agent = DocsAgent(ctx.llm)
    return await agent.run(ctx)
