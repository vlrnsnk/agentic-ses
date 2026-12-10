"""Codebase analysis agent for brownfield projects."""

import json
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from orchestrator.agents.base import Agent
from orchestrator.context import RunContext
from orchestrator.llm.base import LLMClient
from orchestrator.models import Artifact, NodeResult

T = TypeVar("T", bound=BaseModel)


class AnalysisOutput(BaseModel):
    """Structured output for the analysis agent."""

    impacted_files: list[str] = []  # EXISTING files that will be modified (must exist in workspace)
    new_files: list[str] = []  # Files that do not exist yet and will be created
    impacted_apis: list[str] = []
    data_flows: list[str] = []
    risks: list[str] = []


class AnalysisAgent(Agent):
    """Agent that analyzes an existing codebase for brownfield impact assessment.

    Performs deterministic file tree scan and reads first 2KB of each file
    (up to 40 files), then uses LLM to identify impacted files, APIs,
    data flows, and risks for a new requirement.
    """

    name = "analysis"
    prompt_file = "analysis.v1.md"
    output_model = AnalysisOutput
    model = "claude-haiku-5-5"

    def __init__(self, llm: LLMClient | None = None):
        super().__init__(llm)

    def _scan_baseline(self, baseline_dir: Path) -> dict:
        """Scan baseline directory for file tree and file contents.

        Args:
            baseline_dir: The baseline directory to scan.

        Returns:
            Dictionary with 'tree' (list of relative paths) and 'files'
            (dict of path -> first 2KB content).
        """
        if not baseline_dir.exists():
            return {"tree": [], "files": {}}

        all_files = []
        for file_path in baseline_dir.rglob("*"):
            if not file_path.is_file():
                continue

            # Skip .git directory
            try:
                rel_path = file_path.relative_to(baseline_dir)
                if any(part == ".git" for part in rel_path.parts):
                    continue
            except ValueError:
                continue

            all_files.append((rel_path, file_path))

        # Sort for deterministic output
        all_files.sort(key=lambda x: str(x[0]))

        # Cap at 40 files
        all_files = all_files[:40]

        tree = [str(rel) for rel, _ in all_files]
        files_content = {}

        for rel_path, abs_path in all_files:
            try:
                content = abs_path.read_text(encoding="utf-8")
                # Limit to first 2KB
                if len(content) > 2048:
                    content = content[:2048] + "\n... (truncated)"
                files_content[str(rel_path)] = content
            except UnicodeDecodeError:
                files_content[str(rel_path)] = "<binary file>"
            except OSError:
                files_content[str(rel_path)] = "<unreadable>"

        return {"tree": tree, "files": files_content}

    def build_user_prompt(self, ctx: RunContext) -> str:
        """Build user prompt with codebase scan and requirement."""
        workdir = ctx.workdir

        # Read the requirement
        req_path = workdir / "requirement.md"
        if not req_path.exists():
            raise FileNotFoundError(f"Requirement file not found: {req_path}")
        requirement_text = req_path.read_text(encoding="utf-8")

        # Find baseline directory - it's copied into the workspace
        baseline_dir = workdir / "baseline"
        if not baseline_dir.exists():
            # Check if baseline was copied directly into workdir
            # by looking for src/ or other common dirs
            if (workdir / "src").exists():
                baseline_dir = workdir
            else:
                raise FileNotFoundError(f"Baseline directory not found: {baseline_dir}")

        # Scan the baseline
        scan_result = self._scan_baseline(baseline_dir)

        # Build the prompt
        parts = [
            "## New Requirement",
            "",
            requirement_text.strip(),
            "",
            "## Codebase File Tree",
            "",
        ]

        if scan_result["tree"]:
            for path in scan_result["tree"]:
                parts.append(f"- {path}")
        else:
            parts.append("- (empty)")

        parts.extend(
            [
                "",
                "## File Contents (first 2KB each, max 40 files)",
                "",
            ]
        )

        for rel_path, content in scan_result["files"].items():
            parts.append(f"### {rel_path}")
            parts.append("")
            parts.append("```")
            parts.append(content)
            parts.append("```")
            parts.append("")

        parts.append(
            "Analyze the codebase and identify what would be impacted by the new requirement. "
            "Return the analysis in the specified JSON format."
        )

        return "\n".join(parts)

    async def write_outputs(self, ctx: RunContext, parsed: AnalysisOutput) -> list[Artifact]:
        """Write the analysis to analysis.json."""
        output_data = parsed.model_dump()
        content = json.dumps(output_data, indent=2)
        artifact = ctx.workspace.write("analysis.json", content)
        return [artifact]


async def run_analysis_agent(ctx: RunContext) -> NodeResult:
    """Handler function for the analysis node."""
    agent = AnalysisAgent(ctx.llm)
    return await agent.run(ctx)
