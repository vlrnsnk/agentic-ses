"""Security review agent for the orchestrator."""

import json
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from orchestrator.agents.base import Agent
from orchestrator.context import RunContext
from orchestrator.llm.base import LLMClient
from orchestrator.models import Artifact, NodeResult
from orchestrator.policy import scan_network, scan_secrets

T = TypeVar("T", bound=BaseModel)


class Finding(BaseModel):
    """A single security finding."""

    severity: str
    rule: str
    detail: str


class SecurityOutput(BaseModel):
    """Structured output for the security agent."""

    findings: list[Finding] = []


class SecurityAgent(Agent):
    """Agent that performs security review of generated code.

    Performs deterministic scans first (secrets, network usage), then an LLM
    review. Results are merged into findings.json.
    """

    name = "security"
    prompt_file = "security.v1.md"
    output_model = SecurityOutput
    model = "claude-haiku-5-5"

    def __init__(self, llm: LLMClient | None = None):
        super().__init__(llm)

    def _scan_src_files(self, workdir: Path) -> list[Finding]:
        """Run deterministic scans on all files under workdir/src.

        Args:
            workdir: The workspace root directory.

        Returns:
            List of Finding objects from deterministic scans.
        """
        findings = []
        src_dir = workdir / "src"

        if not src_dir.exists():
            return findings

        for file_path in src_dir.rglob("*"):
            if not file_path.is_file():
                continue

            # Skip binary files
            try:
                content = file_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue

            # Get relative path for reporting
            try:
                rel_path = file_path.relative_to(workdir)
            except ValueError:
                rel_path = file_path

            # Scan for secrets
            secret_violation = scan_secrets(content)
            if secret_violation:
                findings.append(
                    Finding(
                        severity="high",
                        rule=secret_violation.rule,
                        detail=f"{rel_path}: {secret_violation.detail}",
                    )
                )

            # Scan for network usage
            network_violation = scan_network(content)
            if network_violation:
                findings.append(
                    Finding(
                        severity="medium",
                        rule=network_violation.rule,
                        detail=f"{rel_path}: {network_violation.detail}",
                    )
                )

        return findings

    def build_user_prompt(self, ctx: RunContext) -> str:
        """Build user prompt with deterministic scan results and source files."""
        workdir = ctx.workdir

        # Run deterministic scans first
        deterministic_findings = self._scan_src_files(workdir)

        # Build the prompt with deterministic findings and source code
        parts = [
            "## Deterministic Scan Results",
            "",
            f"Found {len(deterministic_findings)} finding(s) from deterministic scans:",
            "",
        ]

        if deterministic_findings:
            for finding in deterministic_findings:
                parts.append(f"- [{finding.severity.upper()}] {finding.rule}: {finding.detail}")
        else:
            parts.append("- No deterministic findings")

        parts.extend(
            [
                "",
                "## Source Code to Review",
                "",
            ]
        )

        # Include source files for LLM review (up to a reasonable limit)
        src_dir = workdir / "src"
        if src_dir.exists():
            file_count = 0
            max_files = 20
            for file_path in sorted(src_dir.rglob("*")):
                if file_count >= max_files:
                    parts.append(
                        f"\n... ({max_files} file limit reached, skipping remaining files)"
                    )
                    break

                if not file_path.is_file():
                    continue

                try:
                    content = file_path.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue

                # Skip very large files
                if len(content) > 5000:
                    content = content[:5000] + "\n... (truncated)"

                try:
                    rel_path = file_path.relative_to(workdir)
                except ValueError:
                    rel_path = file_path

                parts.append(f"### {rel_path}")
                parts.append("")
                parts.append("```")
                parts.append(content)
                parts.append("```")
                parts.append("")
                file_count += 1

        parts.append(
            "Review the code for security issues beyond what deterministic scans found. "
            "Return findings in the specified JSON format."
        )

        return "\n".join(parts)

    async def write_outputs(self, ctx: RunContext, parsed: SecurityOutput) -> list[Artifact]:
        """Write the security findings to findings.json, merging with deterministic findings."""
        # Get deterministic findings
        deterministic_findings = self._scan_src_files(ctx.workdir)

        # Combine deterministic and LLM findings
        all_findings = []

        # Add deterministic findings
        for finding in deterministic_findings:
            all_findings.append(finding.model_dump())

        # Add LLM findings
        for finding in parsed.findings:
            all_findings.append(finding.model_dump())

        # Write findings.json
        content = json.dumps({"findings": all_findings}, indent=2)
        artifact = ctx.workspace.write("findings.json", content)

        return [artifact]


async def run_security_agent(ctx: RunContext) -> NodeResult:
    """Handler function for the security node."""
    agent = SecurityAgent(ctx.llm)
    return await agent.run(ctx)
