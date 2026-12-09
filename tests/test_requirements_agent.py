"""Tests for the requirements agent."""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.agents.requirements import (
    RequirementsAgent,
    RequirementsOutput,
    run_requirements_agent,
)
from orchestrator.audit import AuditLog
from orchestrator.context import RunContext
from orchestrator.llm.fake import FakeClient
from orchestrator.models import NodeSpec
from orchestrator.state import RunState as RunStateModel
from orchestrator.workspace import Workspace


def _make_context(workdir: Path, llm: FakeClient) -> RunContext:
    """Create a RunContext for testing."""
    # Initialize workspace
    workspace = Workspace(workdir)
    workspace.init()

    # Create run state
    run_id = "test-run"
    state = RunStateModel(run_id=run_id)

    # Create audit log
    audit = AuditLog(workdir / "audit.jsonl")

    # Create node spec
    spec = NodeSpec(id="requirements", depends_on=[], max_retries=2)

    return RunContext(
        run_id=run_id,
        workdir=workdir,
        state=state,
        spec=spec,
        audit=audit,
        workspace=workspace,
        llm=llm,
    )


@pytest.mark.asyncio
async def test_well_defined_requirement_empty_questions():
    """Well-defined requirement should produce empty open_questions."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        # Write a well-defined requirement
        req_content = """
Build a URL shortener REST API with the following endpoints:
- POST /shorten - Create a short link from a long URL
- GET /{code} - Redirect to the original URL
- GET /stats/{code} - Get click analytics for a link

The service should store links in memory and track click counts per link.
        """.strip()
        (workdir / "requirement.md").write_text(req_content)

        # FakeClient returns valid JSON output
        problem = "Build a URL shortener REST API with create, redirect, and analytics endpoints"
        assumptions = [
            "In-memory storage is sufficient for this scope",
            "No authentication required",
        ]
        risks = [
            "In-memory storage loses data on restart",
            "No rate limiting may allow abuse",
        ]
        fake_output = json.dumps(
            {
                "problem": problem,
                "assumptions": assumptions,
                "open_questions": [],
                "risks": risks,
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)
        result = await run_requirements_agent(ctx)

        # Check result
        assert result is not None
        assert len(result.artifacts) == 1
        assert result.artifacts[0].path == "requirements.json"

        # Read and verify the output
        output_path = workdir / "requirements.json"
        assert output_path.exists()
        output_data = json.loads(output_path.read_text())

        expected_problem = (
            "Build a URL shortener REST API with create, redirect, and analytics endpoints"
        )
        assert output_data["problem"] == expected_problem
        assert "In-memory storage is sufficient for this scope" in output_data["assumptions"]
        assert output_data["open_questions"] == []
        assert "In-memory storage loses data on restart" in output_data["risks"]


@pytest.mark.asyncio
async def test_vague_requirement_non_empty_questions():
    """Vague requirement should produce non-empty open_questions."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        # Write a vague requirement
        req_content = "Make links safer."
        (workdir / "requirement.md").write_text(req_content)

        # FakeClient returns output with open questions
        problem = "Improve link safety for a URL shortener service"
        assumptions = ["Existing URL shortener service exists"]
        open_questions = [
            "What specific threats should be mitigated (malware, phishing, spam)?",
            "Should safety checks be at creation time, redirect time, or both?",
            "Is there an existing blocklist provider to integrate with?",
        ]
        risks = [
            "False positives may block legitimate links",
            "Performance impact of safety checks",
        ]
        fake_output = json.dumps(
            {
                "problem": problem,
                "assumptions": assumptions,
                "open_questions": open_questions,
                "risks": risks,
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)
        result = await run_requirements_agent(ctx)

        # Check result
        assert result is not None
        output_path = workdir / "requirements.json"
        output_data = json.loads(output_path.read_text())

        assert len(output_data["open_questions"]) > 0
        assert "What specific threats should be mitigated" in output_data["open_questions"][0]


@pytest.mark.asyncio
async def test_clarifications_appear_in_prompt():
    """Clarifications file content should appear in the user prompt."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        # Write requirement
        req_content = "Build a URL shortener."
        (workdir / "requirement.md").write_text(req_content)

        # Write clarifications
        clarifications = {
            "answers": {
                "What specific threats should be mitigated?": "Block known malware domains",
                "Should auth be added?": "No auth changes needed",
            }
        }
        (workdir / "clarifications.json").write_text(json.dumps(clarifications))

        fake_output = json.dumps(
            {
                "problem": "Build a URL shortener with malware domain blocking",
                "assumptions": ["No auth changes"],
                "open_questions": [],  # Must be empty when clarifications provided
                "risks": ["False positives in malware detection"],
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)

        # Capture the user prompt by accessing the agent directly
        agent = RequirementsAgent(llm)
        user_prompt = agent.build_user_prompt(ctx)

        # Verify clarifications appear in prompt
        assert "Clarifications" in user_prompt
        assert "Block known malware domains" in user_prompt
        assert "No auth changes needed" in user_prompt


@pytest.mark.asyncio
async def test_requirements_output_model_validation():
    """RequirementsOutput model should validate correctly."""
    # Valid data
    data = {
        "problem": "Test problem",
        "assumptions": ["assumption 1"],
        "open_questions": ["question 1"],
        "risks": ["risk 1"],
    }
    output = RequirementsOutput(**data)
    assert output.problem == "Test problem"
    assert output.assumptions == ["assumption 1"]
    assert output.open_questions == ["question 1"]
    assert output.risks == ["risk 1"]

    # Defaults
    minimal = RequirementsOutput(problem="Minimal")
    assert minimal.assumptions == []
    assert minimal.open_questions == []
    assert minimal.risks == []


@pytest.mark.asyncio
async def test_missing_requirement_file_raises():
    """Missing requirement.md should raise FileNotFoundError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        # Don't create requirement.md

        llm = FakeClient(
            [
                json.dumps(
                    {
                        "problem": "test",
                        "assumptions": [],
                        "open_questions": [],
                        "risks": [],
                    }
                )
            ]
        )
        ctx = _make_context(workdir, llm)

        agent = RequirementsAgent(llm)
        with pytest.raises(FileNotFoundError):
            agent.build_user_prompt(ctx)


@pytest.mark.asyncio
async def test_agent_writes_artifact_with_correct_sha256():
    """Agent should write artifact with correct SHA256."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        req_content = "Build a simple API."
        (workdir / "requirement.md").write_text(req_content)

        fake_output = json.dumps(
            {"problem": "Build a simple API", "assumptions": [], "open_questions": [], "risks": []}
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)
        result = await run_requirements_agent(ctx)

        # Verify artifact
        artifact = result.artifacts[0]
        assert artifact.path == "requirements.json"
        assert artifact.sha256 is not None
        assert len(artifact.sha256) == 64  # SHA256 hex length

        # Verify file content matches artifact
        content = (workdir / "requirements.json").read_text()
        from orchestrator.hashing import sha256_text

        assert artifact.sha256 == sha256_text(content)


def test_requirements_agent_uses_haiku_model():
    """RequirementsAgent should use claude-haiku-5-5 model."""
    from orchestrator.agents.requirements import RequirementsAgent

    assert RequirementsAgent.model == "claude-haiku-5-5"
