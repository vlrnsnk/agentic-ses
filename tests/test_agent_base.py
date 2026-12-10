"""Tests for the agent base class."""

from pathlib import Path

import pytest
from pydantic import BaseModel, Field

from orchestrator.agents.base import Agent
from orchestrator.audit import AuditLog
from orchestrator.context import RunContext
from orchestrator.llm.fake import FakeClient
from orchestrator.models import Artifact, NodeResult, NodeSpec, Status
from orchestrator.state import NodeState, RunState
from orchestrator.workspace import Workspace


class TestOutput(BaseModel):
    """Test output model for the fake agent."""

    message: str
    value: int = Field(ge=0)


class TestAgent(Agent):
    """Tiny test agent that writes a simple artifact."""

    name = "test-agent"
    prompt_file = "test.v1.md"
    output_model = TestOutput
    model = "claude-haiku-5-5"

    def __init__(self, llm: FakeClient | None = None, artifact_content: str = "test output"):
        super().__init__(llm)
        self._artifact_content = artifact_content

    def build_user_prompt(self, ctx: RunContext) -> str:
        return "Return a test message and value."

    async def write_outputs(self, ctx: RunContext, parsed: TestOutput) -> list[Artifact]:
        artifact = ctx.workspace.write(
            rel_path="test_output.txt",
            content=self._artifact_content,
        )
        # Set produced_by to agent name
        artifact = Artifact(path=artifact.path, sha256=artifact.sha256, produced_by=self.name)
        return [artifact]


@pytest.fixture
def test_prompt_file():
    """Create a test prompt file in the orchestrator package prompts directory."""
    prompts_dir = Path(__file__).parent.parent / "orchestrator" / "prompts"
    prompts_dir.mkdir(exist_ok=True)
    prompt_file = prompts_dir / "test.v1.md"
    prompt_file.write_text("You are a test agent. Return JSON with message and value.")
    yield
    # Cleanup
    if prompt_file.exists():
        prompt_file.unlink()


@pytest.fixture
def temp_workdir(tmp_path):
    """Create a temporary workspace."""
    workdir = tmp_path / "workspace"
    workdir.mkdir()
    workspace = Workspace(workdir)
    workspace.init()
    return workdir, workspace


@pytest.mark.asyncio
async def test_agent_base_writes_artifact_and_returns_tokens_cost(test_prompt_file, temp_workdir):
    """Test that a tiny subclass with FakeClient writes its artifact and returns tokens/cost."""
    workdir, workspace = temp_workdir

    # Create fake client with a valid JSON response
    fake_responses = ['{"message": "hello", "value": 42}']
    fake_client = FakeClient(fake_responses)

    # Create agent
    agent = TestAgent(llm=fake_client, artifact_content="test artifact content")

    # Create run state
    run_id = "test-run-123"
    state = RunState(run_id=run_id)
    state.nodes[agent.name] = NodeState(status=Status.PENDING)

    # Create audit log
    audit = AuditLog(workdir / "audit.jsonl")

    # Create node spec
    spec = NodeSpec(id=agent.name)

    # Create run context
    ctx = RunContext(
        run_id=run_id,
        workdir=workdir,
        state=state,
        spec=spec,
        audit=audit,
        workspace=workspace,
    )
    ctx.llm = fake_client

    # Run the agent
    result = await agent.run(ctx)

    # Verify result
    assert isinstance(result, NodeResult)
    assert result.tokens > 0
    assert result.cost_usd == 0.0  # FakeClient has zero cost
    assert len(result.artifacts) == 1
    assert result.artifacts[0].path == "test_output.txt"
    assert result.artifacts[0].produced_by == agent.name

    # Verify artifact was written
    artifact_path = workdir / "test_output.txt"
    assert artifact_path.exists()
    assert artifact_path.read_text() == "test artifact content"

    # Verify audit record
    records = audit.read_all()
    assert len(records) == 1
    record = records[0]
    assert record["node"] == agent.name
    assert record["agent"] == agent.name
    assert record["model"] == agent.model
    assert record["decision"] == "done"
    assert record["tokens"] == result.tokens
    assert record["cost_usd"] == result.cost_usd
    assert "input_hash" in record
    assert "output_hash" in record


@pytest.mark.asyncio
async def test_agent_base_with_multiple_responses(test_prompt_file, temp_workdir):
    """Test agent with multiple fake responses (for repair scenario)."""
    workdir, workspace = temp_workdir

    # First response invalid, second valid (repair)
    fake_responses = [
        '{"message": "bad", "value": "not an int"}',
        '{"message": "fixed", "value": 100}',
    ]
    fake_client = FakeClient(fake_responses)

    agent = TestAgent(llm=fake_client)

    run_id = "test-run-456"
    state = RunState(run_id=run_id)
    state.nodes[agent.name] = NodeState(status=Status.PENDING)

    audit = AuditLog(workdir / "audit.jsonl")
    spec = NodeSpec(id=agent.name)

    ctx = RunContext(
        run_id=run_id,
        workdir=workdir,
        state=state,
        spec=spec,
        audit=audit,
        workspace=workspace,
    )
    ctx.llm = fake_client

    result = await agent.run(ctx)

    # Should succeed after repair
    assert result.tokens > 0
    assert result.cost_usd == 0.0
    assert len(result.artifacts) == 1

    # Audit should have one record
    records = audit.read_all()
    assert len(records) == 1


@pytest.mark.asyncio
async def test_agent_base_llm_not_set_raises(test_prompt_file, temp_workdir):
    """Test that running without LLM client raises an error."""
    workdir, workspace = temp_workdir

    agent = TestAgent(llm=None)  # No LLM client

    run_id = "test-run-789"
    state = RunState(run_id=run_id)
    state.nodes[agent.name] = NodeState(status=Status.PENDING)

    audit = AuditLog(workdir / "audit.jsonl")
    spec = NodeSpec(id=agent.name)

    ctx = RunContext(
        run_id=run_id,
        workdir=workdir,
        state=state,
        spec=spec,
        audit=audit,
        workspace=workspace,
    )
    # Note: not setting ctx.llm

    with pytest.raises(RuntimeError, match="LLM client not set"):
        await agent.run(ctx)
